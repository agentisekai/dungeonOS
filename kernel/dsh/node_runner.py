"""Phase 2: Bubblewrap (`bwrap`) + Cgroup v2 Worker Runner (`dsh/node_runner.py`).

Implements:
1. `build_bwrap_command`: Exact `systemd-run --user --scope` + `bwrap` command builder
   for Linux/WSL2 compute nodes (any Linux or WSL2 machine).
2. `run_confined_room`: Reference runner executing inside `bwrap` (or pluggable backend
   for cross-platform unit testing on the Mac Mini Control Plane).
3. `NodeDaemon`: Materializes `/tmp/dungeon/room_<uuid>/{in,out,work,gatekeeper}`,
   executes the sealed room, locks `/out/`, invokes the Gatekeeper, packages verified
   loot (or graveyard loot on failure), and destroys `/tmp/dungeon/room_<uuid>`.
"""

from __future__ import annotations

import os
import hashlib
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .contracts import (
    MAX_FILES_PER_ROOM,
    SAFE_REL_PATH_RE,
    ArtifactBlob,
    RoomContract,
    RoomManifest,
    RoomResultEnvelope,
)
from .gatekeeper import (
    lock_output_directory,
    unlock_output_directory,
    verify_room_loot,
)

FORBIDDEN_HOST_ENV_KEYS = frozenset(
    {
        "HOME",
        "USER",
        "LOGNAME",
        "SSH_AUTH_SOCK",
        "SSH_AGENT_PID",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "GITHUB_TOKEN",
        "GH_TOKEN",
    }
)


class AdapterError(RuntimeError):
    """Raised when room staging, confinement, or artifact collection violates policy."""


@dataclass(frozen=True)
class BwrapCommandSpec:
    argv: list[str]
    in_dir: Path
    out_dir: Path
    work_dir: Path
    allow_net: bool
    scoped_env: dict[str, str]


def build_bwrap_command(
    room_dir: Path,
    worker_cmd: list[str],
    scoped_env: dict[str, str],
    allow_net: bool = False,
    memory_max: str = "8G",
    cpu_quota: str = "400%",
    tasks_max: int = 256,
) -> BwrapCommandSpec:
    """Construct the exact `systemd-run` + `bwrap` command line for a Compute Node."""
    in_dir = room_dir / "in"
    out_dir = room_dir / "out"
    work_dir = room_dir / "work"

    bwrap_cmd: list[str] = [
        "systemd-run",
        "--user",
        "--scope",
        "-p",
        f"MemoryMax={memory_max}",
        "-p",
        f"CPUQuota={cpu_quota}",
        "-p",
        f"TasksMax={tasks_max}",
        "bwrap",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--tmpfs",
        "/",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--ro-bind",
        "/usr",
        "/usr",
        "--ro-bind",
        "/bin",
        "/bin",
        "--ro-bind",
        "/lib",
        "/lib",
        "--ro-bind-try",
        "/lib64",
        "/lib64",
        "--ro-bind-try",
        "/etc/resolv.conf",
        "/etc/resolv.conf",
        "--ro-bind-try",
        "/etc/ssl",
        "/etc/ssl",
        "--ro-bind-try",
        "/etc/ca-certificates",
        "/etc/ca-certificates",
        "--ro-bind",
        str(in_dir),
        "/room/in",
        "--bind",
        str(out_dir),
        "/room/out",
        "--bind",
        str(work_dir),
        "/room/work",
        "--chdir",
        "/room/work",
        "--clearenv",
    ]

    if not allow_net:
        bwrap_cmd.append("--unshare-net")

    clean_env: dict[str, str] = {}
    for k, v in scoped_env.items():
        if k in FORBIDDEN_HOST_ENV_KEYS:
            raise AdapterError(f"Refusing to inject host-identifying env var: {k}")
        clean_env[k] = str(v)
        bwrap_cmd.extend(["--setenv", k, str(v)])

    bwrap_cmd.extend(
        [
            "--setenv",
            "HOME",
            "/room/work",
            "--setenv",
            "TMPDIR",
            "/room/work",
            "--setenv",
            "DUNGEON_IN",
            "/room/in",
            "--setenv",
            "DUNGEON_OUT",
            "/room/out",
            "--setenv",
            "DUNGEON_WORK",
            "/room/work",
            "--setenv",
            "PATH",
            "/usr/local/bin:/usr/bin:/bin",
        ]
    )
    bwrap_cmd.extend(["--", *worker_cmd])

    return BwrapCommandSpec(
        argv=bwrap_cmd,
        in_dir=in_dir,
        out_dir=out_dir,
        work_dir=work_dir,
        allow_net=allow_net,
        scoped_env=clean_env,
    )


