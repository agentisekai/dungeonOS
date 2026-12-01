"""Held-out (unseen) structured LLM -> Emoji Wire Protocol benchmark.

Tests 10 brand-new unseen tasks (none used during prompt or schema tuning)
against local Ollama (default qwen3:4b, think=false) using Ollama's JSON
schema `format` constraint -> encode_wire() -> lint_wire().
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ENGINE_PKG_PARENT = Path(__file__).resolve().parents[2] / "engine"
if str(ENGINE_PKG_PARENT) not in sys.path:
    sys.path.insert(0, str(ENGINE_PKG_PARENT))

from dungeon_coordinator.emoji_bridge import (  # noqa: E402
    Block,
    ERR,
    OK,
    WARN,
    decode_wire,
    encode_wire,
    lint_wire,
)

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("OLLAMA_FAST_MODEL", "qwen3:4b")

STATUS_MAP = {"OK": OK, "WARN": WARN, "ERR": ERR}

SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["OK", "WARN", "ERR"]},
        "status_text": {"type": "string"},
        "summary": {"type": "string"},
        "concepts": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
    },
    "required": ["status", "status_text", "summary", "concepts"],
}

UNSEEN_TASKS = [
    ("ho_llm_01", "Cold storage bay 3 logged -11.8 C for 25 minutes; threshold is -15.0 C."),
    ("ho_llm_02", "API gateway p99 latency held at 112 ms (SLO target <= 250 ms)."),
    ("ho_llm_03", "Vendor invoice #8841 billed $412.50 matching purchase order $412.50."),
    ("ho_llm_04", "Warehouse badge reader offline at North Gate; fallback PIN log active."),
    ("ho_llm_05", "Backup checksum verified for nightly snapshot 2026-12-01 (0 errors)."),
    ("ho_llm_06", "Lease amendment 26-02 raised daily food-cart permit from $35 to $50."),
    ("ho_llm_07", "Shipping manifest missing weight field on 2 of 18 pallets."),
    ("ho_llm_08", "Canary deploy v5.1.0 passed all 48 smoke checks with 0 HTTP 5xx."),
    ("ho_llm_09", "Duplicate supplier payment draft detected for invoice #TF-204."),
    ("ho_llm_10", "TLS certificate expires in 6 days on edge-proxy-02."),
]


def call_ollama(prompt: str) -> tuple[dict, int]:
    payload = {
        "model": MODEL,
        "stream": False,
        "think": False,
        "format": SCHEMA,
        "options": {"num_predict": 256, "temperature": 0},
        "messages": [
            {
                "role": "system",
                "content": "Classify each operational event concisely into the JSON schema.",
            },
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    content = data["message"]["content"]
    tokens = int(data.get("eval_count", 0))
    return json.loads(content), tokens


def main() -> int:
    t0 = time.perf_counter()
    passed = 0
    lint_errors = 0
    total_tokens = 0

    for bid, text in UNSEEN_TASKS:
        obj, tok = call_ollama(text)
        total_tokens += tok
        blk = Block(
            dungeon="holdout_llm",
            level="ho_llm",
            room=bid,
            out=obj["summary"][:180],
            status=STATUS_MAP[obj["status"]],
            status_text=(obj["status_text"][:40] or "ok"),
            concepts=tuple(c.strip().lower().replace(" ", "_") for c in obj["concepts"][:4] if c.strip()),
        )
        wire, _ = encode_wire(blk)
        errs = lint_wire(wire)
        if errs:
            lint_errors += len(errs)
            continue
        dec = decode_wire(wire)[0]
        if dec.room == bid and dec.status == blk.status:
            passed += 1

    elapsed = time.perf_counter() - t0
    avg_tok = total_tokens / len(UNSEEN_TASKS)
    print(
        f"HOLDOUT_LLM model={MODEL} passed={passed}/{len(UNSEEN_TASKS)} "
        f"lint_errors={lint_errors} avg_tokens={avg_tok:.1f} elapsed_s={elapsed:.2f}"
    )
    return 0 if (passed == len(UNSEEN_TASKS) and lint_errors == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
