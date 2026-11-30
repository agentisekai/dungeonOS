"""Bifrost preflight and live-service health doctor for Dungeon OS.

Stdlib-only module (with injectable `probe_fn` / `pg_probe_fn` for deterministic
offline testing) probing:
- PostgreSQL `dungeon_os` (`knowledge_chunks` table and HNSW vector index)
- All logical roles in `infra/bifrost/aliases.json` (`system-1-fast`,
  `system-1-guard`, `local-embed`, `system-2-heavy`, `cloud-fallback`)
- Optional local `DungeonDaemon` HTTP `/health` endpoint.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.request

from dsh.daemon import GatewayConfig, load_gateway_config
from dsh.system1 import (
    DEFAULT_ALIASES_PATH,
    RoleAliasConfig,
    load_role_aliases,
)
from dsh.vault_retriever import (
    _validate_non_empty_str,
    _validate_non_negative_float,
)

DEFAULT_PROBE_TIMEOUT_SEC: float = 3.0

ProbeFn = Callable[[str, float], tuple[bool, str]]
PgProbeFn = Callable[[str, float], tuple[bool, str]]


@dataclass(frozen=True)
class EndpointHealth:
    """Health probe result for a single Bifrost role, DB, or gateway."""

    name: str
    kind: str
    endpoint: str
    ok: bool
    latency_ms: float
    detail: str
    required: bool = True

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.name, "name")
        _validate_non_empty_str(self.kind, "kind")
        _validate_non_empty_str(self.endpoint, "endpoint")
        if not isinstance(self.ok, bool):
            raise ValueError(f"ok must be a bool, got {self.ok!r}")
        _validate_non_negative_float(self.latency_ms, "latency_ms")
        _validate_non_empty_str(self.detail, "detail")
        if not isinstance(self.required, bool):
            raise ValueError(f"required must be a bool, got {self.required!r}")


@dataclass(frozen=True)
class DoctorReport:
    """Aggregated preflight health report across Dungeon OS dependencies."""

    all_required_ok: bool
    postgres: EndpointHealth
    roles: tuple[EndpointHealth, ...]
    gateway: EndpointHealth | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of the report."""
        return {
            "all_required_ok": self.all_required_ok,
            "postgres": asdict(self.postgres),
            "roles": [asdict(r) for r in self.roles],
            "gateway": asdict(self.gateway) if self.gateway is not None else None,
        }


