"""Held-out (unseen) live dungeonOS server verification suite.

Runs three brand-new live open-run tests against DUNGEONOS_URL (default http://127.0.0.1:8091):
1. Unseen cold-chain open-run + cross-run GraphRAG auto-ingest + deterministic resume
2. Bounded synthetic financial-auditing smoke level (fixtures/synthetic_books.json)
3. Bounded synthetic legal-citation-check smoke level (fixtures/synthetic_shelf.json)
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

BASE = os.environ.get("DUNGEONOS_URL", "http://127.0.0.1:8091").rstrip("/")
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def get_json(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def post_json(path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Dungeon-Request": "1"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_run(run_id: str, timeout: float = 120.0) -> dict:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        rec = get_json(f"/api/programs/runs/{run_id}")
        if rec.get("state") != "RUNNING":
            return rec
        time.sleep(0.5)
    raise TimeoutError(f"Run {run_id} did not finish within {timeout}s")


def run_program(name: str, code: str, resume_from: str = "") -> tuple[dict, float]:
    t0 = time.monotonic()
    payload = {"program": code, "name": name, "request": f"Holdout run: {name}"}
    if resume_from:
        payload["resume_from"] = resume_from
    res = post_json("/api/programs/run", payload)
    run_id = res["run_id"]
    rec = wait_run(run_id)
    return rec, time.monotonic() - t0


COLD_CHAIN_PROGRAM = """
import json
from dataclasses import dataclass
from dungeon import lock, room

@dataclass(frozen=True)
class SensorIn:
    text: str

@dataclass(frozen=True)
class AlertOut:
    status: str

@room(
    'cold_chain_triage',
    SensorIn,
    AlertOut,
    model='local-fast',
    gate=[lock('json_one_of', {'key': 'status', 'allowed': ['normal', 'alert']}, path='out/answer.json')],
)
def cold_chain_triage(inp):
    \"\"\"in/input.json has key "text". Freezer threshold is -15C. If warmer than -15C write {"status": "alert"}, else {"status": "normal"}.\"\"\"

@room(
    'cold_chain_action',
    SensorIn,
    AlertOut,
    model='local-fast',
    gate=[lock('json_one_of', {'key': 'status', 'allowed': ['hold_shipment', 'release_shipment']}, path='out/answer.json')],
)
def cold_chain_action(inp):
    \"\"\"in/input.json has key "text". If status is alert, write {"status": "hold_shipment"}, else {"status": "release_shipment"}.\"\"\"

a = cold_chain_triage(SensorIn("Synthetic trailer-09 freezer logged -11.4 C at dock 4 (threshold -15 C)."))
b = cold_chain_action(SensorIn(f"triage_status={a.status if a else 'unknown'}"))
print(json.dumps({"triage": a.status if a else None, "action": b.status if b else None}))
"""


def build_audit_program(books: dict) -> str:
    j02 = books["books_and_docs.json"]["journal"][1]
    r02 = books["books_and_docs.json"]["source_documents"][1]
    l02 = books["bank_statement.json"]["lines"][1]
    payload = json.dumps({"journal": j02, "receipt": r02, "bank_line": l02})
    return f"""
import json
from dataclasses import dataclass
from dungeon import lock, room

@dataclass(frozen=True)
class AuditItem:
    text: str

@dataclass(frozen=True)
class AuditFlag:
    flag: str

@room(
    'audit_amount_check',
    AuditItem,
    AuditFlag,
    model='local-fast',
    gate=[lock('json_one_of', {{'key': 'flag', 'allowed': ['match', 'amount_mismatch']}}, path='out/answer.json')],
)
def audit_amount_check(inp):
    \"\"\"in/input.json has key "text" with journal, receipt, and bank_line JSON. Compare journal.amount vs receipt.amount and bank_line.shown_amount. Write {{"flag": "amount_mismatch"}} if they differ, else {{"flag": "match"}}.\"\"\"

@room(
    'audit_vendor_check',
    AuditItem,
    AuditFlag,
    model='local-fast',
    gate=[lock('json_one_of', {{'key': 'flag', 'allowed': ['same_vendor', 'different_vendor']}}, path='out/answer.json')],
)
def audit_vendor_check(inp):
    \"\"\"in/input.json has key "text". Check if bank_line.desc refers to the same vendor as journal.vendor. Write {{"flag": "same_vendor"}} or {{"flag": "different_vendor"}}.\"\"\"

