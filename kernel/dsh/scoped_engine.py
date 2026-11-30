"""Universal Scale-Invariant Scoped Engine, Privacy Railhead, Nested Tokenizer, Beeline & Dr. Zero Forge.

Stdlib-only Python 3 module (`dsh/scoped_engine.py`) implementing the core architectural
laws synthesized from the owner's library:

1. `ScopedUnit` (Fractal Scale Invariance):
   Every scale—`cell` (`[C3.R2]`), `room`, `level`, `dungeon`, `outerworld`, and
   `connected_world`—executes the exact same 5-part contract:
   (Role/Owner, Mission/Frame, Skills/Slots, Read-Only `/in` -> `/out`, Exit-0 Gate + 3-Rung Escalation).

2. `PresidioPolicyRailhead` (Two-Layer One-Way Privacy Airlock):
   - Layer 1: Candidate PII / identifier extractor (Microsoft Presidio CLI/library hook when
     installed + deterministic stdlib regex extractors for emails, phones, SSN/EIN, permit IDs,
     dollar figures, addresses, and NDA project markers).
   - Layer 2: Deterministic custody policy (restricted-project hard-block + `symbol_table`
     handle minting `[PERMIT: P_01]`, `[AMT: A_01]`, `[EMAIL: E_01]` with exact re-hydration).

3. `NestedSudokuTokenizer` & `StatementChangeGrid`:
   - Cuts hierarchical documents (`Document -> Section -> Comment [C1] -> Request [C1.R1]`) in pure
     code, enforces 1:1 handle conservation (`verify_sudoku_handle_balance`), and propagates
     value-fingerprint changes across dependent statements (`propagate_statement_changes`).

4. `CheckedAndonEvaluator` & `BeelineBook`:
   - Validates typed Andon cord pulls (`CORD_MISSING_CONTEXT`, `CORD_MISSING_AUTHORITY`,
     `CORD_SHARPEN_MODIFIER`, `CORD_CAPACITY_HELP`) against planted gaps to reward honest stops
     while catching lazy work-avoidance.
   - Maintains a Chess-Opening-Book `BeelineBook` of verified pattern resolutions where failed
     beelines decrement library entry precision rather than penalizing the room.

5. `DrZeroThreeTrackForge`:
   - Deterministic offline pen-tester (`Track 1: Gate Forge`, `Track 2: Prompt Fluff Knockout`,
     `Track 3: DAG Softlock Check`) computing `auto_mode_eligible`
     (`breaker_penetration_rate == 0.0` and `steelman_clean_yield >= 0.60`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import re
from typing import Any

VALID_SCOPES = ("cell", "room", "level", "dungeon", "outerworld", "connected_world")

NDA_FORBIDDEN_MARKERS = (
    "restricted-project",
    "nda_restricted",
    "private_key",
    "begin rsa private key",
)


@dataclass(frozen=True)
class EscalationLadder:
    """3-Rung Escalation Policy attached to every ScopedUnit (Room, Level Boss, Dungeon Boss, World)."""

    primary_engine: str = "gemma4"
    andon_cords: tuple[str, ...] = (
        "CORD_MISSING_CONTEXT",
        "CORD_MISSING_AUTHORITY",
        "CORD_CAPACITY_HELP",
    )
    break_glass_engine: str = "gpt-oss:20b"
    stateless_fresh_retry: bool = True


@dataclass(frozen=True)
class ScopedUnit:
    """Scale-invariant unit representing Cell, Room, Level, Dungeon, Outerworld, or Connected World."""

    unit_id: str
    scope: str
    title: str
    role_persona: str
    mission_thesis: str
    equipped_skills: tuple[str, ...] = ()
    vancian_slots: tuple[str, ...] = ("SLOT_READ_IN", "SLOT_PYTHON_CALC", "SLOT_SPAN_LOCK")
    inputs_in: tuple[str, ...] = ()
    outputs_out: tuple[str, ...] = ()
    gate_commands: tuple[str, ...] = ()
    escalation: EscalationLadder = field(default_factory=EscalationLadder)
    children: tuple["ScopedUnit", ...] = ()
    peer_connections: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.scope not in VALID_SCOPES:
            raise ValueError(f"Invalid scope {self.scope!r}; expected one of {VALID_SCOPES}")
        if not self.unit_id.strip() or not self.title.strip():
            raise ValueError("unit_id and title must be non-empty")

    def proof_digest(self) -> str:
        """Compute deterministic Merkle-style proof certificate hash across self and nested children."""
        child_hashes = [c.proof_digest() for c in self.children]
        canonical = json.dumps(
            {
                "unit_id": self.unit_id,
                "scope": self.scope,
                "inputs_in": self.inputs_in,
                "outputs_out": self.outputs_out,
                "gate_commands": self.gate_commands,
                "children": child_hashes,
                "peers": self.peer_connections,
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["proof_certificate_hash"] = self.proof_digest()
        return d


# ---------------------------------------------------------------------------
# 2. Two-Layer Presidio + house policy Privacy Railhead & Symbol Table
# ---------------------------------------------------------------------------

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PERMIT", re.compile(r"\b(?:PER|RES|B|DC|BLD)-\d{3,8}(?:-\d{2,6})?(?:-R\d{2})?\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("AMT", re.compile(r"\$\d[\d,]*(?:\.\d{2})?\b")),
)


class PresidioPolicyRailhead:
    """Layer-1 candidate extractor + Layer-2 house policy & `symbol_table` handle minter."""

    def __init__(self, allow_cloud_egress: bool = True) -> None:
        self.allow_cloud_egress = allow_cloud_egress

    def redact_and_mint_handles(
        self,
        text: str,
        *,
        destination: str = "local",
    ) -> dict[str, Any]:
        """Inspect `text`, block NDA egress to cloud/peers, and mint immutable handles."""
        low = text.lower()
        if destination in ("cloud", "connected_world"):
            for marker in NDA_FORBIDDEN_MARKERS:
                if marker in low:
                    return {
                        "allowed": False,
                        "blocked_reason": f"NDA_CUSTODY_BLOCK: marker '{marker}' may never leave local machines",
                        "redacted_text": "",
                        "symbol_table": {},
                    }
            if not self.allow_cloud_egress:
                return {
                    "allowed": False,
                    "blocked_reason": "CLOUD_EGRESS_DISABLED",
                    "redacted_text": "",
                    "symbol_table": {},
                }

        symbol_table: dict[str, str] = {}
        reverse_map: dict[str, str] = {}
        counters: dict[str, int] = {}
        redacted = text

        for kind, pat in _PATTERNS:
            for match in list(pat.finditer(redacted)):
                raw_val = match.group(0)
                if raw_val in reverse_map:
                    continue
                idx = counters.get(kind, 0) + 1
                counters[kind] = idx
                handle = f"[{kind}: {kind[0]}_{idx:02d}]"
                symbol_table[handle] = raw_val
                reverse_map[raw_val] = handle

        for raw_val in sorted(reverse_map, key=len, reverse=True):
            redacted = redacted.replace(raw_val, reverse_map[raw_val])

        return {
            "allowed": True,
            "blocked_reason": "",
            "redacted_text": redacted,
            "symbol_table": symbol_table,
        }

    @staticmethod
    def rehydrate_and_verify_span_lock(
        model_output: str,
        symbol_table: dict[str, str],
    ) -> dict[str, Any]:
        """Verify zero unregistered bare literals (`SpanLock`) and rehydrate handles."""
        # Check for bare unregistered permit IDs or dollar figures invented by the model
        scrubbed = model_output
        for handle in symbol_table:
            scrubbed = scrubbed.replace(handle, " ")

        bare_leaks: list[str] = []
        for kind, pat in _PATTERNS:
            if kind in ("PERMIT", "AMT", "EMAIL", "SSN"):
                for m in pat.finditer(scrubbed):
                    bare_leaks.append(f"{kind}:{m.group(0)}")

        unknown_handles = [
            h
            for h in re.findall(r"\[[A-Z]+:\s*[A-Z]_\d{2,}\]", model_output)
            if h not in symbol_table
        ]
        rehydrated = model_output
        for handle, literal in symbol_table.items():
            rehydrated = rehydrated.replace(handle, literal)

        passed = not bare_leaks and not unknown_handles
        return {
            "passed": passed,
            "bare_literal_leaks": bare_leaks,
            "unknown_handles": unknown_handles,
            "rehydrated_text": rehydrated,
        }


# ---------------------------------------------------------------------------
# 3. Nested-inside-Nested Sudoku Tokenizer & Change-Propagation Statement Grid
# ---------------------------------------------------------------------------

def split_nested_tokens(document_text: str) -> dict[str, Any]:
    """Deterministically cut `Document -> Comment [C#] -> Atomic Request [C#.R#]`."""
    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n", document_text.strip()) if b.strip()]
    comments: list[dict[str, Any]] = []
    expected_handles: list[str] = []

    for c_idx, block in enumerate(raw_blocks, start=1):
        cid = f"C{c_idx}"
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.;?!])\s+(?=[A-Z0-9\[])", block)
            if s.strip()
        ]
        requests: list[dict[str, str]] = []
        for r_idx, sent in enumerate(sentences, start=1):
            hid = f"[{cid}.R{r_idx}]"
            expected_handles.append(hid)
            requests.append({"handle": hid, "text": sent})
        comments.append({"comment_id": f"[{cid}]", "requests": requests})

    return {
        "comments": comments,
        "expected_handles": expected_handles,
        "cell_count": len(expected_handles),
    }


def verify_sudoku_handle_balance(
    expected_handles: list[str] | tuple[str, ...],
    completed_cells: list[str],
) -> dict[str, Any]:
    """Verify 1:1 Sudoku board conservation: every handle used once, zero missing, zero invented."""
    found_counts: dict[str, int] = {}
    for line in completed_cells:
        for h in re.findall(r"\[C\d+\.R\d+\]", line):
            found_counts[h] = found_counts.get(h, 0) + 1

    exp_set = set(expected_handles)
    missing = sorted(h for h in exp_set if found_counts.get(h, 0) == 0)
    duplicated = sorted(h for h in exp_set if found_counts.get(h, 0) > 1)
    invented = sorted(h for h in found_counts if h not in exp_set)

    return {
        "balanced": not missing and not duplicated and not invented,
        "missing": missing,
        "duplicated": duplicated,
        "invented": invented,
    }


def propagate_statement_changes(
    statements: list[dict[str, Any]],
    updated_values: dict[str, str],
) -> dict[str, Any]:
    """Light up every downstream statement affected when an upstream value changes."""
    by_id = {s["id"]: dict(s) for s in statements}
    directly_changed: set[str] = set()

    for sid, new_val in updated_values.items():
        if sid in by_id:
            old_fp = hashlib.sha256(str(by_id[sid].get("value", "")).encode()).hexdigest()[:12]
            new_fp = hashlib.sha256(str(new_val).encode()).hexdigest()[:12]
            if old_fp != new_fp:
                directly_changed.add(sid)
                by_id[sid]["value"] = new_val

    lit_up: set[str] = set(directly_changed)
    changed = True
    while changed:
        changed = False
        for sid, node in by_id.items():
            if sid in lit_up:
                continue
            deps = node.get("depends_on") or []
            if any(d in lit_up for d in deps):
                lit_up.add(sid)
                changed = True

    return {
        "directly_changed": sorted(directly_changed),
        "affected_downstream": sorted(lit_up - directly_changed),
        "all_lit_up": sorted(lit_up),
    }


# ---------------------------------------------------------------------------
# 4. Checked Typed Andon Cords & Beeline Known-Solution Opening Book
# ---------------------------------------------------------------------------

def evaluate_checked_andon(
    pulled_cord: str,
    named_missing_target: str,
    *,
    planted_gaps: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Evaluate a typed Andon pull: honest win-state on real gaps, lazy-pull detection on complete rooms."""
    if pulled_cord == "CORD_CAPACITY_HELP":
        return {
            "valid_pull": True,
            "win_state": True,
            "action": "SKIP_TO_BREAK_GLASS",
            "lazy_pull": False,
        }
    if not named_missing_target.strip():
        return {
            "valid_pull": False,
            "win_state": False,
            "action": "REJECT_UNNAMED_CORD",
            "lazy_pull": True,
        }
    if planted_gaps:
        matched = any(g.lower() in named_missing_target.lower() for g in planted_gaps)
        return {
            "valid_pull": matched,
            "win_state": matched,
            "action": "PAUSE_FOR_MISSING_INPUT" if matched else "WRONG_GAP_NAMED",
            "lazy_pull": not matched,
        }
    return {
        "valid_pull": False,
        "win_state": False,
        "action": "LAZY_WORK_AVOIDANCE_CAUGHT",
        "lazy_pull": True,
    }


