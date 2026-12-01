"""Held-out (unseen) GraphRAG retrieval benchmark.

Builds a fresh 150-block synthetic software-release & logistics incident graph
with 3-hop causal chains, distractor blocks, and negative queries (targets absent
from the graph) to verify recall, precision, and p50/p95 latency on unseen data.
"""
from __future__ import annotations

import statistics
import sys
import tempfile
import time
from pathlib import Path

ENGINE_PKG_PARENT = Path(__file__).resolve().parents[2] / "engine"
if str(ENGINE_PKG_PARENT) not in sys.path:
    sys.path.insert(0, str(ENGINE_PKG_PARENT))

from dungeon_coordinator.emoji_bridge import Block, OK, WARN, decode_wire, encode_wire  # noqa: E402
from dungeon_coordinator.graphrag_store import SQLiteGraphRAGAdapter  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "holdout_graphrag.sqlite"
        store = SQLiteGraphRAGAdapter(db_path)
        try:
            # 10 distinct 3-hop chains = 30 blocks, plus 120 distractor blocks = 150 total.
            t_ingest0 = time.perf_counter()
            chains: list[tuple[str, str, str]] = []
            for c in range(10):
                root = f"canary_fault_{c:02d}"
                mid = f"queue_backlog_{c:02d}"
                leaf = f"rollback_gate_{c:02d}"
                chains.append((root, mid, leaf))
                b1 = Block(
                    dungeon="holdout_ops",
                    level=f"ho_run_{c:02d}",
                    room=f"chain-{c:02d}-a",
                    out=f"Telemetry recorded {root} triggering {mid}.",
                    status=WARN,
                    status_text="alert",
                    concepts=(root, mid),
                )
                b2 = Block(
                    dungeon="holdout_ops",
                    level=f"ho_run_{c:02d}",
                    room=f"chain-{c:02d}-b",
                    out=f"Sustained {mid} activates {leaf}.",
                    status=WARN,
                    status_text="escalate",
                    concepts=(mid, leaf),
                )
                b3 = Block(
                    dungeon="holdout_ops",
                    level=f"ho_run_{c:02d}",
                    room=f"chain-{c:02d}-c",
                    out=f"Completed {leaf} verification after traffic drain.",
                    status=OK,
                    status_text="resolved",
                    concepts=(leaf, f"drain_ok_{c:02d}"),
                )
                for blk in (b1, b2, b3):
                    w, _ = encode_wire(blk)
                    store.ingest_wire(w)

            for d in range(120):
                blk = Block(
                    dungeon="holdout_ops",
                    level="ho_dist",
                    room=f"dist-{d:03d}",
                    out=f"Routine warehouse pallet scan #{d} nominal.",
                    status=OK,
                    status_text="ok",
                    concepts=(f"pallet_zone_{d % 12}", "nominal_scan"),
                )
                w, _ = encode_wire(blk)
                store.ingest_wire(w)
            ingest_ms = (time.perf_counter() - t_ingest0) * 1000.0

            latencies_ms: list[float] = []
            hits_leaf = 0
            for c, (root, _mid, _leaf) in enumerate(chains):
                t0 = time.perf_counter()
                wires = store.query(root, hops=3, limit=5)
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                rooms = {decode_wire(w)[0].room for w in wires}
                if f"chain-{c:02d}-c" in rooms:
                    hits_leaf += 1

            neg_queries = ["nonexistent_satellite_telemetry", "quantum_flux_capacitor_999"]
            neg_false_positives = 0
            for nq in neg_queries:
                wires = store.query(nq, hops=3, limit=5)
                neg_false_positives += len(wires)

            p50 = statistics.median(latencies_ms)
            p95 = sorted(latencies_ms)[max(0, int(len(latencies_ms) * 0.95) - 1)]
            recall_at_5 = hits_leaf / len(chains)
            db_kb = db_path.stat().st_size / 1024.0

            print(
                f"HOLDOUT_GRAPHRAG blocks=150 ingest_ms={ingest_ms:.2f} db_kb={db_kb:.1f} "
                f"recall_at_5={recall_at_5:.2f} neg_fp={neg_false_positives} "
                f"p50_ms={p50:.3f} p95_ms={p95:.3f}"
            )
            return 0 if (recall_at_5 == 1.0 and neg_false_positives == 0) else 1
        finally:
            store.close()


if __name__ == "__main__":
    raise SystemExit(main())