res1 = audit_amount_check(AuditItem({payload!r}))
res2 = audit_vendor_check(AuditItem({payload!r}))
print(json.dumps({{"amount_flag": res1.flag if res1 else None, "vendor_flag": res2.flag if res2 else None}}))
"""


def build_legal_program(shelf: dict) -> str:
    q1 = shelf["in/questions.json"][0]
    q2 = shelf["in/questions.json"][1]
    corpus_json = json.dumps(shelf["in/corpus_indexed.json"])
    return f"""
import json
from dataclasses import dataclass
from dungeon import lock, room

@dataclass(frozen=True)
class ShelfQuery:
    text: str

@dataclass(frozen=True)
class ShelfVerdict:
    verdict: str

@room(
    'legal_q1_amendment',
    ShelfQuery,
    ShelfVerdict,
    model='local-fast',
    gate=[lock('json_one_of', {{'key': 'verdict', 'allowed': ['answered_50_6h', 'unsettled']}}, path='out/answer.json')],
)
def legal_q1_amendment(inp):
    \"\"\"in/input.json has key "text" containing a question and a closed-book corpus JSON. Note any later amendment replacing earlier fees. If the corpus states $50 daily fee and 6 hours limit, write {{"verdict": "answered_50_6h"}}, else {{"verdict": "unsettled"}}.\"\"\"

@room(
    'legal_q2_unsettled',
    ShelfQuery,
    ShelfVerdict,
    model='local-fast',
    gate=[lock('json_one_of', {{'key': 'verdict', 'allowed': ['answered', 'unsettled']}}, path='out/answer.json')],
)
def legal_q2_unsettled(inp):
    \"\"\"in/input.json has key "text" containing a question and a closed-book corpus JSON. Answer ONLY from the corpus. If the corpus says nothing about overnight tent camping fees, write {{"verdict": "unsettled"}}, else {{"verdict": "answered"}}.\"\"\"

r1 = legal_q1_amendment(ShelfQuery(json.dumps({{"question": {q1!r}, "corpus": {corpus_json!r}}})))
r2 = legal_q2_unsettled(ShelfQuery(json.dumps({{"question": {q2!r}, "corpus": {corpus_json!r}}})))
print(json.dumps({{"q1": r1.verdict if r1 else None, "q2": r2.verdict if r2 else None}}))
"""


def main() -> int:
    books = json.loads((FIXTURES / "synthetic_books.json").read_text(encoding="utf-8"))
    shelf = json.loads((FIXTURES / "synthetic_shelf.json").read_text(encoding="utf-8"))

    cold_rec, cold_s = run_program("holdout_cold_chain", COLD_CHAIN_PROGRAM)
    cold_id = cold_rec["run_id"]
    resume_rec, resume_s = run_program("holdout_cold_chain_resume", COLD_CHAIN_PROGRAM, resume_from=cold_id)
    replayed = [bool(c.get("replayed")) for c in resume_rec.get("calls", [])]
    gq = post_json("/api/graphrag/query", {"query": "cold_chain_triage", "hops": 2, "limit": 5})

    audit_rec, audit_s = run_program("holdout_audit_smoke", build_audit_program(books))
    legal_rec, legal_s = run_program("holdout_legal_smoke", build_legal_program(shelf))

    ok = (
        cold_rec.get("state") == "ENDED"
        and resume_rec.get("state") == "ENDED"
        and all(replayed) and len(replayed) == 2
        and len(gq.get("blocks", [])) >= 1
        and audit_rec.get("state") == "ENDED"
        and legal_rec.get("state") == "ENDED"
    )
    summary = {
        "ok": ok,
        "cold_chain": {"run_id": cold_id, "state": cold_rec.get("state"), "wall_s": round(cold_s, 2), "said": cold_rec.get("said", "").strip()},
        "resume": {"run_id": resume_rec["run_id"], "state": resume_rec.get("state"), "wall_s": round(resume_s, 2), "replayed": replayed},
        "graphrag_hits": len(gq.get("blocks", [])),
        "audit_smoke": {"run_id": audit_rec["run_id"], "state": audit_rec.get("state"), "wall_s": round(audit_s, 2), "said": audit_rec.get("said", "").strip()},
        "legal_smoke": {"run_id": legal_rec["run_id"], "state": legal_rec.get("state"), "wall_s": round(legal_s, 2), "said": legal_rec.get("said", "").strip()},
    }
    print(json.dumps(summary, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
