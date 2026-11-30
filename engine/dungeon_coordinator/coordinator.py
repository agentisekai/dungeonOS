"""Thin Dungeon OS Coordinator for Forked Hermes (`dungeon_coordinator/coordinator.py`).

Runs a bounded, gated execution pipeline:

    Snappy Fox / Front Desk (instant ack)
      -> System 1 Work Compiler (Classifier + Handle Tokenizer)
      -> Presidio + Custody Policy One-Way Privacy Railhead
      -> the configured `dungeon_queue` (`QueueWorkerPool` + `DockerBackend` / local model endpoint)
      -> Stateless Fresh-Session Andon Redirect (`redirect_and_requeue`)
"""

from __future__ import annotations

from .install_defaults import db_name, model_endpoint
from pathlib import Path
import uuid
from typing import Any

from .kernel_bootstrap import configure_kernel

configure_kernel()

from dsh.builder import plan_dungeon_from_goal, strip_theming_to_mission_cards
from dsh.queue import (
    DungeonJob,
    InMemoryQueueStore,
    PostgresQueueStore,
    QueueStore,
    QueueWorkerPool,
)
from dsh.scoped_engine import PresidioPolicyRailhead

# Dungeon OS execution profiles
DUNGEON_BOT_PROFILES: dict[str, dict[str, Any]] = {
    "owl-front-door": {
        "role": "owl-front-door",
        "wake_word": "owl",
        "purpose": "Snappy live voice/chat front door; never blocks on execution—stacks tasks like firewood into System 1 Work Compiler.",
    },
    "strict-dungeon": {
        "role": "strict-dungeon",
        "backend": "docker",
        "worker_endpoints": {
            "mac_mini_docker": "dungeon-os-room:latest",
            "local_ollama": model_endpoint(),
        },
        "purpose": "Air-gapped Fog-of-War rooms with read-only 0555 /in and Exit-0 Python gates.",
    },
    "cloud-dungeon": {
        "role": "cloud-dungeon",
        "backend": "cloud-redacted",
        "purpose": "Gated room topology over cloud models after mandatory Presidio + custody-policy one-way redaction.",
    },
    "pseudo-dungeon": {
        "role": "pseudo-dungeon",
        "backend": "ea-linux-container",
        "purpose": "Lightweight staged checkpoints for connected EA / inbox / calendar / portal sign-in workflows.",
    },
}

DUNGEON_BOT_PROFILES["jarvis-front-door"] = DUNGEON_BOT_PROFILES["owl-front-door"]  # older name
DUNGEON_BOT_PROFILES["fox-front-door"] = DUNGEON_BOT_PROFILES["owl-front-door"]  # current name (2026-11-28)


def classify_and_compile_work(
    user_message: str,
    *,
    railhead: PresidioPolicyRailhead | None = None,
    prefer_cloud: bool = False,
) -> dict[str, Any]:
    """System 1 Work Compiler: separates instant chat from actionable Dungeon jobs."""
    clean = user_message.strip()
    low = clean.lower()

    # Pure conversational / status ping stays instant on Fox (<10ms)
    chat_prefixes = ("hi ", "hello", "hey fox", "hey owl", "hey jarvis", "what time", "how are you", "status?")
    if clean.endswith("?") and len(clean.split()) <= 8 and any(low.startswith(p) for p in chat_prefixes):
        return {
            "kind": "chat_only",
            "owl_ack": "Ready and listening—no background dungeon needed.",
            "jarvis_ack": "Ready and listening—no background dungeon needed.",
        }

    # Determine execution mode among Strict Dungeon, Cloud Dungeon, and Pseudo-Dungeon
    if prefer_cloud:
        mode = "cloud-dungeon"
        dest = "cloud"
    elif any(k in low for k in ("inbox", "email", "calendar", "ea ", "portal sign")):
        mode = "pseudo-dungeon"
        dest = "local"
    elif "cloud" in low:
        mode = "cloud-dungeon"
        dest = "cloud"
    else:
        mode = "strict-dungeon"
        dest = "local"

    guard = railhead or PresidioPolicyRailhead()
    redaction = guard.redact_and_mint_handles(clean, destination=dest)
    if not redaction["allowed"]:
        return {
            "kind": "blocked_by_railhead",
            "mode": mode,
            "blocked_reason": redaction["blocked_reason"],
            "owl_ack": f"Held at Privacy Railhead: {redaction['blocked_reason']}",
            "jarvis_ack": f"Held at Privacy Railhead: {redaction['blocked_reason']}",
        }

    return {
        "kind": "enqueue_dungeon",
        "mode": mode,
        "redacted_goal": redaction["redacted_text"],
        "symbol_table": redaction["symbol_table"],
        "owl_ack": f"Stacked onto `{mode}` queue ({len(redaction['symbol_table'])} handles locked).",
        "jarvis_ack": f"Stacked onto `{mode}` queue ({len(redaction['symbol_table'])} handles locked).",
    }


