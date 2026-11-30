"""Hardened Docker backend mitigating DSec (arXiv:2609.22978) §6.4–6.5 failure modes."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time

from dsh.node_runner import DEFAULT_DOCKER_IMAGE, DockerBackend, build_docker_command

DEFAULT_MAX_OUTPUT_BYTES = 256 * 1024


def _read_bounded(stream, chunks: list[bytes], limit: int, overflow: threading.Event) -> None:
    total = 0
    while True:
        chunk = stream.read(4096)
        if not chunk:
            break
        remaining = limit - total
        if remaining > 0:
            chunks.append(chunk[:remaining])
        total += len(chunk)
        if total > limit:
            overflow.set()
            break
    stream.close()


def _docker_cp(src: str, dst: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['docker', 'cp', src, dst], capture_output=True, text=True, timeout=30, check=False)


def _container_directory_permissions(entry: tarfile.TarInfo) -> tarfile.TarInfo:
    if entry.isdir():
        entry.mode |= 0o055
    return entry


def _copy_staged_directory(source: Path, destination: str) -> subprocess.CompletedProcess[str]:
    # Docker extracts the members as root. Let the container's unprivileged
    # worker traverse them without changing the private host staging tree.
    with tempfile.TemporaryFile(dir=source.parent) as stream:
        with tarfile.open(fileobj=stream, mode='w') as archive:
            for child in source.iterdir():
                archive.add(child, arcname=child.name, filter=_container_directory_permissions)
        stream.seek(0)
        return subprocess.run(['docker', 'cp', '-', destination], stdin=stream,
                              capture_output=True, text=True, timeout=30, check=False)


def _kill_container(cname: str) -> None:
    subprocess.run(['docker', 'rm', '-f', cname], capture_output=True, text=True, timeout=15, check=False)


def _run_bounded(cname: str, timeout_sec: int, max_output_bytes: int) -> tuple[int, str, str, bool]:
    proc = subprocess.Popen(
        ['docker', 'start', '-a', cname],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    overflow = threading.Event()
    t_out = threading.Thread(target=_read_bounded, args=(proc.stdout, out_chunks, max_output_bytes, overflow), daemon=True)
    t_err = threading.Thread(target=_read_bounded, args=(proc.stderr, err_chunks, max_output_bytes, overflow), daemon=True)
    t_out.start()
    t_err.start()

    deadline = time.monotonic() + timeout_sec
    timed_out = False
    container_terminated = False
    while proc.poll() is None:
        if overflow.is_set() or time.monotonic() >= deadline:
            timed_out = time.monotonic() >= deadline and not overflow.is_set()
            _kill_container(cname)
            container_terminated = True
            proc.kill()
            break
        time.sleep(0.05)

    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    t_out.join(timeout=2)
    t_err.join(timeout=2)
    stdout = b''.join(out_chunks).decode('utf-8', errors='replace')
    stderr = b''.join(err_chunks).decode('utf-8', errors='replace')
    if overflow.is_set():
        if not container_terminated:
            _kill_container(cname)
        return 124, stdout, stderr + '\nDSec output cap exceeded: container terminated', True
    if timed_out:
        return 124, stdout, stderr + '\nTimeout exceeded: container terminated', True
    return proc.returncode, stdout, stderr, False


class HotRooms:
    """Sealed rooms opened ahead of time. Each is used for one step, then set aside and cleared in the background."""

    FOLDERS = ('in', 'out', 'work')
    STEP = ('tar -x -f - -C /room && cd /room/work && '
            '{ timeout -k 2 %d "$@" >/tmp/.o 2>/tmp/.e; echo $? >/tmp/.rc; }; '
            'tar -c -f - -C /room out -C /tmp .o .e .rc')

    def __init__(self, backend, size: int, *, openers: int = 4, tag: str = '') -> None:
        import atexit
        import os
        import queue
        self.backend, self.size, self.openers = backend, size, openers
        self.mine = 'dsh_hot_' + (tag + '_' if tag else '')  # every engine on a machine has its own names
        self.prefix = f'{self.mine}{os.getpid()}_'
        self.ready, self.used = queue.SimpleQueue(), queue.SimpleQueue()
        self.names: set[str] = set()
        self.lock = threading.Lock()
        self.serial = 0
        self.closed = False
        self.wake = threading.Event()
        self._clear_stale()
        threading.Thread(target=self._keep, daemon=True, name='hot-rooms').start()
        atexit.register(self.close)

    def _clear_stale(self) -> None:
        """Rooms left standing by an earlier process of this service are taken down."""
        found = subprocess.run(['docker', 'ps', '-a', '--format', '{{.Names}}', '--filter', 'name=dsh_hot_'],
                               capture_output=True, text=True, timeout=30, check=False)
        stale = [name for name in found.stdout.split() if self._is_stale(name)]
        if stale:
            subprocess.run(['docker', 'rm', '-f', *stale], capture_output=True, text=True, timeout=120, check=False)

    def _is_stale(self, name: str) -> bool:
        """Ours to clear: a room named for this engine's runtime folder, or an old-style room (named for a
        process only) whose process is gone. Another engine's standing rooms are left alone."""
        if self.mine == 'dsh_hot_':
            return name.startswith('dsh_hot_')  # no name of our own: as before
        if name.startswith(self.mine):
            return True
        import os
        import re
        old = re.fullmatch(r'dsh_hot_(\d+)_\d+', name)
        if old is None:
            return False
        try:
            os.kill(int(old.group(1)), 0)
        except ProcessLookupError:
            return True
        except (OSError, OverflowError, ValueError):
            return False
        return False

    def _open(self) -> str | None:
        with self.lock:
            self.serial += 1
            name = self.prefix + str(self.serial)
        argv, made = self.backend.build_argv(Path('/nonexistent-hot-room'), ['sleep', 'infinity'], {}, allow_net=False)
        argv[argv.index('create'):argv.index('create') + 1] = ['run', '-d']
        argv[argv.index(made)] = name
        mounts = []
        for folder in self.FOLDERS:
            mounts += ['--tmpfs', f'/room/{folder}:rw,nosuid,uid=1000,gid=1000,mode=0755,size=64m']
        at = argv.index(self.backend.image)
        argv[at:at] = mounts
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
        if done.returncode != 0:
            return None
        with self.lock:
            self.names.add(name)
        return name

    def _keep(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=self.openers, thread_name_prefix='hot-room-open') as pool:
            while not self.closed:
                spent = []
                while not self.used.empty():
                    spent.append(self.used.get())
                if spent:
                    subprocess.run(['docker', 'rm', '-f', *spent], capture_output=True, text=True, timeout=120, check=False)
                    with self.lock:
                        self.names.difference_update(spent)
                short = self.size - self.ready.qsize()
                if short > 0:
                    for name in pool.map(lambda _n: self._open(), range(min(short, self.openers))):
                        if name is not None:
                            self.ready.put(name)
                        else:
                            time.sleep(1.0)  # docker is not answering; do not spin
                    continue
                self.wake.wait(0.5)
                self.wake.clear()

    def take(self) -> str:
        import queue
        self.wake.set()
        try:
            return self.ready.get(timeout=0.05)
        except queue.Empty:
            name = self._open()  # the pool is empty: open one now rather than wait
            if name is None:
                raise RuntimeError('Could not open a sealed room')
            return name

    def close(self) -> None:
        self.closed = True
        self.wake.set()
        with self.lock:
            names = sorted(self.names)
            self.names.clear()
        if names:
            subprocess.run(['docker', 'rm', '-f', *names], capture_output=True, text=True, timeout=120, check=False)

    def run(self, room_dir: Path, worker_cmd: list[str], scoped_env: dict[str, str], timeout_sec: int,
            *, collect: bool) -> subprocess.CompletedProcess[str]:
        """One step in one room: staged files in, the command, declared files and what it printed back out."""
        import io
        limit = self.backend.max_output_bytes
        if scoped_env:
            self.backend.build_argv(room_dir, worker_cmd, scoped_env, allow_net=False)  # refuses forbidden names
        env = [flag for key, value in scoped_env.items() for flag in ('-e', f'{key}={value}')]

        def staged(entry: tarfile.TarInfo) -> tarfile.TarInfo:
            entry.uid = entry.gid = 1000
            entry.uname = entry.gname = ''
            if entry.isdir():
                entry.mode = 0o755
            return entry

        name = self.take()
        try:
            with tempfile.TemporaryFile(dir=room_dir) as stream:
                with tarfile.open(fileobj=stream, mode='w') as archive:
                    for folder in ('in', 'work'):
                        source = room_dir / folder
                        if source.is_dir():
                            for child in sorted(source.iterdir()):
                                archive.add(child, arcname=f'{folder}/{child.name}', filter=staged)
                stream.seek(0)
                try:
                    done = subprocess.run(['docker', 'exec', '-i', *env, name, '/bin/sh', '-c', self.STEP % timeout_sec, 'sh', *worker_cmd],
                                          stdin=stream, capture_output=True, timeout=timeout_sec + 30, check=False)
                except subprocess.TimeoutExpired:
                    return subprocess.CompletedProcess(worker_cmd, 124, '', 'Timeout exceeded: room set aside')
        finally:
            self.used.put(name)
            self.wake.set()
        if done.returncode != 0 or not done.stdout:
            return subprocess.CompletedProcess(worker_cmd, done.returncode or 1, '',
                                               done.stderr[-limit:].decode('utf-8', 'replace') or 'Sealed room returned nothing')
        if len(done.stdout) > 64 * 1024 * 1024:
            return subprocess.CompletedProcess(worker_cmd, 124, '', 'DSec output cap exceeded: room set aside')
        printed = {'.o': b'', '.e': b'', '.rc': b'1'}
        out_dir = room_dir / 'out'
        try:
            with tarfile.open(fileobj=io.BytesIO(done.stdout), mode='r') as archive:
                for entry in archive:
                    if entry.name in printed:
                        printed[entry.name] = archive.extractfile(entry).read()
                        continue
                    parts = Path(entry.name).parts
                    if not parts or parts[0] != 'out' or '..' in parts or entry.name.startswith('/'):
                        return subprocess.CompletedProcess(worker_cmd, 1, '', 'Sealed room returned a file outside its out folder')
                    if len(parts) == 1:
                        continue
                    if not (entry.isfile() or entry.isdir()):
                        return subprocess.CompletedProcess(worker_cmd, 1, '', 'Output contract rejects symlinks and non-regular artifacts')
                    if not collect:
                        continue
                    target = out_dir.joinpath(*parts[1:])
                    if entry.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(archive.extractfile(entry).read())
        except (tarfile.TarError, OSError):
            return subprocess.CompletedProcess(worker_cmd, 1, '', 'Could not collect sandbox outputs')
        try:
            rc = int(printed['.rc'].strip() or b'1')
        except ValueError:
            rc = 1
        stdout, stderr = printed['.o'], printed['.e']
        if len(stdout) > limit or len(stderr) > limit:
            return subprocess.CompletedProcess(worker_cmd, 124, stdout[:limit].decode('utf-8', 'replace'),
                                               stderr[:limit].decode('utf-8', 'replace') + '\nDSec output cap exceeded: room set aside')
        if rc == 124:
            stderr += b'\nTimeout exceeded: room set aside'
        stdout, stderr = stdout.decode('utf-8', 'replace'), stderr.decode('utf-8', 'replace')
        if collect and rc == 0:
            from .output_sets import enforce_output_set
            try:
                enforce_output_set(room_dir)
            except ValueError as exc:
                rc, stderr = 1, str(exc)
        return subprocess.CompletedProcess(worker_cmd, rc, stdout, stderr)


