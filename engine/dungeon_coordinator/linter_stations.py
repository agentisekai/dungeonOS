"""0-token deterministic linter stations for DungeonOS rooms and pre/post-LLM gates."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import hashlib
from itertools import pairwise
import json
from pathlib import Path
import re
from typing import Any

_SKIP_DIRS = frozenset({".git", ".goldfish", "node_modules", "__pycache__", ".venv", "venv"})
_TEXT_EXTS = frozenset({".html", ".htm", ".css", ".js", ".ts", ".jsx", ".tsx", ".json", ".md", ".txt", ".yaml", ".yml", ".py"})

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_or_anthropic_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)


def _iter_files(root: Path, exts: frozenset[str]) -> list[Path]:
    found: list[Path] = []
    for p in sorted(root.rglob("*")):
        if any(part in _SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        if p.is_file() and p.suffix.lower() in exts:
            found.append(p)
    return found


def _document_checklist_findings(rel, text):
    findings = []
    if not re.search(r'<html[^>]+\blang\s*=\s*["\'][A-Za-z0-9-]+["\']', text, flags=re.IGNORECASE):
        findings.append({"file": rel, "rule": "html_lang_attr", "severity": "error", "detail": "Missing lang attribute on <html>"})
    title_m = re.search(r"<title\b[^>]*>(.*?)</title>", text, flags=re.IGNORECASE | re.DOTALL)
    if not title_m or not title_m.group(1).strip():
        findings.append({"file": rel, "rule": "html_title_tag", "severity": "error", "detail": "Missing or empty <title>"})
    if not re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'][^"\']+["\']', text, flags=re.IGNORECASE):
        findings.append({"file": rel, "rule": "html_meta_description", "severity": "error", "detail": "Missing <meta name=\"description\">"})
    headings = [int(h) for h in re.findall(r"<h([1-6])\b", text, flags=re.IGNORECASE)]
    if headings.count(1) > 1:
        findings.append({"file": rel, "rule": "html_single_h1", "severity": "error", "detail": f"Multiple <h1> tags ({headings.count(1)})"})
    for prev_h, cur_h in pairwise(headings):
        if cur_h > prev_h + 1:
            findings.append({"file": rel, "rule": "html_heading_hierarchy", "severity": "error", "detail": f"Skipped heading level h{prev_h} -> h{cur_h}"})
            break
    return findings


def lint_web_ui_station(
    workspace_dir: str | Path,
    *,
    max_important: int = 0,
    max_inline_styles: int = 3,
    require_viewport: bool = True,
    check_frontend_checklist: bool = False,
) -> dict[str, Any]:
    """0-token HTML/CSS anti-slop & structural linter station."""
    root = Path(workspace_dir)
    findings: list[dict[str, Any]] = []
    important_count = 0
    inline_style_count = 0
    missing_alt_count = 0
    duplicate_id_count = 0
    broken_ref_count = 0

    files = _iter_files(root, frozenset({".html", ".htm", ".css"}))
    for path in files:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")

        imp_hits = len(re.findall(r"!\s*important\b", text, flags=re.IGNORECASE))
        important_count += imp_hits
        if imp_hits > 0:
            findings.append({"file": rel, "rule": "css_no_important", "severity": "error", "detail": f"{imp_hits} !important occurrence(s)"})

        if path.suffix.lower() in (".html", ".htm"):
            if require_viewport and re.search(r"<html\b", text, flags=re.IGNORECASE):
                if not re.search(r'<meta[^>]+name=["\']viewport["\']', text, flags=re.IGNORECASE):
                    findings.append({"file": rel, "rule": "html_viewport_meta", "severity": "error", "detail": "Missing <meta name=\"viewport\">"})
            if check_frontend_checklist and re.search(r"<html\b", text, flags=re.IGNORECASE):
                findings.extend(_document_checklist_findings(rel, text))

            ids = re.findall(r'\bid\s*=\s*["\']([^"\']+)["\']', text, flags=re.IGNORECASE)
            seen: set[str] = set()
            for ident in ids:
                if ident in seen:
                    duplicate_id_count += 1
                    findings.append({"file": rel, "rule": "html_duplicate_id", "severity": "error", "detail": f"Duplicate id={ident}"})
                seen.add(ident)

            for img_tag in re.findall(r"<img\b[^>]*>", text, flags=re.IGNORECASE):
                if not re.search(r'\balt\s*=', img_tag, flags=re.IGNORECASE):
                    missing_alt_count += 1
                    findings.append({"file": rel, "rule": "html_img_alt", "severity": "error", "detail": "<img> missing alt attribute"})

            inl = len(re.findall(r'\bstyle\s*=\s*["\']', text, flags=re.IGNORECASE))
            inline_style_count += inl

            for ref in re.findall(r'\b(?:href|src)\s*=\s*["\']([^"\']+)["\']', text, flags=re.IGNORECASE):
                clean = ref.split("#", 1)[0].split("?", 1)[0].strip()
                if not clean or clean.startswith(("http://", "https://", "mailto:", "tel:", "data:", "javascript:", "//")):
                    continue
                target = (root / clean.lstrip("/")) if clean.startswith("/") else (path.parent / clean)
                if not target.exists():
                    broken_ref_count += 1
                    findings.append({"file": rel, "rule": "html_broken_local_ref", "severity": "error", "detail": f"Missing local ref: {clean}"})

    if inline_style_count > max_inline_styles:
        findings.append({
            "file": ".",
            "rule": "html_inline_style_budget",
            "severity": "error",
            "detail": f"{inline_style_count} inline style attributes exceed budget {max_inline_styles}",
        })

    passed = (
        important_count <= max_important
        and inline_style_count <= max_inline_styles
        and missing_alt_count == 0
        and duplicate_id_count == 0
        and broken_ref_count == 0
        and not any(f["rule"] in ("html_viewport_meta", "html_lang_attr", "html_title_tag", "html_meta_description", "html_single_h1", "html_heading_hierarchy") for f in findings)
    )
    return {
        "station_id": "lint_web_ui",
        "tokens_used": 0,
        "frontend_checklist_enabled": check_frontend_checklist,
        "passed": passed,
        "files_scanned": len(files),
        "metrics": {
            "important_count": important_count,
            "inline_style_count": inline_style_count,
            "missing_alt_count": missing_alt_count,
            "duplicate_id_count": duplicate_id_count,
            "broken_ref_count": broken_ref_count,
        },
        "findings": findings,
    }


def lint_redaction_leak_station(
    workspace_dir: str | Path,
    *,
    restricted_tokens: list[str] | tuple[str, ...] = (),
    authorized_paths: list[str] | tuple[str, ...] = (),
    scan_secret_patterns: bool = True,
) -> dict[str, Any]:
    """0-token redaction, NDA boundary, and secret-pattern leak detector."""
    root = Path(workspace_dir)
    auth_set = {p.replace("\\", "/").strip("/") for p in authorized_paths}
    findings: list[dict[str, Any]] = []
    files = _iter_files(root, _TEXT_EXTS)

    for path in files:
        rel = path.relative_to(root).as_posix()
        if any(rel == ap or rel.startswith(ap + "/") for ap in auth_set if ap):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for tok in restricted_tokens:
            if tok and tok in text:
                findings.append({
                    "file": rel,
                    "rule": "restricted_token_leak",
                    "severity": "error",
                    "detail": f"Restricted token matched ({len(tok)} chars, redacted)",
                })
        if scan_secret_patterns:
            for rule_name, pat in _SECRET_PATTERNS:
                if pat.search(text):
                    findings.append({
                        "file": rel,
                        "rule": rule_name,
                        "severity": "error",
                        "detail": f"Credential pattern {rule_name} detected (value redacted)",
                    })

    return {
        "station_id": "lint_redaction_leak",
        "tokens_used": 0,
        "passed": len(findings) == 0,
        "files_scanned": len(files),
        "leak_count": len(findings),
        "findings": findings,
    }


def lint_accounting_reconcile_station(
    ledger_rows: list[dict[str, Any]],
    settlement_rows: list[dict[str, Any]],
    *,
    id_key: str = "tx_id",
    amount_key: str = "amount",
    currency_key: str = "currency",
    approval_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """0-token exact Decimal ledger vs. settlement reconciliation + optional approval binding."""
    from .declarative_gates import canonical_json

    discrepancies: list[dict[str, Any]] = []

    def _index(rows: list[dict[str, Any]], side: str) -> tuple[dict[str, tuple[Decimal, str]], Decimal]:
        idx: dict[str, tuple[Decimal, str]] = {}
        total = Decimal(0)
        for pos, r in enumerate(rows):
            tid = r.get(id_key)
            if not isinstance(tid, str) or not tid.strip():
                discrepancies.append({"side": side, "rule": "missing_id", "detail": f"Row {pos} missing {id_key}"})
                continue
            if tid in idx:
                discrepancies.append({"side": side, "rule": "duplicate_id", "id": tid, "detail": f"Duplicate {id_key}"})
                continue
            raw_amt = r.get(amount_key)
            if isinstance(raw_amt, bool) or raw_amt is None:
                discrepancies.append({"side": side, "rule": "invalid_amount", "id": tid, "detail": "Missing/bool amount"})
                continue
            try:
                amt = Decimal(str(raw_amt))
                if not amt.is_finite():
                    raise InvalidOperation()
            except InvalidOperation:
                discrepancies.append({"side": side, "rule": "invalid_amount", "id": tid, "detail": f"Non-decimal {raw_amt}"})
                continue
            cur = str(r.get(currency_key, "USD")).upper()
            idx[tid] = (amt, cur)
            total += amt
        return idx, total

    l_idx, l_tot = _index(ledger_rows, "ledger")
    s_idx, s_tot = _index(settlement_rows, "settlement")

    for tid in sorted(set(l_idx) | set(s_idx)):
        if tid not in s_idx:
            discrepancies.append({"rule": "missing_in_settlement", "id": tid, "detail": f"Present in ledger ({l_idx[tid][0]}), missing in settlement"})
        elif tid not in l_idx:
            discrepancies.append({"rule": "missing_in_ledger", "id": tid, "detail": f"Present in settlement ({s_idx[tid][0]}), missing in ledger"})
        else:
            l_amt, l_cur = l_idx[tid]
            s_amt, s_cur = s_idx[tid]
            if l_cur != s_cur:
                discrepancies.append({"rule": "currency_mismatch", "id": tid, "detail": f"Ledger {l_cur} != settlement {s_cur}"})
            if l_amt != s_amt:
                discrepancies.append({"rule": "amount_mismatch", "id": tid, "detail": f"Ledger {l_amt} != settlement {s_amt}"})

    approval_ok = True
    if approval_record is not None:
        prep = str(approval_record.get("preparer", "")).strip()
        appr = str(approval_record.get("approver", "")).strip()
        dig = str(approval_record.get("digest", "")).strip()
        payload = approval_record.get("payload")
        if not prep or not appr or prep.casefold() == appr.casefold():
            approval_ok = False
            discrepancies.append({"rule": "separation_of_duties", "detail": "Preparer and approver must be distinct non-empty identities"})
        else:
            expected_dig = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
            if dig != expected_dig:
                approval_ok = False
                discrepancies.append({"rule": "approval_digest_mismatch", "detail": "Payload mutated after approval"})

    return {
        "station_id": "lint_accounting_reconcile",
        "tokens_used": 0,
        "passed": len(discrepancies) == 0 and approval_ok,
        "ledger_total": str(l_tot),
        "settlement_total": str(s_tot),
        "approval_ok": approval_ok,
        "discrepancies": discrepancies,
    }


LINTER_STATIONS: dict[str, dict[str, Any]] = {
    "lint_web_ui": {
        "fn": lint_web_ui_station,
        "stage": "GUARD",
        "description": "0-token HTML/CSS anti-slop, viewport, alt-text, duplicate-ID, and local-ref linter",
    },
    "lint_redaction_leak": {
        "fn": lint_redaction_leak_station,
        "stage": "GUARD",
        "description": "0-token NDA/restricted-token and credential-pattern leak scanner",
    },
    "lint_accounting_reconcile": {
        "fn": lint_accounting_reconcile_station,
        "stage": "GUARD",
        "description": "0-token exact Decimal ledger-vs-settlement reconciler and approval-binding check",
    },
}


def run_linter_station(station_id: str, **kwargs: Any) -> dict[str, Any]:
    if station_id not in LINTER_STATIONS:
        raise ValueError(f"Unknown linter station: {station_id}")
    return LINTER_STATIONS[station_id]["fn"](**kwargs)
