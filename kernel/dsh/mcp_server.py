"""Stdlib-only Model Context Protocol (MCP) stdio JSON-RPC 2.0 server for Dungeon OS.

Exposes full MCP control over:
- `dungeon_query`: Execute `DungeonPipeline.run(query)`
- `dungeon_ingest`: Run System 1-gated `VaultIngestor.ingest(doc)`
- `dungeon_doctor`: Probe PostgreSQL, Bifrost roles, and optional daemon `/health`
- `dungeon_dispatch`: Parse and execute/verify sealed mission cards in
  parallel waves or sequentially via `MissionDispatcher.dispatch()`
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import Any, TextIO

from dsh.builder import (
    audit_decomposition,
    blueprint_from_dict,
    customize_room,
    plan_dungeon_from_goal,
    strip_theming_to_mission_cards,
)
from dsh.dispatcher import (
    MissionCard,
    MissionDispatcher,
    make_subprocess_executor,
    parse_mission_card,
)
from dsh.doctor import run_doctor
from dsh.pipeline import DungeonPipeline
from dsh.trail import TrailStore
from dsh.vault_ingestor import IngestDocument
from dsh.vault_retriever import _validate_non_empty_str

MCP_PROTOCOL_VERSION: str = "2024-11-05"
SERVER_NAME: str = "dungeon-os"
SERVER_VERSION: str = "0.2.0"

_TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "dungeon_query",
        "description": (
            "Route and execute a query through DungeonPipeline "
            "(System 1 routing, pgvector retrieval, epistemic verification, "
            "and web_mine fallback)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "User query string."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_ingest",
        "description": (
            "Submit a document for System 1-gated chunking, 1024-d embedding, "
            "and pgvector upsert via VaultIngestor."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string"},
                "content": {"type": "string"},
                "domain": {"type": "string"},
                "project_id": {"type": "string"},
                "doc_type": {"type": "string", "default": "text"},
                "metadata": {"type": "object"},
            },
            "required": ["doc_id", "content", "domain", "project_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_doctor",
        "description": (
            "Run Bifrost and PostgreSQL preflight health probes across "
            "dungeon_os, all 5 role aliases, and optional local DungeonDaemon."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "dbname": {"type": "string", "default": "dungeon_os"},
                "check_gateway": {"type": "boolean", "default": False},
                "timeout_sec": {"type": "number", "default": 3.0},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_dispatch",
        "description": (
            "Parse and execute/verify sealed mission cards in parallel waves "
            "or sequentially via MissionDispatcher."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cards": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Paths to sealed mission card Markdown files.",
                },
                "sequential": {"type": "boolean", "default": False},
                "workers": {"type": "integer", "default": 4},
                "executor_cmd": {
                    "type": "string",
                    "description": (
                        "Optional command template to execute each card "
                        "(supports {card_path}, {room_id}, {workspace_root}, {title})."
                    ),
                },
            },
            "required": ["cards"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_plan",
        "description": "Reverse-engineer an End Goal into a starter multi-room DungeonBlueprint.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "end_goal": {"type": "string"},
                "dungeon_name": {"type": "string", "default": "Quest Dungeon"},
                "theme": {"type": "string", "default": "dnd"},
            },
            "required": ["end_goal"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_audit",
        "description": "Audit a DungeonBlueprint for missing gates, unclear sources, or oversized rooms.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "blueprint": {"type": "object"},
            },
            "required": ["blueprint"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_compile",
        "description": "Strip all RPG theming from a DungeonBlueprint into pure sealed Mission Cards.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "blueprint": {"type": "object"},
                "workspace_root": {"type": "string"},
            },
            "required": ["blueprint"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_customize_room",
        "description": (
            "Update a single room in a DungeonBlueprint (specialist_role, "
            "preferred_app, model_role, starter_gear, declared_loot, "
            "guard_commands, depends_on, success_criteria) from voice/chat edits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "blueprint": {"type": "object"},
                "room_id": {"type": "string"},
                "updates": {"type": "object"},
            },
            "required": ["blueprint", "room_id", "updates"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dungeon_trail_update",
        "description": "Update a live room sprite state (waiting, thinking, fighting, celebrating, fallen).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "room_id": {"type": "string"},
                "state": {"type": "string"},
                "detail": {"type": "string"},
            },
            "required": ["room_id", "state"],
            "additionalProperties": False,
        },
    },
]


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _tool_ok(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}],
        "isError": False,
    }


def _tool_error(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps({"error": message})}],
        "isError": True,
    }


class DungeonMCPServer:
    """MCP JSON-RPC 2.0 server exposing Dungeon OS control tools."""

    def __init__(
        self,
        *,
        pipeline: DungeonPipeline | None = None,
        aliases_path: Path | str | None = None,
        dispatcher: MissionDispatcher | None = None,
        doctor_fn: Any = None,
    ) -> None:
        self.aliases_path = (
            Path(aliases_path) if aliases_path is not None else None
        )
        self._pipeline = pipeline
        self._dispatcher = dispatcher
        self._doctor_fn = doctor_fn if doctor_fn is not None else run_doctor
        self._trail_store = TrailStore()

    def _get_pipeline(self) -> DungeonPipeline:
        if self._pipeline is None:
            self._pipeline = DungeonPipeline(aliases_path=self.aliases_path)
        return self._pipeline

    def _get_dispatcher(self, workers: int) -> MissionDispatcher:
        if self._dispatcher is not None:
            return self._dispatcher
        return MissionDispatcher(max_workers=workers)

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "dungeon_query":
            query = _validate_non_empty_str(args.get("query"), "query")
            trace = self._get_pipeline().run(query)
            return _tool_ok(trace.to_dict())

        if name == "dungeon_ingest":
            doc = IngestDocument(
                doc_id=args.get("doc_id", ""),
                content=args.get("content", ""),
                domain=args.get("domain", ""),
                project_id=args.get("project_id", ""),
                doc_type=args.get("doc_type", "text"),
                metadata=args.get("metadata", {}),
            )
            res = self._get_pipeline().ingestor.ingest(doc)
            return _tool_ok(
                {
                    "doc_id": res.doc_id,
                    "embedded": res.embedded,
                    "chunk_count": res.chunk_count,
                    "reason": res.reason,
                    "triage": asdict(res.triage),
                }
            )

        if name == "dungeon_doctor":
            dbname = args.get("dbname", "dungeon_os")
            check_gateway = bool(args.get("check_gateway", False))
            timeout_sec = float(args.get("timeout_sec", 3.0))
            report = self._doctor_fn(
                aliases_path=self.aliases_path,
                dbname=dbname,
                timeout_sec=timeout_sec,
                check_gateway=check_gateway,
            )
            return _tool_ok(report.to_dict())

        if name == "dungeon_dispatch":
            card_paths = args.get("cards")
            if not isinstance(card_paths, list) or not card_paths:
                raise ValueError("cards must be a non-empty list of file paths")
            sequential = bool(args.get("sequential", False))
            workers = int(args.get("workers", 4))
            executor_cmd = args.get("executor_cmd")

            parsed: list[MissionCard] = []
            for idx, cp in enumerate(card_paths):
                deps = (
                    (parsed[idx - 1].room_id,)
                    if sequential and idx > 0
                    else (() if sequential else None)
                )
                parsed.append(parse_mission_card(cp, depends_on=deps))

            if executor_cmd is not None:
                dispatcher = MissionDispatcher(
                    executor_fn=make_subprocess_executor(executor_cmd),
                    max_workers=workers,
                )
            else:
                dispatcher = self._get_dispatcher(workers)
            report = dispatcher.dispatch(parsed)
            return _tool_ok(report.to_dict())

        if name == "dungeon_plan":
            bp = plan_dungeon_from_goal(
                args.get("end_goal", ""),
                dungeon_name=args.get("dungeon_name", "Quest Dungeon"),
                theme=args.get("theme", "dnd"),
            )
            return _tool_ok(bp.to_dict())

        if name == "dungeon_audit":
            bp = blueprint_from_dict(args.get("blueprint", {}))
            findings = [f.to_dict() for f in audit_decomposition(bp)]
            return _tool_ok({"findings": findings})

        if name == "dungeon_compile":
            bp = blueprint_from_dict(args.get("blueprint", {}))
            ws = args.get("workspace_root") or "."
            cards = strip_theming_to_mission_cards(bp, workspace_root=ws)
            return _tool_ok({"cards": cards})

        if name == "dungeon_customize_room":
            bp = blueprint_from_dict(args.get("blueprint", {}))
            room_id = args.get("room_id", "")
            updates = args.get("updates", {})
            if not isinstance(updates, dict):
                raise ValueError("updates must be a JSON object")
            updated_bp = customize_room(bp, room_id, **updates)
            return _tool_ok(updated_bp.to_dict())

        if name == "dungeon_trail_update":
            snap = self._trail_store.update_node(
                args.get("room_id", ""),
                state=args.get("state", ""),
                detail=args.get("detail"),
            )
            return _tool_ok(snap.to_dict())

        raise KeyError(f"Unknown tool: {name!r}")

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request/notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request")

        method = message.get("method")
        req_id = message.get("id")
        params = message.get("params") or {}

        # Notifications have no `id` and expect no response.
        if req_id is None and isinstance(method, str) and method.startswith("notifications/"):
            return None

        if method == "initialize":
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {
                        "name": SERVER_NAME,
                        "version": SERVER_VERSION,
                    },
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": _TOOLS_SPEC})

        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _jsonrpc_error(req_id, -32602, "tools/call requires 'name'")
            tool_name = params["name"]
            tool_args = params.get("arguments") or {}
            if not isinstance(tool_args, dict):
                return _jsonrpc_error(req_id, -32602, "'arguments' must be an object")
            try:
                result = self._call_tool(tool_name, tool_args)
            except KeyError as exc:
                return _jsonrpc_error(req_id, -32601, str(exc))
            except Exception as exc:
                return _jsonrpc_result(req_id, _tool_error(str(exc)))
            return _jsonrpc_result(req_id, result)

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method!r}")

    def serve_stdio(
        self,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        """Read newline-delimited JSON-RPC messages from `stdin` and write to `stdout`."""
        in_stream = stdin if stdin is not None else sys.stdin
        out_stream = stdout if stdout is not None else sys.stdout

        for line in in_stream:
            raw = line.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError as exc:
                resp: dict[str, Any] | None = _jsonrpc_error(
                    None, -32700, f"Parse error: {exc}"
                )
            else:
                resp = self.handle_message(msg)

            if resp is not None:
                out_stream.write(json.dumps(resp) + "\n")
                out_stream.flush()


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `dsh.mcp_server`."""
    parser = argparse.ArgumentParser(
        prog="dsh.mcp_server",
        description="Run the Dungeon OS MCP stdio JSON-RPC 2.0 server.",
    )
    parser.add_argument(
        "--aliases",
        default=None,
        help="Optional path to aliases.json.",
    )
    args = parser.parse_args(argv)
    server = DungeonMCPServer(aliases_path=args.aliases)
    server.serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