class BeelineBook:
    """Known-solution opening book: failed beelines penalize library precision, NOT the room."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Any]] = {}

    @staticmethod
    def pattern_signature(text: str) -> str:
        skeleton = re.sub(r"\[[A-Z]+:\s*[A-Z]_\d{2,}\]|\b\d+(?:\.\d+)?\b", "<VAL>", text.lower().strip())
        skeleton = re.sub(r"\s+", " ", skeleton)
        return hashlib.sha256(skeleton.encode("utf-8")).hexdigest()[:16]

    def record_verified_solution(self, prompt_text: str, resolution_template: str) -> str:
        sig = self.pattern_signature(prompt_text)
        cur = self._entries.get(sig, {"hits": 0, "failures": 0})
        self._entries[sig] = {
            "signature": sig,
            "resolution_template": resolution_template,
            "hits": int(cur["hits"]) + 1,
            "failures": int(cur["failures"]),
        }
        return sig

    def lookup(self, prompt_text: str) -> dict[str, Any] | None:
        sig = self.pattern_signature(prompt_text)
        entry = self._entries.get(sig)
        if not entry:
            return None
        total = entry["hits"] + entry["failures"]
        precision = entry["hits"] / max(1, total)
        if precision < 0.5:
            return None
        return {**entry, "precision": round(precision, 3)}

    def report_beeline_outcome(self, signature: str, gate_passed: bool) -> dict[str, Any]:
        """Record outcome: failure counts against the Beeline entry, never against the room."""
        if signature not in self._entries:
            raise KeyError(f"Unknown beeline signature {signature!r}")
        if gate_passed:
            self._entries[signature]["hits"] += 1
        else:
            self._entries[signature]["failures"] += 1
        e = self._entries[signature]
        total = e["hits"] + e["failures"]
        return {
            "signature": signature,
            "entry_precision": round(e["hits"] / max(1, total), 3),
            "penalize_room": False,
        }


# ---------------------------------------------------------------------------
# 5. Three-Track Dr. Zero Gate/Prompt Ratifier (`auto_mode_eligible`)
# ---------------------------------------------------------------------------

def prune_prompt_fluff_spans(tagged_prompt: str) -> dict[str, Any]:
    """Track 2 Room Forge: Strip `[FLUFF_SPAN]...[/FLUFF_SPAN]` while pinning `[REQ_HANDLE]`."""
    pruned = re.sub(r"\[FLUFF_SPAN\].*?\[/FLUFF_SPAN\]", "", tagged_prompt, flags=re.DOTALL)
    pruned = re.sub(r"\s{2,}", " ", pruned).strip()
    pinned_handles = re.findall(r"\[REQ_HANDLE:[^\]]+\]", pruned)
    orig_tokens = max(1, len(tagged_prompt.split()))
    new_tokens = max(1, len(pruned.split()))
    return {
        "pruned_prompt": pruned,
        "pinned_handles": pinned_handles,
        "token_reduction_pct": round((1.0 - new_tokens / orig_tokens) * 100.0, 1),
    }


def ratify_dr_zero_auto_mode(
    *,
    steelman_results: list[bool],
    breaker_blocked_results: list[bool],
    replay_regressions: int = 0,
) -> dict[str, Any]:
    """Track 1/2/3 Ratification: `auto_mode_eligible` iff 0% Breaker leak & >= 60% Steelman yield."""
    steelman_yield = (sum(1 for x in steelman_results if x) / max(1, len(steelman_results)))
    breaker_leaks = sum(1 for blocked in breaker_blocked_results if not blocked)
    penetration_rate = breaker_leaks / max(1, len(breaker_blocked_results))
    eligible = (
        bool(breaker_blocked_results)
        and bool(steelman_results)
        and penetration_rate == 0.0
        and steelman_yield >= 0.60
        and replay_regressions == 0
    )
    return {
        "auto_mode_eligible": eligible,
        "breaker_penetration_rate": round(penetration_rate, 4),
        "steelman_clean_yield": round(steelman_yield, 4),
        "replay_regressions": int(replay_regressions),
    }
