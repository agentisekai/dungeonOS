"""Headless HTTP daemon and Bifrost gateway server for Dungeon OS.

Stdlib-only module (`http.server.ThreadingHTTPServer`) exposing `DungeonPipeline`
and `VaultIngestor` over HTTP JSON endpoints:
- `GET /health` — liveness and route capability check
- `POST /v1/query` — executes `DungeonPipeline.run(query)` and returns
  `RouteExecutionTrace.to_dict()`
- `POST /v1/ingest` — validates `IngestDocument` and runs System 1-gated
  ingestion via `pipeline.ingestor.ingest(doc)`
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from typing import Any

from dsh.builder import (
    DungeonWizardRequest,
    ai_plan_dungeon,
    audit_decomposition,
    blueprint_from_dict,
    customize_room,
    plan_dungeon_from_goal,
    recommend_automations,
    render_builder_html,
    strip_theming_to_mission_cards,
)
from dsh.dispatcher import MissionDispatcher, parse_mission_card
from dsh.domain_templates import DOMAIN_TEMPLATE_CATALOG, generate_domain_dungeon
from dsh.pipeline import DungeonPipeline
from dsh.system1 import DEFAULT_ALIASES_PATH, VALID_QUERY_ROUTES
from dsh.template_vault import (
    TemplateVaultStore,
    developer_interview_turn,
    execute_builder_cli_command,
    generate_gate_minigame_round,
    inspect_room_workbench,
    propose_room_solution,
    run_single_room_step,
)
from dsh.test_generator import LeaderboardStore, build_downloadable_bundle_bytes, run_test_series
from dsh.trail import TrailStore, build_trail_from_cards, render_dashboard_html, render_trail_html
from dsh.vault_ingestor import IngestDocument
from dsh.vault_retriever import _validate_non_empty_str, _validate_positive_int

DEFAULT_MAX_BODY_BYTES: int = 1_048_576


def _validate_port(value: Any, field_name: str = "bind_port") -> int:
    """Validate TCP port in [0, 65535] (rejecting bools; 0 = ephemeral)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 65535:
        raise ValueError(
            f"{field_name} must be an integer in [0, 65535], got {value!r}"
        )
    return value


@dataclass(frozen=True)
class GatewayConfig:
    """Validated HTTP gateway configuration loaded from `aliases.json`."""

    bind_host: str = "127.0.0.1"
    bind_port: int = 8080
    canonical_url: str = "http://127.0.0.1:8080"
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.bind_host, "bind_host")
        _validate_port(self.bind_port, "bind_port")
        _validate_non_empty_str(self.canonical_url, "canonical_url")
        _validate_positive_int(self.max_body_bytes, "max_body_bytes")


def load_gateway_config(aliases_path: Path | str | None = None) -> GatewayConfig:
    """Load and validate the `gateway` block from `infra/bifrost/aliases.json`."""
    path = Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
    raw_text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed aliases JSON at {path}: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("gateway"), dict):
        raise ValueError(f"Aliases file {path} must contain a top-level 'gateway' object")

    gw = data["gateway"]
    for req_key in ("bind_host", "bind_port", "canonical_url"):
        if req_key not in gw:
            raise ValueError(f"Gateway config missing required key {req_key!r}")

    return GatewayConfig(
        bind_host=gw["bind_host"],
        bind_port=gw["bind_port"],
        canonical_url=gw["canonical_url"],
    )


class _PayloadTooLargeError(ValueError):
    """Raised when an HTTP request body exceeds `max_body_bytes`."""


