"""System 1 Flywheel: QC failure sanitization & `system1_training_pairs` persistence.

Stdlib-only module (zero third-party runtime dependencies) that:
1. Routes raw QC failure payloads through `sys1-redactor` (with an
   injectable `redact_fn` for deterministic offline testing).
2. Enforces a deterministic regex leak guard before setting `verified_leak_free=True`.
3. Persists `(raw_qc_payload, sanitized_room_payload, verified_leak_free)` into
   PostgreSQL `dungeon_os.system1_training_pairs` via `psql` using base64-encoded
   JSONB payloads (immune to SQL quoting/escaping issues).
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Callable

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_REDACTOR_MODEL = "sys1-redactor"

# Patterns that must NEVER appear in a sanitized room payload.
_LEAK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
    re.compile(r"\b(correlation_id|parent_event_id|event_id|provenance_event_id)\b", re.I),
    re.compile(r"\btest_[a-zA-Z0-9_]+\b"),
    re.compile(r"sealed_eval", re.I),
    re.compile(r"\bAssertionError\b"),
)

RedactFn = Callable[[str], str]


def _default_ollama_redact(prompt: str, *, model: str = DEFAULT_REDACTOR_MODEL, url: str = DEFAULT_OLLAMA_URL) -> str:
    payload = json.dumps(
        {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"num_predict": 128, "temperature": 0.0},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data.get("response", "")).strip()


def contains_leak(text: str) -> list[str]:
    """Return list of regex pattern strings matched in `text`."""
    hits: list[str] = []
    for pat in _LEAK_PATTERNS:
        if pat.search(text):
            hits.append(pat.pattern)
    return hits


def _scrub_leaks(text: str) -> str:
    out = text
    for pat in _LEAK_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def sanitize_qc_payload(
    raw_qc_payload: dict[str, Any],
    *,
    redact_fn: RedactFn | None = None,
) -> tuple[dict[str, Any], bool]:
    """Sanitize a raw QC failure payload for downstream rooms.

    Returns `(sanitized_room_payload, verified_leak_free)`.
    """
    room_id = str(raw_qc_payload.get("room_id", "unknown"))
    summary_input = str(raw_qc_payload.get("gate_report", ""))[:2000]
    prompt = f"Redact provenance IDs, test names, and assertion values from room {room_id} QC failure:\n{summary_input}"

    redacted_text = ""
    if redact_fn is not None:
        redacted_text = redact_fn(prompt)
    else:
        try:
            redacted_text = _default_ollama_redact(prompt)
        except Exception:
            redacted_text = _scrub_leaks(summary_input)

    if not redacted_text:
        redacted_text = _scrub_leaks(summary_input)

    initial_hits = contains_leak(redacted_text)
    if initial_hits:
        redacted_text = _scrub_leaks(redacted_text)

    remaining_hits = contains_leak(redacted_text)
    verified_leak_free = len(remaining_hits) == 0

    sanitized = {
        "room_id": room_id,
        "behavioral_delta": redacted_text,
        "leak_guard_scrubbed": bool(initial_hits),
    }
    return sanitized, verified_leak_free


def _find_psql(psql_bin: str = "psql") -> str:
    found = shutil.which(psql_bin)
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/psql", "/usr/local/bin/psql"):
        if Path(candidate).exists():
            return candidate
    return psql_bin


def record_training_pair(
    raw_qc_payload: dict[str, Any],
    sanitized_room_payload: dict[str, Any],
    *,
    verified_leak_free: bool,
    discovered_test_cases: dict[str, Any] | list[Any] | None = None,
    split: str = "train",
    provenance_event_id: str | None = None,
    dbname: str = "dungeon_os",
    psql_bin: str = "psql",
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> int | None:
    """Insert a row into `dungeon_os.system1_training_pairs` and return `pair_id`."""
    raw_b64 = base64.b64encode(json.dumps(raw_qc_payload).encode("utf-8")).decode("ascii")
    san_b64 = base64.b64encode(json.dumps(sanitized_room_payload).encode("utf-8")).decode("ascii")
    if discovered_test_cases is not None:
        disc_b64 = base64.b64encode(json.dumps(discovered_test_cases).encode("utf-8")).decode("ascii")
        disc_sql = f"convert_from(decode('{disc_b64}', 'base64'), 'UTF8')::jsonb"
    else:
        disc_sql = "NULL"

    split_safe = split if split in ("train", "val", "test") else "train"
    prov_sql = f"'{provenance_event_id}'::uuid" if provenance_event_id else "NULL"
    leak_sql = "TRUE" if verified_leak_free else "FALSE"

    sql = (
        "INSERT INTO system1_training_pairs "
        "(provenance_event_id, split, raw_qc_payload, discovered_test_cases, sanitized_room_payload, verified_leak_free) "
        f"VALUES ({prov_sql}, '{split_safe}', "
        f"convert_from(decode('{raw_b64}', 'base64'), 'UTF8')::jsonb, "
        f"{disc_sql}, "
        f"convert_from(decode('{san_b64}', 'base64'), 'UTF8')::jsonb, "
        f"{leak_sql}) RETURNING pair_id;"
    )

    run_fn = runner or subprocess.run
    proc = run_fn(
        [_find_psql(psql_bin), "-q", "-d", dbname, "-tAc", sql],
        capture_output=True,
        text=True,
        timeout=10.0,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"psql exited {proc.returncode}")
    out = proc.stdout.strip()
    return int(out) if out.isdigit() else None