def _http_get_probe(url: str, timeout_sec: float) -> tuple[bool, str]:
    """Probe an HTTP endpoint with GET and return `(ok, detail)`."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return (200 <= resp.status < 400), f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        # 401/403 from an external API still proves reachability, but mark non-2xx.
        return False, f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        return False, str(exc)


def _psql_probe(dbname: str, timeout_sec: float) -> tuple[bool, str]:
    """Probe PostgreSQL `dungeon_os` schema via `psql`."""
    sql = (
        "SELECT count(*) FROM pg_indexes "
        "WHERE tablename = 'knowledge_chunks' "
        "AND indexname IN ('idx_chunks_domain_proj', 'idx_chunks_embedding');"
    )
    try:
        proc = subprocess.run(
            ["psql", "-d", dbname, "-tAc", sql],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except Exception as exc:
        return False, str(exc)

    if proc.returncode != 0:
        err = proc.stderr.strip() or f"psql exit {proc.returncode}"
        return False, err

    count_str = proc.stdout.strip()
    if count_str == "2":
        return True, "knowledge_chunks + btree + HNSW index verified"
    return False, f"Expected 2 indexes on knowledge_chunks, got {count_str!r}"


def _role_probe_url(role: RoleAliasConfig) -> str:
    """Compute the non-mutating health/discovery URL for a Bifrost role."""
    base = role.endpoint.rstrip("/")
    if role.provider == "ollama":
        return f"{base}/api/tags"
    return f"{base}/models"


def run_doctor(
    *,
    aliases_path: Path | str | None = None,
    dbname: str = "dungeon_os",
    timeout_sec: float = DEFAULT_PROBE_TIMEOUT_SEC,
    check_gateway: bool = False,
    required_roles: tuple[str, ...] = ("system-1-fast",),
    probe_fn: ProbeFn | None = None,
    pg_probe_fn: PgProbeFn | None = None,
) -> DoctorReport:
    """Run preflight probes against PostgreSQL, Bifrost roles, and optional gateway."""
    _validate_non_empty_str(dbname, "dbname")
    _validate_non_negative_float(timeout_sec, "timeout_sec")
    path = Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH

    http_probe = probe_fn if probe_fn is not None else _http_get_probe
    pg_probe = pg_probe_fn if pg_probe_fn is not None else _psql_probe

    t0 = time.perf_counter()
    pg_ok, pg_detail = pg_probe(dbname, timeout_sec)
    pg_health = EndpointHealth(
        name="postgres",
        kind="pgvector",
        endpoint=f"postgresql:///{dbname}",
        ok=pg_ok,
        latency_ms=(time.perf_counter() - t0) * 1000.0,
        detail=pg_detail,
        required=True,
    )

    roles_cfg = load_role_aliases(path)
    role_results: list[EndpointHealth] = []
    for role_name, cfg in roles_cfg.items():
        probe_url = _role_probe_url(cfg)
        rt0 = time.perf_counter()
        ok, detail = http_probe(probe_url, timeout_sec)
        role_results.append(
            EndpointHealth(
                name=role_name,
                kind=cfg.provider,
                endpoint=probe_url,
                ok=ok,
                latency_ms=(time.perf_counter() - rt0) * 1000.0,
                detail=detail,
                required=role_name in required_roles,
            )
        )

    gw_health: EndpointHealth | None = None
    if check_gateway:
        gw_cfg: GatewayConfig = load_gateway_config(path)
        host = "127.0.0.1" if gw_cfg.bind_host == "0.0.0.0" else gw_cfg.bind_host
        gw_url = f"http://{host}:{gw_cfg.bind_port}/health"
        gt0 = time.perf_counter()
        gw_ok, gw_detail = http_probe(gw_url, timeout_sec)
        gw_health = EndpointHealth(
            name="gateway",
            kind="http_daemon",
            endpoint=gw_url,
            ok=gw_ok,
            latency_ms=(time.perf_counter() - gt0) * 1000.0,
            detail=gw_detail,
            required=False,
        )

    all_required_ok = pg_health.ok and all(
        r.ok for r in role_results if r.required
    )
    return DoctorReport(
        all_required_ok=all_required_ok,
        postgres=pg_health,
        roles=tuple(role_results),
        gateway=gw_health,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `dsh.doctor`."""
    parser = argparse.ArgumentParser(
        prog="dsh.doctor",
        description="Run Dungeon OS Bifrost & PostgreSQL preflight probes.",
    )
    parser.add_argument("--aliases", default=None, help="Path to aliases.json.")
    parser.add_argument("--dbname", default="dungeon_os", help="PostgreSQL database name.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_PROBE_TIMEOUT_SEC,
        help="Probe timeout in seconds.",
    )
    parser.add_argument(
        "--check-gateway",
        action="store_true",
        help="Also probe the local DungeonDaemon /health endpoint.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print DoctorReport as JSON.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    try:
        report = run_doctor(
            aliases_path=args.aliases,
            dbname=args.dbname,
            timeout_sec=args.timeout,
            check_gateway=args.check_gateway,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        pg = report.postgres
        print(f"[{'OK' if pg.ok else 'FAIL'}] {pg.name} ({pg.endpoint}): {pg.detail}")
        for role in report.roles:
            tag = "OK" if role.ok else ("FAIL" if role.required else "WARN")
            print(
                f"[{tag}] {role.name} ({role.endpoint}) "
                f"[{role.latency_ms:.1f}ms]: {role.detail}"
            )
        if report.gateway is not None:
            gw = report.gateway
            print(f"[{'OK' if gw.ok else 'WARN'}] {gw.name} ({gw.endpoint}): {gw.detail}")

    return 0 if report.all_required_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