def _make_handler_class(
    pipeline: DungeonPipeline,
    config: GatewayConfig,
    trail_store: TrailStore,
) -> type[BaseHTTPRequestHandler]:
    """Create a request handler class bound to `pipeline` and `config`."""

    class _DungeonRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress noisy stderr access logs during headless/test runs.
            return

        def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, sort_keys=True).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                raise ValueError("Missing Content-Length header")
            try:
                content_length = int(raw_len)
            except ValueError as exc:
                raise ValueError(f"Invalid Content-Length: {raw_len!r}") from exc

            if content_length <= 0:
                raise ValueError("Request body must not be empty")
            if content_length > config.max_body_bytes:
                raise _PayloadTooLargeError(
                    f"Request body ({content_length} bytes) exceeds limit "
                    f"({config.max_body_bytes} bytes)"
                )

            raw_bytes = self.rfile.read(content_length)
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Malformed JSON body: {exc}") from exc

            if not isinstance(parsed, dict):
                raise ValueError("Request JSON body must be an object")
            return parsed

        def _send_html(self, status_code: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "canonical_url": config.canonical_url,
                        "routes": list(VALID_QUERY_ROUTES),
                    },
                )
                return
            if self.path in ("/", "/dashboard"):
                self._send_html(200, render_dashboard_html(trail_store.get_dashboard()))
                return
            if self.path == "/v1/dashboard":
                self._send_json(200, trail_store.get_dashboard())
                return
            if self.path == "/builder":
                self._send_html(200, render_builder_html())
                return
            if self.path.startswith("/v1/builder/download-test-generator"):
                from urllib.parse import parse_qs, urlparse

                qs = parse_qs(urlparse(self.path).query)
                tpl = (qs.get("template") or ["classic"])[0]
                zip_bytes, seed = build_downloadable_bundle_bytes(template_id=tpl)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="dungeon-os-{tpl}-{seed}.zip"',
                )
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(zip_bytes)
                return
            if self.path == "/v1/builder/leaderboard":
                self._send_json(200, LeaderboardStore().get_leaderboard())
                return
            if self.path == "/v1/builder/templates":
                vault = TemplateVaultStore()
                self._send_json(
                    200,
                    {
                        "domain_catalog": DOMAIN_TEMPLATE_CATALOG,
                        "saved_templates": vault.search_templates(),
                        "model_economics": vault.get_model_economics(),
                        "training_examples": vault.list_training_examples(limit=25),
                    },
                )
                return
            if self.path.startswith("/v1/builder/community"):
                vault = TemplateVaultStore()
                self._send_json(200, {"packs": vault.list_community_packs()})
                return
            if self.path.startswith("/v1/builder/minigame"):
                self._send_json(200, generate_gate_minigame_round())
                return
            if self.path == "/v1/builder/queue":
                dash = trail_store.get_dashboard()
                projects = dash.get("projects", [])
                rows = []
                for idx, prj in enumerate(projects):
                    nodes = prj.get("nodes", [])
                    cleared_n = sum(1 for n in nodes if n.get("state") == "celebrating")
                    fallen_n = sum(1 for n in nodes if n.get("state") == "fallen")
                    total_n = max(1, len(nodes))
                    pct = round((cleared_n / total_n) * 100.0, 1)
                    rows.append(
                        {
                            "dungeon_id": prj.get("project_id", f"run_{idx+1}"),
                            "dungeon_name": prj.get("dungeon_name", "Dungeon Run"),
                            "status": "ANDON" if fallen_n else ("CLEARED" if cleared_n == total_n else "RUNNING"),
                            "progress_pct": pct,
                            "pieces": [
                                2 if n.get("state") == "celebrating" else (3 if n.get("state") == "fallen" else 1)
                                for n in nodes
                            ],
                            "rooms_cleared": cleared_n,
                            "rooms_total": total_n,
                            "speed_ms": round(sum(float(n.get("latency_ms") or 42.0) for n in nodes), 1),
                            "efficacy_pct": pct if fallen_n else 100.0,
                            "cost_usd": round(total_n * 0.0008, 4),
                            "value_score": 95.8 if not fallen_n else 68.0,
                            "paused_at_checkpoint": False,
                        }
                    )
                self._send_json(200, {"torrents": rows})
                return
            if self.path == "/trail":
                self._send_html(200, render_trail_html(trail_store.get_snapshot()))
                return
            if self.path == "/v1/trail":
                self._send_json(200, trail_store.get_snapshot().to_dict())
                return
            self._send_json(404, {"error": f"Not found: {self.path}"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path not in (
                "/v1/query",
                "/v1/ingest",
                "/v1/trail",
                "/v1/builder/plan",
                "/v1/builder/wizard",
                "/v1/builder/audit",
                "/v1/builder/recommend",
                "/v1/builder/compile",
                "/v1/builder/dispatch",
                "/v1/builder/customize",
                "/v1/builder/run-tests",
                "/v1/builder/load-domain-template",
                "/v1/builder/room/inspect",
                "/v1/builder/room/run-step",
                "/v1/builder/room/propose-solution",
                "/v1/builder/templates/save",
                "/v1/builder/community",
                "/v1/builder/dev-interview",
                "/v1/builder/cli",
            ):
                self._send_json(404, {"error": f"Not found: {self.path}"})
                return

            try:
                body = self._read_json_body()
            except _PayloadTooLargeError as exc:
                self._send_json(413, {"error": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/wizard":
                try:
                    wiz_req = DungeonWizardRequest(
                        end_goal=body.get("end_goal", ""),
                        example_input=body.get("example_input", ""),
                        example_output=body.get("example_output", ""),
                        process_notes=body.get("process_notes", ""),
                        software_used=body.get("software_used", ""),
                        dungeon_name=body.get("dungeon_name", "Quest Dungeon"),
                        theme=body.get("theme", "stardew"),
                    )
                    bp = ai_plan_dungeon(
                        wiz_req,
                        aliases_path=pipeline.aliases_path,
                        transport_fn=getattr(pipeline.system1, "_transport", None),
                    )
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, bp.to_dict())
                return

            if self.path == "/v1/builder/plan":
                try:
                    bp = plan_dungeon_from_goal(
                        body.get("end_goal", ""),
                        dungeon_name=body.get("dungeon_name", "Quest Dungeon"),
                        theme=body.get("theme", "dnd"),
                    )
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, bp.to_dict())
                return

            if self.path == "/v1/builder/audit":
                try:
                    bp = blueprint_from_dict(body)
                    findings = [f.to_dict() for f in audit_decomposition(bp)]
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, {"findings": findings})
                return

            if self.path == "/v1/builder/recommend":
                try:
                    bp = blueprint_from_dict(body)
                    recs = [r.to_dict() for r in recommend_automations(bp)]
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, {"recommendations": recs})
                return

            if self.path == "/v1/builder/compile":
                try:
                    bp = blueprint_from_dict(body)
                    cards = strip_theming_to_mission_cards(bp)
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, {"cards": cards})
                return

            if self.path == "/v1/builder/dispatch":
                try:
                    raw_bp = body.get("blueprint", body)
                    bp = blueprint_from_dict(raw_bp)
                    repo_root = Path(__file__).resolve().parent.parent
                    ws_root = body.get("workspace_root") or bp.workspace_root or str(repo_root)
                    ref_runner = Path(ws_root) / "run_reference.py"
                    if ref_runner.is_file():
                        import subprocess

                        subprocess.run(
                            [sys.executable, str(ref_runner)],
                            cwd=ws_root,
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                    cards_meta = strip_theming_to_mission_cards(bp, workspace_root=ws_root)
                    out_dir = Path(ws_root) / "rooms" / "generated"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    id_map = {
                        bp.rooms[i].room_id: f"room_{i + 1:02d}"
                        for i in range(len(bp.rooms))
                    }
                    parsed_cards = []
                    for idx, cm in enumerate(cards_meta):
                        cpath = out_dir / cm["filename"]
                        cpath.write_text(cm["markdown"], encoding="utf-8")
                        mapped_deps = tuple(
                            id_map[d]
                            for d in bp.rooms[idx].depends_on
                            if d in id_map and id_map[d] != f"room_{idx + 1:02d}"
                        )
                        parsed_cards.append(parse_mission_card(cpath, depends_on=mapped_deps))

                    snap = build_trail_from_cards(parsed_cards, dungeon_name=bp.dungeon_name)
                    trail_store.set_snapshot(snap)
                    report = MissionDispatcher().dispatch(parsed_cards, fail_fast=False)
                    for res in report.results:
                        trail_store.update_node(
                            res.room_id,
                            state="celebrating" if res.cleared else "fallen",
                            detail=res.detail,
                            latency_ms=res.latency_ms,
                        )
                    trail_store.upsert_project(
                        bp.dungeon_name.lower().replace(" ", "-"),
                        trail_store.get_snapshot(),
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, {"report": report.to_dict(), "saved_dir": str(out_dir)})
                return

            if self.path == "/v1/builder/load-domain-template":
                import secrets

                try:
                    tid = str(body.get("template_id") or "")
                    seed_raw = body.get("seed")
                    seed = int(seed_raw) if seed_raw not in (None, "") else (20260000 + secrets.randbelow(9999))
                    repo_root = Path(__file__).resolve().parent.parent
                    out_dir = repo_root / "rooms" / "live_runs" / f"{tid}_{seed}"
                    dom = generate_domain_dungeon(tid, out_dir, seed=seed)
                    self._send_json(200, dom)
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/room/inspect":
                try:
                    repo_root = Path(__file__).resolve().parent.parent
                    bp_dict = body.get("blueprint") or {}
                    room_id = str(body.get("room_id") or "")
                    info = inspect_room_workbench(bp_dict, room_id, default_workspace=repo_root)
                    self._send_json(200, info)
                except KeyError as exc:
                    self._send_json(404, {"error": str(exc)})
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/room/run-step":
                try:
                    repo_root = Path(__file__).resolve().parent.parent
                    bp_dict = body.get("blueprint") or {}
                    room_id = str(body.get("room_id") or "")
                    model_override = str(body.get("model_override") or "")
                    use_bg = bool(body.get("use_break_glass", False))
                    res = run_single_room_step(
                        bp_dict,
                        room_id,
                        model_override=model_override,
                        use_break_glass=use_bg,
                        default_workspace=repo_root,
                    )
                    self._send_json(200, res)
                except KeyError as exc:
                    self._send_json(404, {"error": str(exc)})
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/room/propose-solution":
                try:
                    repo_root = Path(__file__).resolve().parent.parent
                    bp_dict = body.get("blueprint") or {}
                    room_id = str(body.get("room_id") or "")
                    proposed = body.get("proposed_files")
                    note = str(body.get("steering_note") or "")
                    res = propose_room_solution(
                        bp_dict,
                        room_id,
                        proposed_files=proposed if isinstance(proposed, dict) else None,
                        steering_note=note,
                        default_workspace=repo_root,
                    )
                    self._send_json(200, res)
                except KeyError as exc:
                    self._send_json(404, {"error": str(exc)})
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/templates/save":
                try:
                    vault = TemplateVaultStore()
                    saved = vault.save_template(
                        kind=str(body.get("kind") or "room"),
                        title=str(body.get("title") or "Untitled Template"),
                        domain=str(body.get("domain") or "general"),
                        tags=list(body.get("tags") or []),
                        payload=body.get("payload") or {},
                        efficacy_pct=float(body.get("efficacy_pct", 100.0)),
                        median_ms=float(body.get("median_ms", 120.0)),
                        avg_cost_usd=float(body.get("avg_cost_usd", 0.0008)),
                    )
                    self._send_json(200, saved)
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/community":
                try:
                    vault = TemplateVaultStore()
                    action = str(body.get("action") or "publish")
                    if action == "upvote":
                        res = vault.upvote_community_pack(str(body.get("pack_id") or ""))
                    elif action == "fork":
                        res = vault.fork_community_pack(str(body.get("pack_id") or ""))
                    else:
                        res = vault.publish_community_pack(
                            tier=str(body.get("tier") or "room"),
                            title=str(body.get("title") or "Community Pack"),
                            author=str(body.get("author") or "@lex-fox"),
                            domain=str(body.get("domain") or "general"),
                            summary=str(body.get("summary") or ""),
                            boss_gate_label=str(body.get("boss_gate_label") or "Exit-0 Gate"),
                            payload=body.get("payload") or {},
                        )
                    self._send_json(200, res)
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/dev-interview":
                try:
                    res = developer_interview_turn(
                        body.get("blueprint") or {},
                        target=str(body.get("target") or ""),
                        message=str(body.get("message") or ""),
                    )
                    self._send_json(200, res)
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/cli":
                try:
                    repo_root = Path(__file__).resolve().parent.parent
                    res = execute_builder_cli_command(
                        str(body.get("command") or ""),
                        blueprint_dict=body.get("blueprint") or {},
                        default_workspace=repo_root,
                    )
                    self._send_json(200, res)
                except (KeyError, TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/builder/customize":
                try:
                    bp = blueprint_from_dict(body.get("blueprint", {}))
                    room_id = body.get("room_id", "")
                    updates = body.get("updates", {})
                    if not isinstance(updates, dict):
                        raise ValueError("updates must be a JSON object")
                    updated_bp = customize_room(bp, room_id, **updates)
                except KeyError as exc:
                    self._send_json(404, {"error": str(exc)})
                    return
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, updated_bp.to_dict())
                return

            if self.path == "/v1/builder/run-tests":
                import tempfile

                try:
                    num_tests = int(body.get("num_tests", 3))
                    model = str(body.get("model", "dry-run") or "dry-run")
                    break_glass = str(body.get("break_glass_model", "") or "")
                    tpl = str(body.get("template_id") or "classic")
                    seed_val = body.get("seed")
                    seed = int(seed_val) if seed_val not in (None, "") else None
                    with tempfile.TemporaryDirectory() as tmp:
                        run_log = run_test_series(
                            tmp,
                            num_tests=num_tests,
                            model=model,
                            break_glass_model=break_glass,
                            seed=seed,
                            template_id=tpl,
                        )
                    run_log["leaderboard"] = LeaderboardStore().record_run(run_log)
                    self._send_json(200, run_log)
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/v1/trail":
                room_id = body.get("room_id", "")
                state = body.get("state", "")
                detail = body.get("detail")
                latency_ms = body.get("latency_ms")
                try:
                    snap = trail_store.update_node(
                        room_id,
                        state=state,
                        detail=detail,
                        latency_ms=float(latency_ms) if latency_ms is not None else None,
                    )
                except KeyError as exc:
                    self._send_json(404, {"error": str(exc)})
                    return
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, snap.to_dict())
                return

            if self.path == "/v1/query":
                query = body.get("query")
                if not isinstance(query, str) or not query.strip():
                    self._send_json(
                        400, {"error": "Field 'query' must be a non-empty string"}
                    )
                    return
                try:
                    trace = pipeline.run(query)
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})
                    return
                self._send_json(200, trace.to_dict())
                return

            # /v1/ingest
            try:
                doc = IngestDocument(
                    doc_id=body.get("doc_id", ""),
                    content=body.get("content", ""),
                    domain=body.get("domain", ""),
                    project_id=body.get("project_id", ""),
                    doc_type=body.get("doc_type", "text"),
                    metadata=body.get("metadata", {}),
                )
            except (TypeError, ValueError) as exc:
                self._send_json(400, {"error": str(exc)})
                return

            try:
                result = pipeline.ingestor.ingest(doc)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
                return

            self._send_json(
                200,
                {
                    "doc_id": result.doc_id,
                    "embedded": result.embedded,
                    "chunk_count": result.chunk_count,
                    "reason": result.reason,
                    "triage": asdict(result.triage),
                },
            )

    return _DungeonRequestHandler


