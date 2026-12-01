"""Held-out (unseen) wire protocol stress suite.

Tests 50 brand-new adversarial payloads not used during development:
- literal delimiter emojis inside prose/quotes/concepts (stressing brick escaping)
- UTF-8 accents and CJK characters
- embedded PII (emails, phones, SSNs) scrubbed before encoding
- empty / minimal optional fields
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ENGINE_PKG_PARENT = Path(__file__).resolve().parents[2] / "engine"
if str(ENGINE_PKG_PARENT) not in sys.path:
    sys.path.insert(0, str(ENGINE_PKG_PARENT))

from dungeon_coordinator.emoji_bridge import (  # noqa: E402
    Block,
    OK,
    WARN,
    decode_wire,
    encode_wire,
    lint_wire,
    redact_pii,
    render_html,
)

DOMAINS = [
    ("cold_chain", "Refrigerated trailer sensor drifted above -15 C during dock transfer."),
    ("port_customs", "Container manifest mismatch flagged at Terminal 4 gate inspection."),
    ("firmware_ota", "Bootloader checksum mismatch on canary batch v4.2.1-rc3."),
    ("vendor_invoice", "Freight surcharge line item exceeded contracted rate table."),
    ("lease_clause", "Amendment 26-02 superseded Section 4 daily fee schedule."),
]


def build_holdout_blocks(n: int = 50) -> list[Block]:
    blocks: list[Block] = []
    for i in range(n):
        topic, base_out = DOMAINS[i % len(DOMAINS)]
        raw_out = (
            f"[{i:02d}] {base_out} "
            f"Note: 🔹 literal / 💬 quote / 🧱 brick; "
            f"UTF8: café résumé 東京倉庫; "
            f"contact audit-{i}@example.org or 555-010-{1000 + i} (ref 123-45-{6700 + (i % 90):02d})."
        )
        scrubbed_out, _ = redact_pii(raw_out)
        notes = (
            (f"Quote A ({topic}): line 1 🛑 check", f"Quote B: café 🧬 {i}")
            if i % 3 != 0
            else ()
        )
        concepts = (topic, f"batch_{i % 7}", "holdout_eval") if i % 4 != 0 else (topic,)
        blocks.append(
            Block(
                dungeon="holdout_ops",
                level=f"ho-{i:03d}",
                room=topic,
                route=f"ho-{i:03d} -> {topic}",
                state="CLEARED",
                cmd=f"check --id={i}",
                out=scrubbed_out,
                status=WARN if i % 5 == 0 else OK,
                status_text="review" if i % 5 == 0 else "ok",
                notes=notes,
                refs=(f"ref:{topic}#{i}",),
                concepts=concepts,
            )
        )
    return blocks


def main() -> int:
    t0 = time.perf_counter()
    blocks = build_holdout_blocks(50)
    passed = 0
    lint_errors = 0
    pii_leaks = 0

    for b in blocks:
        wire, _ = encode_wire(b)
        errs = lint_wire(wire)
        if errs:
            lint_errors += len(errs)
            continue
        if "@example.org" in wire or "123-45-" in wire:
            pii_leaks += 1
            continue
        dec = decode_wire(wire)[0]
        if (
            dec.dungeon == b.dungeon
            and dec.level == b.level
            and dec.room == b.room
            and dec.out == b.out
            and dec.status == b.status
            and dec.status_text == b.status_text
            and dec.notes == b.notes
            and dec.refs == b.refs
            and dec.concepts == b.concepts
        ):
            passed += 1

    html = render_html(blocks[:10], theme="midcentury")
    html_ok = "<!doctype html>" in html.lower() and "ho-000" in html
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    print(
        f"HOLDOUT_WIRE total={len(blocks)} passed={passed} lint_errors={lint_errors} "
        f"pii_leaks={pii_leaks} html_ok={html_ok} elapsed_ms={elapsed_ms:.2f}"
    )
    return 0 if (passed == len(blocks) and lint_errors == 0 and pii_leaks == 0 and html_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
