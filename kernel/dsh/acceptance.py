"""Bounded reference-based acceptance, separate from structural gate success.

All specifications, qualification labels and references are controller authority.
They must never be accepted from a worker. Exact-reference checks establish only
that declared reference contract, not general semantic or photographic truth.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from .contracts import ArtifactBlob, validate_safe_rel_path

MAX_CASES = 256
MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
CHECKER_VERSION = "reference-acceptance-v1"


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def checker_digest() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _nonempty(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + " must be a nonempty string")


def validate_policy(policy: dict) -> None:
    if not isinstance(policy, dict):
        raise ValueError("Acceptance policy must be an object")
    if set(policy) != {"request", "scope", "requirements", "checks", "review_reference"}:
        raise ValueError("Acceptance policy has missing or unknown fields")
    _nonempty(policy["request"], "Original request")
    _nonempty(policy["review_reference"], "Requirement review reference")
    if not isinstance(policy["scope"], dict) or not policy["scope"]:
        raise ValueError("Declared supported scope is required")
    for key, value in policy["scope"].items():
        _nonempty(key, "Scope key")
        _nonempty(value, "Scope value")
    requirements = policy["requirements"]
    if not isinstance(requirements, dict) or not requirements:
        raise ValueError("Requirement catalog is required")
    for rid, quote in requirements.items():
        _nonempty(rid, "Requirement ID")
        _nonempty(quote, "Request quote")
        if quote not in policy["request"]:
            raise ValueError("Requirement quote absent from original request: " + rid)
    checks = policy["checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError("Requirement checks are required")
    ids, covered = set(), set()
    for check in checks:
        if not isinstance(check, dict) or set(check) != {"id", "requirement", "kind", "path", "pointer", "expected"}:
            raise ValueError("Check has missing or unknown fields")
        _nonempty(check["id"], "Check ID")
        if check["id"] in ids:
            raise ValueError("Duplicate check ID")
        ids.add(check["id"])
        if check["requirement"] not in requirements:
            raise ValueError("Check refers to unknown requirement")
        covered.add(check["requirement"])
        validate_safe_rel_path(check["path"])
        kind = check["kind"]
        if kind not in ("artifact_sha256", "input_sha256", "json_equals"):
            raise ValueError("Unsupported evidence check: " + str(kind))
        if kind != "json_equals":
            expected = check["expected"]
            expected_hashes = expected if isinstance(expected, list) else [expected]
            if not expected_hashes or any(not isinstance(h, str) or len(h) != 64 or
                                          any(c not in "0123456789abcdef" for c in h)
                                          for h in expected_hashes):
                raise ValueError("SHA-256 evidence must be a lowercase digest or finite digest list")
            if check["pointer"] != "":
                raise ValueError("Digest checks cannot use JSON pointers")
        else:
            pointer = check["pointer"]
            if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
                raise ValueError("JSON pointer must be empty or start with /")
            digest(check["expected"])  # rejects NaN/non-JSON values
    if covered != set(requirements):
        raise ValueError("Uncovered requirements: " + ", ".join(sorted(set(requirements) - covered)))


def _pointer(value: Any, pointer: str) -> Any:
    if not pointer:
        return value
    for part in pointer[1:].split("/"):
        # RFC 6901, including strict rejection of malformed escapes.
        import re
        if re.search(r"~(?![01])", part):
            raise ValueError("Malformed JSON pointer escape")
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not part.isdigit() or (len(part) > 1 and part.startswith("0")):
                raise KeyError(part)
            value = value[int(part)]
        elif isinstance(value, dict):
            value = value[part]
        else:
            raise KeyError(part)
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def evaluate(policy: dict, artifacts: dict[str, bytes], inputs: dict[str, bytes]) -> dict:
    """Evaluate immutable byte snapshots; no code execution or filesystem reads."""
    validate_policy(policy)
    results = []
    for check in policy["checks"]:
        status, reason = "UNKNOWN", "Evidence unavailable"
        data = (inputs if check["kind"] == "input_sha256" else artifacts).get(check["path"])
        if data is not None:
            try:
                if check["kind"] == "json_equals":
                    value = json.loads(data, object_pairs_hook=_unique_object,
                                       parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
                    actual = _pointer(value, check["pointer"])
                    # Canonical JSON preserves distinctions such as true versus 1.
                    passed = digest(actual) == digest(check["expected"])
                else:
                    expected = check["expected"]
                    passed = hashlib.sha256(data).hexdigest() in (expected if isinstance(expected, list) else [expected])
                status = "PASS" if passed else "FAIL"
                reason = "Reference matched" if passed else "Reference mismatch"
            except (ValueError, KeyError, IndexError, TypeError, UnicodeError, RecursionError):
                status, reason = "FAIL", "Malformed or missing referenced value"
        results.append({"check": check["id"], "requirement": check["requirement"],
                        "status": status, "reason": reason})
    requirements = {}
    for rid in policy["requirements"]:
        statuses = {r["status"] for r in results if r["requirement"] == rid}
        requirements[rid] = ("FAIL" if "FAIL" in statuses else
                             "UNKNOWN" if "UNKNOWN" in statuses else "PASS")
    return {"accepted": all(s == "PASS" for s in requirements.values()),
            "requirements": requirements, "checks": results}


def decode_snapshot(encoded: dict) -> dict[str, bytes]:
    if not isinstance(encoded, dict) or len(encoded) > 128:
        raise ValueError("Invalid qualification snapshot")
    snapshot = {}
    for name, data in encoded.items():
        validate_safe_rel_path(name)
        if not isinstance(data, str) or len(data) > MAX_SNAPSHOT_BYTES * 2:
            raise ValueError("Snapshot payload must be bounded base64 text")
        try:
            snapshot[name] = base64.b64decode(data, validate=True)
        except ValueError as exc:
            raise ValueError("Invalid base64 evidence") from exc
    if sum(map(len, snapshot.values())) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot budget exceeded")
    return snapshot


def qualify(policy: dict, bundle: dict) -> dict:
    """Replay attributed labels, requiring positive and per-requirement negative
    cases in both development and heldout splits. The caller owns label truth
    and private heldout custody; this function cannot establish those facts.
    """
    validate_policy(policy)
    if not isinstance(bundle, dict) or set(bundle) != {"policy_sha256", "checker_sha256", "reference", "reviewer", "cases"}:
        raise ValueError("Invalid qualification bundle")
    if bundle["policy_sha256"] != digest(policy) or bundle["checker_sha256"] != checker_digest():
        raise ValueError("Qualification policy/checker version mismatch")
    _nonempty(bundle["reference"], "Independent reference provenance")
    _nonempty(bundle["reviewer"], "Reference reviewer identity")
    cases = bundle["cases"]
    if not isinstance(cases, list) or not cases or len(cases) > MAX_CASES:
        raise ValueError("Qualification cases missing or excessive")
    coverage = {split: set() for split in ("development", "heldout")}
    positives = set()
    seen_ids, snapshots = set(), {}
    outcomes = []
    total_bytes = 0
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"id", "split", "artifacts", "inputs", "failed_requirements"}:
            raise ValueError("Invalid labelled case")
        _nonempty(case["id"], "Case ID")
        split = case["split"]
        if case["id"] in seen_ids or split not in coverage:
            raise ValueError("Duplicate case or invalid split")
        seen_ids.add(case["id"])
        outputs, inputs = decode_snapshot(case["artifacts"]), decode_snapshot(case["inputs"])
        total_bytes += sum(map(len, outputs.values())) + sum(map(len, inputs.values()))
        if total_bytes > MAX_SNAPSHOT_BYTES:
            raise ValueError("Qualification corpus budget exceeded")
        snapshot_id = digest({"artifacts": {n: hashlib.sha256(b).hexdigest() for n, b in outputs.items()},
                              "inputs": {n: hashlib.sha256(b).hexdigest() for n, b in inputs.items()}})
        if snapshot_id in snapshots:
            raise ValueError("Duplicate qualification evidence, including across splits")
        snapshots[snapshot_id] = split
        labels = case["failed_requirements"]
        if not isinstance(labels, list) or len(set(labels)) != len(labels) or not set(labels) <= set(policy["requirements"]):
            raise ValueError("Invalid requirement labels")
        result = evaluate(policy, outputs, inputs)
        failed = {rid for rid, status in result["requirements"].items() if status != "PASS"}
        if failed != set(labels):
            raise ValueError("Independent label disagreement: " + case["id"])
        if not failed:
            positives.add(split)
        coverage[split].update(failed)
        outcomes.append({"id": case["id"], "split": split, "requirements": result["requirements"]})
    for split, covered in coverage.items():
        if split not in positives or covered != set(policy["requirements"]):
            raise ValueError("Incomplete positive/adversarial coverage: " + split)
    return {"qualified": True, "policy_sha256": digest(policy), "checker_sha256": checker_digest(),
            "corpus_sha256": digest(bundle), "reference": bundle["reference"],
            "reviewer": bundle["reviewer"], "scope": policy["scope"], "outcomes": outcomes}


def accept_snapshot(policy: dict, bundle: dict, artifacts: list[ArtifactBlob],
                    inputs: list[ArtifactBlob], *, manifest_sha256: str,
                    attempt_id: str, dispatch_id: str) -> dict:
    """Controller receipt over the exact bytes to be returned/promoted."""
    qualification = qualify(policy, bundle)
    checked_outputs = {c["path"] for c in policy["checks"] if c["kind"] != "input_sha256"}
    if {b.rel_path for b in artifacts} != checked_outputs:
        raise ValueError("Every promoted artifact must have acceptance evidence")
    for blobs in (artifacts, inputs):
        if len({b.rel_path for b in blobs}) != len(blobs):
            raise ValueError("Duplicate artifact identity")
    result = evaluate(policy, {b.rel_path: b.decode_bytes() for b in artifacts},
                      {b.rel_path: b.decode_bytes() for b in inputs})
    return {"version": CHECKER_VERSION, "attempt_id": attempt_id, "dispatch_id": dispatch_id,
            "manifest_sha256": manifest_sha256, "qualification": qualification,
            "artifact_hashes": {b.rel_path: b.sha256 for b in artifacts}, **result}


def verify_receipt(receipt: dict | None, policy: dict, bundle: dict, artifacts: list[ArtifactBlob],
                   inputs: list[ArtifactBlob], *, manifest_sha256: str, dispatch_id: str) -> None:
    """Recompute at promotion; a worker-supplied PASS or stale receipt is insufficient."""
    if not receipt or not isinstance(receipt.get("attempt_id"), str) or not receipt["attempt_id"]:
        raise ValueError("Acceptance receipt missing")
    expected = accept_snapshot(policy, bundle, artifacts, inputs, manifest_sha256=manifest_sha256,
                               attempt_id=receipt["attempt_id"], dispatch_id=dispatch_id)
    if digest(receipt) != digest(expected) or not expected["accepted"]:
        raise ValueError("Acceptance receipt or promoted bytes do not match")


def main(argv=None) -> int:
    import argparse
    import sys
    parser = argparse.ArgumentParser(prog="dos acceptance")
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("qualify", help="Replay a controller-owned policy and labelled corpus")
    command.add_argument("contract", type=Path, help="RoomContract JSON with acceptance and qualification")
    args = parser.parse_args(argv)
    try:
        from .contracts import RoomContract
        contract = RoomContract.from_dict(json.loads(args.contract.read_text()))
        if contract.acceptance is None:
            raise ValueError("Structural-only contracts cannot qualify substantive acceptance")
        report = qualify(contract.acceptance, contract.qualification)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({"qualified": False, "error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