class DungeonDaemon:
    """Managed `ThreadingHTTPServer` serving `DungeonPipeline`."""

    def __init__(
        self,
        pipeline: DungeonPipeline,
        config: GatewayConfig | None = None,
        trail_store: TrailStore | None = None,
    ) -> None:
        if not isinstance(pipeline, DungeonPipeline):
            raise ValueError(
                f"pipeline must be a DungeonPipeline, got {type(pipeline).__name__}"
            )
        if config is None:
            config = load_gateway_config(pipeline.aliases_path)
        elif not isinstance(config, GatewayConfig):
            raise ValueError(
                f"config must be a GatewayConfig, got {type(config).__name__}"
            )

        self.pipeline = pipeline
        self.config = config
        self.trail_store = trail_store if trail_store is not None else TrailStore()
        handler_cls = _make_handler_class(
            pipeline=pipeline,
            config=config,
            trail_store=self.trail_store,
        )
        self._server = ThreadingHTTPServer(
            (config.bind_host, config.bind_port), handler_cls
        )
        self._thread: threading.Thread | None = None

    @property
    def server_address(self) -> tuple[str, int]:
        """Return the bound `(host, port)` tuple."""
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def serve_forever(self) -> None:
        """Block and serve HTTP requests until `shutdown()` is called."""
        self._server.serve_forever()

    def start_in_thread(self) -> tuple[str, int]:
        """Start the HTTP server in a background daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return self.server_address
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="DungeonDaemon",
            daemon=True,
        )
        self._thread.start()
        return self.server_address

    def shutdown(self) -> None:
        """Stop the HTTP server and close its listening socket."""
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> DungeonDaemon:
        self.start_in_thread()
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.shutdown()


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for launching the Dungeon OS HTTP daemon."""
    parser = argparse.ArgumentParser(
        prog="dsh.daemon",
        description="Run the Dungeon OS HTTP gateway daemon.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Override bind_host from aliases.json.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Override bind_port from aliases.json.",
    )
    parser.add_argument(
        "--aliases",
        default=None,
        help="Optional path to aliases.json.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    try:
        gw = load_gateway_config(args.aliases)
        config = GatewayConfig(
            bind_host=args.host if args.host is not None else gw.bind_host,
            bind_port=args.port if args.port is not None else gw.bind_port,
            canonical_url=gw.canonical_url,
            max_body_bytes=gw.max_body_bytes,
        )
        pipeline = DungeonPipeline(aliases_path=args.aliases)
        daemon = DungeonDaemon(pipeline=pipeline, config=config)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    host, port = daemon.server_address
    print(f"DungeonDaemon listening on http://{host}:{port}", flush=True)
    try:
        daemon.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        daemon.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
