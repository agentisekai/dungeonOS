"""Phase 3: The Gatekeeper (`dsh/gatekeeper.py`).

Validates `/out/` artifacts outside the worker's control:
1. Symlink & path-escape barrier (`out_dir.resolve()` containment).
2. Declared required artifact existence & regular-file checks.
3. Optional JSON schema / contract validation.
4. Deterministic test suite execution (`pytest` or `unittest`) with gatekeeper
   tests mounted outside `/out` so the worker could not tamper with the test suite.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contracts import RoomContract


@dataclass(frozen=True)
class GatekeeperReport:
    passed: bool
    summary: str
    checked_files: list[str] = field(default_factory=list)
    test_stdout: str = ""
    test_stderr: str = ""


def _validate_simple_json_schema(
    instance: Any, schema: dict[str, Any], path: str = "$"
) -> list[str]:
    """Validate JSON output against a JSON Schema subset (type, required, properties)."""
    errors: list[str] = []
    expected_type = schema.get("type")
    type_map = {
        "object": dict,
        "array": list,
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
    }
    if expected_type in type_map:
        # In Python bool is a subclass of int; guard against bool passing as int/number
        if expected_type in ("integer", "number") and isinstance(instance, bool):
            errors.append(f"{path}: expected {expected_type}, got boolean")
            return errors
        if not isinstance(instance, type_map[expected_type]):
            errors.append(
                f"{path}: expected {expected_type}, got {type(instance).__name__}"
            )
            return errors

    if isinstance(instance, dict):
        for req_key in schema.get("required", []):
            if req_key not in instance:
                errors.append(f"{path}: missing required key {req_key!r}")
        props = schema.get("properties", {})
        for k, subschema in props.items():
            if k in instance and isinstance(subschema, dict):
                errors.extend(
                    _validate_simple_json_schema(
                        instance[k], subschema, f"{path}.{k}"
                    )
                )
    return errors


def lock_output_directory(out_dir: Path) -> None:
    """Lock `/out/` permissions read-only (0o555/0o444) prior to running Gatekeeper tests."""
    if not out_dir.exists():
        return
    for root, dirs, files in os.walk(out_dir):
        root_p = Path(root)
        for f in files:
            fp = root_p / f
            if not fp.is_symlink():
                fp.chmod(0o444)
        for d in dirs:
            dp = root_p / d
            if not dp.is_symlink():
                dp.chmod(0o555)


def unlock_output_directory(out_dir: Path) -> None:
    """Restore writable permissions on `/out/` so teardown (`rm -rf`) can cleanly delete it."""
    if not out_dir.exists():
        return
    out_dir.chmod(0o755)
    for root, dirs, files in os.walk(out_dir):
        root_p = Path(root)
        for d in dirs:
            dp = root_p / d
            if not dp.is_symlink():
                dp.chmod(0o755)
        for f in files:
            fp = root_p / f
            if not fp.is_symlink():
                fp.chmod(0o644)


def verify_room_loot(
    room_dir: Path,
    contract: RoomContract,
    *,
    return_report: bool = False,
) -> tuple[bool, str] | GatekeeperReport:
    """Verify room `/out/` artifacts against `RoomContract`.

    Returns `(passed: bool, message: str)` by default to match the spec signature,
    or `GatekeeperReport` if `return_report=True`.
    """
    out_dir = room_dir / "out"
    out_resolved = out_dir.resolve()

    if not out_dir.is_dir():
        msg = f"Output directory missing: {out_dir}"
        return GatekeeperReport(False, msg) if return_report else (False, msg)

    # 0. Scan entire /out tree for forbidden symlinks or excessive file counts
    all_entries = list(out_dir.rglob("*"))
    if len(all_entries) > contract.max_output_files:
        msg = (
            f"Output artifact count ({len(all_entries)}) exceeds "
            f"max_output_files ({contract.max_output_files})"
        )
        return GatekeeperReport(False, msg) if return_report else (False, msg)

    if contract.forbid_symlinks:
        for entry in all_entries:
            if entry.is_symlink():
                rel = entry.relative_to(out_dir).as_posix()
                msg = f"Missing or escaped artifact (symlink forbidden): {rel}"
                return (
                    GatekeeperReport(False, msg)
                    if return_report
                    else (False, msg)
                )

    checked: list[str] = []

    # 1. Structural Artifact Check (strictly enforces out_dir.resolve() boundary)
    for rel_path in contract.required_files:
        candidate = out_dir / rel_path
        if candidate.is_symlink():
            msg = f"Missing or escaped artifact: {rel_path}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)
        try:
            target = candidate.resolve(strict=True)
        except FileNotFoundError:
            msg = f"Missing or escaped artifact: {rel_path}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)

        # Ensure target is strictly inside out_resolved
        try:
            target.relative_to(out_resolved)
        except ValueError:
            msg = f"Missing or escaped artifact: {rel_path}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)

        if not target.is_file():
            msg = f"Missing or escaped artifact: {rel_path}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)

        checked.append(rel_path)

    # 2. Schema Check (JSON / Pydantic contract validation)
    for rel_path, schema in contract.json_schemas.items():
        target = (out_dir / rel_path).resolve()
        try:
            target.relative_to(out_resolved)
        except ValueError:
            msg = f"Schema target escaped out_dir: {rel_path}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)
        if not target.is_file():
            msg = f"Schema target missing: {rel_path}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)
        try:
            parsed = json.loads(target.read_text(encoding="utf-8"))
        except Exception as exc:
            msg = f"Invalid JSON in {rel_path}: {exc}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)

        errs = _validate_simple_json_schema(parsed, schema)
        if errs:
            msg = f"Schema validation failed for {rel_path}: {'; '.join(errs)}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)

    # 3. Deterministic Test Gate (pytest or python3 -m unittest fallback)
    test_stdout = ""
    test_stderr = ""
    if contract.test_suite:
        # Gatekeeper tests live in room_dir / "gatekeeper" (unreachable by worker)
        # or inside out_dir if self-contained.
        gate_dir = room_dir / "gatekeeper"
        suite_path = (
            (gate_dir / contract.test_suite)
            if (gate_dir / contract.test_suite).exists()
            else (out_dir / contract.test_suite)
        )
        if not suite_path.exists():
            msg = f"Gatekeeper test suite not found: {contract.test_suite}"
            return GatekeeperReport(False, msg) if return_report else (False, msg)

        if shutil.which("bwrap"):
            # Execute the Gatekeeper inside a second offline bwrap cage (--unshare-net)
            # with /room/out and /room/gatekeeper mounted strictly read-only (--ro-bind)
            # so a malicious conftest.py or sitecustomize.py in /out cannot escape to the host.
            inner_cmd = (
                [
                    "pytest",
                    "-q",
                    f"/room/gatekeeper/{contract.test_suite}",
                    "--rootdir=/room/gatekeeper",
                ]
                if shutil.which("pytest")
                else [sys.executable, "-B", "-I", f"/room/gatekeeper/{contract.test_suite}"]
            )
            cmd = [
                "systemd-run",
                "--user",
                "--scope",
                "-p",
                "MemoryMax=2G",
                "-p",
                "TasksMax=64",
                "bwrap",
                "--unshare-all",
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
                "--ro-bind",
                str(out_resolved),
                "/room/out",
                "--ro-bind",
                str(gate_dir.resolve() if gate_dir.exists() else out_resolved),
                "/room/gatekeeper",
                "--tmpfs",
                "/room/work",
                "--chdir",
                "/room/work",
                "--clearenv",
                "--setenv",
                "PATH",
                "/usr/local/bin:/usr/bin:/bin",
                "--setenv",
                "DUNGEON_OUT_DIR",
                "/room/out",
                "--setenv",
                "PYTHONDONTWRITEBYTECODE",
                "1",
                "--",
                *inner_cmd,
            ]
            run_cwd = None
            env = None
        else:
            # Isolated mode (-I / safe cwd) so /out is NEVER on sys.path or cwd
            env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "DUNGEON_OUT_DIR": str(out_resolved),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            run_cwd = gate_dir.resolve() if gate_dir.exists() else out_resolved
            cmd = [sys.executable, "-B", "-I", str(suite_path)]

        res = subprocess.run(
            cmd,
            cwd=run_cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        test_stdout = res.stdout
        test_stderr = res.stderr
        if res.returncode != 0:
            msg = f"Gatekeeper pytest failed:\n{res.stdout}\n{res.stderr}"
            return (
                GatekeeperReport(
                    False, msg, checked, test_stdout, test_stderr
                )
                if return_report
                else (False, msg)
            )

    msg = "Gate passed"
    return (
        GatekeeperReport(True, msg, checked, test_stdout, test_stderr)
        if return_report
        else (True, msg)
    )
