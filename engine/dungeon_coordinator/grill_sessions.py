"""Persisted, model-first Grill Me sessions wired to Pathfinder downstream runs."""
from __future__ import annotations

from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
import re
import threading
import uuid

from .doctor_sessions import digest
from .models import route_inference_enabled
from .pathfinder_original_skill import (
    original_skill_binding, run_original_skill, validate_original_skill_inputs,
)

_SESSION = re.compile(r"grl_[0-9a-f]{12}")
_AUTHORITIES = ("evidence", "delegated", "owner")


def _text(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value.encode("utf-8")) <= limit


def _validate_questions(questions):
    if not isinstance(questions, list) or not 1 <= len(questions) <= 24:
        raise ValueError("Supply a reviewed plan with 1-24 questions")
    by_id = {}
    for row in questions:
        if not isinstance(row, dict) or not {"id", "question", "authority", "depends_on"} <= row.keys():
            raise ValueError("A question needs an ID, wording, authority and prerequisites")
        qid, authority, deps = row["id"], row["authority"], row["depends_on"]
        if not _text(qid, 64) or qid in by_id or not _text(row["question"], 500):
            raise ValueError("Question IDs and wording must be unique and bounded")
        if not isinstance(deps, list) or any(not _text(dep, 64) for dep in deps):
            raise ValueError("Dependencies must name declared questions")
        if authority not in _AUTHORITIES:
            raise ValueError("Question authority must be evidence, delegated, or owner")
        allowed = row.get("sources" if authority == "evidence" else "options")
        if (
            not isinstance(allowed, list)
            or not 1 <= len(allowed) <= 12
            or any(not _text(item, 240) for item in allowed)
            or len(set(allowed)) != len(allowed)
        ):
            raise ValueError("Every question needs reviewed evidence sources or allowed answers")
        if "when" in row:
            cond = row["when"]
            if (
                not isinstance(cond, dict)
                or set(cond) != {"question_id", "equals"}
                or cond["question_id"] not in deps
                or not _text(cond["equals"], 500)
            ):
                raise ValueError("A condition must compare a direct prerequisite's settled answer")
        by_id[qid] = deepcopy(row)
    graph = {qid: row["depends_on"] for qid, row in by_id.items()}
    if set().union(*graph.values()) - by_id.keys():
        raise ValueError("Question references an unknown prerequisite")
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError:
        raise ValueError("Question plan has a dependency cycle") from None
    return by_id, order


def _validate_evidence(evidence):
    if not isinstance(evidence, dict) or any(
        not _text(key, 64)
        or not isinstance(rec, dict)
        or set(rec) != {"source", "value"}
        or not _text(rec["source"], 500)
        or not _text(rec["value"], 1000)
        for key, rec in evidence.items()
    ):
        raise ValueError("Evidence must map bounded IDs to a trusted source and value")
    return deepcopy(evidence)


def _validate_owner_answers(by_id, order, answers):
    if not isinstance(answers, dict):
        raise ValueError("Owner answers must be a mapping of question IDs to chosen options")
    owner_deps = {}
    for qid in order:
        parents = by_id[qid]["depends_on"]
        owner_deps[qid] = {p for p in parents if by_id[p]["authority"] == "owner"}
        owner_deps[qid].update(*(owner_deps[p] for p in parents))
    for qid, answer in answers.items():
        if qid not in by_id or by_id[qid]["authority"] != "owner" or answer not in by_id[qid]["options"]:
            raise ValueError("An owner answer must match an owner question and its allowed options")
        if owner_deps[qid] - answers.keys():
            raise ValueError("Owner answer was submitted before its prerequisites")


_CHALLENGE_VERDICTS = ("fits_evidence", "unresolved_dependency", "does_not_fit_evidence", "unsure")
_CHALLENGE_PAGE = (
    "Check the proposed answer against the question and its prerequisites. First write problem: the open "
    "dependency or the mismatch you found, or \"none found\". Then challenge_verdict, one label: "
    "fits_evidence = the question's own words support the proposal and nothing it depends on is open; "
    "unresolved_dependency = it depends on something not settled yet; does_not_fit_evidence = the question's "
    "words point to another option; unsure = you cannot tell. Example, another subject: question \"The printer "
    "only takes A4. Which paper size?\" proposal A4 -> {\"problem\": \"none found\", \"challenge_verdict\": "
    "\"fits_evidence\"}; proposal Letter -> {\"problem\": \"the printer only takes A4\", \"challenge_verdict\": "
    "\"does_not_fit_evidence\"}; question \"Which paper size for the printer we have not chosen yet?\" proposal "
    "A4 -> {\"problem\": \"the printer is not chosen\", \"challenge_verdict\": \"unresolved_dependency\"}; "
    "a question you cannot judge -> {\"problem\": \"cannot tell from the question\", \"challenge_verdict\": \"unsure\"}."
)

