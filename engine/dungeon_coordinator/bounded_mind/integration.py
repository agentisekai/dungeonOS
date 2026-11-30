"""Composition adapters wiring bounded-mind Fox to existing DungeonOS services."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
import uuid

from dungeon_coordinator.library import CapabilityLibrary, project_source_allowed

from .clock import SystemUTCClock, TrustedClock
from .contracts import PRIVACY_LEVELS, BudgetSpec, PolicySpec, canonical_json
from .dispatcher import DispatchBridge
from .retrieval import detect_injection_signals
from .runner import BoundedMindHarness
from .state_store import get_file_lock


def _format_catalog_evidence(entry: dict[str, Any], *, privacy: str, lookup_kind: str) -> dict[str, Any]:
    desc = str(entry.get("description") or "")
    name = str(entry.get("name") or "")
    signals = detect_injection_signals(f"{name}\n{desc}")
    return {
        "evidence_id": f"lib_{entry['id']}",
        "source_ref": str(entry.get("source") or entry["id"]),
        "privacy": privacy,
        "lookup_kind": lookup_kind,
        "summary": f"{name}: {desc[:180]}",
        "content": f"{name} ({entry.get('kind', 'skill')}): {desc}",
        "valid_at_utc": "catalog_pinned",
        "learned_at_utc": "catalog_pinned",
        "trust_label": "untrusted_data",
        "injection_signals": list(signals),
    }


def _ranked_full_entries(library: CapabilityLibrary, query: str, limit: int) -> list[dict[str, Any]]:
    by_id = {str(item["id"]): item for item in library.entries() if "id" in item}
    raw = library.search(query[:512], limit=min(20, max(limit * 4, limit, 1)))
    return [by_id[item["id"]] for item in raw.get("items", []) if item.get("id") in by_id]


class PublicSkillDiscoveryAdapter:
    """Public tool/skill discovery ONLY: returns entries explicitly marked public, never unclassified."""

    lookup_kind = "public_tool_discovery"

    def __init__(self, library: CapabilityLibrary):
        self.library = library

    def retrieve(
        self,
        query: str,
        *,
        project_scope: str,
        owner_scope: str,
        allowed_privacy: tuple[str, ...],
        limit: int = 4,
    ) -> dict[str, Any]:
        if "public" not in allowed_privacy:
            return {
                "lookup_kind": self.lookup_kind,
                "items": [],
                "omissions": [{"category": "retrieval_policy_filtered", "reason": "privacy_restricted", "count": 1}],
            }
        counts = {"excluded_project_scope": 0, "unclassified_privacy": 0, "non_public_or_out_of_scope": 0}
        items: list[dict[str, Any]] = []
        for entry in _ranked_full_entries(self.library, query, limit):
            if not project_source_allowed(entry):
                counts["excluded_project_scope"] += 1
                continue
            privacy = entry.get("privacy")
            if privacy is None:
                counts["unclassified_privacy"] += 1
                continue
            entry_proj = entry.get("project_scope")
            entry_owner = entry.get("owner_scope")
            if (
                privacy != "public"
                or entry_proj not in (None, "included", project_scope)
                or entry_owner not in (None, owner_scope)
            ):
                counts["non_public_or_out_of_scope"] += 1
                continue
            items.append(_format_catalog_evidence(entry, privacy="public", lookup_kind=self.lookup_kind))
            if len(items) == limit:
                break

        omissions = [
            {"category": "library_policy_filtered", "reason": reason, "count": count}
            for reason, count in counts.items()
            if count
        ]
        return {"lookup_kind": self.lookup_kind, "items": items, "omissions": omissions}


class ScopedProjectRecallAdapter:
    """Scoped project recall ONLY: requires exact project + owner + declared allowed privacy."""

    lookup_kind = "scoped_project_recall"

    def __init__(self, library: CapabilityLibrary):
        self.library = library

    def retrieve(
        self,
        query: str,
        *,
        project_scope: str,
        owner_scope: str,
        allowed_privacy: tuple[str, ...],
        limit: int = 4,
    ) -> dict[str, Any]:
        counts = {
            "excluded_project_scope": 0,
            "unclassified_privacy": 0,
            "other_project": 0,
            "other_owner": 0,
            "privacy_restricted": 0,
        }
        items: list[dict[str, Any]] = []
        for entry in _ranked_full_entries(self.library, query, limit):
            if not project_source_allowed(entry):
                counts["excluded_project_scope"] += 1
                continue
            privacy = entry.get("privacy")
            if privacy not in PRIVACY_LEVELS:
                counts["unclassified_privacy"] += 1
                continue
            if entry.get("project_scope") != project_scope:
                counts["other_project"] += 1
                continue
            if entry.get("owner_scope") != owner_scope:
                counts["other_owner"] += 1
                continue
            if privacy == "public" or privacy not in allowed_privacy:
                counts["privacy_restricted"] += 1
                continue
            items.append(_format_catalog_evidence(entry, privacy=privacy, lookup_kind=self.lookup_kind))
            if len(items) == limit:
                break

        omissions = [
            {"category": "project_recall_filtered", "reason": reason, "count": count}
            for reason, count in counts.items()
            if count
        ]
        return {"lookup_kind": self.lookup_kind, "items": items, "omissions": omissions}


LibraryRetrievalAdapter = PublicSkillDiscoveryAdapter


class LabelledLookups:
    """Runs project recall and public tool discovery as two separate, labelled lookups."""

    lookup_kind = "labelled_lookups"

    def __init__(self, *adapters: Any):
        self.adapters = [adapter for adapter in adapters if adapter is not None]

    def retrieve(self, query: str, *, project_scope: str, owner_scope: str,
                 allowed_privacy: tuple[str, ...], limit: int = 4) -> dict[str, Any]:
        results = [adapter.retrieve(query, project_scope=project_scope, owner_scope=owner_scope,
                                    allowed_privacy=allowed_privacy, limit=limit) for adapter in self.adapters]
        queues = [list(result.get("items") or []) for result in results]
        items: list[dict[str, Any]] = []
        while len(items) < limit and any(queues):
            for queue in queues:
                if queue and len(items) < limit:
                    items.append(queue.pop(0))
        omissions = [omission for result in results for omission in (result.get("omissions") or [])]
        return {"lookup_kind": self.lookup_kind,
                "lookups": [{"lookup_kind": result.get("lookup_kind"), "count": len(result.get("items") or [])}
                            for result in results],
                "items": items, "omissions": omissions}


class RequestIntakeDispatchAdapter:
    """Bridges validated bounded-mind dispatches to RequestIntake without duplicating jobs."""

    def __init__(self, requests: Any, state_dir: Path | str):
        self.requests = requests
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.map_path = self.state_dir / "dispatch_intake_map.json"
        self.journal_path = self.state_dir / "dispatch_intake_journal.jsonl"
        self._file_lock = get_file_lock(self.state_dir / "dispatch_intake.lock")

    def _load_map_and_reconcile(self) -> tuple[dict[str, str], bool]:
        mapping: dict[str, str] = {}
        if self.map_path.exists():
            mapping = json.loads(self.map_path.read_text(encoding="utf-8"))
        dirty = False
        if self.journal_path.exists():
            for raw in self.journal_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not raw.strip():
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                d_id = item.get("dispatch_request_id")
                i_id = item.get("intake_request_id")
                if isinstance(d_id, str) and isinstance(i_id, str) and mapping.get(d_id) != i_id:
                    mapping[d_id] = i_id
                    dirty = True
        return mapping, dirty

    def _load_map(self) -> dict[str, str]:
        mapping, _ = self._load_map_and_reconcile()
        return mapping

    def _append_journal(self, dispatch_request_id: str, intake_request_id: str) -> None:
        line = canonical_json({
            "dispatch_request_id": dispatch_request_id,
            "intake_request_id": intake_request_id,
        }) + "\n"
        with self.journal_path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    def _save_map(self, mapping: dict[str, str]) -> None:
        tmp = self.state_dir / f".dispatch_intake_map.{uuid.uuid4().hex}.tmp"
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(canonical_json(mapping))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(self.map_path)

    def submit_accepted_dispatch(
        self,
        dispatch_record: dict[str, Any],
        *,
        prompt: str,
        mode: str = "use",
    ) -> dict[str, Any]:
        req_id = dispatch_record["request_id"]
        with self._file_lock.acquire():
            mapping, dirty = self._load_map_and_reconcile()
            if req_id in mapping:
                if dirty:
                    self._save_map(mapping)
                intake_id = mapping[req_id]
                return {
                    "dispatch_request_id": req_id,
                    "intake_request_id": intake_id,
                    "replayed": True,
                    "record": self.requests.get(intake_id),
                }

            prepared = self.requests.prepare(prompt, mode=mode, client_key=f"bounded-mind:{req_id}")
            intake_id = prepared["request_id"]
            self._append_journal(req_id, intake_id)
            mapping[req_id] = intake_id
            self._save_map(mapping)
            return {
                "dispatch_request_id": req_id,
                "intake_request_id": intake_id,
                "replayed": False,
                "record": prepared,
            }

    def sync_verified_artifact(
        self,
        *,
        store: Any,
        dispatcher: DispatchBridge,
        dispatch_request_id: str,
        completed_at_utc: str,
    ) -> dict[str, Any]:
        with self._file_lock.acquire():
            mapping, dirty = self._load_map_and_reconcile()
            if dirty:
                self._save_map(mapping)
            if dispatch_request_id not in mapping:
                raise KeyError(f"No RequestIntake mapping for dispatch {dispatch_request_id}")
            intake_id = mapping[dispatch_request_id]
        result = self.requests.results(intake_id)
        if not result.get("ready"):
            return {"ready": False, "state": result.get("state"), "intake_request_id": intake_id}
        files = result.get("files") or []
        if not files:
            return {"ready": False, "state": "NO_ARTIFACTS", "intake_request_id": intake_id}
        primary = files[0]
        updated = dispatcher.bind_artifact(
            store=store,
            request_id=dispatch_request_id,
            artifact_id=f"{intake_id}:{primary['path']}",
            artifact_sha256=primary["sha256"],
            artifact_kind=primary.get("role", "terminal"),
            completed_at_utc=completed_at_utc,
        )
        return {"ready": True, "intake_request_id": intake_id, "dispatch": updated}


class BoundedChatService:
    """Opt-in front-desk service composing BoundedMindHarness with existing DungeonOS seams."""

    def __init__(
        self,
        *,
        root: Path | str,
        model: Any,
        archive: Any = None,
        library: CapabilityLibrary | None = None,
        project_recall: ScopedProjectRecallAdapter | None = None,
        requests: Any = None,
        clock: TrustedClock | None = None,
        policy: PolicySpec | None = None,
        budgets: BudgetSpec | None = None,
        project_scope: str = "proj_alpha",
        owner_scope: str = "owner",
    ):
        self.root = Path(root)
        self.state_dir = self.root / "state"
        self.episode_dir = self.root / "episodes"
        self.model = model
        self.archive = archive
        self.public_skill_discovery = PublicSkillDiscoveryAdapter(library) if library is not None else None
        self.project_recall = project_recall
        if self.project_recall is not None and self.public_skill_discovery is not None:
            self.retrieval = LabelledLookups(self.project_recall, self.public_skill_discovery)
        else:
            self.retrieval = self.project_recall or self.public_skill_discovery
        self.intake_bridge = RequestIntakeDispatchAdapter(requests, self.state_dir) if requests is not None else None
        self.clock = clock or SystemUTCClock()
        self.policy = policy or PolicySpec()
        self.budgets = budgets or BudgetSpec()
        self.project_scope = project_scope
        self.owner_scope = owner_scope
        self._harnesses: dict[str, BoundedMindHarness] = {}

    def _harness(self, session_id: str) -> BoundedMindHarness:
        if session_id not in self._harnesses:
            self._harnesses[session_id] = BoundedMindHarness(
                state_dir=self.state_dir,
                episode_dir=self.episode_dir,
                session_id=session_id,
                model=self.model,
                clock=self.clock,
                policy=self.policy,
                budgets=self.budgets,
                retrieval=self.retrieval,
                archive=self.archive,
                project_scope=self.project_scope,
                owner_scope=self.owner_scope,
            )
        return self._harnesses[session_id]

    def send_turn(
        self,
        session_id: str,
        turn_id: str,
        user_request: str,
        *,
        budgets: BudgetSpec | None = None,
    ) -> dict[str, Any]:
        harness = self._harness(session_id)
        receipt = harness.run_turn(turn_id, user_request, budgets=budgets)
        if receipt.get("dispatch") and self.intake_bridge is not None:
            intake_link = self.intake_bridge.submit_accepted_dispatch(
                receipt["dispatch"],
                prompt=user_request,
            )
            receipt["intake_link"] = intake_link
        return receipt

    def get_session_status(self, session_id: str) -> dict[str, Any]:
        harness = self._harness(session_id)
        return {
            "session_id": session_id,
            "state_version": harness.store.state_version,
            "state_hash": harness.store.state_hash,
            "active_keys": sorted(harness.store.active_by_key.keys()),
            "archive_status": self.archive.status() if self.archive is not None else {"state": "UNCONFIGURED"},
        }

    def verify_replay(self, session_id: str) -> dict[str, Any]:
        return self._harness(session_id).verify_replay_modes()
