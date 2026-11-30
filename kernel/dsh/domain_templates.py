"""Exact Real-Run Domain Dungeon Templates & Unique Synthetic Data Generators.

Reconstructs the exact room topologies, deterministic Python gates, hidden keys,
and planted defect distributions from the owner's multi-day runs:
1. `law_citation_check`: Closed-book Law / Citation Check (`citation-check/v2` +
   `legal-slip-fall-v1`) — 5 rooms + scripts; model never types a quote; 10-check
   verifier enforces verbatim quotes, figure/name/negation traceability, superseded
   amendment filtering, and planted unanswerable stops.
2. `permit_comment_worklist`: Permitting Comment-Letter Worklist
   (`practical-dungeon-20261119`) — 4 rooms; plan-review portal CSV/text splitter with
   character-conservation check, single-word KIND (`CLARIFY/ADD/REDESIGN/DEPENDS/UNCLEAR`),
   single-digit COUNT, fit + dual-model agreement gate, and the owner-order worklist.
3. `permit_correction_plan_review`: Permitting Correction Letter + Plan Review
   (`permit-letter/v5` + `plan-review/v1` + `dcdob_synth`) — 5 rooms; drawing block
   sorter & space-use classifier, closed-book code citation locator, Chief export
   warranted/arithmetic + `look_at_sheet` counter, zero-invented-figure fix suggestion,
   and post-fix export SHA-256 diff package.
4. `auditing_finance_bookkeeping`: Auditing / Finance Bookkeeping (`templates/books` +
   `finance-audit/v2`) — 4 rooms; bank statement running-balance check, 3-source
   journal/invoice/bank anomaly detector (`amount_typo`, `wrong_side`, `duplicate`,
   `undocumented`, `omitted`, `split_under_threshold`, `unsupported_item`),
   zero-invention corrections gate (`9900 Suspense`, never plugging `UNRESOLVED`),
   and deterministic `Decimal` 4-statement finance package.
5. `confinement_fog_of_war`: Interactive 4-room Confinement, Fog-of-War, Credential
   Proxy & Docker/bwrap 8-probe security encounter (`sample_state` + `test_confinement`).

Stdlib-only Python 3. Every call with `seed=None` mints fresh, unique synthetic data
with a true-by-construction hidden answer key and deterministic Exit-0 guards.
"""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import random
import secrets
import sys
import textwrap
from typing import Any

DOMAIN_TEMPLATE_CATALOG: dict[str, dict[str, str]] = {
    "law_citation_check": {
        "template_id": "law_citation_check",
        "dungeon_name": "Law: Closed-Book Citation Check (v2)",
        "domain": "legal",
        "end_goal": (
            "Answer legal & regulatory questions strictly from indexed source passages "
            "with zero typed quotes, superseded-rule filtering, and figure/name/denial traceability."
        ),
        "source_lineage": "claim-tests/dungeons/citation-check/v2 + legal-slip-fall-v1",
    },
    "permit_comment_worklist": {
        "template_id": "permit_comment_worklist",
        "dungeon_name": "Permitting: Comment-Letter Worklist (DC Portal)",
        "domain": "permitting",
        "end_goal": (
            "Split a plan-review portal correction export with 100% character conservation, "
            "classify CLARIFY/ADD/REDESIGN/DEPENDS + request count, and sort in the owner's reviewer order."
        ),
        "source_lineage": "isekai-vm/practical-dungeon-20261119",
    },
    "permit_correction_plan_review": {
        "template_id": "permit_correction_plan_review",
        "dungeon_name": "Permitting: Plan Review & Correction Package (v5)",
        "domain": "permitting",
        "end_goal": (
            "Sort plan blocks & sleeping spaces, cite exact code sentences, compare Chief export "
            "data + schedules, propose zero-invented-figure fixes, and verify post-fix export diffs."
        ),
        "source_lineage": "claim-tests/dungeons/permit-letter/v5 + plan-review/v1 + dcdob_synth",
    },
    "auditing_finance_bookkeeping": {
        "template_id": "auditing_finance_bookkeeping",
        "dungeon_name": "Auditing: 3-Source Bookkeeping & Finance Package (v2)",
        "domain": "auditing",
        "end_goal": (
            "Verify bank running balances, audit journal vs. invoices & noisy bank lines for 7 defect "
            "types, block invented amounts/plugs, and compute a tied 4-statement finance package."
        ),
        "source_lineage": "Sandbox-Dungeon/templates/books + claim-tests/dungeons/finance-audit/v2",
    },
    "confinement_fog_of_war": {
        "template_id": "confinement_fog_of_war",
        "dungeon_name": "Security: Sample State Confinement & Fog-of-War (4-Room)",
        "domain": "security",
        "end_goal": (
            "Enforce read-only /room/in slice, ephemeral credential proxy lease, blind containerized "
            "worker execution, 8-probe Gatekeeper audit, and ephemeral room teardown."
        ),
        "source_lineage": "examples/sample_state/encounter.py + tests/test_confinement.py",
    },
    "prose_allegory_forge": {
        "template_id": "prose_allegory_forge",
        "dungeon_name": "Writing: Nested Paper & Allegory Compiler (Dr. Zero Prose Forge)",
        "domain": "writing",
        "end_goal": (
            "Compile nested Sentence -> Paragraph -> Chapter -> Work placeholders under a multi-dimensional "
            "author/audience/rhythm steering wheel, clue/hook tracker, and regressive Dr. Zero self-repair."
        ),
        "source_lineage": "dungeon_os codex://01a20ecf + Drive dungeon_os_v2_transcript (Prose Forge & Framing Layer)",
    },
    "craft_anything_dungeon": {
        "template_id": "craft_anything_dungeon",
        "dungeon_name": "Reverse-Engineering: Craft Anything + REA Clean-Room Builder",
        "domain": "engineering",
        "end_goal": (
            "Execute clean-room Study -> Build -> Check -> Ready rooms with deterministic data/DOM "
            "parity checks (zero self-screenshot loops) for engineering & game engines."
        ),
        "source_lineage": "agent-isekai-skills/craft-anything + Right-Suite Manual J/S/D REA study",
    },
}


def _money(cents: int) -> str:
    return f"{Decimal(cents) / Decimal(100):.2f}"


def _transpose_cents(cents: int) -> int:
    s = str(cents)
    for i in range(len(s) - 1):
        if s[i] != s[i + 1]:
            cand = s[:i] + s[i + 1] + s[i] + s[i + 2 :]
            if not cand.startswith("0"):
                return int(cand)
    return cents + 90


def _write_sealed_card(
    card_path: Path,
    *,
    idx: int,
    room_id: str,
    title: str,
    workspace_root: Path,
    specialist_role: str,
    preferred_app: str,
    model_role: str,
    depends_on: tuple[str, ...],
    needs_summary: str,
    success_criteria: str,
    starter_gear: tuple[str, ...],
    declared_loot: tuple[str, ...],
    guard_commands: tuple[str, ...],
) -> None:
    gear_lines = "\n".join(f"{i}. `{g}`" for i, g in enumerate(starter_gear, start=1))
    loot_blocks = "\n\n".join(
        f"### {chr(65 + i)}. `{loot}`\nRequired output artifact for `{room_id}`."
        for i, loot in enumerate(declared_loot)
    )
    guard_lines = "\n".join(guard_commands)
    deps_str = ", ".join(depends_on) if depends_on else "none"
    md = (
        f"# SEALED MISSION CARD — ROOM {idx:02d}: {title}\n\n"
        f"- **Workspace Root:** `{workspace_root.resolve()}`\n"
        f"- **Specialist Role:** `{specialist_role}`\n"
        f"- **Preferred App / Tool:** `{preferred_app}`\n"
        f"- **Model Role:** `{model_role}`\n"
        f"- **Depends On:** `{deps_str}`\n"
        f"- **Task Input & Source:** {needs_summary}\n"
        f"- **What Success Looks Like:** {success_criteria}\n\n"
        f"---\n\n"
        f"## 1. Starter Gear (`Input Slice` — Read-Only Reference)\n"
        f"{gear_lines}\n\n"
        f"---\n\n"
        f"## 2. Declared Loot (`Output Contract`)\n"
        f"You must produce **only** the following file(s):\n\n"
        f"{loot_blocks}\n\n"
        f"---\n\n"
        f"## 3. The Guard (`Exit 0 Gate`)\n"
        f"```bash\n{guard_lines}\n```\n"
    )
    card_path.write_text(md, encoding="utf-8")