def _schema_for(phase, packet):
    if phase == "answer" and "evidence" in packet:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["answer", "source"],
            "properties": {
                "answer": {"type": "string"},
                "source": {"type": "string", "enum": sorted(packet["evidence"])},
            },
        }
    if phase == "challenge":
        # One label per reason, the reason written first (owner's room-page lessons, 29 Nov). Only
        # "fits_evidence" settles a delegated question; every other answer holds it for the owner.
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["problem", "challenge_verdict"],
            "properties": {"problem": {"type": "string"},
                           "challenge_verdict": {"type": "string", "enum": list(_CHALLENGE_VERDICTS)}},
        }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer", "reason"],
        "properties": {
            "answer": {"type": "string", "enum": list(packet["options"])},
            "reason": {"type": "string"},
        },
    }


def _suggested(response, options):
    if set(response) != {"answer", "reason"} or response["answer"] not in options or not _text(response["reason"], 600):
        return None
    return response["answer"]


def _fact(response, records):
    if set(response) != {"answer", "source"} or not isinstance(response["source"], str):
        return None
    record = records.get(response["source"])
    if record is None or response["answer"] != record["value"]:
        return None
    return {"answer": record["value"], "authority": "record", "source": record["source"]}


def _ask_model(models, alias, phase, packet):
    schema = _schema_for(phase, packet)
    prompt = json.dumps({"role": "grill_me", "phase": phase, "packet": packet}, ensure_ascii=False)
    try:
        ev = models.generate(alias, "room-reviewer", prompt, response_schema=schema)
        raw = json.loads(str(ev.get("text") or "{}"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError, RuntimeError, TypeError):
        return {}


def _settle_question(question, packet, evidence, owner_answers, existing_asks, models, alias):
    qid, authority = question["id"], question["authority"]
    if authority == "evidence":
        records = {ref: evidence[ref] for ref in question["sources"] if ref in evidence}
        if not records:
            return None, "Need verified evidence."
        res = _fact(_ask_model(models, alias, "answer", {**packet, "evidence": records}), records)
        return (res, None) if res is not None else (None, "Need verified evidence.")
    if authority == "delegated":
        proposal = _ask_model(models, alias, "answer", {**packet, "options": question["options"]})
        choice = _suggested(proposal, question["options"])
        if choice is None:
            return None, "Delegated choice needs review."
        review = _ask_model(models, alias, "challenge", {
            **packet, "options": question["options"], "proposal": proposal,
            "instruction": _CHALLENGE_PAGE,
        })
        if (set(review) == {"problem", "challenge_verdict"} and review["challenge_verdict"] == "fits_evidence"
                and _text(review["problem"], 600)):
            return {"answer": choice, "authority": "delegated_model",
                    "reason": proposal["reason"], "challenge": review["problem"]}, None
        return None, "Delegated choice needs review."
    if qid in owner_answers:
        return {"answer": owner_answers[qid], "authority": "owner"}, None
    if qid in existing_asks:
        return ("ASK", existing_asks[qid]), None
    options = list(question["options"])
    rec = _ask_model(models, alias, "recommend", {
        **packet, "options": options,
        "instruction": "Recommend an option for the owner. Only the owner can decide.",
    })
    return ("ASK", {"id": qid, "question": question["question"], "options": options,
                    "recommendation": _suggested(rec, options)}), None


def _advance_frontier(record, models):
    by_id, order = _validate_questions(record["questions"])
    evidence = record["evidence"]
    owner_answers = record["owner_answers"]
    _validate_owner_answers(by_id, order, owner_answers)
    alias = record["model_alias"]
    settled = deepcopy(record.get("settled") or {})
    existing_asks = {row["id"]: deepcopy(row) for row in record.get("questions_for_owner") or []}
    held, skipped, asks = {}, {}, []
    for qid in order:
        if qid in settled:
            continue
        question = by_id[qid]
        deps = question["depends_on"]
        if any(dep in skipped for dep in deps):
            skipped[qid] = "A prerequisite was skipped."
            continue
        if set(deps) - settled.keys():
            continue
        cond = question.get("when")
        if cond and settled[cond["question_id"]]["answer"] != cond["equals"]:
            skipped[qid] = "The prerequisite answer does not activate this question."
            continue
        packet = {"id": qid, "question": question["question"],
                  "prerequisites": {dep: settled[dep]["answer"] for dep in deps}}
        outcome, hold_reason = _settle_question(
            question, packet, evidence, owner_answers, existing_asks, models, alias
        )
        if hold_reason is not None:
            held[qid] = hold_reason
        elif isinstance(outcome, tuple) and outcome[0] == "ASK":
            asks.append(outcome[1])
        else:
            settled[qid] = outcome
    state = ("WAITING_FOR_OWNER" if asks else
             "HELD_FOR_EVIDENCE_OR_REVIEW" if held else
             "NEEDS_FINAL_CONFIRMATION")
    record.update(state=state, settled=settled, held=held, skipped=skipped,
                  questions_for_owner=asks, can_act=False)
    return record


def _build_approved_brief(record):
    lines = []
    base = record.get("base_brief") or ""
    if base.strip():
        lines.append(base.strip())
    lines.append("\n## Approved Grill Me Decisions")
    for qid, item in record["settled"].items():
        lines.append(f"- {qid}: {item['answer']} (authority: {item['authority']})")
    for qid, reason in record["skipped"].items():
        lines.append(f"- {qid}: SKIPPED ({reason})")
    return "\n".join(lines).strip() + "\n"


def _chat_brief_path(binding):
    unpinned = [path for path, pin in binding["inputs"].items() if pin is None]
    return unpinned[0] if len(unpinned) == 1 else None


class GrillSessions:
    """Persisted custody for model-first Grill Me interviews and downstream runs."""

    def __init__(self, service):
        self.service = service
        self.root = service.root / "grill-sessions"
        (self.root / "history").mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def _read(self, session_id):
        if not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
            raise ValueError("Invalid grill session ID")
        path = self.root / (session_id + ".json")
        if not path.is_file():
            raise KeyError("Unknown grill session")
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, record):
        record["revision"] = int(record.get("revision", 0)) + 1
        snap = self.root / "history" / (digest(record) + ".json")
        if not snap.exists():
            snap.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        path = self.root / (record["session_id"] + ".json")
        temp = path.with_suffix(".new")
        temp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
        return deepcopy(record)

    def _require_model_alias(self, alias):
        chosen = alias or self.service.config.get("designer_model", "local-reviewer")
        route = self.service.config.get("models", {}).get(chosen)
        if not isinstance(route, dict) or not route_inference_enabled(route):
            raise ValueError("Grill Me requires an enabled configured model alias")
        return chosen

    def get(self, session_id):
        with self.lock:
            return deepcopy(self._read(session_id))

    def chat_modules(self):
        registry = self.service.config.get("pathfinder_original_skills")
        modules = []
        for name in sorted(registry if isinstance(registry, dict) else {}):
            try:
                binding = original_skill_binding(self.service.config, name)
            except (KeyError, TypeError, ValueError):
                continue
            modules.append({
                "id": name,
                "inputs": [{"path": path, "pinned": pin is not None}
                           for path, pin in binding["inputs"].items()],
                "brief_input_path": _chat_brief_path(binding),
            })
        try:
            self._require_model_alias(None)
        except ValueError as exc:
            return {"modules": modules, "hold": str(exc)}
        return {"modules": modules, "hold": None}

    def start_chat(self, *, task, module, inputs=None):
        if not _text(task, 16384):
            raise ValueError("Describe the task in at most 16 KiB of UTF-8 text")
        if inputs is not None and not isinstance(inputs, dict):
            raise ValueError("Supply module inputs as a mapping of paths to text")
        binding = original_skill_binding(self.service.config, module)
        base_inputs = {} if inputs is None else inputs
        brief_path = _chat_brief_path(binding)
        checked = dict(base_inputs)
        questions = []
        if brief_path:
            if brief_path in checked:
                raise ValueError("The approved brief supplies this module input")
            checked[brief_path] = task
            questions.append({
                "id": "result_detail", "question": "How much detail should the result include?",
                "authority": "owner", "depends_on": [],
                "options": ["Concise summary", "Detailed result"],
            })
        validate_original_skill_inputs(binding, checked)
        if questions:
            return self.start(questions=questions, downstream_skill=module, base_brief=task,
                              base_inputs=base_inputs, brief_input_path=brief_path)
        with self.lock:
            return self._start([], {}, {}, None, module, task, base_inputs, None)

    def start(self, *, questions, evidence=None, owner_answers=None, model_alias=None,
              downstream_skill=None, base_brief="", base_inputs=None, brief_input_path=None):
        with self.lock:
            by_id, order = _validate_questions(questions)
            clean_evidence = _validate_evidence(evidence or {})
            clean_owner = deepcopy(owner_answers or {})
            _validate_owner_answers(by_id, order, clean_owner)
            return self._start(questions, clean_evidence, clean_owner, model_alias, downstream_skill,
                               base_brief, base_inputs, brief_input_path)

    def _start(self, questions, evidence, owner_answers, model_alias, downstream_skill,
               base_brief, base_inputs, brief_input_path):
        alias = self._require_model_alias(model_alias)
        record = {
            "session_id": "grl_" + uuid.uuid4().hex[:12],
            "revision": 0,
            "model_alias": alias,
            "questions": deepcopy(questions),
            "evidence": evidence,
            "owner_answers": owner_answers,
            "settled": {},
            "held": {},
            "skipped": {},
            "questions_for_owner": [],
            "state": "NEEDS_FINAL_CONFIRMATION",
            "can_act": False,
            "downstream_skill": downstream_skill,
            "base_brief": str(base_brief or ""),
            "base_inputs": deepcopy(base_inputs or {}),
            "brief_input_path": brief_input_path,
            "approved_brief": None,
            "approved_brief_sha256": None,
            "downstream_run": None,
        }
        if questions:
            _advance_frontier(record, self.service.models)
        return self._write(record)

    def answer(self, *, session_id, answers):
        with self.lock:
            record = self._read(session_id)
            if record["state"] in ("APPROVED", "COMPLETED"):
                raise ValueError("Grill session is already approved or completed")
            if not isinstance(answers, dict) or not answers:
                raise ValueError("Supply at least one owner answer")
            merged = {**record["owner_answers"], **answers}
            by_id, order = _validate_questions(record["questions"])
            _validate_owner_answers(by_id, order, merged)
            record["owner_answers"] = merged
            _advance_frontier(record, self.service.models)
            return self._write(record)

    def confirm(self, *, session_id, approved=True):
        with self.lock:
            record = self._read(session_id)
            if record["state"] != "NEEDS_FINAL_CONFIRMATION":
                raise ValueError("Final confirmation requires all questions to be settled")
            if approved is not True:
                record["state"] = "REJECTED"
                record["can_act"] = False
                return self._write(record)
            brief = _build_approved_brief(record)
            record["approved_brief"] = brief
            record["approved_brief_sha256"] = hashlib.sha256(brief.encode("utf-8")).hexdigest()
            record["state"] = "APPROVED"
            record["can_act"] = True
            return self._write(record)

    def run_downstream(self, *, session_id, inputs=None):
        with self.lock:
            record = self._read(session_id)
            if record["state"] != "APPROVED" or record.get("can_act") is not True:
                raise ValueError("Downstream execution requires an approved Grill Me session")
            skill = record.get("downstream_skill")
            if not isinstance(skill, str) or not skill.strip():
                raise ValueError("No downstream Pathfinder skill is bound to this Grill Me session")
            run_inputs = deepcopy(record.get("base_inputs") or {})
            brief_path = record.get("brief_input_path")
            if brief_path and brief_path not in run_inputs:
                run_inputs[brief_path] = record["approved_brief"]
            if inputs:
                run_inputs.update(inputs)
            result = run_original_skill(self.service.pathfinder, {
                "original_skill": skill, "inputs": run_inputs,
            })
            record["downstream_run"] = {
                "run_id": result.get("run_id"),
                "status": result.get("status"),
                "path": result.get("path"),
                "artifacts_url": result.get("artifacts_url"),
                "last_error": result.get("last_error"),
            }
            record["state"] = "COMPLETED" if result.get("status") == "cleared" else "DOWNSTREAM_HELD"
            saved = self._write(record)
            return {"session": saved, "run": result}