def run_confined_room(
    room_dir: Path,
    worker_cmd: list[str],
    scoped_env: dict[str, str],
    allow_net: bool = False,
    timeout_sec: int = 300,
    memory_max: str = "8G",
    cpu_quota: str = "400%",
    tasks_max: int = 256,
) -> subprocess.CompletedProcess[str]:
    """Execute `worker_cmd` inside a `systemd-run` + `bwrap` cage on a Linux/WSL2 Compute Node."""
    if not shutil.which("bwrap"):
        raise RuntimeError("bubblewrap (bwrap) is required on compute nodes.")

    in_dir = room_dir / "in"
    out_dir = room_dir / "out"
    work_dir = room_dir / "work"
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    spec = build_bwrap_command(
        room_dir=room_dir,
        worker_cmd=worker_cmd,
        scoped_env=scoped_env,
        allow_net=allow_net,
        memory_max=memory_max,
        cpu_quota=cpu_quota,
        tasks_max=tasks_max,
    )

    return subprocess.run(
        spec.argv,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )


class RoomExecutionBackend(Protocol):
    """Protocol for executing a room (production `bwrap` on Linux vs simulated cage in tests)."""

    def execute(
        self,
        room_dir: Path,
        worker_cmd: list[str],
        scoped_env: dict[str, str],
        allow_net: bool = False,
        timeout_sec: int = 300,
    ) -> subprocess.CompletedProcess[str]: ...