class ThinDungeonCoordinator:
    """Stateless coordinator connecting Front Desk & Fox to the configured `dungeon_queue`."""

    def __init__(
        self,
        store: QueueStore | None = None,
        *,
        work_root: Path | str = "runtime_cards",
        scar_endpoint: str | None = None,
        docker_image: str = "dungeon-os-room:latest",
    ) -> None:
        self.store: QueueStore = store if store is not None else InMemoryQueueStore()
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.scar_endpoint = scar_endpoint or model_endpoint()
        self.docker_image = docker_image
        self.railhead = PresidioPolicyRailhead()

    @classmethod
    def with_postgres(
        cls,
        dbname: str | None = None,
        **kwargs: Any,
    ) -> ThinDungeonCoordinator:
        pg = PostgresQueueStore(dbname=dbname or db_name())
        pg.ensure_schema()
        return cls(store=pg, **kwargs)

    def submit_from_owl(
        self,
        user_message: str,
        *,
        dungeon_name: str | None = None,
        card_paths: list[str] | None = None,
        priority: int = 100,
        prefer_cloud: bool = False,
    ) -> dict[str, Any]:
        """Accept a Front Desk / Fox request, compile & redact, and enqueue immediately."""
        compiled = classify_and_compile_work(
            user_message,
            railhead=self.railhead,
            prefer_cloud=prefer_cloud,
        )
        if compiled["kind"] != "enqueue_dungeon":
            return compiled

        mode = compiled["mode"]
        profile = DUNGEON_BOT_PROFILES[mode]
        d_name = dungeon_name or f"{mode}:{compiled['redacted_goal'][:42]}"

        if card_paths is None:
            job_slug = uuid.uuid4().hex[:8]
            job_dir = self.work_root / f"job_{job_slug}"
            job_dir.mkdir(parents=True, exist_ok=True)
            bp = plan_dungeon_from_goal(compiled["redacted_goal"], dungeon_name=d_name)
            cards_meta = strip_theming_to_mission_cards(bp, workspace_root=str(job_dir))
            materialized: list[str] = []
            for cm in cards_meta:
                p = job_dir / cm["filename"]
                p.write_text(cm["markdown"], encoding="utf-8")
                materialized.append(str(p))
            card_paths = materialized

        fresh_session_id = f"stateless_{uuid.uuid4().hex[:12]}"
        job = self.store.enqueue(
            d_name,
            card_paths,
            priority=priority,
            backend=str(profile.get("backend", "docker")),
            metadata={
                "execution_mode": mode,
                "session_id": fresh_session_id,
                "stateless": True,
                "symbol_table": compiled["symbol_table"],
                "scar_endpoint": self.scar_endpoint,
                "docker_image": self.docker_image,
            },
        )
        return {
            "kind": "enqueued",
            "job": job,
            "mode": mode,
            "session_id": fresh_session_id,
            "owl_ack": compiled["owl_ack"],
            "jarvis_ack": compiled["owl_ack"],  # older callers
        }

    submit_from_jarvis = submit_from_owl  # older name

    def drain_once(
        self,
        *,
        max_concurrent_dungeons: int = 2,
        max_jobs: int | None = None,
        runner_fn: Any = None,
        break_glass_fn: Any = None,
    ) -> list[tuple[str, str]]:
        """Drain queued dungeons via bounded `QueueWorkerPool`."""
        pool = QueueWorkerPool(
            self.store,
            max_concurrent_dungeons=max_concurrent_dungeons,
            runner_fn=runner_fn,
            break_glass_fn=break_glass_fn,
            andon_switch=True,
        )
        return pool.drain(max_jobs=max_jobs)

    def resolve_andon_interrupt(
        self,
        job_id: str,
        lex_redirect_answer: str,
        *,
        priority: int = 10,
    ) -> dict[str, Any]:
        """Route the owner's Andon answer via `redirect_and_requeue()` into a brand-new stateless session."""
        fresh_retry_session = f"stateless_retry_{uuid.uuid4().hex[:12]}"
        structured_note = f"[fresh_session={fresh_retry_session}] {lex_redirect_answer.strip()}"
        requeued: DungeonJob = self.store.redirect_and_requeue(
            job_id,
            structured_note,
            priority=priority,
        )
        return {
            "job_id": requeued.job_id,
            "status": requeued.status,
            "fresh_session_id": fresh_retry_session,
            "prior_history_discarded": True,
            "redirects": requeued.payload.get("redirects", []),
        }