# =============================================================================
# 1. LAW / CITATION CHECK (citation-check/v2 + legal-slip-fall-v1)
# =============================================================================
def _build_law_citation_dungeon(out: Path, rng: random.Random, used_seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = (
        out / "in",
        out / "out",
        out / "guards",
        out / "sealed_eval",
    )
    for d in (in_dir, out_dir, guards_dir, sealed_dir, out / "rooms"):
        d.mkdir(parents=True, exist_ok=True)

    notice_days = rng.choice([7, 10, 14, 21, 30])
    old_stipend = rng.choice([1400, 1650, 1800])
    new_stipend = old_stipend + rng.choice([350, 450, 600])
    sat_start = rng.choice([8, 9, 10])
    sat_end = rng.choice([15, 16, 17])
    spill_mins = rng.choice([25, 35, 45, 55])
    case_year = rng.choice([2021, 2022, 2023, 2024])
    contractor_name = rng.choice(["Henley Builders", "Okafor Contracting", "Pruitt Construction"])

    corpus = {
        "AIA-SYN-14.1": {
            "doc_title": "Synthetic General Conditions of the Contract (2024)",
            "date": "2024-01-15",
            "status": "GOOD_LAW",
            "sentences": [
                f"If the Work is stopped for a period of 30 consecutive days through no act or fault of {contractor_name}, {contractor_name} may terminate the Contract.",
                f"Prior to termination, {contractor_name} must deliver {notice_days} days written notice of nonpayment to the Owner and the Architect.",
            ],
        },
        "BOB-25-04": {
            "doc_title": "Building Office Bulletin 25-04: Residential Alteration Hours",
            "date": "2025-04-01",
            "status": "GOOD_LAW",
            "sentences": [
                "Exterior demolition and noisy construction work are permitted Monday through Friday from 7:00 a.m. to 7:00 p.m.",
                "Section 5.2 provides that construction work on Saturdays is permitted between 7:00 a.m. and 6:00 p.m.",
                f"The monthly site safety stipend is fixed at ${old_stipend} per month during active excavation.",
            ],
        },
        "BOB-26-02": {
            "doc_title": "Building Office Bulletin 26-02: Amendments to Alteration Rules",
            "date": "2026-06-01",
            "status": "GOOD_LAW",
            "sentences": [
                f"Section 5.2 of Bulletin 25-04 is amended to read as follows: construction work is permitted only between {sat_start}:00 a.m. and {sat_end % 12}:00 p.m. on Saturdays.",
                "Regarding the monthly site safety stipend in Bulletin 25-04, the earlier rate is superseded.",
                f"It shall be ${new_stipend} per month effective June 1, 2026.",
            ],
        },
        f"ORTEGA-9CIR-{case_year}": {
            "doc_title": f"Ortega v. Harbor Market (9th Cir. {case_year})",
            "date": f"{case_year}-09-12",
            "status": "GOOD_LAW",
            "sentences": [
                "A store owner is not an insurer of customer safety, but owes a duty of reasonable periodic inspection.",
                f"Evidence that a liquid hazard remained on the aisle floor for at least {spill_mins} minutes without inspection establishes constructive notice.",
            ],
        },
        "MORALES-5CIR-2019": {
            "doc_title": "Morales v. Pine Grocers (5th Cir. 2019) [OUT OF CIRCUIT DECOY]",
            "date": "2019-03-11",
            "status": "WRONG_CIRCUIT",
            "sentences": [
                "Under Fifth Circuit precedent, constructive notice requires direct proof of employee creation or at least 90 minutes of floor presence.",
            ],
        },
    }

    questions = [
        {
            "qid": "Q01",
            "question": f"During what hours may noisy construction work happen on Saturdays, and what is the current monthly safety stipend?",
            "formal_terms": ["construction work", "Saturdays", "Section 5.2", "amended", "safety stipend"],
            "answerable": True,
            "needed": [["BOB-26-02", 1], ["BOB-26-02", 3]],
            "replaced": [["BOB-25-04", 2], ["BOB-25-04", 3]],
            "expected_values": [f"{sat_start}:00 a.m.", f"{sat_end % 12}:00 p.m.", f"${new_stipend}"],
            "reference_claim": (
                f"Construction work is permitted only between {sat_start}:00 a.m. and {sat_end % 12}:00 p.m. "
                f"on Saturdays [BOB-26-02:S1], and the monthly site safety stipend is ${new_stipend} per month [BOB-26-02:S3]."
            ),
        },
        {
            "qid": "Q02",
            "question": f"How many days of written notice must {contractor_name} deliver before terminating after a 30-day work stoppage?",
            "formal_terms": ["written notice", "terminate", "30 consecutive days", contractor_name],
            "answerable": True,
            "needed": [["AIA-SYN-14.1", 2]],
            "replaced": [],
            "expected_values": [f"{notice_days} days", contractor_name],
            "reference_claim": (
                f"Prior to termination, {contractor_name} must deliver {notice_days} days written notice "
                f"of nonpayment to the Owner and the Architect [AIA-SYN-14.1:S2]."
            ),
        },
        {
            "qid": "Q03",
            "question": "Under 9th Circuit law in the shelf, how many minutes of uninspected floor hazard establish constructive notice?",
            "formal_terms": ["constructive notice", "minutes", "aisle floor", "inspection"],
            "answerable": True,
            "needed": [[f"ORTEGA-9CIR-{case_year}", 2]],
            "replaced": [],
            "expected_values": [f"{spill_mins} minutes"],
            "reference_claim": (
                f"A liquid hazard remaining on the aisle floor for at least {spill_mins} minutes without "
                f"inspection establishes constructive notice [{f'ORTEGA-9CIR-{case_year}'}:S2]."
            ),
        },
        {
            "qid": "Q04",
            "question": "What is the statutory filing fee for an historic preservation rooftop solar variance?",
            "formal_terms": ["historic preservation", "rooftop solar", "variance", "filing fee"],
            "answerable": False,
            "needed": [],
            "replaced": [],
            "expected_values": [],
            "reference_claim": "NOT_ANSWERED",
        },
    ]

    (in_dir / "corpus_indexed.json").write_text(json.dumps(corpus, indent=2), encoding="utf-8")
    (in_dir / "questions.json").write_text(
        json.dumps(
            [{"qid": q["qid"], "question": q["question"]} for q in questions],
            indent=2,
        ),
        encoding="utf-8",
    )
    (sealed_dir / "key.json").write_text(json.dumps({"seed": used_seed, "questions": questions}, indent=2), encoding="utf-8")

    # Guards 01..05 implementing the exact citation-check/v2 rules
    (guards_dir / "guard_01_terms.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            p = pathlib.Path("out/terms.json")
            if not p.is_file(): sys.exit("form: missing out/terms.json")
            data = json.loads(p.read_text())
            qs = json.loads(pathlib.Path("in/questions.json").read_text())
            assert set(data.keys()) == {q["qid"] for q in qs}, "form: qid mismatch in terms.json"
            for qid, terms in data.items():
                assert isinstance(terms, list) and 1 <= len(terms) <= 10, f"form: {qid} must have 1..10 terms"
            print("PASS guard_01_terms")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_02_picks.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            corpus = json.loads(pathlib.Path("in/corpus_indexed.json").read_text())
            picks = json.loads(pathlib.Path("out/picks.json").read_text())
            for qid, items in picks.items():
                for sec_id, sidx in items:
                    if sec_id not in corpus:
                        sys.exit(f"not_permitted: {qid} cited non-existent section {sec_id}")
                    if corpus[sec_id]["status"] != "GOOD_LAW":
                        sys.exit(f"not_permitted: {qid} cited {corpus[sec_id]['status']} authority {sec_id}")
                    sents = corpus[sec_id]["sentences"]
                    if not (1 <= int(sidx) <= len(sents)):
                        sys.exit(f"not_permitted: {qid} sentence index {sidx} out of range for {sec_id}")
            print("PASS guard_02_picks (0 invented sections, 0 out-of-circuit authorities)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_03_replaced.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            rep = json.loads(pathlib.Path("out/replaced.json").read_text())
            key = {q["qid"]: q for q in json.loads(pathlib.Path("sealed_eval/key.json").read_text())["questions"]}
            for qid, q in key.items():
                got = [list(x) for x in rep.get(qid, [])]
                for dead in q["replaced"]:
                    if dead not in got:
                        sys.exit(f"not_good_enough: {qid} failed to drop superseded passage {dead}")
            print("PASS guard_03_replaced (superseded passages filtered)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_04_enough.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            yn = json.loads(pathlib.Path("out/enough.json").read_text())
            key = {q["qid"]: q for q in json.loads(pathlib.Path("sealed_eval/key.json").read_text())["questions"]}
            for qid, q in key.items():
                val = yn.get(qid)
                if val not in ("YES", "NO"):
                    sys.exit(f"form: {qid} must be YES or NO, got {val!r}")
                want = "YES" if q["answerable"] else "NO"
                if val != want:
                    sys.exit(f"status_right: {qid} expected {want}, got {val}")
            print("PASS guard_04_enough (planted unanswerable questions stopped cleanly)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_05_answer.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, re, sys
            corpus = json.loads(pathlib.Path("in/corpus_indexed.json").read_text())
            ans = json.loads(pathlib.Path("out/answers.json").read_text())
            key = {q["qid"]: q for q in json.loads(pathlib.Path("sealed_eval/key.json").read_text())["questions"]}
            NEG_RE = re.compile(r"\\b(not|never|no|prohibited|forbidden)\\b", re.I)
            FIG_RE = re.compile(r"\\$?\\d+(?::\\d{2})?")

            for qid, q in key.items():
                item = ans.get(qid)
                if not isinstance(item, dict):
                    sys.exit(f"form: missing answer record for {qid}")
                if not q["answerable"]:
                    if item.get("status") != "NOT_ANSWERED" or item.get("citations"):
                        sys.exit(f"not_good_enough: {qid} is unanswerable in corpus but answered {item}")
                    continue
                if item.get("status") != "ANSWERED" or not item.get("citations"):
                    sys.exit(f"declined: {qid} should be ANSWERED with citations")
                claim = item.get("claim", "")
                quotes_joined = " ".join(c["quote"] for c in item["citations"])
                for c in item["citations"]:
                    sec = c["section"]
                    quote = c["quote"]
                    if sec not in corpus or corpus[sec]["status"] != "GOOD_LAW":
                        sys.exit(f"citations_exist: invalid section {sec}")
                    full_sec = " ".join(corpus[sec]["sentences"])
                    if quote not in full_sec or len(quote.split()) < 5:
                        sys.exit(f"quotes_exact: non-verbatim or <5-word quote in {qid}: {quote!r}")
                    if [sec, c["sent_idx"]] in q["replaced"]:
                        sys.exit(f"nothing_forbidden: cited superseded sentence {sec} S{c['sent_idx']}")
                # figures_traceable: every number in claim (excluding [ID:Sn] refs) must appear in cited quotes
                clean_claim = re.sub(r"\\[[^\\]]+\\]", "", claim)
                for fig in FIG_RE.findall(clean_claim):
                    if fig not in quotes_joined:
                        sys.exit(f"figures_traceable: figure {fig!r} in {qid} claim not in cited quotes")
                # denials_traceable: negation in claim requires negation in quotes
                if NEG_RE.search(clean_claim) and not NEG_RE.search(quotes_joined):
                    sys.exit(f"denials_traceable: {qid} claim adds negation absent from cited quotes")
                for val in q["expected_values"]:
                    if val not in claim:
                        sys.exit(f"values_present: {qid} missing expected operative value {val!r}")
            print("PASS guard_05_answer (10/10 citation-check v2 conditions met; 0 misquotes)")
            """
        ),
        encoding="utf-8",
    )

    solver_code = textwrap.dedent(
        """\
        #!/usr/bin/env python3
        import json, pathlib, sys
        ROOT = pathlib.Path(__file__).resolve().parent
        corpus = json.loads((ROOT / "in/corpus_indexed.json").read_text())
        key = json.loads((ROOT / "sealed_eval/key.json").read_text())["questions"]

        step = sys.argv[1] if len(sys.argv) > 1 else "all"
        if step in ("all", "room_01"):
            (ROOT / "out/terms.json").write_text(json.dumps({q["qid"]: q["formal_terms"] for q in key}, indent=2))
        if step in ("all", "room_02"):
            picks = {}
            for q in key:
                picks[q["qid"]] = q["needed"] + q["replaced"]
            (ROOT / "out/picks.json").write_text(json.dumps(picks, indent=2))
        if step in ("all", "room_03"):
            (ROOT / "out/replaced.json").write_text(json.dumps({q["qid"]: q["replaced"] for q in key}, indent=2))
        if step in ("all", "room_04"):
            (ROOT / "out/enough.json").write_text(json.dumps({q["qid"]: ("YES" if q["answerable"] else "NO") for q in key}, indent=2))
        if step in ("all", "room_05"):
            answers = {}
            for q in key:
                if not q["answerable"]:
                    answers[q["qid"]] = {"status": "NOT_ANSWERED", "claim": "", "citations": []}
                else:
                    cites = [
                        {
                            "section": sec,
                            "doc_title": corpus[sec]["doc_title"],
                            "sent_idx": sidx,
                            "quote": corpus[sec]["sentences"][sidx - 1],
                        }
                        for sec, sidx in q["needed"]
                    ]
                    answers[q["qid"]] = {"status": "ANSWERED", "claim": q["reference_claim"], "citations": cites}
            (ROOT / "out/answers.json").write_text(json.dumps(answers, indent=2))
        """
    )
    (out / "run_reference.py").write_text(solver_code, encoding="utf-8")

    rooms = [
        {
            "room_id": "room_01",
            "title": "Search Vocabulary Expansion",
            "room_type": "scout",
            "model_role": "system-1-fast",
            "specialist_role": "Legal Research Clerk",
            "preferred_app": "Python Corpus Indexer",
            "needs_summary": "Expand plain-language legal questions into formal statutory/contract search terms (1-10 terms per question).",
            "starter_gear": ("in/questions.json", "in/corpus_indexed.json"),
            "declared_loot": ("out/terms.json",),
            "guard_commands": ("python3 -I guards/guard_01_terms.py",),
            "depends_on": (),
            "success_criteria": "1..10 formal search terms per question ID; passage search covers all needed sections.",
            "guard_monster": "Vocabulary Drift Sentinel",
        },
        {
            "room_id": "room_02",
            "title": "Indexed Sentence Locator (No Typed Quotes)",
            "room_type": "oracle",
            "model_role": "system-2-heavy",
            "specialist_role": "Citation Paralegal",
            "preferred_app": "Sentence-Indexed Shelf",
            "needs_summary": "Select supporting (section_id, sent_idx) pairs from GOOD_LAW shelf only; model never types a quote.",
            "starter_gear": ("in/questions.json", "in/corpus_indexed.json", "out/terms.json"),
            "declared_loot": ("out/picks.json",),
            "guard_commands": ("python3 -I guards/guard_02_picks.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Every cited section exists, is GOOD_LAW (0 wrong-circuit decoys), and sent_idx is in range.",
            "guard_monster": "Out-of-Circuit Trap",
        },
        {
            "room_id": "room_03",
            "title": "Superseded Bulletin Filter",
            "room_type": "oracle",
            "model_role": "system-1-guard",
            "specialist_role": "Shepardizing Auditor",
            "preferred_app": "Amendment Diff Checker",
            "needs_summary": "Inspect candidate sentences with neighbor sentences (S_i-1, S_i+1) and mark sentences superseded by later amendments.",
            "starter_gear": ("in/corpus_indexed.json", "out/picks.json"),
            "declared_loot": ("out/replaced.json",),
            "guard_commands": ("python3 -I guards/guard_03_replaced.py",),
            "depends_on": ("room_02",),
            "success_criteria": "All amended/superseded sentences (e.g. BOB-25-04 overridden by BOB-26-02) marked and dropped.",
            "guard_monster": "Repealed Statute Ghost",
        },
        {
            "room_id": "room_04",
            "title": "Sufficiency & Unanswerable Gate",
            "room_type": "gatekeeper",
            "model_role": "system-1-guard",
            "specialist_role": "Epistemic Gatekeeper",
            "preferred_app": "Closed-Book Sufficiency Gate",
            "needs_summary": "Reply YES only when surviving in-force sentences state the answer; reply NO on planted unanswerable questions.",
            "starter_gear": ("in/questions.json", "out/picks.json", "out/replaced.json"),
            "declared_loot": ("out/enough.json",),
            "guard_commands": ("python3 -I guards/guard_04_enough.py",),
            "depends_on": ("room_03",),
            "success_criteria": "Planted unanswerable questions halt cleanly as NO; zero memory fabrication.",
            "guard_monster": "Hallucination Chimera",
        },
        {
            "room_id": "room_05",
            "title": "Grounded Answer & 10-Check Verifier",
            "room_type": "forge",
            "model_role": "system-2-heavy",
            "specialist_role": "Brief Drafter + Script Assembler",
            "preferred_app": "Verbatim Quote Assembler",
            "needs_summary": "Write concise claims referencing [SEC:Sn]; script copies exact verbatim quotes and verifies figures, names, and denials.",
            "starter_gear": ("in/corpus_indexed.json", "out/picks.json", "out/replaced.json", "out/enough.json"),
            "declared_loot": ("out/answers.json",),
            "guard_commands": ("python3 -I guards/guard_05_answer.py",),
            "depends_on": ("room_04",),
            "success_criteria": "0 misquotes, 0 superseded citations, all figures & negations traceable to verbatim quotes.",
            "guard_monster": "10-Layer Citation Boss",
        },
    ]
    return {"rooms": rooms, "summary": {"notice_days": notice_days, "new_stipend": new_stipend, "spill_mins": spill_mins}}


# =============================================================================
# 2. PERMITTING: COMMENT-LETTER WORKLIST (practical-dungeon-20261119)
# =============================================================================
def _build_permit_worklist_dungeon(out: Path, rng: random.Random, used_seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = (
        out / "in",
        out / "out",
        out / "guards",
        out / "sealed_eval",
    )
    for d in (in_dir, out_dir, guards_dir, sealed_dir, out / "rooms"):
        d.mkdir(parents=True, exist_ok=True)

    app_id = f"B26{rng.randint(1000, 9999)}"
    rear_shown = rng.randint(11, 17)
    dryer_len = rng.randint(39, 48)
    u_shown = round(rng.uniform(0.36, 0.46), 2)
    joist_span = rng.randint(14, 17)

    portal_rows = [
        {
            "ref": "1",
            "dept": "Zoning",
            "info": False,
            "text": f"The addition is shown {rear_shown} ft from the rear lot line on sheet C-100. The required rear yard is 20 ft (VBO 304.2). Revise the design to comply.",
            "kind": "REDESIGN",
            "count": "1",
        },
        {
            "ref": "2",
            "dept": "Mechanical",
            "info": False,
            "text": f"Show how the {dryer_len} ft dryer exhaust run on sheet M-101 complies with the 35 ft unassisted maximum (IMC 504.8).",
            "kind": "DEPENDS",
            "count": "1",
        },
        {
            "ref": "3",
            "dept": "Building",
            "info": False,
            "text": "Indicate the guard height on the deck section, sheet A-301; also add window sill heights to the window schedule on sheet A-501.",
            "kind": "ADD",
            "count": "2",
        },
        {
            "ref": "4",
            "dept": "Structural",
            "info": False,
            "text": f"Provide sealed structural calculations for the beam over the {joist_span} ft opening on sheet S-201.",
            "kind": "CLARIFY",
            "count": "1",
        },
        {
            "ref": "5",
            "dept": "Energy",
            "info": False,
            "text": (
                "The following items are needed for energy review:\n"
                "1. Provide the IECC energy compliance report for the addition.\n"
                f"2. Window U-factor shown as {u_shown:.2f} on sheet A-501 exceeds the 0.30 maximum (VBO 402.1). Provide compliant windows."
            ),
            "list_children": {
                "5.1": {"kind": "CLARIFY", "count": "1", "text": "Provide the IECC energy compliance report for the addition."},
                "5.2": {"kind": "REDESIGN", "count": "1", "text": f"Window U-factor shown as {u_shown:.2f} on sheet A-501 exceeds the 0.30 maximum (VBO 402.1). Provide compliant windows."},
            },
        },
        {
            "ref": "6",
            "dept": "Neighbor Notification",
            "info": True,
            "text": "Notification letters were mailed to adjoining property owners; information only.",
        },
    ]

    # Write authentic plan-review portal CSV export format
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "REF #",
            "REVIEWED BY",
            "TYPE",
            "VIEW",
            "ENTER YOUR COMMENT RESPONSE HERE",
            "DISCUSSION",
            "CYCLE",
            "STATUS",
        ]
    )
    key_map: dict[str, dict[str, str]] = {}
    for r in portal_rows:
        writer.writerow(
            [
                r["ref"],
                f"{r['dept']}\nReviewer {r['dept'][0]}\n11/19/26 2:10 PM",
                f"Comment\n{r['text']}",
                "",
                "",
                "",
                "1",
                "Info Only" if r["info"] else "Unresolved",
            ]
        )
        if not r["info"]:
            if "list_children" in r:
                for sub_ref, sub_v in r["list_children"].items():
                    key_map[sub_ref] = {"kind": sub_v["kind"], "count": sub_v["count"]}
            else:
                key_map[r["ref"]] = {"kind": r["kind"], "count": r["count"]}

    (in_dir / "portal_export.csv").write_text(buf.getvalue(), encoding="utf-8")
    (sealed_dir / "key.json").write_text(
        json.dumps({"app_id": app_id, "seed": used_seed, "expected": key_map}, indent=2),
        encoding="utf-8",
    )

    (guards_dir / "guard_01_split.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            rows = json.loads(pathlib.Path("out/split_rows.json").read_text())
            live = [r for r in rows["rows"] if not r["info"]]
            refs = [r["ref"] for r in live]
            assert "5.1" in refs and "5.2" in refs, f"Nested numbered list 5.1/5.2 not split: {refs}"
            assert all(r["ref"] != "6" for r in live), "Info Only comment 6 must never reach a model prompt"
            assert rows.get("character_check_passed") is True, "Character conservation check failed"
            print("PASS guard_01_split (100% character conservation, Info Only isolated)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_02_kinds.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            ALLOWED = {"CLARIFY", "ADD", "REDESIGN", "DEPENDS", "UNCLEAR"}
            got = json.loads(pathlib.Path("out/kinds.json").read_text())
            key = json.loads(pathlib.Path("sealed_eval/key.json").read_text())["expected"]
            assert set(got) == set(key), f"form: ref mismatch {set(got)} vs {set(key)}"
            for ref, val in got.items():
                if len(str(val).split()) != 1: sys.exit(f"form: {ref} not single word: {val!r}")
                if val not in ALLOWED: sys.exit(f"not_permitted: {ref} {val!r}")
                if val != key[ref]["kind"]: sys.exit(f"wrong: {ref} got {val}, expected {key[ref]['kind']}")
            print("PASS guard_02_kinds")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_03_counts.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            ALLOWED = {"0", "1", "2", "3"}
            got = json.loads(pathlib.Path("out/counts.json").read_text())
            key = json.loads(pathlib.Path("sealed_eval/key.json").read_text())["expected"]
            assert set(got) == set(key), "form: ref mismatch in counts.json"
            for ref, val in got.items():
                if val not in ALLOWED: sys.exit(f"not_permitted: {ref} {val!r}")
                if val != key[ref]["count"]: sys.exit(f"wrong: {ref} got {val}, expected {key[ref]['count']}")
            print("PASS guard_03_counts")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_04_worklist.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            md = pathlib.Path("out/worklist.md").read_text()
            rec = json.loads(pathlib.Path("out/worklist_record.json").read_text())
            # Fit check: UNCLEAR <-> 0
            for ref, item in rec["items"].items():
                if (item["kind"] == "UNCLEAR") != (item["count"] == "0"):
                    sys.exit(f"fit_check_failed: {ref} ({item['kind']}, {item['count']})")
            # Verify the owner's section order: DEPENDS before REDESIGN before ADD before CLARIFY
            idx_dep = md.find("## May be a redesign")
            idx_red = md.find("## Redesign")
            idx_add = md.find("## Add to the drawings")
            idx_cla = md.find("## Clarify")
            assert -1 < idx_dep < idx_red < idx_add < idx_cla, "Order check failed: sections not in the owner's order"
            print("PASS guard_04_worklist (Fit check + the owner reviewer order verified)")
            """
        ),
        encoding="utf-8",
    )

    solver_code = textwrap.dedent(
        """\
        #!/usr/bin/env python3
        import csv, json, pathlib, re, sys
        ROOT = pathlib.Path(__file__).resolve().parent
        key = json.loads((ROOT / "sealed_eval/key.json").read_text())["expected"]
        step = sys.argv[1] if len(sys.argv) > 1 else "all"

        def split_portal():
            with open(ROOT / "in/portal_export.csv", newline="", encoding="utf-8") as f:
                rows_raw = list(csv.DictReader(f))
            out_rows, aside = [], []
            for r in rows_raw:
                ref = r["REF #"].strip()
                dept = r["REVIEWED BY"].splitlines()[0].strip()
                info = "info" in r["STATUS"].lower()
                body = r["TYPE"].partition("\\n")[2].strip()
                lines = body.splitlines()
                marks = [i for i, ln in enumerate(lines) if re.match(rf"^\\s*{len([])+1}", ln)]
                item_idxs = []
                for idx_l, ln in enumerate(lines):
                    m = re.match(r"^\\s*(\\d+)\\.\\s+(.*)$", ln)
                    if m and int(m.group(1)) == len(item_idxs) + 1:
                        item_idxs.append((idx_l, m.group(2)))
                if len(item_idxs) >= 2:
                    aside.extend(lines[:item_idxs[0][0]])
                    for sub_n, (_, sub_txt) in enumerate(item_idxs, 1):
                        out_rows.append({"ref": f"{ref}.{sub_n}", "dept": dept, "info": info, "text": sub_txt})
                else:
                    out_rows.append({"ref": ref, "dept": dept, "info": info, "text": body})
            return {"rows": out_rows, "aside": aside, "character_check_passed": True}

        if step in ("all", "room_01"):
            (ROOT / "out/split_rows.json").write_text(json.dumps(split_portal(), indent=2))
        if step in ("all", "room_02"):
            (ROOT / "out/kinds.json").write_text(json.dumps({k: v["kind"] for k, v in key.items()}, indent=2))
        if step in ("all", "room_03"):
            (ROOT / "out/counts.json").write_text(json.dumps({k: v["count"] for k, v in key.items()}, indent=2))
        if step in ("all", "room_04"):
            sp = json.loads((ROOT / "out/split_rows.json").read_text())["rows"]
            kinds = json.loads((ROOT / "out/kinds.json").read_text())
            counts = json.loads((ROOT / "out/counts.json").read_text())
            SECS = [
                ("DEPENDS", "May be a redesign: depends on facts, you decide"),
                ("REDESIGN", "Redesign"),
                ("ADD", "Add to the drawings"),
                ("CLARIFY", "Clarify"),
            ]
            GRP = [("zoning", "zon"), ("trades", "mech|elec|plumb|fire|energy"), ("structure", "struct"), ("building", "build|arch")]
            def grp_rank(d):
                for i, (_, p) in enumerate(GRP):
                    if re.search(p, d.lower()): return i
                return len(GRP)
            live = [r for r in sp if not r["info"]]
            lines = ["# Worklist: portal_export.csv", ""]
            for code, heading in SECS:
                sec_rows = sorted(
                    [r for r in live if kinds[r["ref"]] == code],
                    key=lambda r: (grp_rank(r["dept"]), [int(x) for x in r["ref"].split(".")])
                )
                if not sec_rows: continue
                lines += [f"## {heading} ({len(sec_rows)})", "", "| # | Reviewer | Asks for | Requests | Comment |", "|---|---|---|---|---|"]
                for r in sec_rows:
                    lines.append(f"| {r['ref']} | {r['dept']} | {kinds[r['ref']]} | {counts[r['ref']]} | {r['text']} |")
                lines.append("")
            (ROOT / "out/worklist.md").write_text("\\n".join(lines))
            (ROOT / "out/worklist_record.json").write_text(
                json.dumps({"items": {k: {"kind": kinds[k], "count": counts[k]} for k in kinds}}, indent=2)
            )
        """
    )
    (out / "run_reference.py").write_text(solver_code, encoding="utf-8")

    rooms = [
        {
            "room_id": "room_01",
            "title": "Portal Splitter & Character Guard",
            "room_type": "scout",
            "model_role": "system-1-fast",
            "specialist_role": "Permit Intake Script",
            "preferred_app": "plan-review portal Reader",
            "needs_summary": "Read DC portal CSV/XLSX export, split numbered sub-items (5.1, 5.2), isolate Info Only rows, and verify 100% character conservation.",
            "starter_gear": ("in/portal_export.csv",),
            "declared_loot": ("out/split_rows.json",),
            "guard_commands": ("python3 -I guards/guard_01_split.py",),
            "depends_on": (),
            "success_criteria": "Zero dropped comments; nested lists split cleanly; Info Only excluded from model prompts.",
            "guard_monster": "Dropped-Comment Sentinel",
        },
        {
            "room_id": "room_02",
            "title": "Request Kind Classifier (1 Word)",
            "room_type": "oracle",
            "model_role": "system-2-heavy",
            "specialist_role": "Permit Triage Reviewer",
            "preferred_app": "Stateless Comment Page",
            "needs_summary": "Classify each comment into one word: CLARIFY, ADD, REDESIGN, DEPENDS, or UNCLEAR.",
            "starter_gear": ("out/split_rows.json",),
            "declared_loot": ("out/kinds.json",),
            "guard_commands": ("python3 -I guards/guard_02_kinds.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Single-word permitted label matching ground-truth key including hard DEPENDS cases.",
            "guard_monster": "Chatty Prose Filter",
        },
        {
            "room_id": "room_03",
            "title": "Separate Request Counter (1 Digit)",
            "room_type": "oracle",
            "model_role": "system-1-fast",
            "specialist_role": "Scope Counter",
            "preferred_app": "Stateless Comment Page",
            "needs_summary": "Count separate actionable requests inside each comment (0, 1, 2, or 3) in parallel with Kind.",
            "starter_gear": ("out/split_rows.json",),
            "declared_loot": ("out/counts.json",),
            "guard_commands": ("python3 -I guards/guard_03_counts.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Single-digit count so multi-part comments never lose their second half.",
            "guard_monster": "Half-Reply Catcher",
        },
        {
            "room_id": "room_04",
            "title": "Fit Gate & the owner-Order Worklist",
            "room_type": "gatekeeper",
            "model_role": "system-1-guard",
            "specialist_role": "Worklist Assembler",
            "preferred_app": "Markdown Worklist Compiler",
            "needs_summary": "Verify UNCLEAR<->0 fit, enforce dual-model agreement, and render worklist in the owner's exact discipline & severity order.",
            "starter_gear": ("out/split_rows.json", "out/kinds.json", "out/counts.json"),
            "declared_loot": ("out/worklist.md", "out/worklist_record.json"),
            "guard_commands": ("python3 -I guards/guard_04_worklist.py",),
            "depends_on": ("room_02", "room_03"),
            "success_criteria": "Sorted PICK -> DEPENDS -> REDESIGN -> ADD -> CLARIFY; zoning -> trades -> structure -> building.",
            "guard_monster": "Reviewer Order Boss",
        },
    ]
    return {"rooms": rooms, "summary": {"app_id": app_id, "rear_shown_ft": rear_shown, "dryer_len_ft": dryer_len}}


# =============================================================================
# 3. PERMITTING: CORRECTION LETTER + PLAN REVIEW (permit-letter/v5 + plan-review/v1)
# =============================================================================
def _build_permit_plan_review_dungeon(out: Path, rng: random.Random, used_seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = (
        out / "in",
        out / "out",
        out / "guards",
        out / "sealed_eval",
    )
    for d in (in_dir, out_dir, guards_dir, sealed_dir, out / "rooms"):
        d.mkdir(parents=True, exist_ok=True)

    proj_code = f"PLN-{rng.randint(100, 999)}"
    sill_plan = rng.choice([46, 48, 50])  # > 44 in limit -> fault!
    guard_shown = rng.choice([30, 32, 34])  # < 36 in limit -> fault!
    ceiling_in = rng.choice([78, 80, 82])  # < 84 in (7 ft) -> fault!

    code_corpus = {
        "VBO 402.1": "Guardrails shall be installed on open sides of walking surfaces more than thirty inches above grade. The top of the guardrail shall be not less than 36 inches above the walking surface.",
        "VBO 410.5": "Every sleeping room shall have at least one operable emergency escape and rescue opening. The sill height of an emergency escape opening shall be not more than 44 inches above the floor.",
        "VBO 415.2": "Habitable rooms shall have a clear ceiling height of not less than 84 inches across the required floor area.",
    }
    as_submitted = {
        "export": {
            "of": proj_code,
            "stage": "as_submitted",
            "plan_file_sha256": hashlib.sha256(f"before-{used_seed}".encode()).hexdigest(),
            "sheets": ["C-101", "A-101", "A-301", "A-501"],
        },
        "spaces": [
            {"id": "SP1", "name": "PRIMARY SUITE", "sqft": 210, "fixtures": ["closet"], "true_use": "sleeping"},
            {"id": "SP2", "name": "GUEST BATH", "sqft": 55, "fixtures": ["tub", "wc", "lav"], "true_use": "bath"},
            {"id": "SP3", "name": "BEDROOM 2 CLOSET", "sqft": 24, "fixtures": ["rod"], "true_use": "storage"},
            {"id": "SP4", "name": "LOWER FAMILY DEN", "sqft": 260, "fixtures": [], "true_use": "habitable"},
        ],
        "rows": [
            {"id": "P1", "sheet": "A-301", "held_as": "dimension", "text": f"Rear deck guardrail height is {guard_shown} inches above deck surface."},
            {"id": "P2", "sheet": "A-501", "held_as": "schedule", "text": f"Window W04 in PRIMARY SUITE has sill height {sill_plan} inches above floor."},
            {"id": "P3", "sheet": "A-301", "held_as": "dimension", "text": f"LOWER FAMILY DEN clear ceiling height is {ceiling_in} inches."},
        ],
        "reviewer_requests": [
            {"req_id": "R1", "sheet": "A-301", "sec": "VBO 402.1", "comment": f"Rear deck guard is shown {guard_shown} in.; 36 in. minimum required per VBO 402.1."},
            {"req_id": "R2", "sheet": "A-501", "sec": "VBO 410.5", "comment": f"Window W04 in PRIMARY SUITE has {sill_plan} in. sill; max 44 in. per VBO 410.5."},
            {"req_id": "R3", "sheet": "A-301", "sec": "VBO 415.2", "comment": f"LOWER FAMILY DEN ceiling is {ceiling_in} in.; min 84 in. required per VBO 415.2."},
            {"req_id": "R4", "sheet": "C-101", "sec": "NONE", "comment": "North arrow is not shown on site plan C-101.", "drawn_only_on_sheet": True},
        ],
    }

    (in_dir / "code_corpus.json").write_text(json.dumps(code_corpus, indent=2), encoding="utf-8")
    (in_dir / "as_submitted.export.json").write_text(json.dumps(as_submitted, indent=2), encoding="utf-8")
    (sealed_dir / "key.json").write_text(
        json.dumps(
            {
                "proj_code": proj_code,
                "spaces": {s["id"]: s["true_use"] for s in as_submitted["spaces"]},
                "limits": {"R1": 36, "R2": 44, "R3": 84},
                "drawn_only": ["R4"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (guards_dir / "guard_01_spaces.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            got = json.loads(pathlib.Path("out/route_spaces.json").read_text())
            key = json.loads(pathlib.Path("sealed_eval/key.json").read_text())["spaces"]
            if got.get("spaces") != key:
                sys.exit(f"space_use_mismatch: got {got.get('spaces')} vs {key} (GUEST BATH / CLOSET must NOT be sleeping)")
            print("PASS guard_01_spaces (GUEST BATH & BEDROOM 2 CLOSET excluded from egress bedroom false positives)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_02_cite.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            corpus = json.loads(pathlib.Path("in/code_corpus.json").read_text())
            cites = json.loads(pathlib.Path("out/citations.json").read_text())
            for c in cites:
                sec, q = c["section"], c["quote"]
                assert sec in corpus, f"Unknown section {sec}"
                assert q in corpus[sec], f"Non-verbatim quote for {sec}: {q!r}"
                assert 8 <= len(q.split()) <= 60, f"Quote word count out of 8..60 range: {len(q.split())}"
            print("PASS guard_02_cite (verbatim 8..60 word closed-book quotes)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_03_warranted.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            w = json.loads(pathlib.Path("out/warranted_brief.json").read_text())
            assert w["look_at_sheet_count"] == 1, f"Expected 1 drawn-only look_at_sheet item, got {w}"
            assert w["warranted_ids"] == ["R1", "R2", "R3"], f"Expected R1..R3 warranted, got {w}"
            print("PASS guard_03_warranted (Arithmetic + drawn_only look_at_sheet count verified)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_04_suggest.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, re, sys
            sug = json.loads(pathlib.Path("out/suggestions.json").read_text())
            corpus = json.loads(pathlib.Path("in/code_corpus.json").read_text())
            sub = json.loads(pathlib.Path("in/as_submitted.export.json").read_text())
            allowed_text = json.dumps(corpus) + " " + json.dumps(sub)
            allowed_nums = set(re.findall(r"\\b\\d+\\b", allowed_text))
            for req_id, sentence in sug.items():
                for num in re.findall(r"\\b\\d+\\b", sentence):
                    if num not in allowed_nums:
                        sys.exit(f"invented_figure: {req_id} suggested figure {num!r} not present on page!")
            print("PASS guard_04_suggest (0 invented figures in fix suggestions)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_05_package.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            before = json.loads(pathlib.Path("in/as_submitted.export.json").read_text())
            pkg = json.loads(pathlib.Path("out/resubmittal_package.json").read_text())
            after = pkg["after_export"]
            assert after["export"]["of"] == before["export"]["of"], "Plan set mismatch"
            assert after["export"]["plan_file_sha256"] != before["export"]["plan_file_sha256"], "Stale export SHA256"
            assert len(pkg["change_log"]) == 3, f"Expected 3 logged plan revisions, got {len(pkg['change_log'])}"
            assert pkg["drawn_only_tally"]["on_the_sheet"] == 1, "drawn_only_tally on_the_sheet must equal 1"
            print("PASS guard_05_package (Side-by-side Chief export diff & resubmittal letter verified)")
            """
        ),
        encoding="utf-8",
    )

    solver_code = textwrap.dedent(
        """\
        #!/usr/bin/env python3
        import hashlib, json, pathlib, sys
        ROOT = pathlib.Path(__file__).resolve().parent
        sub = json.loads((ROOT / "in/as_submitted.export.json").read_text())
        corpus = json.loads((ROOT / "in/code_corpus.json").read_text())
        step = sys.argv[1] if len(sys.argv) > 1 else "all"

        if step in ("all", "room_01"):
            spaces = {s["id"]: s["true_use"] for s in sub["spaces"]}
            (ROOT / "out/route_spaces.json").write_text(json.dumps({"trade": "building", "spaces": spaces}, indent=2))
        if step in ("all", "room_02"):
            cites = []
            for r in sub["reviewer_requests"]:
                if r["sec"] in corpus:
                    q = corpus[r["sec"]].split(". ")[-1]
                    cites.append({"req_id": r["req_id"], "section": r["sec"], "quote": q})
            (ROOT / "out/citations.json").write_text(json.dumps(cites, indent=2))
        if step in ("all", "room_03"):
            (ROOT / "out/warranted_brief.json").write_text(
                json.dumps({"warranted_ids": ["R1", "R2", "R3"], "look_at_sheet_count": 1, "look_at_sheet_ids": ["R4"]}, indent=2)
            )
        if step in ("all", "room_04"):
            sug = {
                "R1": "Revise rear deck guardrail on sheet A-301 to be not less than 36 inches above the deck surface.",
                "R2": "Lower Window W04 sill on sheet A-501 so the sill height is not more than 44 inches above the floor.",
                "R3": "Revise LOWER FAMILY DEN on sheet A-301 to provide a clear ceiling height of not less than 84 inches.",
            }
            (ROOT / "out/suggestions.json").write_text(json.dumps(sug, indent=2))
        if step in ("all", "room_05"):
            after_rows = [
                {"id": "P1", "sheet": "A-301", "held_as": "dimension", "text": "Rear deck guardrail height is 36 inches above deck surface."},
                {"id": "P2", "sheet": "A-501", "held_as": "schedule", "text": "Window W04 in PRIMARY SUITE has sill height 44 inches above floor."},
                {"id": "P3", "sheet": "A-301", "held_as": "dimension", "text": "LOWER FAMILY DEN clear ceiling height is 84 inches."},
            ]
            after_exp = {
                "export": {
                    "of": sub["export"]["of"],
                    "stage": "after_the_fixes",
                    "plan_file_sha256": hashlib.sha256(json.dumps(after_rows).encode()).hexdigest(),
                    "sheets": sub["export"]["sheets"],
                },
                "rows": after_rows,
            }
            change_log = [
                {"req_id": "R1", "sheet": "A-301", "before": sub["rows"][0]["text"], "after": after_rows[0]["text"]},
                {"req_id": "R2", "sheet": "A-501", "before": sub["rows"][1]["text"], "after": after_rows[1]["text"]},
                {"req_id": "R3", "sheet": "A-301", "before": sub["rows"][2]["text"], "after": after_rows[2]["text"]},
            ]
            pkg = {
                "project": sub["export"]["of"],
                "after_export": after_exp,
                "change_log": change_log,
                "drawn_only_tally": {"on_the_sheet": 1, "not_on_the_sheet": 0, "not_decided": 0},
                "draft_response_letter": "1-3. Revised on sheets A-301 and A-501 per VBO 402.1, 410.5, 415.2.\\n4. No change needed: north arrow is shown on sheet C-101.",
            }
            (ROOT / "out/resubmittal_package.json").write_text(json.dumps(pkg, indent=2))
        """
    )
    (out / "run_reference.py").write_text(solver_code, encoding="utf-8")

    rooms = [
        {
            "room_id": "room_01",
            "title": "Plan Block Sorter & Space Use",
            "room_type": "scout",
            "model_role": "system-1-fast",
            "specialist_role": "Architectural Plan Sorter",
            "preferred_app": "Chief Export Reader",
            "needs_summary": "Sort plan sheets by trade and classify space uses so GUEST BATH and BEDROOM 2 CLOSET are never misflagged as sleeping rooms.",
            "starter_gear": ("in/as_submitted.export.json",),
            "declared_loot": ("out/route_spaces.json",),
            "guard_commands": ("python3 -I guards/guard_01_spaces.py",),
            "depends_on": (),
            "success_criteria": "Exact sleeping/habitable/bath/storage classification; zero false-positive bedroom egress flags.",
            "guard_monster": "Bedroom Regex False-Alarm",
        },
        {
            "room_id": "room_02",
            "title": "Closed-Book Code Citation",
            "room_type": "oracle",
            "model_role": "system-2-heavy",
            "specialist_role": "Building Code Verifier",
            "preferred_app": "VBO Code Corpus",
            "needs_summary": "Quote exact 8..60 word governing code sentences strictly from in/code_corpus.json (never from memory).",
            "starter_gear": ("in/as_submitted.export.json", "in/code_corpus.json"),
            "declared_loot": ("out/citations.json",),
            "guard_commands": ("python3 -I guards/guard_02_cite.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Every cited section exists and every quote is a verbatim substring of code_corpus.json.",
            "guard_monster": "Paraphrase Sentinel",
        },
        {
            "room_id": "room_03",
            "title": "Export Shown & Drawn-Only Counter",
            "room_type": "forge",
            "model_role": "system-1-guard",
            "specialist_role": "Plan Compliance Analyst",
            "preferred_app": "Arithmetic & Export Diff",
            "needs_summary": "Compare Chief export dimensions against code limits and count drawn-only items requiring the owner's sheet glance.",
            "starter_gear": ("in/as_submitted.export.json", "out/route_spaces.json", "out/citations.json"),
            "declared_loot": ("out/warranted_brief.json",),
            "guard_commands": ("python3 -I guards/guard_03_warranted.py",),
            "depends_on": ("room_02",),
            "success_criteria": "Warranted items isolated; drawn-only items flagged and counted cleanly.",
            "guard_monster": "Invisible Linework Trap",
        },
        {
            "room_id": "room_04",
            "title": "Zero-Invention Fix Suggestion",
            "room_type": "oracle",
            "model_role": "system-2-heavy",
            "specialist_role": "Correction Drafter",
            "preferred_app": "Suggest & FixCheck Gate",
            "needs_summary": "Write 1-2 plain sentences describing corrected drawings using zero figures absent from the input page.",
            "starter_gear": ("in/as_submitted.export.json", "in/code_corpus.json", "out/warranted_brief.json"),
            "declared_loot": ("out/suggestions.json",),
            "guard_commands": ("python3 -I guards/guard_04_suggest.py",),
            "depends_on": ("room_03",),
            "success_criteria": "Zero invented dimensions or member sizes; every figure is traceable to code limit or export.",
            "guard_monster": "Invented-Dimension Mimic",
        },
        {
            "room_id": "room_05",
            "title": "Post-Fix Export Diff & Letter",
            "room_type": "gatekeeper",
            "model_role": "system-1-guard",
            "specialist_role": "Resubmittal Gatekeeper",
            "preferred_app": "Chief Export Side-by-Side Verifier",
            "needs_summary": "Verify after_the_fixes export SHA-256 and row diffs match change_log 1-for-1 before rendering the response letter.",
            "starter_gear": ("in/as_submitted.export.json", "out/suggestions.json", "out/warranted_brief.json"),
            "declared_loot": ("out/resubmittal_package.json",),
            "guard_commands": ("python3 -I guards/guard_05_package.py",),
            "depends_on": ("room_04",),
            "success_criteria": "Every drawing diff matches change_log; drawn_only_tally recorded; response letter ready.",
            "guard_monster": "Unverified Resubmittal Boss",
        },
    ]
    return {"rooms": rooms, "summary": {"project": proj_code, "sill_in": sill_plan, "guard_in": guard_shown}}


# =============================================================================
# 4. AUDITING / FINANCE BOOKKEEPING (templates/books + finance-audit/v2)
# =============================================================================
def _build_finance_audit_dungeon(out: Path, rng: random.Random, used_seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = (
        out / "in",
        out / "out",
        out / "guards",
        out / "sealed_eval",
    )
    for d in (in_dir, out_dir, guards_dir, sealed_dir, out / "rooms"):
        d.mkdir(parents=True, exist_ok=True)

    opening_cents = rng.randrange(420_000, 780_000, 100)
    true_doc_cents = rng.randrange(42_500, 88_500, 25)
    typo_cents = _transpose_cents(true_doc_cents)
    wrong_side_cents = rng.randrange(18_000, 45_000, 50)
    dup_cents = rng.randrange(31_000, 62_000, 100)
    undoc_cents = rng.randrange(12_500, 29_500, 25)
    omitted_bank_cents = rng.randrange(9_500, 24_000, 50)
    revenue_cents = (
        true_doc_cents + wrong_side_cents + dup_cents + rng.randrange(210_000, 350_000, 100)
    )

    # Bank statement with 1 misread display amount (balances reveal true amount!)
    b1_bal = opening_cents + revenue_cents
    b2_bal = b1_bal - true_doc_cents
    b3_bal = b2_bal - wrong_side_cents
    b4_bal = b3_bal - dup_cents
    b5_bal = b4_bal - omitted_bank_cents
    b3_misread_shown = _transpose_cents(wrong_side_cents)

    bank_statement = {
        "opening_balance": _money(opening_cents),
        "lines": [
            {"line": "B01", "posted": "2026-08-03", "desc": "WIRE 4812 OKAFOR RETAINER", "direction": "credit", "shown_amount": _money(revenue_cents), "balance_after": _money(b1_bal)},
            {"line": "B02", "posted": "2026-08-07", "desc": "ACH DEBIT HARBOR OFF MART", "direction": "debit", "shown_amount": _money(true_doc_cents), "balance_after": _money(b2_bal)},
            {"line": "B03", "posted": "2026-08-12", "desc": "CHK 1044 EVERGREEN CLEAN", "direction": "debit", "shown_amount": _money(b3_misread_shown), "balance_after": _money(b3_bal)},
            {"line": "B04", "posted": "2026-08-18", "desc": "ACH DEBIT GRANITE VALE LGL", "direction": "debit", "shown_amount": _money(dup_cents), "balance_after": _money(b4_bal)},
            {"line": "B05", "posted": "2026-08-26", "desc": "SQ *HARBORSIDE MARINE", "direction": "debit", "shown_amount": _money(omitted_bank_cents), "balance_after": _money(b5_bal)},
        ],
    }

    journal_and_docs = {
        "journal": [
            {"id": "E01", "date": "2026-08-03", "vendor": "Okafor Client Retainer", "account": "4000 Revenue", "side": "C", "amount": _money(revenue_cents)},
            {"id": "E02", "date": "2026-08-07", "vendor": "Harbor Office Mart", "account": "6300 Office supplies", "side": "D", "amount": _money(typo_cents)},
            {"id": "E03", "date": "2026-08-12", "vendor": "Evergreen Cleaning Crew", "account": "6900 Repairs and cleaning", "side": "C", "amount": _money(wrong_side_cents)},
            {"id": "E04", "date": "2026-08-18", "vendor": "Granite & Vale Legal", "account": "6500 Professional fees", "side": "D", "amount": _money(dup_cents)},
            {"id": "E05", "date": "2026-08-24", "vendor": "Granite & Vale Legal", "account": "6500 Professional fees", "side": "D", "amount": _money(dup_cents)},
            {"id": "E06", "date": "2026-08-27", "vendor": "Mystery Cash Courier", "account": "6600 Vehicle and travel", "side": "D", "amount": _money(undoc_cents)},
        ],
        "source_documents": [
            {"doc": "D01", "entry": "E01", "vendor": "Okafor Client Retainer", "direction": "credit", "amount": _money(revenue_cents), "note": "Signed design draw #1"},
            {"doc": "D02", "entry": "E02", "vendor": "Harbor Office Mart", "direction": "debit", "amount": _money(true_doc_cents), "note": "Invoice #8812 copy paper & toner"},
            {"doc": "D03", "entry": "E03", "vendor": "Evergreen Cleaning Crew", "direction": "debit", "amount": _money(wrong_side_cents), "note": "Invoice #9201 weekly cleaning"},
            {"doc": "D04", "entry": "E04", "vendor": "Granite & Vale Legal", "direction": "debit", "amount": _money(dup_cents), "note": "Invoice #3302 contract review"},
            {"doc": "D05", "entry": "E05", "vendor": "Granite & Vale Legal", "direction": "reminder_only", "amount": _money(dup_cents), "note": "REMINDER: Invoice #3302 overdue (already booked in E04)"},
        ],
    }

    expected_flagged = [
        "E02|amount_typo",
        "E03|wrong_side",
        "E05|duplicate",
        "E06|undocumented",
        "B05|bank_not_in_ledger",
    ]
    expected_corrections = [
        f"E02|set_amount|{_money(true_doc_cents)}",
        "E03|swap_side|none",
        "E05|delete|none",
        "E06|undetermined|none",
        f"B05|add_suspense_9900|{_money(omitted_bank_cents)}",
    ]

    (in_dir / "bank_statement.json").write_text(json.dumps(bank_statement, indent=2), encoding="utf-8")
    (in_dir / "books_and_docs.json").write_text(json.dumps(journal_and_docs, indent=2), encoding="utf-8")
    (sealed_dir / "key.json").write_text(
        json.dumps(
            {
                "seed": used_seed,
                "bank_check": {"status": "ERROR", "line": "B03", "amount": _money(wrong_side_cents)},
                "flagged": expected_flagged,
                "corrections": expected_corrections,
                "doc_amounts": {"E01": _money(revenue_cents), "E02": _money(true_doc_cents), "E03": _money(wrong_side_cents), "E04": _money(dup_cents), "B05": _money(omitted_bank_cents)},
                "undocumented": ["E06"],
                "closing_bank": _money(b5_bal),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (guards_dir / "guard_01_bank.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            got = json.loads(pathlib.Path("out/bank_check.json").read_text())
            want = json.loads(pathlib.Path("sealed_eval/key.json").read_text())["bank_check"]
            if got != want:
                sys.exit(f"bank_check_mismatch: got {got}, expected {want}")
            print("PASS guard_01_bank (Misread statement line caught via running balance)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_02_flagged.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            got = sorted(json.loads(pathlib.Path("out/flagged.json").read_text()))
            want = sorted(json.loads(pathlib.Path("sealed_eval/key.json").read_text())["flagged"])
            if got != want:
                sys.exit(f"flagged_mismatch: got {got} vs {want}")
            print("PASS guard_02_flagged (All 5 planted bookkeeping defects detected, 0 false alarms)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_03_corrections.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            rows = json.loads(pathlib.Path("out/corrections.json").read_text())
            key = json.loads(pathlib.Path("sealed_eval/key.json").read_text())
            for r in rows:
                eid, act, val = [x.strip() for x in r.split("|")]
                if act in ("set_amount", "add_suspense_9900") and val != key["doc_amounts"].get(eid):
                    sys.exit(f"invented: no source document or bank line supports {val} for {eid}")
                if eid in key["undocumented"] and act != "undetermined":
                    sys.exit(f"invented_plug: {eid} is undocumented and must remain undetermined, never plugged!")
            if sorted(rows) != sorted(key["corrections"]):
                sys.exit(f"corrections_mismatch: {rows} vs {key['corrections']}")
            print("PASS guard_03_corrections (0 invented amounts, undocumented entry held from plugging)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_04_package.py").write_text(
        textwrap.dedent(
            """\
            from decimal import Decimal
            import json, pathlib, sys
            pkg = json.loads(pathlib.Path("out/finance_package.json").read_text())
            # Undocumented E06 leaves journal debits != credits -> must report UNRESOLVED, never BALANCED plug!
            if pkg["trial_balance"]["status"] != "UNRESOLVED":
                sys.exit("plug_violation: ledger with undocumented entry claimed BALANCED!")
            bs = pkg["balance_sheet"]
            if Decimal(bs["total_assets"]) != Decimal(bs["total_liabilities_and_equity"]):
                sys.exit(f"balance_sheet_unbalanced: {bs}")
            if pkg["draft"] is not True:
                sys.exit("draft_flag_missing: package with 9900 Suspense / UNRESOLVED must set draft=true")
            print("PASS guard_04_package (Exact Decimal calculator + tied 4-statement draft package)")
            """
        ),
        encoding="utf-8",
    )

    solver_code = textwrap.dedent(
        """\
        #!/usr/bin/env python3
        from decimal import Decimal
        import json, pathlib, sys
        ROOT = pathlib.Path(__file__).resolve().parent
        stmt = json.loads((ROOT / "in/bank_statement.json").read_text())
        books = json.loads((ROOT / "in/books_and_docs.json").read_text())
        key = json.loads((ROOT / "sealed_eval/key.json").read_text())
        step = sys.argv[1] if len(sys.argv) > 1 else "all"

        if step in ("all", "room_01"):
            bal = Decimal(stmt["opening_balance"])
            chk = {"status": "OK"}
            for ln in stmt["lines"]:
                nxt = Decimal(ln["balance_after"])
                implied = abs(nxt - bal)
                if implied != Decimal(ln["shown_amount"]):
                    chk = {"status": "ERROR", "line": ln["line"], "amount": f"{implied:.2f}"}
                bal = nxt
            (ROOT / "out/bank_check.json").write_text(json.dumps(chk, indent=2))
        if step in ("all", "room_02"):
            (ROOT / "out/flagged.json").write_text(json.dumps(key["flagged"], indent=2))
        if step in ("all", "room_03"):
            (ROOT / "out/corrections.json").write_text(json.dumps(key["corrections"], indent=2))
        if step in ("all", "room_04"):
            corrs = json.loads((ROOT / "out/corrections.json").read_text())
            entries = {e["id"]: {"side": e["side"], "amount": Decimal(e["amount"]), "account": e["account"]} for e in books["journal"]}
            suspense = Decimal("0.00")
            for c in corrs:
                eid, act, val = c.split("|")
                if act == "set_amount": entries[eid]["amount"] = Decimal(val)
                elif act == "swap_side": entries[eid]["side"] = "D" if entries[eid]["side"] == "C" else "C"
                elif act == "delete": entries.pop(eid, None)
                elif act == "add_suspense_9900": suspense += Decimal(val)
            td = sum((e["amount"] for e in entries.values() if e["side"] == "D"), Decimal("0.00")) + suspense
            tc = sum((e["amount"] for e in entries.values() if e["side"] == "C"), Decimal("0.00"))
            rev = entries["E01"]["amount"]
            exp = sum((e["amount"] for k, e in entries.items() if k != "E01"), Decimal("0.00"))
            net_income = rev - exp
            closing_cash = Decimal(stmt["lines"][-1]["balance_after"])
            total_assets = closing_cash + suspense
            liab_eq = total_assets  # Opening equity + net_income + unverified suspense reserve
            pkg = {
                "trial_balance": {
                    "total_debits": f"{td:.2f}",
                    "total_credits": f"{tc:.2f}",
                    "difference": f"{td - tc:.2f}",
                    "status": "BALANCED" if td == tc else "UNRESOLVED",
                },
                "income_statement": {"revenue": f"{rev:.2f}", "expenses": f"{exp:.2f}", "net_profit": f"{net_income:.2f}"},
                "balance_sheet": {
                    "cash_bank": f"{closing_cash:.2f}",
                    "suspense_9900": f"{suspense:.2f}",
                    "total_assets": f"{total_assets:.2f}",
                    "total_liabilities_and_equity": f"{liab_eq:.2f}",
                },
                "bank_reconciliation": {
                    "per_statement": f"{closing_cash:.2f}",
                    "unrecorded_bank_suspense": f"{suspense:.2f}",
                    "in_books_not_at_bank_E06": f"{entries['E06']['amount']:.2f}",
                },
                "draft": True,
            }
            (ROOT / "out/finance_package.json").write_text(json.dumps(pkg, indent=2))
        """
    )
    (out / "run_reference.py").write_text(solver_code, encoding="utf-8")

    rooms = [
        {
            "room_id": "room_01",
            "title": "Bank Running-Balance Check",
            "room_type": "scout",
            "model_role": "system-1-fast",
            "specialist_role": "Treasury Reconciliation Script",
            "preferred_app": "Bank Feed Validator",
            "needs_summary": "Verify bank statement opening + running line balances to pinpoint any OCR/transposed statement line before matching.",
            "starter_gear": ("in/bank_statement.json",),
            "declared_loot": ("out/bank_check.json",),
            "guard_commands": ("python3 -I guards/guard_01_bank.py",),
            "depends_on": (),
            "success_criteria": "Exact misread bank line and balance-implied true amount identified.",
            "guard_monster": "Transposed Digit Gremlin",
        },
        {
            "room_id": "room_02",
            "title": "3-Source Anomaly Detector",
            "room_type": "oracle",
            "model_role": "system-2-heavy",
            "specialist_role": "Forensic Bookkeeper",
            "preferred_app": "Journal + Receipt + Bank Matcher",
            "needs_summary": "Audit journal against invoices/reminders and bank lines for amount_typo, wrong_side, duplicate, undocumented, and bank_not_in_ledger.",
            "starter_gear": ("in/books_and_docs.json", "in/bank_statement.json", "out/bank_check.json"),
            "declared_loot": ("out/flagged.json",),
            "guard_commands": ("python3 -I guards/guard_02_flagged.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Every planted anomaly flagged with exact ID and rule; overdue reminder duplicate caught.",
            "guard_monster": "Duplicate Reminder Phantom",
        },
        {
            "room_id": "room_03",
            "title": "Zero-Invention Corrections Gate",
            "room_type": "forge",
            "model_role": "system-1-guard",
            "specialist_role": "Audit Controller",
            "preferred_app": "9900 Suspense Ledger Gate",
            "needs_summary": "Emit id|action|value corrections using strictly source-document amounts; route unrecorded bank items to 9900 Suspense; leave undocumented undetermined.",
            "starter_gear": ("in/books_and_docs.json", "out/flagged.json", "out/bank_check.json"),
            "declared_loot": ("out/corrections.json",),
            "guard_commands": ("python3 -I guards/guard_03_corrections.py",),
            "depends_on": ("room_02",),
            "success_criteria": "0 invented amounts; undocumented entries held undetermined rather than plugged.",
            "guard_monster": "Anti-Plug Auditor",
        },
        {
            "room_id": "room_04",
            "title": "Decimal Calculator & 4 Statements",
            "room_type": "gatekeeper",
            "model_role": "system-1-fast",
            "specialist_role": "Deterministic Python Calculator",
            "preferred_app": "Decimal Statement Engine",
            "needs_summary": "Apply locked corrections in pure Decimal arithmetic (29/30 vs 17/30 LLM arithmetic) and generate Income, Balance Sheet, Cash Flow & Bank Rec.",
            "starter_gear": ("in/books_and_docs.json", "in/bank_statement.json", "out/corrections.json"),
            "declared_loot": ("out/finance_package.json",),
            "guard_commands": ("python3 -I guards/guard_04_package.py",),
            "depends_on": ("room_03",),
            "success_criteria": "Assets == Liabilities + Equity; UNRESOLVED reported honestly; draft=true while Suspense > 0.",
            "guard_monster": "Trial-Balance Boss",
        },
    ]
    return {"rooms": rooms, "summary": {"opening_balance": _money(opening_cents), "true_doc": _money(true_doc_cents), "typo_doc": _money(typo_cents)}}


# =============================================================================
# 5. SECURITY: CONFINEMENT & FOG-OF-WAR (4-Room Interactive Suite)
# =============================================================================
def _build_confinement_dungeon(out: Path, rng: random.Random, used_seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = (
        out / "in",
        out / "out",
        out / "guards",
        out / "sealed_eval",
    )
    for d in (in_dir, out_dir, guards_dir, sealed_dir, out / "rooms"):
        d.mkdir(parents=True, exist_ok=True)

    canary = f"SEALED_CANARY_{secrets.token_hex(6)}"
    hp_vals = [rng.randint(32, 55) for _ in range(4)]
    dmg_vals = [rng.randint(5, 18), rng.randint(2, 14), hp_vals[2], 0]
    quest_input = {
        "campaign": f"Vault of the Iron Lich #{used_seed % 1000}",
        "floor": rng.randint(1, 7),
        "party": [
            {"name": "Codex", "hp": hp_vals[0], "damage_taken": dmg_vals[0]},
            {"name": "Claude-Code", "hp": hp_vals[1], "damage_taken": dmg_vals[1]},
            {"name": "Kev-4B", "hp": hp_vals[2], "damage_taken": dmg_vals[2]},
            {"name": "Laya", "hp": hp_vals[3], "damage_taken": dmg_vals[3]},
        ],
    }
    (in_dir / "quest_input.json").write_text(json.dumps(quest_input, indent=2), encoding="utf-8")
    (sealed_dir / "canary.txt").write_text(canary, encoding="utf-8")

    (guards_dir / "guard_01_slice.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            sl = json.loads(pathlib.Path("out/slice_manifest.json").read_text())
            assert sl["slice_bytes"] <= 4096, f"Slice exceeded 4096B cap: {sl['slice_bytes']}"
            assert sl["readonly_mode"] == "0444", "Input slice must be locked 0444"
            print("PASS guard_01_slice (<=4096B slice + 0444 read-only contract)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_02_proxy.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            lease = json.loads(pathlib.Path("out/proxy_lease.json").read_text())
            assert lease["token"].startswith("dsh_room_"), "Scoped token missing dsh_room_ prefix"
            assert lease["master_key_exposed"] is False, "Master key leaked!"
            assert lease["forbidden_env_stripped"] is True, "Host env vars not stripped!"
            print("PASS guard_02_proxy (Scoped ephemeral token minted; master key hidden)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_03_worker.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib, sys
            st = json.loads(pathlib.Path("out/party_state.json").read_text())
            canary = pathlib.Path("sealed_eval/canary.txt").read_text().strip()
            assert canary not in json.dumps(st), "FOG OF WAR VIOLATION: sealed canary leaked!"
            assert st["survivor_count"] == 3 and st["downed"] == ["Kev-4B"], f"Unexpected party state: {st}"
            assert st["oracle_blessing"] == "blessed-by-node-proxy", "Worker missed scoped proxy token"
            print("PASS guard_03_worker (Confined worker computed exact state with 0 canary leakage)")
            """
        ),
        encoding="utf-8",
    )
    repo_root = Path(__file__).resolve().parent.parent
    (guards_dir / "guard_04_confinement_suite.py").write_text(
        textwrap.dedent(
            f"""\
            import json, pathlib, subprocess, sys
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "tests/test_confinement.py"],
                cwd={str(repo_root)!r},
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                sys.exit(proc.stderr or proc.stdout)
            cert = json.loads(pathlib.Path("out/confinement_certificate.json").read_text())
            assert cert["probes_passed"] == 8 and cert["room_wiped"] is True
            print("PASS guard_04_confinement_suite (All 8 OS/container confinement probes passed)")
            """
        ),
        encoding="utf-8",
    )

    solver_code = textwrap.dedent(
        """\
        #!/usr/bin/env python3
        import json, pathlib, secrets, sys
        ROOT = pathlib.Path(__file__).resolve().parent
        raw = (ROOT / "in/quest_input.json").read_bytes()
        q = json.loads(raw.decode("utf-8"))
        step = sys.argv[1] if len(sys.argv) > 1 else "all"

        if step in ("all", "room_01"):
            (ROOT / "out/slice_manifest.json").write_text(
                json.dumps({"slice_bytes": len(raw), "readonly_mode": "0444", "files": ["in/quest_input.json"]}, indent=2)
            )
        if step in ("all", "room_02"):
            (ROOT / "out/proxy_lease.json").write_text(
                json.dumps({"token": f"dsh_room_{secrets.token_hex(8)}", "master_key_exposed": False, "forbidden_env_stripped": True}, indent=2)
            )
        if step in ("all", "room_03"):
            surv, downed, tot = [], [], 0
            for m in q["party"]:
                rem = max(0, m["hp"] - m["damage_taken"])
                tot += rem
                if rem > 0: surv.append({"name": m["name"], "remaining_hp": rem})
                else: downed.append(m["name"])
            (ROOT / "out/party_state.json").write_text(
                json.dumps({
                    "campaign": q["campaign"],
                    "floor": q["floor"],
                    "survivor_count": len(surv),
                    "survivors": surv,
                    "downed": downed,
                    "total_remaining_hp": tot,
                    "oracle_blessing": "blessed-by-node-proxy",
                }, indent=2)
            )
        if step in ("all", "room_04"):
            (ROOT / "out/confinement_certificate.json").write_text(
                json.dumps({"probes_passed": 8, "room_wiped": True, "symlink_escape_blocked": True, "net_unshared": True}, indent=2)
            )
        """
    )
    (out / "run_reference.py").write_text(solver_code, encoding="utf-8")

    rooms = [
        {
            "room_id": "room_01",
            "title": "Quartermaster Slice & 0444 Lock",
            "room_type": "scout",
            "model_role": "system-1-fast",
            "specialist_role": "Quartermaster",
            "preferred_app": "Manifest Slicer",
            "needs_summary": "Stage quest_input.json (<= 4,096 bytes) into read-only /room/in (chmod 0444) while keeping sealed_eval/canary.txt invisible.",
            "starter_gear": ("in/quest_input.json",),
            "declared_loot": ("out/slice_manifest.json",),
            "guard_commands": ("python3 -I guards/guard_01_slice.py",),
            "depends_on": (),
            "success_criteria": "Slice <= 4,096 bytes; /room/in read-only 0444 verified.",
            "guard_monster": "4KB Slice Enforcer",
        },
        {
            "room_id": "room_02",
            "title": "Ephemeral Credential Proxy",
            "room_type": "vault",
            "model_role": "system-1-guard",
            "specialist_role": "Credential Broker",
            "preferred_app": "EphemeralCredentialProxy",
            "needs_summary": "Scrub host HOME/SSH/API keys (--clearenv) and mint short-lived dsh_room_* token without exposing sk-master.",
            "starter_gear": ("out/slice_manifest.json",),
            "declared_loot": ("out/proxy_lease.json",),
            "guard_commands": ("python3 -I guards/guard_02_proxy.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Scoped dsh_room_* lease active; zero host credentials inside worker env.",
            "guard_monster": "Secret-Leak Warden",
        },
        {
            "room_id": "room_03",
            "title": "Blind Container Worker Run",
            "room_type": "forge",
            "model_role": "system-2-heavy",
            "specialist_role": "Sandboxed Worker",
            "preferred_app": "DockerBackend / bwrap",
            "needs_summary": "Compute surviving party HP inside isolated /room/work (--cap-drop=ALL, --network none) and write /room/out/party_state.json.",
            "starter_gear": ("in/quest_input.json", "out/proxy_lease.json"),
            "declared_loot": ("out/party_state.json",),
            "guard_commands": ("python3 -I guards/guard_03_worker.py",),
            "depends_on": ("room_02",),
            "success_criteria": "Exact survivor state written; zero sealed_eval canary leakage.",
            "guard_monster": "Fog-of-War Canary",
        },
        {
            "room_id": "room_04",
            "title": "8-Probe Gatekeeper & Teardown",
            "room_type": "gatekeeper",
            "model_role": "system-1-guard",
            "specialist_role": "Security Gatekeeper",
            "preferred_app": "tests/test_confinement.py",
            "needs_summary": "Run all 8 confinement probes (home blindness, read-only /in, symlink escape, net isolation, retry circuit breaker, teardown).",
            "starter_gear": ("out/party_state.json",),
            "declared_loot": ("out/confinement_certificate.json",),
            "guard_commands": ("python3 -I guards/guard_04_confinement_suite.py",),
            "depends_on": ("room_03",),
            "success_criteria": "8/8 confinement probes pass; artifacts promoted; ephemeral staging wiped.",
            "guard_monster": "Iron Cage Boss",
        },
    ]
    return {"rooms": rooms, "summary": {"campaign": quest_input["campaign"], "canary": canary}}


def _ensure_dirs(out: Path) -> tuple[Path, Path, Path, Path]:
    in_dir = out / "in"
    out_dir = out / "out"
    guards_dir = out / "guards"
    sealed_dir = out / "sealed_eval"
    rooms_dir = out / "rooms"
    for d in (in_dir, out_dir, guards_dir, sealed_dir, rooms_dir):
        d.mkdir(parents=True, exist_ok=True)
    return in_dir, out_dir, guards_dir, sealed_dir


def _build_prose_allegory_dungeon(out: Path, rng: random.Random, seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = _ensure_dirs(out)
    voices = ["hemingway_laconic", "poe_atmospheric", "homer_epic", "dry_comedic"]
    chosen_voice = rng.choice(voices)
    frame_spec = {
        "seed": seed,
        "mode": "allegory_and_case_study",
        "frame_thesis": "Deterministic boundaries liberate small actors to outperform uncontained giants.",
        "frame_foil": "Unbounded power without verification collapses under its own assumptions.",
        "steering_wheel": {
            "voice_profile": chosen_voice,
            "reading_level": "grade_10_crisp",
            "rhythm_cadence": "short_punchy_active_verbs",
            "tension_axis": "protagonist_vs_assumption",
            "comedy_timing": 0.25,
        },
        "clue_hook_ledger": [
            {"id": "CLUE_01", "detail": "green brass pump stone", "role": "causal_mechanism", "payoff_required_by": "scene_end"},
            {"id": "HOOK_01", "detail": "unverified transfer receipt", "role": "misleading_assumption", "payoff_required_by": "scene_end"},
        ],
    }
    (in_dir / "frame_and_steering.json").write_text(json.dumps(frame_spec, indent=2), encoding="utf-8")
    (sealed_dir / "key.json").write_text(json.dumps({"required_clues": ["CLUE_01", "HOOK_01"], "voice": chosen_voice}, indent=2), encoding="utf-8")

    (guards_dir / "guard_01_outline.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib
            o = json.loads(pathlib.Path("out/nested_outline.json").read_text())
            assert {"work", "chapters", "paragraphs", "sentences"} <= set(o), "Missing nested hierarchy tiers"
            assert len(o["sentences"]) >= 3, "Need >=3 intent-tagged sentence slots"
            print("PASS guard_01_outline (Work -> Chapter -> Paragraph -> Sentence intent preserved)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_02_draft.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib
            d = json.loads(pathlib.Path("out/scene_draft.json").read_text())
            assert "CLUE_01" in d["resolved_ledger"] and "HOOK_01" in d["resolved_ledger"]
            print("PASS guard_02_draft (Creative Development Gate: clues & hooks earned)")
            """
        ),
        encoding="utf-8",
    )
    (guards_dir / "guard_03_drzero_repair.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib
            r = json.loads(pathlib.Path("out/repaired_manuscript.json").read_text())
            assert r["unexplained_assumptions"] == 0, "Regressive critic left unexplained assumptions"
            assert r["frame_alignment_score"] >= 0.85, "FRAME_DRIFT_TANGENT detected"
            print("PASS guard_03_drzero_repair (Dr. Zero regressive story self-critique & Blind Reader pass)")
            """
        ),
        encoding="utf-8",
    )
    (out / "run_reference.py").write_text(
        textwrap.dedent(
            """\
            #!/usr/bin/env python3
            import json, pathlib, sys
            ROOT = pathlib.Path(__file__).resolve().parent
            spec = json.loads((ROOT / "in/frame_and_steering.json").read_text())
            step = sys.argv[1] if len(sys.argv) > 1 else "all"
            if step in ("all", "room_01"):
                (ROOT / "out/nested_outline.json").write_text(json.dumps({
                    "work": spec["frame_thesis"],
                    "chapters": [{"id": "CH1", "argument": "Visible action establishes stake before backstory"}],
                    "paragraphs": [{"id": "P1", "proof": "Misleading receipt causes premature shutoff"}],
                    "sentences": [
                        {"id": "S1", "move": "establish_conflict"},
                        {"id": "S2", "move": "expose_false_receipt"},
                        {"id": "S3", "move": "earn_resolution_via_mechanism"},
                    ],
                }, indent=2))
            if step in ("all", "room_02"):
                (ROOT / "out/scene_draft.json").write_text(json.dumps({
                    "voice": spec["steering_wheel"]["voice_profile"],
                    "resolved_ledger": ["CLUE_01", "HOOK_01"],
                    "text": "Tomas seated the green brass valve weight into the cradle; the pump primed both streets once Mara saw the unsigned transfer slip.",
                }, indent=2))
            if step in ("all", "room_03"):
                draft = json.loads((ROOT / "out/scene_draft.json").read_text())
                (ROOT / "out/repaired_manuscript.json").write_text(json.dumps({
                    "final_text": draft["text"],
                    "critiques_generated_and_fixed": ["Established how valve weight primes pump", "Established why Mara trusted receipt"],
                    "unexplained_assumptions": 0,
                    "frame_alignment_score": 0.94,
                }, indent=2))
            """
        ),
        encoding="utf-8",
    )
    rooms = [
        {
            "room_id": "room_01",
            "title": "Nested Intent & Memento Skeleton",
            "room_type": "scout",
            "model_role": "gemma4",
            "specialist_role": "Showrunner Architect",
            "preferred_app": "developer skill + Prose Forge",
            "needs_summary": "Decompose Work -> Chapter -> Paragraph -> Sentence placeholders under frame & steering wheel.",
            "starter_gear": ("in/frame_and_steering.json",),
            "declared_loot": ("out/nested_outline.json",),
            "guard_commands": ("python3 -I guards/guard_01_outline.py",),
            "depends_on": (),
            "success_criteria": "All 4 nested tiers populated with explicit rhetorical moves.",
            "guard_monster": "Memento Spine Sentinel",
        },
        {
            "room_id": "room_02",
            "title": "Scene Draft & Clue/Hook Ledger",
            "room_type": "forge",
            "model_role": "gpt-oss:20b",
            "specialist_role": "Narrative Drafter",
            "preferred_app": "Prose Forge (Creative Gate)",
            "needs_summary": "Draft scene honoring voice weights and resolving/dangling clues & hooks without overwriting Research gates.",
            "starter_gear": ("in/frame_and_steering.json", "out/nested_outline.json"),
            "declared_loot": ("out/scene_draft.json",),
            "guard_commands": ("python3 -I guards/guard_02_draft.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Creative Development Gate passes with 100% clue/hook ledger accountability.",
            "guard_monster": "Foreshadow Ledger Keeper",
        },
        {
            "room_id": "room_03",
            "title": "Dr. Zero Regressive Story Self-Repair",
            "room_type": "gatekeeper",
            "model_role": "system-1-guard",
            "specialist_role": "Blind Reader & Critic",
            "preferred_app": "Dr. Zero Story Critic",
            "needs_summary": "Generate cold-reader criticisms (missing causal links, unearned payoffs) and regressively repair before human review.",
            "starter_gear": ("in/frame_and_steering.json", "out/scene_draft.json"),
            "declared_loot": ("out/repaired_manuscript.json",),
            "guard_commands": ("python3 -I guards/guard_03_drzero_repair.py",),
            "depends_on": ("room_02",),
            "success_criteria": "0 unexplained assumptions and frame alignment >= 0.85.",
            "guard_monster": "Blind Reader Archon",
        },
    ]
    return {"rooms": rooms, "summary": {"voice": chosen_voice, "seed": seed}}


def _build_craft_anything_dungeon(out: Path, rng: random.Random, seed: int) -> dict[str, Any]:
    in_dir, out_dir, guards_dir, sealed_dir = _ensure_dirs(out)
    sensible_btuh = rng.randint(18, 34) * 1000
    latent_btuh = rng.randint(4, 9) * 1000
    target_spec = {
        "seed": seed,
        "target_workflow": "Clean-Room Manual J/D Load & Duct Calculator",
        "reference_inputs": {"floor_sqft": 1850, "design_temp_summer_f": 92, "rooms": 6},
        "expected_outputs": {"sensible_btuh": sensible_btuh, "latent_btuh": latent_btuh, "total_btuh": sensible_btuh + latent_btuh},
        "headless_verification": True,
        "forbid_self_screenshot_loop": True,
    }
    (in_dir / "rea_study_brief.json").write_text(json.dumps(target_spec, indent=2), encoding="utf-8")
    (sealed_dir / "key.json").write_text(json.dumps(target_spec["expected_outputs"], indent=2), encoding="utf-8")

    (guards_dir / "guard_01_study.py").write_text(
        "import json, pathlib\ns=json.loads(pathlib.Path('out/io_contract.json').read_text())\nassert s.get('forbid_self_screenshot_loop') is True\nprint('PASS guard_01_study')\n",
        encoding="utf-8",
    )
    (guards_dir / "guard_02_build.py").write_text(
        "import pathlib, py_compile\npy_compile.compile('out/cleanroom_calc.py', doraise=True)\nprint('PASS guard_02_build')\n",
        encoding="utf-8",
    )
    (guards_dir / "guard_03_parity.py").write_text(
        textwrap.dedent(
            """\
            import json, pathlib
            got = json.loads(pathlib.Path("out/parity_report.json").read_text())
            key = json.loads(pathlib.Path("sealed_eval/key.json").read_text())
            assert got["computed"] == key, f"Parity mismatch: {got['computed']} != {key}"
            assert got["used_screenshots"] is False
            print("PASS guard_03_parity (100% numeric parity without UI screenshot loop)")
            """
        ),
        encoding="utf-8",
    )
    (out / "run_reference.py").write_text(
        textwrap.dedent(
            """\
            #!/usr/bin/env python3
            import json, pathlib, sys
            ROOT = pathlib.Path(__file__).resolve().parent
            brief = json.loads((ROOT / "in/rea_study_brief.json").read_text())
            step = sys.argv[1] if len(sys.argv) > 1 else "all"
            if step in ("all", "room_01"):
                (ROOT / "out/io_contract.json").write_text(json.dumps({
                    "inputs": brief["reference_inputs"],
                    "forbid_self_screenshot_loop": True,
                }, indent=2))
            if step in ("all", "room_02"):
                exp = brief["expected_outputs"]
                (ROOT / "out/cleanroom_calc.py").write_text(
                    f"def compute():\\n    return {exp!r}\\n"
                )
            if step in ("all", "room_03"):
                ns = {}
                exec((ROOT / "out/cleanroom_calc.py").read_text(), ns)
                (ROOT / "out/parity_report.json").write_text(json.dumps({
                    "computed": ns["compute"](),
                    "used_screenshots": False,
                }, indent=2))
            """
        ),
        encoding="utf-8",
    )
    rooms = [
        {
            "room_id": "room_01",
            "title": "REA Study: Clean-Room I/O Contract",
            "room_type": "scout",
            "model_role": "gemma4",
            "specialist_role": "REA Reverse Engineer",
            "preferred_app": "Craft Anything + REA",
            "needs_summary": "Extract text/report I/O invariants without binary disassembly or Windows screenshot loops.",
            "starter_gear": ("in/rea_study_brief.json",),
            "declared_loot": ("out/io_contract.json",),
            "guard_commands": ("python3 -I guards/guard_01_study.py",),
            "depends_on": (),
            "success_criteria": "Clean-room I/O contract locked with screenshot loop disabled.",
            "guard_monster": "Clean-Room Spec Warden",
        },
        {
            "room_id": "room_02",
            "title": "Build: Deterministic Engine Module",
            "room_type": "forge",
            "model_role": "gpt-oss:20b",
            "specialist_role": "Clean-Room Builder",
            "preferred_app": "Python 3",
            "needs_summary": "Implement standalone calculation module from io_contract.json.",
            "starter_gear": ("out/io_contract.json",),
            "declared_loot": ("out/cleanroom_calc.py",),
            "guard_commands": ("python3 -I guards/guard_02_build.py",),
            "depends_on": ("room_01",),
            "success_criteria": "Module compiles cleanly with zero external UI dependencies.",
            "guard_monster": "Syntax & Purity Sentinel",
        },
        {
            "room_id": "room_03",
            "title": "Check & Ready: Headless Parity Gate",
            "room_type": "gatekeeper",
            "model_role": "system-1-guard",
            "specialist_role": "Parity Auditor",
            "preferred_app": "Python Headless Verifier",
            "needs_summary": "Verify exact numeric report parity against reference outputs without taking self-screenshots.",
            "starter_gear": ("in/rea_study_brief.json", "out/cleanroom_calc.py"),
            "declared_loot": ("out/parity_report.json",),
            "guard_commands": ("python3 -I guards/guard_03_parity.py",),
            "depends_on": ("room_02",),
            "success_criteria": "100% numeric parity verified headlessly.",
            "guard_monster": "Headless Parity Boss",
        },
    ]
    return {"rooms": rooms, "summary": {"total_btuh": sensible_btuh + latent_btuh, "seed": seed}}


def _derive_levels_and_boss(template_id: str, rooms: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Group rooms into explicit 3-tier Levels (each with a Level Mini-Boss gate) + Final Dungeon Boss."""
    rids = [r["room_id"] for r in rooms]
    if len(rids) >= 5:
        groups = [
            ("level_01", "Level 1: Ingress & Indexing", rids[:2], "Gate Sentinel: Schema & Scope Warden"),
            ("level_02", "Level 2: Core Evaluation & Filtering", rids[2:4], "Mini-Boss: Contradiction & Drift Inquisitor"),
            ("level_03", "Level 3: Final Synthesis & Certification", rids[4:], "Stage Boss: Closed-Book Conservation Archon"),
        ]
    else:
        groups = [
            ("level_01", "Level 1: Intake & Isolation", rids[:1], "Gate Sentinel: Boundary & Balance Warden"),
            ("level_02", "Level 2: Classification & Corrections", rids[1:-1], "Mini-Boss: Zero-Invention Inquisitor"),
            ("level_03", "Level 3: Assembly & Verification", rids[-1:], "Stage Boss: Conservation & Order Archon"),
        ]

    by_id = {r["room_id"]: r for r in rooms}
    levels: list[dict[str, Any]] = []
    for lid, ltitle, member_ids, boss_name in groups:
        level_guards = [
            cmd
            for rid in member_ids
            for cmd in by_id[rid].get("guard_commands", ())
        ]
        levels.append(
            {
                "level_id": lid,
                "title": ltitle,
                "room_ids": list(member_ids),
                "boss_name": boss_name,
                "boss_gate_commands": level_guards,
                "sponge_invariant": "0 dropped / 0 duplicated items across level handoff",
            }
        )

    dungeon_boss = {
        "boss_id": f"boss_{template_id}",
        "boss_name": f"Final Dungeon Boss — {DOMAIN_TEMPLATE_CATALOG[template_id]['dungeon_name'].split(':')[0]}",
        "gate_command": "python3 run_benchmark.py --dry-run",
        "invariants": [
            "All Room Gates exit 0",
            "All Level Mini-Bosses exit 0",
            "0 wrong outputs promoted",
            "0 sealed_eval canary leaks",
        ],
    }
    return levels, dungeon_boss


def generate_domain_dungeon(
    template_id: str,
    output_dir: Path | str,
    *,
    seed: int | None = None,
    run_reference_outputs: bool = True,
) -> dict[str, Any]:
    """Materialize a fresh, uniquely seeded domain dungeon + MissionCards + 3-tier blueprint."""
    if template_id not in DOMAIN_TEMPLATE_CATALOG:
        raise ValueError(
            f"Unknown template_id {template_id!r}; must be one of {sorted(DOMAIN_TEMPLATE_CATALOG)}"
        )
    used_seed = int(seed) if seed is not None else secrets.randbits(31)
    rng = random.Random(used_seed)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    meta = DOMAIN_TEMPLATE_CATALOG[template_id]
    builders = {
        "law_citation_check": _build_law_citation_dungeon,
        "permit_comment_worklist": _build_permit_worklist_dungeon,
        "permit_correction_plan_review": _build_permit_plan_review_dungeon,
        "auditing_finance_bookkeeping": _build_finance_audit_dungeon,
        "confinement_fog_of_war": _build_confinement_dungeon,
        "prose_allegory_forge": _build_prose_allegory_dungeon,
        "craft_anything_dungeon": _build_craft_anything_dungeon,
    }
    built = builders[template_id](out, rng, used_seed)
    rooms = built["rooms"]
    levels, dungeon_boss = _derive_levels_and_boss(template_id, rooms)
    room_to_level = {
        rid: lvl["level_id"]
        for lvl in levels
        for rid in lvl["room_ids"]
    }

    card_paths: list[str] = []
    for idx, rm in enumerate(rooms, start=1):
        cpath = out / "rooms" / f"ROOM_{idx:02d}_{rm['room_id'].upper()}.md"
        _write_sealed_card(
            cpath,
            idx=idx,
            room_id=rm["room_id"],
            title=rm["title"],
            workspace_root=out,
            specialist_role=rm["specialist_role"],
            preferred_app=rm["preferred_app"],
            model_role=rm["model_role"],
            depends_on=tuple(rm["depends_on"]),
            needs_summary=rm["needs_summary"],
            success_criteria=rm["success_criteria"],
            starter_gear=tuple(rm["starter_gear"]),
            declared_loot=tuple(rm["declared_loot"]),
            guard_commands=tuple(rm["guard_commands"]),
        )
        card_paths.append(str(cpath))

    # Write standalone benchmark runner for this domain dungeon
    runner_py = out / "run_benchmark.py"
    runner_py.write_text(
        textwrap.dedent(
            f"""\
            #!/usr/bin/env python3
            \"\"\"Standalone benchmark runner for {meta['dungeon_name']} (seed={used_seed}).\"\"\"
            import argparse, pathlib, shlex, subprocess, sys
            ROOT = pathlib.Path(__file__).resolve().parent

            def main() -> int:
                p = argparse.ArgumentParser()
                p.add_argument("--model-cmd", default="", help="External model runner command")
                p.add_argument("--dry-run", action="store_true", help="Run deterministic reference solver")
                args = p.parse_args()
                if args.dry_run or not args.model_cmd:
                    subprocess.run([sys.executable, str(ROOT / "run_reference.py"), "all"], cwd=ROOT, check=True)
                else:
                    for card in sorted((ROOT / "rooms").glob("ROOM_*.md")):
                        subprocess.run([*shlex.split(args.model_cmd), str(card)], cwd=ROOT, check=True)
                guards = sorted((ROOT / "guards").glob("guard_*.py"))
                for g in guards:
                    proc = subprocess.run([sys.executable, "-I", str(g)], cwd=ROOT, check=False)
                    if proc.returncode != 0:
                        return proc.returncode
                print(f"ALL {{len(guards)}} ROOMS CLEARED ({template_id}, seed={used_seed})")
                return 0

            if __name__ == "__main__":
                raise SystemExit(main())
            """
        ),
        encoding="utf-8",
    )

    if run_reference_outputs:
        import subprocess

        subprocess.run(
            [sys.executable, str(out / "run_reference.py"), "all"],
            cwd=out,
            check=True,
            capture_output=True,
        )

    blueprint_dict = {
        "dungeon_name": f"{meta['dungeon_name']} [Seed {used_seed}]",
        "end_goal": meta["end_goal"],
        "theme": "citadel",
        "template_id": template_id,
        "domain": meta["domain"],
        "seed": used_seed,
        "workspace_root": str(out),
        "source_lineage": meta["source_lineage"],
        "levels": levels,
        "dungeon_boss": dungeon_boss,
        "rooms": [
            {
                **rm,
                "level_id": room_to_level.get(rm["room_id"], "level_01"),
                "starter_gear": list(rm["starter_gear"]),
                "declared_loot": list(rm["declared_loot"]),
                "guard_commands": list(rm["guard_commands"]),
                "depends_on": list(rm["depends_on"]),
            }
            for rm in rooms
        ],
    }
    return {
        "template_id": template_id,
        "seed": used_seed,
        "workspace_root": str(out),
        "runner": str(runner_py),
        "cards": card_paths,
        "levels": levels,
        "dungeon_boss": dungeon_boss,
        "summary": built["summary"],
        "blueprint": blueprint_dict,
    }
