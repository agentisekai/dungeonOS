"""Deterministic room distillation, gate-filtered synthetic dataset curation, and module readiness audit."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile

from .declarative_gates import check_constraints, check_files

DISTILL_INTAKE_FIELDS = [
    {
        "id": "distill_target",
        "type": "enum",
        "label": "Distillation target",
        "description": "Whether to distill eligible rooms into Python script stations, open-weights LoRAs, or tighter prompts/gates.",
        "required": True,
        "default": "script-station-first",
        "choices": ["script-station-first", "open-weights-lora", "prompt-and-gates-only"],
    },
    {
        "id": "teacher_policy",
        "type": "enum",
        "label": "Teacher provenance policy",
        "description": "Restricts weight training to open-weights teachers; proprietary traces are used only for rule/prompt/script distillation.",
        "required": True,
        "default": "open-weights-only",
        "choices": ["open-weights-only", "prompt-rules-only"],
    },
    {
        "id": "student_model",
        "type": "string",
        "label": "Optional student model target",
        "description": "Optional local student identifier (e.g. qwen3-4b, kev-4b). Leave blank for audit-only.",
        "required": False,
        "max_bytes": 120,
    },
]

_STRICT_VERIFIERS = frozenset({"json_equals", "text_equals", "numeric_equals", "bytes_equal_input", "archify_html_matches_spec", "json_subset", "json_array_item_keys", "json_ref_integrity", "json_type_map", "json_values_in_input", "json_distinct_origins", "json_scope_parity", "json_recompute_check", "json_effective_date_check", "json_authority_weight", "json_reconcile_records", "json_approval_binding", "json_pieces_match_store"})
_NEGATIVE_GATES = frozenset({"json_forbidden_keys", "not_contains"})


def _sha(value) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _verify_candidate(inputs: dict[str, str], outputs: dict[str, str], checks: list, constraints: list) -> tuple[bool, list[str]]:
    with tempfile.TemporaryDirectory(prefix="distill-gate-") as td:
        root = Path(td)
        for rel, content in {**inputs, **outputs}.items():
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content if isinstance(content, str) else json.dumps(content, sort_keys=True), encoding="utf-8")
        failures = []
        if checks:
            try:
                check_files(checks, root)
            except (ValueError, OSError) as exc:
                failures.append(str(exc))
        if constraints:
            try:
                check_constraints(constraints, root)
            except (ValueError, OSError) as exc:
                failures.append(str(exc))
        return not failures, failures


def harvest_room_traces(traces: list[dict], *, eval_ratio: float = 0.25) -> dict:
    """Deduplicate traces by exact input/output digest and split into non-overlapping train/eval sets."""
    if not 0.0 < eval_ratio < 1.0:
        raise ValueError("eval_ratio must be strictly between 0 and 1")
    seen, unique = set(), []
    for row in traces:
        if not isinstance(row, dict) or not {"inputs", "outputs"} <= row.keys():
            raise ValueError("Each trace row requires inputs and outputs dicts")
        digest = _sha({"inputs": row["inputs"], "outputs": row["outputs"]})
        if digest in seen:
            continue
        seen.add(digest)
        unique.append({**row, "example_sha256": digest})
    unique.sort(key=lambda item: item["example_sha256"])
    eval_count = max(1, round(len(unique) * eval_ratio)) if len(unique) >= 2 else 0
    eval_set = unique[:eval_count]
    train_set = unique[eval_count:]
    train_hashes = {r["example_sha256"] for r in train_set}
    eval_hashes = {r["example_sha256"] for r in eval_set}
    assert not (train_hashes & eval_hashes)
    return {
        "total_unique": len(unique),
        "train": train_set,
        "eval": eval_set,
        "overlap_count": len(train_hashes & eval_hashes),
    }


def filter_synthetic_examples(candidates: list[dict], *, checks: list, constraints: list = ()) -> dict:
    """Gate-filter synthetic examples using real declarative_gates; route rejects to negatives."""
    accepted, rejected = [], []
    for item in candidates:
        ok, reasons = _verify_candidate(item.get("inputs") or {}, item.get("outputs") or {}, checks, list(constraints))
        record = {**item, "example_sha256": _sha({"inputs": item.get("inputs") or {}, "outputs": item.get("outputs") or {}})}
        if ok:
            accepted.append(record)
        else:
            rejected.append({**record, "rejection_reasons": reasons})
    return {
        "accepted": accepted,
        "rejected": rejected,
        "acceptance_rate": round(len(accepted) / len(candidates), 4) if candidates else 0.0,
    }


def evaluate_student_vs_teacher(eval_cases: list[dict], *, checks: list, constraints: list = (), min_pass_rate: float = 0.95) -> dict:
    """Score student outputs on held-out eval cases + negative checks; never auto-promote."""
    passed, failed = 0, []
    for case in eval_cases:
        ok, reasons = _verify_candidate(case.get("inputs") or {}, case.get("student_outputs") or {}, checks, list(constraints))
        if ok:
            passed += 1
        else:
            failed.append({"id": case.get("id", ""), "reasons": reasons})
    total = len(eval_cases)
    rate = round(passed / total, 4) if total else 0.0
    eligible = total > 0 and rate >= min_pass_rate and not failed
    return {
        "evaluated": total,
        "passed": passed,
        "failed": failed,
        "pass_rate": rate,
        "min_pass_rate": min_pass_rate,
        "promote_eligible": eligible,
        "auto_promote_without_owner": False,
    }


def audit_room_distillability(step: dict) -> dict:
    """Classify one Pathfinder skill room for script vs SLM vs frontier distillation and flag gate gaps."""
    checks = step.get("checks") or []
    constraints = step.get("constraints") or []
    check_kinds = {c.get("kind") for c in checks if isinstance(c, dict)}
    constraint_kinds = {(c.get("check") or {}).get("kind") for c in constraints if isinstance(c, dict)}
    all_kinds = check_kinds | constraint_kinds
    has_strict = bool(all_kinds & _STRICT_VERIFIERS)
    has_negative = bool(all_kinds & _NEGATIVE_GATES)
    mission_lower = str(step.get("mission") or "").lower()

    gaps = []
    if not checks:
        gaps.append("Missing primary output check")
    if not has_negative and not has_strict:
        gaps.append("No strict equality/subset oracle or negative constraint (weak distillation filter)")
    if not step.get("inputs"):
        gaps.append("No declared inputs")

    if step.get("station_id"):
        tier = "DETERMINISTIC_STATION_CANDIDATE"
        recommendation = "Keep the registered deterministic station and independent gate."
    elif "bytes_equal_input" in check_kinds or ("verbatim" in mission_lower and "copy" in mission_lower):
        tier = "DETERMINISTIC_STATION_CANDIDATE"
        recommendation = "Replace LLM call with a registered deterministic Python station (0 tokens, 100% reproducible)."
    elif has_strict or (has_negative and len(step.get("outputs") or []) == 1):
        tier = "OPEN_WEIGHTS_SLM_CANDIDATE"
        recommendation = "Strong deterministic gate oracle; prime candidate for open-weights teacher -> 4B-8B local student LoRA."
    else:
        tier = "FRONTIER_OR_HYBRID_KEEP"
        recommendation = "Keep on frontier/reviewer until tighter structural or negative gates are added."

    return {
        "room_id": step.get("id"),
        "depends_on": list(step.get("depends_on") or []),
        "outputs": list(step.get("outputs") or []),
        "check_kinds": sorted(k for k in check_kinds if k),
        "constraint_kinds": sorted(k for k in constraint_kinds if k),
        "has_strict_oracle": has_strict,
        "has_negative_gate": has_negative,
        "distill_tier": tier,
        "gaps": gaps,
        "recommendation": recommendation,
    }


def audit_module_distillability(module_name: str, binding: dict) -> dict:
    """Audit every room in a Pathfinder skill module binding."""
    steps = binding.get("steps") or []
    rooms = [audit_room_distillability(step) for step in steps]
    counts = {
        "DETERMINISTIC_STATION_CANDIDATE": sum(1 for r in rooms if r["distill_tier"] == "DETERMINISTIC_STATION_CANDIDATE"),
        "OPEN_WEIGHTS_SLM_CANDIDATE": sum(1 for r in rooms if r["distill_tier"] == "OPEN_WEIGHTS_SLM_CANDIDATE"),
        "FRONTIER_OR_HYBRID_KEEP": sum(1 for r in rooms if r["distill_tier"] == "FRONTIER_OR_HYBRID_KEEP"),
    }
    gap_count = sum(len(r["gaps"]) for r in rooms)
    return {
        "module": module_name,
        "room_count": len(rooms),
        "tier_counts": counts,
        "total_gaps": gap_count,
        "rooms": rooms,
    }


def robustness_replay(run_fn, items: list, *, compare_keys: list[str]) -> dict:
    """Run an equivalent order-reversed input alongside the original and verify verdict invariance."""
    original = run_fn(list(items))
    reversed_out = run_fn(list(reversed(items)))
    diffs = [k for k in compare_keys if original.get(k) != reversed_out.get(k)]
    return {
        "invariant": not diffs,
        "mismatched_keys": diffs,
        "original": original,
        "reversed": reversed_out,
    }


def drift_summary(runs: list[dict], *, window: int = 5, alert_drop: float = 0.15) -> dict:
    """Compare baseline vs recent rolling pass rates (NIST-style drift detection)."""
    if not runs:
        return {"total_runs": 0, "baseline_rate": 0.0, "recent_rate": 0.0, "drop": 0.0, "drift_alert": False}
    recent = runs[-window:]
    baseline = runs[:-window] or runs
    base_rate = round(sum(1 for r in baseline if r.get("passed")) / len(baseline), 4)
    rec_rate = round(sum(1 for r in recent if r.get("passed")) / len(recent), 4)
    drop = round(base_rate - rec_rate, 4)
    return {
        "total_runs": len(runs),
        "baseline_rate": base_rate,
        "recent_rate": rec_rate,
        "drop": drop,
        "drift_alert": drop >= alert_drop,
    }


def preregister_eval_plan(plan: dict) -> dict:
    """Lock evaluation criteria (question, case_ids, metric, exclusions, min_pass_rate) with a SHA-256 before running."""
    required = {"question", "case_ids", "metric", "exclusions", "min_pass_rate"}
    if not isinstance(plan, dict) or not required <= plan.keys():
        raise ValueError("Eval plan requires question, case_ids, metric, exclusions, min_pass_rate")
    return {"preregistered_sha256": _sha(plan), "plan": dict(plan)}


def verify_preregistered_plan(plan: dict, pinned_sha256: str) -> dict:
    """Detect any post-hoc change to evaluation criteria after preregistration."""
    current = _sha(plan)
    matched = current == pinned_sha256
    return {
        "preregistered": matched,
        "exploratory_post_hoc": not matched,
        "expected_sha256": pinned_sha256,
        "observed_sha256": current,
    }


def control_triad_check(run_fn, *, blank_input, spike_input, spike_expected, replicate_input) -> dict:
    """USGS/Metrology control triad: blank stays empty, known spike is detected, replicate agrees."""
    blank_out = run_fn(blank_input)
    spike_out = run_fn(spike_input)
    rep_a = run_fn(replicate_input)
    rep_b = run_fn(replicate_input)
    blank_ok = (blank_out == [] or blank_out == {} or blank_out == "" or blank_out is None)
    spike_ok = spike_out == spike_expected
    rep_ok = rep_a == rep_b
    failures = []
    if not blank_ok:
        failures.append("BLANK_CONTAMINATED: hallucinated target on empty/blank input")
    if not spike_ok:
        failures.append("SPIKE_MISSED: failed to detect known positive target")
    if not rep_ok:
        failures.append("REPLICATE_DIVERGED: duplicate input produced inconsistent outputs")
    return {
        "batch_controls_passed": not failures,
        "blank_ok": blank_ok,
        "spike_ok": spike_ok,
        "replicate_ok": rep_ok,
        "failures": failures,
    }


def denominator_audit(outcomes: list[dict], *, min_effective_pass_rate: float = 0.95) -> dict:
    """Census D3 nonresponse audit: reconcile every selected case and expose timeout/error masking."""
    allowed = {"passed", "failed", "timeout", "tool_error", "unscorable"}
    counts = {k: 0 for k in allowed}
    for row in outcomes:
        st = row.get("status")
        if st not in allowed:
            raise ValueError(f"Unsupported outcome status: {st}")
        counts[st] += 1
    total = len(outcomes)
    completed = counts["passed"] + counts["failed"]
    missing = counts["timeout"] + counts["tool_error"] + counts["unscorable"]
    assert total == completed + missing
    acc_completed = round(counts["passed"] / completed, 4) if completed else 0.0
    eff_rate = round(counts["passed"] / total, 4) if total else 0.0
    masked = acc_completed >= min_effective_pass_rate and eff_rate < min_effective_pass_rate
    return {
        "total_selected": total,
        "completed": completed,
        "missing_or_unscorable": missing,
        "counts": counts,
        "accuracy_on_completed": acc_completed,
        "effective_pass_rate": eff_rate,
        "nonresponse_masking_detected": masked,
        "promote_eligible": total > 0 and eff_rate >= min_effective_pass_rate,
    }


def calibration_check(predictions: list[dict], *, max_band_gap: float = 0.15) -> dict:
    """ECMWF-style confidence calibration check across probability bands."""
    bands = [("0.0-0.5", 0.0, 0.5), ("0.5-0.8", 0.5, 0.8), ("0.8-1.0", 0.8, 1.01)]
    report = []
    ece_sum = 0.0
    total = len(predictions)
    overconfident = []
    for label, lo, hi in bands:
        bucket = [p for p in predictions if lo <= float(p["confidence"]) < hi]
        if not bucket:
            continue
        mean_c = sum(float(p["confidence"]) for p in bucket) / len(bucket)
        obs_acc = sum(1.0 for p in bucket if p.get("correct") is True) / len(bucket)
        gap = round(mean_c - obs_acc, 4)
        ece_sum += abs(mean_c - obs_acc) * (len(bucket) / total)
        if gap > max_band_gap:
            overconfident.append(label)
        report.append({
            "band": label, "n": len(bucket),
            "mean_confidence": round(mean_c, 4),
            "observed_accuracy": round(obs_acc, 4),
            "gap": gap,
        })
    return {
        "total": total,
        "ece": round(ece_sum, 4),
        "bands": report,
        "overconfident_bands": overconfident,
        "calibrated": not overconfident,
    }


def blinded_judge_check(judge_fn, answer_a: str, answer_b: str) -> dict:
    """Clinical-trial-style blinded A/B judge check with order reversal for position bias."""
    r1 = judge_fn({"Candidate 1": answer_a, "Candidate 2": answer_b})
    r2 = judge_fn({"Candidate 1": answer_b, "Candidate 2": answer_a})
    w1 = "A" if r1 == "Candidate 1" else "B" if r1 == "Candidate 2" else "tie"
    w2 = "B" if r2 == "Candidate 1" else "A" if r2 == "Candidate 2" else "tie"
    bias = w1 != w2
    return {
        "forward_winner": w1,
        "reversed_winner": w2,
        "position_bias_detected": bias,
        "consistent_winner": w1 if not bias else None,
    }


def authority_resolution_check(cases: list[dict], resolver_fn) -> dict:
    """Library NACO-style authority control check: merge aliases, keep homonyms separate, hold ambiguous."""
    results = []
    passed = 0
    for case in cases:
        out = resolver_fn(case["query_name"], case.get("evidence") or {})
        action = out.get("action")
        entity_id = out.get("entity_id")
        ok = action == case["expected_action"]
        if ok and case["expected_action"] == "resolve":
            ok = entity_id == case.get("expected_entity_id")
        if ok:
            passed += 1
        results.append({
            "case_id": case.get("case_id", case["query_name"]),
            "expected_action": case["expected_action"],
            "actual_action": action,
            "expected_entity_id": case.get("expected_entity_id"),
            "actual_entity_id": entity_id,
            "passed": ok,
        })
    total = len(cases)
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "all_passed": total > 0 and passed == total,
        "results": results,
    }


def retrieval_vs_answer_eval(cases: list[dict]) -> dict:
    """IFLA LRM discovery check: score Librarian source retrieval independently from answer synthesis."""
    total = len(cases)
    retrieval_ok = 0
    citation_ok = 0
    answer_ok = 0
    retrieval_ok_answer_bad = []
    answer_lucky_without_source = []
    for c in cases:
        exp_src = c["expected_source_id"]
        r_ok = exp_src in (c.get("retrieved_source_ids") or [])
        c_ok = c.get("cited_source_id") == exp_src
        a_ok = c.get("answer_correct") is True
        if r_ok:
            retrieval_ok += 1
        if c_ok:
            citation_ok += 1
        if a_ok:
            answer_ok += 1
        if r_ok and not a_ok:
            retrieval_ok_answer_bad.append(c["case_id"])
        if a_ok and not (r_ok and c_ok):
            answer_lucky_without_source.append(c["case_id"])
    return {
        "total": total,
        "retrieval_pass_rate": round(retrieval_ok / total, 4) if total else 0.0,
        "citation_alignment_rate": round(citation_ok / total, 4) if total else 0.0,
        "answer_pass_rate": round(answer_ok / total, 4) if total else 0.0,
        "retrieval_ok_answer_bad": retrieval_ok_answer_bad,
        "answer_lucky_without_source": answer_lucky_without_source,
        "fully_grounded": total > 0 and retrieval_ok == total and citation_ok == total and answer_ok == total,
    }


def verify_restore_roundtrip(package_dir: Path, manifest: dict, *, actor: str = "preservation-verifier") -> dict:
    """PREMIS-style digital preservation restore & integrity check."""
    from datetime import UTC, datetime
    root = Path(package_dir)
    verified_files = []
    unavailable_files = []
    missing_files = []
    hash_mismatches = []
    known_ids = set()
    for entry in manifest.get("files", []):
        fid = entry["id"]
        status = entry.get("status", "present")
        if status in ("unavailable", "omitted_under_policy"):
            if entry.get("reason"):
                unavailable_files.append(fid)
                known_ids.add(fid)
            else:
                missing_files.append(fid)
            continue
        target = root / entry["rel_path"]
        if not target.is_file():
            missing_files.append(fid)
            continue
        actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_sha != entry["sha256"]:
            hash_mismatches.append({"id": fid, "expected": entry["sha256"], "actual": actual_sha})
            continue
        verified_files.append(fid)
        known_ids.add(fid)
    broken_links = []
    for link in manifest.get("links", []):
        if link["from_id"] not in known_ids or link["to_id"] not in known_ids:
            broken_links.append(link)
    ok = not missing_files and not hash_mismatches and not broken_links
    return {
        "event_type": "restore_verification",
        "timestamp": datetime.now(UTC).isoformat(),
        "actor": actor,
        "package": str(root),
        "outcome": "pass" if ok else "fail",
        "verified_files": verified_files,
        "unavailable_files": unavailable_files,
        "missing_files": missing_files,
        "hash_mismatches": hash_mismatches,
        "broken_links": broken_links,
    }
