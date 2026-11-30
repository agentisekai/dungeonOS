"""Zero-dependency macOS Seatbelt + APFS room executor and System-1 preflight gate."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time

DEFAULT_PROFILE = Path(__file__).resolve().parent / 'profiles' / 'dungeon_room.sb'

FORBIDDEN_PATTERNS = [
    re.compile(r'(?:grep|rg|find|ls|du|rm|chmod|chown)\s+[^\n]*\s+/(?:\s|$|\*)'),
    re.compile(r':\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;'),
    re.compile(r'/dev/(?:zero|random|urandom)\s*>\s*'),
]


@dataclass
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    andon_triggered: bool = False
    andon_reason: str | None = None


def preflight_check(command: str) -> str | None:
    """System-1 fast static check before invoking sandbox-exec or offline gates."""
    for pattern in FORBIDDEN_PATTERNS:
        if pattern.search(command):
            return f"PREFLIGHT_BLOCKED: Matched forbidden pattern '{pattern.pattern}'"
    return None


def create_apfs_room_clone(master_repo: Path, room_base: Path) -> Path:
    """Zero-copy APFS clone so room mutations never touch master files."""
    if room_base.exists():
        shutil.rmtree(room_base)
    subprocess.run(['cp', '-cR', str(master_repo), str(room_base)], check=True, timeout=60)
    return room_base


def _build_sandbox_cmd(
    command: str,
    room_resolved: str,
    sb_profile_path: Path,
    max_cpu_sec: int,
    max_file_bytes: int,
    python_executable: str,
) -> tuple[list[str], dict[str, str]]:
    py_path = Path(python_executable)
    py_prefix = str(Path(sys.prefix).resolve())
    py_base = str(Path(sys.base_prefix).resolve())
    py_bin_dir = str(py_path.parent)
    py_real_bin_dir = str(py_path.resolve().parent)
    blocks = max(1, max_file_bytes // 1024)
    wrapped = f'ulimit -t {int(max_cpu_sec)} -f {blocks} -c 0; {command}'
    sandbox_cmd = [
        '/usr/bin/sandbox-exec',
        '-f', str(sb_profile_path.resolve()),
        '-D', f'ROOM_DIR={room_resolved}',
        '-D', f'PYTHON_PREFIX={py_prefix}',
        '-D', f'PYTHON_BASE_PREFIX={py_base}',
        '-D', f'PYTHON_BIN_DIR={py_bin_dir}',
        '-D', f'PYTHON_REAL_BIN_DIR={py_real_bin_dir}',
        '/bin/bash', '-c', wrapped,
    ]
    clean_env = {
        'PATH': f'{py_bin_dir}:{py_real_bin_dir}:/opt/homebrew/bin:/usr/bin:/bin',
        'HOME': room_resolved,
        'TMPDIR': room_resolved,
        'LANG': 'en_US.UTF-8',
        'PYTHONDONTWRITEBYTECODE': '1',
    }
    return sandbox_cmd, clean_env


def _stream_bounded_pipes(
    proc: subprocess.Popen[bytes],
    start_time: float,
    wall_timeout_sec: float,
    max_output_bytes: int,
) -> tuple[bytearray, bytearray, str | None]:
    stdout_chunks = bytearray()
    stderr_chunks = bytearray()
    streams = [s for s in (proc.stdout, proc.stderr) if s is not None]
    andon_reason: str | None = None

    while streams:
        if time.monotonic() - start_time > wall_timeout_sec:
            return stdout_chunks, stderr_chunks, f'WALL_TIMEOUT_EXCEEDED ({wall_timeout_sec}s)'
        ready, _, _ = select.select(streams, [], [], 0.25)
        for stream in ready:
            chunk = os.read(stream.fileno(), 4096)
            if not chunk:
                streams.remove(stream)
                continue
            if stream is proc.stdout:
                stdout_chunks.extend(chunk)
                if len(stdout_chunks) > max_output_bytes:
                    andon_reason = f'STDOUT_LIMIT_EXCEEDED (>{max_output_bytes} bytes)'
                    break
            else:
                stderr_chunks.extend(chunk)
                if len(stderr_chunks) > max_output_bytes:
                    andon_reason = f'STDERR_LIMIT_EXCEEDED (>{max_output_bytes} bytes)'
                    break
        if andon_reason:
            break
    return stdout_chunks, stderr_chunks, andon_reason


def run_confined_command(
    command: str,
    room_dir: Path,
    sb_profile_path: Path = DEFAULT_PROFILE,
    *,
    max_output_bytes: int = 65_536,
    max_file_bytes: int = 52_428_800,
    max_cpu_sec: int = 15,
    wall_timeout_sec: float = 30.0,
    python_executable: str | None = None,
) -> ExecutionResult:
    start_time = time.monotonic()
    violation = preflight_check(command)
    if violation:
        return ExecutionResult(
            exit_code=126,
            stdout='',
            stderr=violation,
            duration_ms=0,
            andon_triggered=True,
            andon_reason=violation,
        )

    room_resolved = str(room_dir.resolve())
    sandbox_cmd, clean_env = _build_sandbox_cmd(
        command,
        room_resolved,
        sb_profile_path,
        max_cpu_sec,
        max_file_bytes,
        python_executable or sys.executable,
    )
    proc = subprocess.Popen(
        sandbox_cmd,
        cwd=room_resolved,
        env=clean_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    stdout_chunks, stderr_chunks, andon_reason = _stream_bounded_pipes(
        proc, start_time, wall_timeout_sec, max_output_bytes,
    )
    if andon_reason:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)
        duration_ms = int((time.monotonic() - start_time) * 1000)
        return ExecutionResult(
            exit_code=-9,
            stdout=stdout_chunks[:max_output_bytes].decode('utf-8', errors='replace'),
            stderr=(
                stderr_chunks[:max_output_bytes].decode('utf-8', errors='replace')
                + f'\n[ANDON_CORD_TRIPPED: {andon_reason}]'
            ),
            duration_ms=duration_ms,
            andon_triggered=True,
            andon_reason=andon_reason,
        )

    exit_code = proc.wait(timeout=5)
    duration_ms = int((time.monotonic() - start_time) * 1000)
    if exit_code in (-signal.SIGXCPU, 128 + signal.SIGXCPU):
        andon_reason = 'RLIMIT_CPU_EXCEEDED'
    elif exit_code in (-signal.SIGXFSZ, 128 + signal.SIGXFSZ):
        andon_reason = 'RLIMIT_FSIZE_EXCEEDED'
    return ExecutionResult(
        exit_code=exit_code,
        stdout=stdout_chunks.decode('utf-8', errors='replace'),
        stderr=stderr_chunks.decode('utf-8', errors='replace'),
        duration_ms=duration_ms,
        andon_triggered=bool(andon_reason),
        andon_reason=andon_reason,
    )
