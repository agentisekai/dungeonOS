#!/usr/bin/env python3
"""Unified Dungeon OS CLI (`dos` / `dsh`).

Spools up any Dungeon OS subsystem from a single command line:
  dos doctor                    Check Postgres, Docker, Ollama, and OpenRouter
  dos serve [--port 8080]       Start the headless daemon + /builder UI
  dos dispatch <cards...>       Run MissionCards in parallel waves
  dos query "<prompt>"          Route a query through System 1 + Vault
  dos testgen --run ...         Generate & run unique test series + Run Log
  dos queue status|enqueue|drain|redirect|pause|resume   Manage dungeon_os dungeon_queue
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from dsh import daemon, doctor, dispatcher, pipeline, test_generator
from dsh.domain_templates import DOMAIN_TEMPLATE_CATALOG, generate_domain_dungeon
from dsh.queue import PostgresQueueStore, QueueWorkerPool
from dsh.template_vault import (
    TemplateVaultStore,
    execute_builder_cli_command,
    inspect_room_workbench,
    propose_room_solution,
    run_single_room_step,
)


def _handle_queue(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dos queue")
    sub = p.add_subparsers(dest="qcmd", required=True)

    p_status = sub.add_parser("status", help="Show queue counts by status")
    p_status.add_argument("--dbname", default="dungeon_os")

    p_enq = sub.add_parser("enqueue", help="Enqueue a dungeon job")
    p_enq.add_argument("name", help="Dungeon name")
    p_enq.add_argument("cards", nargs="+", help="MissionCard paths")
    p_enq.add_argument("--priority", type=int, default=100)
    p_enq.add_argument("--backend", default="docker")
    p_enq.add_argument("--dbname", default="dungeon_os")

    p_drain = sub.add_parser("drain", help="Drain queued dungeons")
    p_drain.add_argument("--max-concurrent", type=int, default=2)
    p_drain.add_argument("--max-jobs", type=int, default=None)
    p_drain.add_argument("--dbname", default="dungeon_os")

    p_red = sub.add_parser("redirect", help="Attach Andon answer and re-queue")
    p_red.add_argument("job_id")
    p_red.add_argument("answer")
    p_red.add_argument("--priority", type=int, default=None)
    p_red.add_argument("--dbname", default="dungeon_os")

    for command in ("pause", "resume"):
        action = sub.add_parser(command, help=f"{command.title()} at a verified wave checkpoint")
        action.add_argument("job_id")
        action.add_argument("--dbname", default="dungeon_os")
        if command == "resume":
            action.add_argument("--priority", type=int, default=None)

    args = p.parse_args(argv)
    store = PostgresQueueStore(dbname=args.dbname)
    store.ensure_schema()

    if args.qcmd in ("pause", "resume"):
        job = (store.request_checkpoint_pause(args.job_id) if args.qcmd == "pause"
               else store.resume_from_checkpoint(args.job_id, priority=args.priority))
        print(json.dumps({"job_id": job.job_id, "status": job.status}, indent=2))
        return 0
    if args.qcmd == "status":
        print(json.dumps(store.stats(), indent=2))
        return 0
    if args.qcmd == "enqueue":
        job = store.enqueue(
            args.name, args.cards, priority=args.priority, backend=args.backend
        )
        print(json.dumps({"job_id": job.job_id, "status": job.status}, indent=2))
        return 0
    if args.qcmd == "drain":
        pool = QueueWorkerPool(store, max_concurrent_dungeons=args.max_concurrent)
        outcomes = pool.drain(max_jobs=args.max_jobs)
        print(json.dumps({"outcomes": outcomes, "stats": store.stats()}, indent=2))
        return 0
    if args.qcmd == "redirect":
        job = store.redirect_and_requeue(
            args.job_id, args.answer, priority=args.priority
        )
        print(json.dumps({"job_id": job.job_id, "status": job.status}, indent=2))
        return 0
    return 1


def _handle_template(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dos template")
    sub = p.add_subparsers(dest="tcmd", required=True)
    sub.add_parser("list", help="List real-run domain templates & indexed vault templates")

    p_gen = sub.add_parser("generate", help="Materialize a fresh unique domain dungeon")
    p_gen.add_argument("template_id", choices=sorted(DOMAIN_TEMPLATE_CATALOG))
    p_gen.add_argument("--out", default="./domain_dungeon_run")
    p_gen.add_argument("--seed", type=int, default=None)

    p_search = sub.add_parser("search", help="Search indexed room/prompt/gate/level/dungeon templates")
    p_search.add_argument("--query", default="")
    p_search.add_argument("--kind", default="")
    p_search.add_argument("--domain", default="")

    args = p.parse_args(argv)
    vault = TemplateVaultStore()
    if args.tcmd == "list":
        print(
            json.dumps(
                {
                    "domain_generators": DOMAIN_TEMPLATE_CATALOG,
                    "indexed_templates": vault.search_templates(),
                },
                indent=2,
            )
        )
        return 0
    if args.tcmd == "generate":
        info = generate_domain_dungeon(args.template_id, args.out, seed=args.seed)
        print(json.dumps(info, indent=2))
        return 0
    if args.tcmd == "search":
        print(
            json.dumps(
                vault.search_templates(query=args.query, kind=args.kind, domain=args.domain),
                indent=2,
            )
        )
        return 0
    return 1


def _handle_community(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dos community")
    sub = p.add_subparsers(dest="ccmd", required=True)
    p_ls = sub.add_parser("list", help="List Community Bazaar packs")
    p_ls.add_argument("--tier", default="")
    p_ls.add_argument("--domain", default="")
    p_up = sub.add_parser("upvote", help="Star/upvote a community pack")
    p_up.add_argument("pack_id")
    p_fk = sub.add_parser("fork", help="Fork a community pack into local Template Vault")
    p_fk.add_argument("pack_id")
    args = p.parse_args(argv)
    vault = TemplateVaultStore()
    if args.ccmd == "list":
        print(json.dumps(vault.list_community_packs(tier=args.tier, domain=args.domain), indent=2))
        return 0
    if args.ccmd == "upvote":
        print(json.dumps(vault.upvote_community_pack(args.pack_id), indent=2))
        return 0
    if args.ccmd == "fork":
        print(json.dumps(vault.fork_community_pack(args.pack_id), indent=2))
        return 0
    return 1


def _handle_economics(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dos economics")
    p.add_argument("--room-type", default="", help="Optional room archetype (scout|forge|oracle|vault|gatekeeper)")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    vault = TemplateVaultStore()
    econ = vault.get_model_economics(args.room_type)
    if args.json:
        print(json.dumps(econ, indent=2))
    else:
        res = execute_builder_cli_command(f"economics {args.room_type}".strip(), vault=vault)
        print(res["output"])
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if not args_list or args_list[0] in ("-h", "--help"):
        print(
            "Dungeon OS CLI (`dos`)\n\n"
            "Subcommands:\n"
            "  phases     Build/verify phase candidates and inspect dependency impact\n"
            "  acceptance Qualify requirement coverage and reference evidence\n"
            "  doctor     Check Postgres, Docker, Ollama, and OpenRouter\n"
            "  serve      Start the headless daemon & /builder Workstation UI\n"
            "  builder    Alias for `serve`\n"
            "  dispatch   Run sealed MissionCards\n"
            "  query      Route a query through DungeonPipeline\n"
            "  testgen    Generate/run unique test series & Dungeon Run Log\n"
            "  template   List, search, or generate 3-tier Law/Permit/Audit dungeons\n"
            "  economics  Rank models by Efficacy, Speed, and Efficacy-vs-Cost driver\n"
            "  community  Browse, star, or fork Community Bazaar rooms/levels/dungeons\n"
            "  queue      Manage dungeon_os dungeon_queue (status|enqueue|drain|redirect|pause|resume)\n"
        )
        return 0

    cmd, rest = args_list[0], args_list[1:]
    if cmd == "phases":
        from .phase_library import main as phases_main
        return phases_main(rest)
    if cmd == "acceptance":
        from .acceptance import main as acceptance_main
        return acceptance_main(rest)
    if cmd == "doctor":
        return doctor.main(rest)
    if cmd in ("serve", "builder"):
        return daemon.main(rest)
    if cmd == "dispatch":
        return dispatcher.main(rest)
    if cmd == "query":
        return pipeline.main(rest)
    if cmd == "testgen":
        return test_generator.main(rest)
    if cmd == "template":
        return _handle_template(rest)
    if cmd == "community":
        return _handle_community(rest)
    if cmd == "economics":
        return _handle_economics(rest)
    if cmd == "queue":
        return _handle_queue(rest)

    print(f"Unknown subcommand: {cmd!r}. Run `dos --help`.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