class HardenedDockerBackend(DockerBackend):
    """DockerBackend with --log-driver=none and bounded stdout/stderr capture."""

    def __init__(
        self,
        *,
        image: str = DEFAULT_DOCKER_IMAGE,
        memory_max: str = '4g',
        cpus: str = '2',
        pids_limit: int = 256,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
    ) -> None:
        super().__init__(image=image, memory_max=memory_max, cpus=cpus, pids_limit=pids_limit)
        self.max_output_bytes = max_output_bytes

    def build_argv(
        self,
        room_dir: Path,
        worker_cmd: list[str],
        scoped_env: dict[str, str],
        *,
        allow_net: bool = False,
    ) -> tuple[list[str], str]:
        spec = build_docker_command(
            room_dir=room_dir,
            worker_cmd=worker_cmd,
            scoped_env=scoped_env,
            image=self.image,
            allow_net=allow_net,
            memory_max=self.memory_max,
            cpus=self.cpus,
            pids_limit=self.pids_limit,
        )
        argv = list(spec.argv)
        argv.insert(2, '--log-driver=none')
        return argv, spec.container_name

    def check_once(self, room_dir: Path, worker_cmd: list[str], timeout_sec: int = 60) -> subprocess.CompletedProcess[str]:
        """Run a check that collects no files in one docker command.

        The staged work folder is sent to a fresh container on standard input and unpacked there; the command
        then runs with the same image and hardening flags as execute(). Nothing is copied back and no host
        folder is mounted. For gates and gate self-tests only: their result is the exit code and what they print."""
        if not shutil.which('docker'):
            raise RuntimeError('docker CLI is required for HardenedDockerBackend.')
        work_dir = room_dir / 'work'
        work_dir.mkdir(parents=True, exist_ok=True)
        hot = getattr(self, 'hot_rooms', None)
        if hot is not None:
            return hot.run(room_dir, worker_cmd, {}, timeout_sec, collect=False)
        unpack = ['/bin/sh', '-eu', '-c', 'tar -x -f - -C /room/work && exec "$@"', 'sh', *worker_cmd]
        argv, cname = self.build_argv(room_dir, unpack, {}, allow_net=False)
        at = argv.index('create')
        argv[at:at + 1] = ['run', '--rm', '-i']

        def staged(entry: tarfile.TarInfo) -> tarfile.TarInfo:
            entry.uid = entry.gid = 0
            entry.uname = entry.gname = ''
            if entry.isdir():
                entry.mode = 0o755
            return entry

        try:
            with tempfile.TemporaryFile(dir=room_dir) as stream:
                with tarfile.open(fileobj=stream, mode='w') as archive:
                    for child in sorted(work_dir.iterdir()):
                        archive.add(child, arcname=child.name, filter=staged)
                stream.seek(0)
                done = subprocess.run(argv, stdin=stream, capture_output=True, timeout=timeout_sec + 20, check=False)
        except subprocess.TimeoutExpired:
            _kill_container(cname)
            return subprocess.CompletedProcess(worker_cmd, 124, '', 'Check timed out')
        limit = self.max_output_bytes
        return subprocess.CompletedProcess(worker_cmd, done.returncode,
                                           done.stdout[-limit:].decode('utf-8', 'replace'),
                                           done.stderr[-limit:].decode('utf-8', 'replace'))

    def chain_once(self, worker_cmd: list[str], payload: bytes, timeout_sec: int = 160) -> subprocess.CompletedProcess[bytes]:
        """One command in one sealed room: bytes in on standard input, bytes back on standard output.

        The room is a standing room when there are standing rooms, else a fresh container with the same image and
        hardening flags as execute() and the same three in-memory room folders a standing room has. No host
        folder is mounted and nothing is copied in or out besides the two streams. Used by script_gates.py to
        run the scripts of a chain of plain script rooms one after another in the same room."""
        if not shutil.which('docker'):
            raise RuntimeError('docker CLI is required for HardenedDockerBackend.')
        hot = getattr(self, 'hot_rooms', None)
        if hot is not None:
            name = hot.take()
            try:
                return subprocess.run(['docker', 'exec', '-i', name, *worker_cmd], input=payload, capture_output=True,
                                      timeout=timeout_sec + 30, check=False)
            except subprocess.TimeoutExpired:
                return subprocess.CompletedProcess(worker_cmd, 124, b'', b'Timeout exceeded: room set aside')
            finally:
                hot.used.put(name)
                hot.wake.set()
        argv, cname = self.build_argv(Path('/nonexistent-chain-room'), worker_cmd, {}, allow_net=False)
        at = argv.index('create')
        argv[at:at + 1] = ['run', '--rm', '-i']
        mounts = []
        for folder in ('in', 'out', 'work'):
            mounts += ['--tmpfs', f'/room/{folder}:rw,nosuid,uid=1000,gid=1000,mode=0755,size=64m']
        at = argv.index(self.image)
        argv[at:at] = mounts
        try:
            return subprocess.run(argv, input=payload, capture_output=True, timeout=timeout_sec + 30, check=False)
        except subprocess.TimeoutExpired:
            _kill_container(cname)
            return subprocess.CompletedProcess(worker_cmd, 124, b'', b'Timeout exceeded: container terminated')

    def execute(
        self,
        room_dir: Path,
        worker_cmd: list[str],
        scoped_env: dict[str, str],
        allow_net: bool = False,
        timeout_sec: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        if not shutil.which('docker'):
            raise RuntimeError('docker CLI is required for HardenedDockerBackend.')
        in_dir, out_dir, work_dir = room_dir / 'in', room_dir / 'out', room_dir / 'work'
        for folder in (in_dir, out_dir, work_dir):
            folder.mkdir(parents=True, exist_ok=True)
        hot = getattr(self, 'hot_rooms', None)
        if hot is not None and not allow_net:
            return hot.run(room_dir, worker_cmd, scoped_env, timeout_sec, collect=True)
        argv, cname = self.build_argv(room_dir, worker_cmd, scoped_env, allow_net=allow_net)
        try:
            create_proc = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
            if create_proc.returncode != 0:
                return create_proc
            for folder, target in ((in_dir, '/room/in/'), (work_dir, '/room/work/')):
                if any(folder.iterdir()):
                    cp = _copy_staged_directory(folder, f'{cname}:{target}')
                    if cp.returncode != 0:
                        return cp
            rc, stdout, stderr, aborted = _run_bounded(cname, timeout_sec, self.max_output_bytes)
            if not aborted:
                copied = _docker_cp(f'{cname}:/room/out/.', str(out_dir))
                if copied.returncode:
                    return subprocess.CompletedProcess(worker_cmd, 1, stdout, 'Could not collect sandbox outputs')
                if rc == 0:
                    from .output_sets import enforce_output_set
                    try:
                        enforce_output_set(room_dir)
                    except ValueError as exc:
                        rc, stderr = 1, str(exc)
            return subprocess.CompletedProcess(worker_cmd, rc, stdout, stderr)
        finally:
            _kill_container(cname)
