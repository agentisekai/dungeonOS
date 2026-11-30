"""Room contracts, manifests, and wire envelopes for Dungeon OS.

Works standalone with standard-library validation and seamlessly upgrades to
Pydantic v2 (`BaseModel`) when installed on the Control Plane or Compute Node.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SAFE_REL_PATH_RE = re.compile(r"^[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]+)*$")
MAX_FILES_PER_ROOM = 128
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB


def validate_safe_rel_path(rel_path: str) -> str:
    """Reject absolute paths, parent traversal ('..'), or empty/unsafe path segments."""
    if not rel_path or rel_path.startswith("/") or "\\" in rel_path:
        raise ValueError(f"Unsafe or absolute artifact path: {rel_path!r}")
    parts = rel_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Path traversal segment prohibited in: {rel_path!r}")
    if not SAFE_REL_PATH_RE.match(rel_path):
        raise ValueError(f"Path contains disallowed characters: {rel_path!r}")
    return rel_path


@dataclass(frozen=True)
class ArtifactBlob:
    """Content-addressed file payload shipped over ZeroMQ (zero shared filesystem)."""

    rel_path: str
    content_b64: str
    sha256: str
    executable: bool = False

    def __post_init__(self) -> None:
        validate_safe_rel_path(self.rel_path)
        raw = base64.b64decode(self.content_b64.encode("ascii"))
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError(
                f"Artifact {self.rel_path!r} exceeds MAX_FILE_BYTES ({ len(raw)} > {MAX_FILE_BYTES})"
            )
        digest = hashlib.sha256(raw).hexdigest()
        if digest != self.sha256:
            raise ValueError(
                f"SHA-256 mismatch for {self.rel_path!r}: expected {self.sha256}, got {digest}"
            )

    @classmethod
    def from_bytes(
        cls, rel_path: str, data: bytes, executable: bool = False
    ) -> ArtifactBlob:
        validate_safe_rel_path(rel_path)
        return cls(
            rel_path=rel_path,
            content_b64=base64.b64encode(data).decode("ascii"),
            sha256=hashlib.sha256(data).hexdigest(),
            executable=executable,
        )

    @classmethod
    def from_file(cls, rel_path: str, host_path: Path) -> ArtifactBlob:
        data = host_path.read_bytes()
        is_exec = bool(host_path.stat().st_mode & 0o111)
        return cls.from_bytes(rel_path=rel_path, data=data, executable=is_exec)

    def decode_bytes(self) -> bytes:
        return base64.b64decode(self.content_b64.encode("ascii"))


@dataclass
class RoomContract:
    """Gatekeeper verification contract for a Room encounter."""

    room_id: str
    required_files: list[str] = field(default_factory=list)
    json_schemas: dict[str, dict[str, Any]] = field(default_factory=dict)
    test_suite: str | None = None
    forbid_symlinks: bool = True
    max_output_files: int = MAX_FILES_PER_ROOM
    acceptance: dict[str, Any] | None = None
    qualification: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if not self.room_id or not self.room_id.strip():
            raise ValueError("room_id must be a non-empty string")
        for f in self.required_files:
            validate_safe_rel_path(f)
        for f in self.json_schemas:
            validate_safe_rel_path(f)
        if self.test_suite is not None:
            validate_safe_rel_path(self.test_suite)
        if (self.acceptance is None) != (self.qualification is None):
            raise ValueError("Acceptance policy and qualification must be supplied together")
        if self.acceptance is not None:
            from .acceptance import validate_policy
            validate_policy(self.acceptance)
            if len(set(self.required_files)) != len(self.required_files):
                raise ValueError("Duplicate declared output")
            checked_outputs = {c["path"] for c in self.acceptance["checks"] if c["kind"] != "input_sha256"}
            if checked_outputs != set(self.required_files):
                raise ValueError("Every declared artifact requires acceptance evidence")
            if any(p.split("/")[0] == ".dungeon-acceptance" for p in self.required_files):
                raise ValueError("Acceptance evidence namespace is reserved")
            for check in self.acceptance["checks"]:
                if check["kind"] != "input_sha256" and check["path"] not in self.required_files:
                    raise ValueError("Acceptance evidence must refer to declared output")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoomContract:
        return cls(**data)


@dataclass
class RoomManifest:
    """Phase 1 (Scoping) manifest packed by the Quartermaster on the Mac Mini."""

    room_id: str
    card_id: str
    party_member: str  # e.g., "codex", "claude-code", "kev-4b", "laya"
    worker_cmd: list[str]
    input_slice: list[ArtifactBlob] = field(default_factory=list)
    gatekeeper_tests: list[ArtifactBlob] = field(default_factory=list)
    contract: RoomContract | None = None
    allow_egress: bool = False
    timeout_sec: int = 300
    memory_max: str = "8G"
    cpu_quota: str = "400%"
    tasks_max: int = 256
    scoped_env: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.room_id:
            raise ValueError("room_id is required")
        if not self.worker_cmd:
            raise ValueError("worker_cmd must be a non-empty command list")
        if len(self.input_slice) > MAX_FILES_PER_ROOM:
            raise ValueError(f"input_slice exceeds {MAX_FILES_PER_ROOM} files")
        for k in self.scoped_env:
            if k in ("HOME", "SSH_AUTH_SOCK", "AWS_SHARED_CREDENTIALS_FILE"):
                raise ValueError(f"Forbidden host-leaking env key in scoped_env: {k}")

    def to_json(self) -> str:
        payload = asdict(self)
        return json.dumps(payload, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, raw_json: str) -> RoomManifest:
        data = json.loads(raw_json)
        input_slice = [ArtifactBlob(**b) for b in data.pop("input_slice", [])]
        gatekeeper_tests = [ArtifactBlob(**b) for b in data.pop("gatekeeper_tests", [])]
        contract_data = data.pop("contract", None)
        contract = RoomContract.from_dict(contract_data) if contract_data else None
        return cls(
            input_slice=input_slice,
            gatekeeper_tests=gatekeeper_tests,
            contract=contract,
            **data,
        )


@dataclass
class RoomDispatchEnvelope:
    """ZeroMQ message envelope sent from Mac Mini ROUTER to Compute Node DEALER."""

    envelope_id: str
    target_node: str
    manifest: RoomManifest

    def to_bytes(self) -> bytes:
        return json.dumps(
            {
                "envelope_id": self.envelope_id,
                "target_node": self.target_node,
                "manifest": json.loads(self.manifest.to_json()),
            }
        ).encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes) -> RoomDispatchEnvelope:
        d = json.loads(raw.decode("utf-8"))
        manifest = RoomManifest.from_json(json.dumps(d["manifest"]))
        return cls(
            envelope_id=d["envelope_id"],
            target_node=d["target_node"],
            manifest=manifest,
        )


@dataclass
class RoomResultEnvelope:
    """ZeroMQ reply sent from Compute Node DEALER back to Mac Mini Control Plane."""

    envelope_id: str
    room_id: str
    node_name: str
    worker_exit_code: int
    worker_stdout: str
    worker_stderr: str
    gate_passed: bool
    gate_report: str
    output_loot: list[ArtifactBlob] = field(default_factory=list)
    graveyard_loot: list[ArtifactBlob] = field(default_factory=list)
    room_wiped: bool = False
    acceptance_receipt: dict[str, Any] | None = None

    def to_bytes(self) -> bytes:
        return json.dumps(asdict(self)).encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes) -> RoomResultEnvelope:
        d = json.loads(raw.decode("utf-8"))
        output_loot = [ArtifactBlob(**b) for b in d.pop("output_loot", [])]
        graveyard_loot = [ArtifactBlob(**b) for b in d.pop("graveyard_loot", [])]
        return cls(output_loot=output_loot, graveyard_loot=graveyard_loot, **d)


@dataclass(frozen=True)
class NodeCapabilities:
    """Registered Compute Node metadata (any Linux or WSL2 machine)."""

    node_name: str
    endpoint: str
    supported_models: tuple[str, ...]
    max_concurrent_rooms: int = 4
    isolation_backend: str = "bwrap"  # "bwrap" on Linux/WSL2, "dev" ONLY in explicit unit tests
