"""Final-version core verification suite for dungeonOS engine modules.

Tests only the final committed engine modules under ../engine/dungeon_coordinator/:
- emoji_bridge.py (Single-Codepoint Emoji Wire Protocol: encode, decode, lint, redact, HTML)
- graphrag_store.py (Modular SQLite FTS5 + recursive CTE multi-hop retrieval)
- cross_run_recall.py (Cross-run GraphRAG auto-ingest & query + deterministic resume cache)
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ENGINE_PKG_PARENT = Path(__file__).resolve().parents[1] / "engine"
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
    redact_pii,
    render_html,
)
from dungeon_coordinator.graphrag_store import (  # noqa: E402
    RustGraphRAGStubAdapter,
    SQLiteGraphRAGAdapter,
)
from dungeon_coordinator.cross_run_recall import (  # noqa: E402
    ingest_program_run,
    load_resume_cache,
    query_recall,
    resume_key,
    save_verified_call,
)


class FinalEngineSuiteTests(unittest.TestCase):
    def test_emoji_wire_roundtrip_and_escaping(self) -> None:
        blk = Block(
            dungeon="final_suite",
            level="lvl_001",
            room="escape_check",
            route="lvl_001 -> call_1 -> escape_check",
            state="CLEARED",
            cmd="python3 check.py --flag=🔹",
            out="Verified delimiter escaping cleanly: 🔹 🛑 💬 📝 🧬 🧱",
            status=OK,
            status_text="ok",
            notes=("Line 1 🔹 literal", "Line 2 🧱 brick"),
            refs=("ref:doc#1",),
            concepts=("delimiter_escape", "wire_protocol"),
        )
        wire, _ = encode_wire(blk)
        self.assertEqual(lint_wire(wire), [])
        dec = decode_wire(wire)[0]
        self.assertEqual(dec.dungeon, blk.dungeon)
        self.assertEqual(dec.level, blk.level)
        self.assertEqual(dec.room, blk.room)
        self.assertEqual(dec.out, blk.out)
        self.assertEqual(dec.status, blk.status)
        self.assertEqual(dec.status_text, blk.status_text)
        self.assertEqual(dec.notes, blk.notes)
        self.assertEqual(dec.refs, blk.refs)
        self.assertEqual(dec.concepts, blk.concepts)

    def test_pii_redaction_and_html_render(self) -> None:
        text = "Email ops@example.org or call 555-234-5678 regarding SSN 123-45-6789."
        redacted, engine_used = redact_pii(text)
        self.assertNotIn("ops@example.org", redacted)
        self.assertNotIn("123-45-6789", redacted)
        self.assertTrue(bool(engine_used))

        blk = Block(
            dungeon="final_suite",
            level="lvl_html",
            room="pii_scrub",
            out=redacted,
            status=WARN,
            status_text="scrubbed",
            concepts=("pii_scrub",),
        )
        html = render_html([blk], theme="midcentury")
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn('data-theme="midcentury"', html)
        self.assertIn("lvl_html", html)

    def test_sqlite_graphrag_fts5_and_multihop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "graphrag.sqlite"
            store = SQLiteGraphRAGAdapter(db_path)
            try:
                blocks = [
                    Block(
                        dungeon="ops",
                        level="run_1",
                        room="b1",
                        out="Turbine vibration triggered bearing inspection.",
                        status=OK,
                        status_text="clear",
                        concepts=("turbine_vibration", "bearing_inspection"),
                    ),
                    Block(
                        dungeon="ops",
                        level="run_1",
                        room="b2",
                        out="Bearing inspection requires torque calibration.",
                        status=OK,
                        status_text="clear",
                        concepts=("bearing_inspection", "torque_calibration"),
                    ),
                    Block(
                        dungeon="ops",
                        level="run_1",
                        room="b3",
                        out="Torque calibration clears release gate.",
                        status=OK,
                        status_text="clear",
                        concepts=("torque_calibration", "release_gate"),
                    ),
                ]
                for b in blocks:
                    w, _ = encode_wire(b)
                    store.ingest_wire(w)

                wires = store.query("turbine vibration", hops=3, limit=5)
                rooms = [decode_wire(w)[0].room for w in wires]
                self.assertIn("b1", rooms)
                self.assertIn("b2", rooms)
                self.assertIn("b3", rooms)
            finally:
                store.close()

    def test_rust_graphrag_stub_raises(self) -> None:
        stub = RustGraphRAGStubAdapter()
        with self.assertRaises(NotImplementedError):
            stub.query("anything")

    def test_cross_run_recall_and_resume_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            svc = SimpleNamespace(root=td, config={"graphrag_recall": True})
            run_id = "prun_final_test"
            (Path(td) / "programs" / run_id).mkdir(parents=True, exist_ok=True)
            key = resume_key("cold_chain_check", {"in/input.json": '{"sensor": "freezer-bay-2"}'})
            save_verified_call(
                svc,
                run_id,
                key,
                {"room": "cold_chain_check", "files": {"out/answer.json": '{"status":"alert"}'}},
            )
            loaded = load_resume_cache(svc, run_id)
            self.assertIn(key, loaded)

            rec = {
                "run_id": run_id,
                "name": "cold_chain_demo",
                "calls": [
                    {
                        "n": 1,
                        "room": "cold_chain_check",
                        "kind": "model",
                        "state": "CLEARED",
                        "job_id": "lvl_1",
                        "seconds": 0.42,
                    }
                ],
            }
            ing = ingest_program_run(svc, rec)
            self.assertGreaterEqual(ing.get("ingested", 0), 1)
            qres = query_recall(svc, {"query": "cold_chain_check", "hops": 2, "limit": 5})
            self.assertGreaterEqual(qres.get("count", 0), 1)


def main() -> int:
    t0 = time.perf_counter()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FinalEngineSuiteTests)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    elapsed = time.perf_counter() - t0
    print(f"FINAL_SUITE_SUMMARY tests={result.testsRun} failures={len(result.failures)} errors={len(result.errors)} elapsed_s={elapsed:.3f}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