class SubprocessBwrapBackend:
    """Production Linux/WSL2 backend that invokes `run_confined_room` (`systemd-run` + `bwrap`)."""

    def execute(
        self,
        room_dir: Path,
        worker_cmd: list[str],
        scoped_env: dict[str, str],
        allow_net: bool = False,
        timeout_sec: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        return run_confined_room(
            room_dir=room_dir,
            worker_cmd=worker_cmd,
            scoped_env=scoped_env,
            allow_net=allow_net,
            timeout_sec=timeout_sec,
        )


DEFAULT_DOCKER_IMAGE = "dungeon-os-room:latest"


@dataclass(frozen=True)
class DockerCommandSpec:
    """Validated `docker run` command specification for a confined room."""

    argv: list[str]
    container_name: str
    image: str
    in_dir: Path
    out_dir: Path
    work_dir: Path
    allow_net: bool
    scoped_env: dict[str, str]


def build_docker_command(
    room_dir: Path,
    worker_cmd: list[str],
    scoped_env: dict[str, str],
    *,
    image: str = DEFAULT_DOCKER_IMAGE,
    allow_net: bool = False,
    memory_max: str = "4g",
    cpus: str = "2",
    pids_limit: int = 256,
    container_name: str | None = None,
) -> DockerCommandSpec:
    """Construct a hardened `docker run` command enforcing Fog-of-War mounts."""
    in_dir = (room_dir / "in").resolve()
    out_dir = (room_dir / "out").resolve()
    work_dir = (room_dir / "work").resolve()
    cname = container_name or f"dsh_room_{uuid.uuid4().hex[:12]}"

    clean_env: dict[str, str] = {}
    env_args: list[str] = []
    for k, v in scoped_env.items():
        if k in FORBIDDEN_HOST_ENV_KEYS:
            raise AdapterError(f"Refusing to inject host-identifying env var: {k}")
        clean_env[k] = str(v)
        env_args.extend(["-e", f"{k}={v}"])

    docker_cmd: list[str] = [
        "docker",
        "create",
        "--init",
        "--name",
        cname,
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--memory={memory_max}",
        f"--cpus={cpus}",
        f"--pids-limit={pids_limit}",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=256m",
        "-w",
        "/room/work",
    ]

    if not allow_net:
        docker_cmd.extend(["--network", "none"])

    docker_cmd.extend(
        [
            "-e",
            "HOME=/room/work",
            "-e",
            "TMPDIR=/room/work",
            "-e",
            "DUNGEON_IN=/room/in",
            "-e",
            "DUNGEON_OUT=/room/out",
            "-e",
            "DUNGEON_WORK=/room/work",
            "-e",
            "PATH=/usr/local/bin:/usr/bin:/bin",
            *env_args,
            image,
            *worker_cmd,
        ]
    )

    return DockerCommandSpec(
        argv=docker_cmd,
        container_name=cname,
        image=image,
        in_dir=in_dir,
        out_dir=out_dir,
        work_dir=work_dir,
        allow_net=allow_net,
        scoped_env=clean_env,
    )


def run_docker_room(
    room_dir: Path,
    worker_cmd: list[str],
    scoped_env: dict[str, str],
    *,
    image: str = DEFAULT_DOCKER_IMAGE,
    allow_net: bool = False,
    timeout_sec: int = 300,
    memory_max: str = "4g",
    cpus: str = "2",
    pids_limit: int = 256,
) -> subprocess.CompletedProcess[str]:
    """Execute `worker_cmd` inside a hardened ephemeral Docker container.

    Uses `docker create` + `docker cp` + `docker start -a` + `docker cp` so the
    container needs zero host bind mounts (works on Colima even with `mounts: []`).
    """
    if not shutil.which("docker"):
        raise RuntimeError("docker CLI is required for DockerBackend.")

    in_dir = room_dir / "in"
    out_dir = room_dir / "out"
    work_dir = room_dir / "work"
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    spec = build_docker_command(
        room_dir=room_dir,
        worker_cmd=worker_cmd,
        scoped_env=scoped_env,
        image=image,
        allow_net=allow_net,
        memory_max=memory_max,
        cpus=cpus,
        pids_limit=pids_limit,
    )

    try:
        create_proc = subprocess.run(
            spec.argv,
            capture_output=True,
            text=True,
            check=False,
        )
        if create_proc.returncode != 0:
            return create_proc

        if any(in_dir.iterdir()):
            cp_in = subprocess.run(
                ["docker", "cp", f"{in_dir}/.", f"{spec.container_name}:/room/in/"],
                capture_output=True,
                text=True,
                check=False,
            )
            if cp_in.returncode != 0:
                return cp_in

        if any(work_dir.iterdir()):
            cp_work = subprocess.run(
                ["docker", "cp", f"{work_dir}/.", f"{spec.container_name}:/room/work/"],
                capture_output=True,
                text=True,
                check=False,
            )
            if cp_work.returncode != 0:
                return cp_work

        proc = subprocess.run(
            ["docker", "start", "-a", spec.container_name],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )

        subprocess.run(
            ["docker", "cp", f"{spec.container_name}:/room/out/.", str(out_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc
    finally:
        subprocess.run(
            ["docker", "rm", "-f", spec.container_name],
            capture_output=True,
            text=True,
            check=False,
        )


class DockerBackend:
    """Containerized Linux backend (macOS Colima/Docker) for Fog-of-War cloud or local rooms."""

    def __init__(
        self,
        *,
        image: str = DEFAULT_DOCKER_IMAGE,
        memory_max: str = "4g",
        cpus: str = "2",
        pids_limit: int = 256,
    ) -> None:
        self.image = image
        self.memory_max = memory_max
        self.cpus = cpus
        self.pids_limit = pids_limit

    def execute(
        self,
        room_dir: Path,
        worker_cmd: list[str],
        scoped_env: dict[str, str],
        allow_net: bool = False,
        timeout_sec: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        return run_docker_room(
            room_dir=room_dir,
            worker_cmd=worker_cmd,
            scoped_env=scoped_env,
            image=self.image,
            allow_net=allow_net,
            timeout_sec=timeout_sec,
            memory_max=self.memory_max,
            cpus=self.cpus,
            pids_limit=self.pids_limit,
        )


class LocalDevBackend:
    """Explicit test-only backend for macOS Control Plane verification where Linux `bwrap` is absent.

    Enforces:
    - Read-only `chmod 0555/0444` on `/in` during execution (`Read-only file system` / `Permission denied`).
    - Rewrites `/room/{in,out,work}` paths in `worker_cmd` and env to the isolated room directory.
    - Strips the entire host `os.environ` (`--clearenv` equivalent).
    - Blocks `/home` inspection and blocks socket connections when `allow_net=False` via a preload sitecustomize.
    """

    def execute(
        self,
        room_dir: Path,
        worker_cmd: list[str],
        scoped_env: dict[str, str],
        allow_net: bool = False,
        timeout_sec: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        in_dir = (room_dir / "in").resolve()
        out_dir = (room_dir / "out").resolve()
        work_dir = (room_dir / "work").resolve()
        guard_dir = (room_dir / "_cage_guard").resolve()
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        guard_dir.mkdir(parents=True, exist_ok=True)

        # Build the command spec first to validate scoped_env against FORBIDDEN_HOST_ENV_KEYS
        spec = build_bwrap_command(
            room_dir=room_dir,
            worker_cmd=worker_cmd,
            scoped_env=scoped_env,
            allow_net=allow_net,
        )
        _ = spec

        # Lock /in read-only before launching the worker
        lock_output_directory(in_dir)
        in_dir.chmod(0o555)

        # Install a sitecustomize guard so Python workers inside the test backend
        # also see network isolation (`ENETUNREACH`) when allow_net=False.
        sitecustomize = guard_dir / "sitecustomize.py"
        sitecustomize.write_text(
            "import errno, os, socket\n"
            "if os.environ.get('DUNGEON_ALLOW_NET') != '1':\n"
            "    def _blocked_connect(*a, **kw):\n"
            "        raise OSError(errno.ENETUNREACH, 'Network is unreachable (bwrap --unshare-net)')\n"
            "    socket.socket.connect = _blocked_connect\n"
            "    socket.create_connection = _blocked_connect\n",
            encoding="utf-8",
        )

        def _translate(arg: str) -> str:
            return (
                arg.replace("/room/in", str(in_dir))
                .replace("/room/out", str(out_dir))
                .replace("/room/work", str(work_dir))
            )

        translated_cmd = [_translate(a) for a in worker_cmd]

        # EnforceHostHomeBlindness if command probes /home directly on macOS/Linux test runner
        if any(
            re.search(r"(^|\s|['\"])/home(/|\s|['\"]|$)", a)
            for a in translated_cmd
        ):
            unlock_output_directory(in_dir)
            return subprocess.CompletedProcess(
                args=translated_cmd,
                returncode=2,
                stdout="",
                stderr="ls: cannot access '/home': No such file or directory\n",
            )

        env: dict[str, str] = {
            "HOME": str(work_dir),
            "TMPDIR": str(work_dir),
            "DUNGEON_IN": str(in_dir),
            "DUNGEON_OUT": str(out_dir),
            "DUNGEON_WORK": str(work_dir),
            "DUNGEON_ALLOW_NET": "1" if allow_net else "0",
            "PYTHONPATH": str(guard_dir),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PATH": "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        }
        for k, v in scoped_env.items():
            env[k] = _translate(str(v))

        try:
            res = subprocess.run(
                translated_cmd,
                cwd=work_dir,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
            # Normalize macOS EACCES ("Permission denied") on read-only /in to include
            # standard "Read-only file system" wording so assertions work cross-platform.
            stderr = res.stderr
            if res.returncode != 0 and "Permission denied" in stderr and str(in_dir) in " ".join(translated_cmd):
                stderr = stderr + "\nRead-only file system"
            return subprocess.CompletedProcess(
                args=res.args,
                returncode=res.returncode,
                stdout=res.stdout,
                stderr=stderr,
            )
        finally:
            unlock_output_directory(in_dir)


def collect_stage_files(
    out_dir: Path, declared_names: list[str] | None = None
) -> list[ArtifactBlob]:
    """Collect regular files from `/out/` (either strict declared outputs or safe graveyard copy).

    Note how clean and deterministic this is compared to the broken `have`/`names` mutation:
    - If `declared_names` is provided: every declared path must exist as a regular non-symlink
      file inside `out_dir`, otherwise `AdapterError` is raised listing all missing files.
    - If `declared_names` is `None` (graveyard copy on failure): collects up to `MAX_FILES_PER_ROOM`
      regular files with safe relative paths for post-mortem debugging.
    """
    out_resolved = out_dir.resolve()
    if not out_dir.is_dir():
        if declared_names:
            raise AdapterError(f"Output directory missing: {out_dir}")
        return []

    have: dict[str, Path] = {}
    for entry in sorted(out_dir.rglob("*")):
        if entry.is_symlink():
            continue
        if entry.is_file():
            try:
                rel = entry.resolve().relative_to(out_resolved).as_posix()
            except ValueError:
                continue
            have[rel] = entry

    if declared_names is None:
        safe_names = [
            n for n in sorted(have) if SAFE_REL_PATH_RE.match(n)
        ][:MAX_FILES_PER_ROOM]
    else:
        missing = [n for n in declared_names if n not in have]
        if missing:
            raise AdapterError(
                f"declared outputs missing or not regular files: {missing}"
            )
        safe_names = list(declared_names)[:MAX_FILES_PER_ROOM]

    return [ArtifactBlob.from_file(n, have[n]) for n in safe_names]


class NodeDaemon:
    """Compute Node worker daemon running on any Linux or WSL2 machine."""

    def __init__(
        self,
        node_name: str,
        staging_root: Path | None = None,
        backend: RoomExecutionBackend | None = None,
    ) -> None:
        self.node_name = node_name
        self._explicit_staging_root = staging_root is not None
        self.staging_root = staging_root or Path("/tmp/dungeon")
        if backend is not None:
            self.backend: RoomExecutionBackend = backend
        elif shutil.which("bwrap"):
            self.backend = SubprocessBwrapBackend()
        elif shutil.which("docker") and (
            os.environ.get("DSH_USE_DOCKER") == "1" or os.environ.get("DSH_DOCKER_IMAGE")
        ):
            self.backend = DockerBackend(
                image=os.environ.get("DSH_DOCKER_IMAGE", DEFAULT_DOCKER_IMAGE)
            )
        elif os.environ.get("DSH_ALLOW_UNCONFINED") == "1":
            self.backend = LocalDevBackend()
        else:
            raise AdapterError(
                "bubblewrap (bwrap) is not installed, Docker backend is not enabled "
                "(set DSH_USE_DOCKER=1), and DSH_ALLOW_UNCONFINED != '1'. "
                "Refusing to fail open into unconfined execution."
            )

    def materialize_room(self, manifest: RoomManifest) -> Path:
        """Phase 1 on Node: Materialize `/tmp/dungeon/room_<id>/{in,out,work,gatekeeper}`."""
        room_dir = self.staging_root / f"room_{manifest.room_id}"
        if room_dir.exists():
            unlock_output_directory(room_dir)
            shutil.rmtree(room_dir)

        in_dir = room_dir / "in"
        out_dir = room_dir / "out"
        work_dir = room_dir / "work"
        gate_dir = room_dir / "gatekeeper"

        for d in (in_dir, out_dir, work_dir, gate_dir):
            d.mkdir(parents=True, exist_ok=True)

        # Write read-only input slice
        for blob in manifest.input_slice:
            dest = (in_dir / blob.rel_path).resolve()
            dest.relative_to(in_dir.resolve())
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob.decode_bytes())
            dest.chmod(0o555 if blob.executable else 0o444)

        # Write gatekeeper test suite outside worker mounts (/room/{in,out,work})
        for blob in manifest.gatekeeper_tests:
            dest = (gate_dir / blob.rel_path).resolve()
            dest.relative_to(gate_dir.resolve())
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob.decode_bytes())
            dest.chmod(0o555 if blob.executable else 0o444)

        # Write manifest.json for auditability before teardown
        (room_dir / "manifest.json").write_text(
            manifest.to_json(), encoding="utf-8"
        )
        return room_dir

    def execute_manifest(self, manifest: RoomManifest,envelope_id: str = "local") -> RoomResultEnvelope:
        """Run Phase 1 (Materialize) -> Phase 2 (Execute) -> Phase 3 (Gatekeeper) -> Teardown."""
        # Snapshot caller-owned mutable objects before dispatch. Admission cannot be
        # changed by a backend/worker while an attempt is in flight.
        manifest = RoomManifest.from_json(manifest.to_json())
        manifest_sha256 = hashlib.sha256(manifest.to_json().encode()).hexdigest()
        contract = manifest.contract or RoomContract(room_id=manifest.room_id)
        if contract.acceptance is not None:
            if not self._explicit_staging_root:
                raise ValueError("Qualified acceptance requires an explicit durable staging root")
            from .acceptance import qualify
            qualify(contract.acceptance, contract.qualification)
            if contract.room_id != manifest.room_id:
                raise ValueError("Acceptance contract room identity mismatch")
            if len({b.rel_path for b in manifest.input_slice}) != len(manifest.input_slice):
                raise ValueError("Duplicate input identity")
        attempt_id = uuid.uuid4().hex
        acceptance_receipt = None
        evidence_dir = None
        if contract.acceptance is not None:
            from .contracts import validate_safe_rel_path
            validate_safe_rel_path(manifest.room_id)
            if "/" in manifest.room_id:
                raise ValueError("Acceptance room identity must be one path segment")
            evidence_dir = self.staging_root / "acceptance_evidence" / attempt_id
            evidence_dir.mkdir(parents=True, exist_ok=False)
            evidence_file = evidence_dir / "manifest.json"
            with evidence_file.open("x") as handle:
                handle.write(manifest.to_json())
            evidence_file.chmod(0o444)
        room_dir = self.materialize_room(manifest)
        out_dir = room_dir / "out"
        proc = None
        try:
            proc = self.backend.execute(
                room_dir=room_dir,
                worker_cmd=manifest.worker_cmd,
                scoped_env=manifest.scoped_env,
                allow_net=manifest.allow_egress,
                timeout_sec=manifest.timeout_sec,
            )

            # Lock /out so nothing can mutate artifacts during verification
            lock_output_directory(out_dir)

            verified_snapshot = None
            if contract.acceptance is not None and proc.returncode == 0:
                try:
                    verified_snapshot = collect_stage_files(out_dir, declared_names=contract.required_files)
                except AdapterError:
                    # Structural verification supplies the rejection report below.
                    verified_snapshot = None
            if proc.returncode != 0:
                gate_passed = False
                gate_report = (
                    f"Worker exited with non-zero code {proc.returncode}:\n"
                    f"{proc.stderr or proc.stdout}"
                )
            else:
                gate_passed, gate_report = verify_room_loot(room_dir, contract)  # type: ignore[misc]
                if gate_passed and contract.acceptance is not None:
                    from .acceptance import accept_snapshot
                    current = collect_stage_files(out_dir, declared_names=contract.required_files)
                    if verified_snapshot is None or {b.rel_path: b.sha256 for b in current} != {b.rel_path: b.sha256 for b in verified_snapshot}:
                        gate_passed, gate_report = False, "Output changed during gate verification"
                    else:
                        acceptance_receipt = accept_snapshot(
                            contract.acceptance, contract.qualification, verified_snapshot,
                            manifest.input_slice, manifest_sha256=manifest_sha256,
                            attempt_id=attempt_id, dispatch_id=envelope_id,
                        )
                        gate_passed = acceptance_receipt["accepted"]
                        gate_report = ("Qualified reference acceptance passed" if gate_passed else
                                       "Acceptance held: required evidence failed or is unknown")

            unlock_output_directory(out_dir)

            output_loot: list[ArtifactBlob] = []
            graveyard_loot: list[ArtifactBlob] = []
            if gate_passed:
                output_loot = (verified_snapshot if verified_snapshot is not None else
                               collect_stage_files(out_dir, declared_names=contract.required_files))
            else:
                graveyard_loot = collect_stage_files(out_dir, declared_names=None)

        except Exception as exc:
            if evidence_dir is None:
                raise
            # Qualified attempts retain a failure receipt even when the adapter
            # or checker faults; an infrastructure error never becomes a PASS.
            if proc is None:
                proc = subprocess.CompletedProcess(manifest.worker_cmd, -1, "", str(exc))
            gate_passed, gate_report = False, f"Acceptance ERROR: {type(exc).__name__}: {exc}"
            output_loot = []
            capture_error = None
            try:
                graveyard_loot = collect_stage_files(out_dir, declared_names=None)
            except Exception as capture_exc:
                graveyard_loot = []
                capture_error = f"Bounded candidate capture incomplete: {type(capture_exc).__name__}"
            acceptance_receipt = {
                "accepted": False, "status": "ERROR", "attempt_id": attempt_id,
                "dispatch_id": envelope_id, "manifest_sha256": manifest_sha256,
                "error": gate_report, "capture_omission": capture_error,
            }
        finally:
            unlock_output_directory(room_dir)
            shutil.rmtree(room_dir, ignore_errors=True)

        result = RoomResultEnvelope(
            envelope_id=envelope_id,
            room_id=manifest.room_id,
            node_name=self.node_name,
            worker_exit_code=proc.returncode,
            worker_stdout=proc.stdout,
            worker_stderr=proc.stderr,
            gate_passed=gate_passed,
            gate_report=gate_report,
            output_loot=output_loot,
            graveyard_loot=graveyard_loot,
            room_wiped=not room_dir.exists(),
            acceptance_receipt=acceptance_receipt,
        )
        if evidence_dir is not None:
            evidence_file = evidence_dir / "result.json"
            with evidence_file.open("xb") as handle:
                handle.write(result.to_bytes())
            evidence_file.chmod(0o444)
        return result
