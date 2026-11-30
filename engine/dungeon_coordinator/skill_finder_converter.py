"""Find & Convert Skills meta-module: local skill discovery + Gate-Pack-backed conversion blueprint."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .gate_packs import boundary_safety, build, evidence_grounded, release_authority, structured_graph

FIND_CONVERT_INTAKE_FIELDS = [
    {
        "id": "search_scope",
        "type": "enum",
        "label": "Discovery scope",
        "description": "Where skill-scout searches before proposing a candidate to convert.",
        "required": True,
        "default": "local-first-then-public",
        "choices": ["local-first-then-public", "local-only", "public-first"],
    },
    {
        "id": "gate_strictness",
        "type": "enum",
        "label": "Gate pack strictness",
        "description": "Controls whether generated room maps require zero module_distill gaps and Goldfish review.",
        "required": True,
        "default": "strict-zero-gaps",
        "choices": ["standard-packs", "strict-zero-gaps", "redteam-hardened"],
    },
    {
        "id": "extra_keywords",
        "type": "string",
        "label": "Optional extra search keywords",
        "description": "Optional comma-separated synonyms for skill discovery.",
        "required": False,
        "max_bytes": 300,
    },
]

_RISK_PATTERNS = {
    "shell_exec": re.compile(r"\b(bash|subprocess|sh\b|rm\s+-rf|curl\s+.*\|\s*sh)\b", re.IGNORECASE),
    "network_call": re.compile(r"\b(https?://|requests\.|urllib|fetch\(|playwright|firecrawl)\b", re.IGNORECASE),
    "credential_ref": re.compile(r"\b(api[_-]?key|token|password|secret|oauth)\b", re.IGNORECASE),
}

FIND_CONVERT_SKILL_MD = """---
name: find-and-convert-skill
disable-model-invocation: true
---
# Find and Convert Skill

## 1. Scout Candidates
Copy the reviewed candidate from in/discovery-bundle.json with its exact skill_path and sha256; never install.

## 2. Vet Security
Inspect the complete pinned source at in/selected-skill.md and the discovered risk flags; never install or run tools.

## 3. Map Rooms
Map the complete selected source into an acyclic graph with id, depends_on, outputs, gate_pack, and source_section.

## 4. Qualify Candidate
Emit final conversion blueprint with zero_distill_gaps=true, owner_approval_required=true, auto_deployed=false.
"""


# The module text for the script-first build (line_store=True): one section per room, one sentence each.
# The engine pins every room to a section of this text and hands the room that section as an input. Fog of
# war (owner, 2026-11-28: "the page states only this room's job. Nothing about other rooms, the level, or
# what happens next"): each section says only what its own room does. Found 2026-11-28: with the old text
# above, the picker and both judges were handed section 3, which describes a different and larger job
# ("map the complete selected source into an acyclic graph with id, depends_on, outputs, gate_pack").
# The headings carry no numbers: "4. Pick" would tell a room there are three jobs before it.
FIND_CONVERT_LINES_SKILL_MD = """---
name: find-and-convert-skill-lines
disable-model-invocation: true
---
# Find and Convert Skill, one small job per room

## Scout
Copy the candidate whose hash matches the pinned text.

## Vet
List the risk flags found by fixed patterns.

## Index
Cut the text into numbered sentences.

## Pick
Pick the sentences that tell the reader to do, check or produce something. Answer none when there are none.

## Kit
Cut out the picked sentences, each with the line that introduces it.

## Review
For each sentence answer one question: does it tell the reader to do, check or produce something?

## Count
Count the answers. Judge nothing.

## Blueprint
Build the blueprint from the picked sentences. Never deployed.
"""


def _parse_frontmatter(text: str) -> tuple[str, str]:
    name, desc = "", ""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            fm = parts[1]
            m_name = re.search(r"^name:\s*(.+)$", fm, re.MULTILINE)
            m_desc = re.search(r"^description:\s*(.+)$", fm, re.MULTILINE)
            if m_name:
                name = m_name.group(1).strip().strip("\"'")
            if m_desc:
                desc = m_desc.group(1).strip().strip("\"'")
    return name, desc


def discover_local_skills(query: str, roots: list[str | Path], *, limit: int = 8) -> list[dict]:
    """Read-only local SKILL.md discovery with exact SHA-256 pinning and static risk flags."""
    terms = [t.lower() for t in re.findall(r"[a-z0-9_-]{2,}", query)]
    if not terms:
        raise ValueError("Supply a non-empty discovery query")
    results = []
    seen_hashes = set()
    for root in roots:
        base = Path(root)
        if not base.is_dir():
            continue
        for skill_file in sorted(base.rglob("SKILL.md")):
            try:
                raw = skill_file.read_bytes()
                text = raw.decode("utf-8", errors="replace")
            except OSError:
                continue
            digest = hashlib.sha256(raw).hexdigest()
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            name, desc = _parse_frontmatter(text)
            skill_name = name or skill_file.parent.name
            haystack = f"{skill_name} {desc}".lower()
            score = sum(3 for t in terms if t in skill_name.lower()) + sum(1 for t in terms if t in haystack)
            if score <= 0:
                continue
            risks = sorted(label for label, pat in _RISK_PATTERNS.items() if pat.search(text))
            results.append({
                "name": skill_name,
                "description": desc[:240],
                "skill_path": str(skill_file),
                "sha256": digest,
                "score": score,
                "risk_flags": risks,
                "source_excerpt": text[:900],
                "installed_candidate": False,
            })
    results.sort(key=lambda r: (-r["score"], r["name"]))
    return results[: max(1, min(limit, 20))]


def _target_identity(selected_candidate):
    fields = ("name", "skill_path", "sha256")
    if not isinstance(selected_candidate, dict) or any(
        not isinstance(selected_candidate.get(key), str) or not selected_candidate[key].strip()
        for key in fields
    ):
        raise ValueError("Choose a discovered skill with a reviewed name, path, and SHA-256")
    if not re.fullmatch(r"[a-f0-9]{64}", selected_candidate["sha256"]):
        raise ValueError("The selected skill requires an exact SHA-256")
    return {key: selected_candidate[key] for key in fields}


def build_find_and_convert_binding(library_id: str, source_sha256: str, *,
                                   selected_candidate: dict, goldfish: bool = True,
                                   line_store: bool = False, reviewer=None) -> dict:
    """Bind conversion to the owner-selected candidate and its complete UTF-8 source."""
    selection = _target_identity(selected_candidate)
    selected_source = "in/selected-skill.md"
    source_pin = selection["sha256"]
    sc_chk, sc_con = evidence_grounded(
        "out/candidates.json", input_path="in/discovery-bundle.json",
        array_key="candidates", value_key="sha256",
        invariants={"installed_candidate": False, "candidates": [selection]},
    )
    vt_chk, vt_con = boundary_safety(
        "out/security-vet.json",
        invariants={"selected_skill": selection["name"], "auto_installed": False, "unvetted_shell_allowed": False},
        required_keys=["risk_flags"],
    )
    vt_con.append({"id": "risk-flags-array", "check": {
        "path": "out/security-vet.json", "kind": "json_type_map", "expected": {"risk_flags": "array"},
    }})
    mp_chk, mp_con = structured_graph(
        "out/room-map.json",
        array_key="rooms", id_key="id", refs_key="depends_on",
        item_required_keys=["id", "depends_on", "outputs", "gate_pack", "source_section"],
        item_forbidden_keys=["unapproved_tool"],
        min_items=2, acyclic=True,
    )
    mp_con.append({"id": "pinned-source-sections", "check": {
        "path": "out/room-map.json", "kind": "json_values_in_input",
        "expected": {"input": selected_source, "array_key": "rooms", "value_key": "source_section"},
    }})
    ql_chk, ql_con = release_authority(
        "out/module-blueprint.json",
        invariants={"module_name": selection["name"], "source_sha256": source_pin,
                    "zero_distill_gaps": True, "owner_approval_required": True, "auto_deployed": False},
        required_keys=["rooms", "room_count", "risk_flags"],
        type_map={"rooms": "array", "risk_flags": "array", "room_count": "integer"},
    )
    ql_con.append({"id": "verified-room-map", "check": {
        "path": "out/module-blueprint.json", "kind": "json_counted_array_matches_input",
        "expected": {"input": "out/room-map.json", "array_key": "rooms", "count_key": "room_count"},
    }})
    binding = {
        "library_id": library_id,
        "source_sha256": source_sha256,
        "mission": "Convert one reviewed skill into a source-pinned DungeonOS blueprint for owner approval.",
        "model": "local-worker",
        "planner": "local-reviewer",
        "goldfish_exit_gate": goldfish,
        "goldfish_invariants": [
            "Review coverage against the complete pinned target skill in in/selected-skill.md. The discovery excerpt is a preview.",
            "The blueprint must preserve the vetted room map. Running the target skill, installing it, and deploying the draft are out of scope.",
        ],
        "inputs": {"in/discovery-bundle.json": None, "in/convert-options.json": None, selected_source: source_pin},
        "outputs": ["out/module-blueprint.json"],
        "checks": ql_chk,
        "resources": {},
        "steps": [
            {
                "id": "scout-candidates", "source_heading": "1. Scout Candidates",
                "mission": f"Copy the reviewed candidate matching SHA-256 {source_pin} from in/discovery-bundle.json. "
                           "Write out/candidates.json with candidates containing exactly its name, skill_path, and sha256, "
                           "and installed_candidate=false.",
                "inputs": ["in/discovery-bundle.json", "in/convert-options.json"], "depends_on": [],
                "outputs": ["out/candidates.json"], "checks": sc_chk, "constraints": sc_con,
            },
            {
                "id": "vet-security", "source_heading": "2. Vet Security",
                "mission": "Inspect the complete selected source and its discovery metadata as evidence. "
                           "Write out/security-vet.json with selected_skill, risk_flags (array), "
                           "auto_installed=false, and unvetted_shell_allowed=false.",
                "inputs": [selected_source, "in/discovery-bundle.json", "out/candidates.json"],
                "depends_on": ["scout-candidates"],
                "outputs": ["out/security-vet.json"], "checks": vt_chk, "constraints": vt_con,
            },
            {
                "id": "map-rooms", "source_heading": "3. Map Rooms",
                "mission": "Map the full source at in/selected-skill.md into out/room-map.json. Write rooms as an acyclic "
                           "array of at least two objects with id, depends_on, outputs, gate_pack, and a verbatim "
                           "source_section for each room. Cover the complete procedure. Never include unapproved_tool.",
                "inputs": [selected_source, "out/security-vet.json", "in/convert-options.json"],
                "depends_on": ["vet-security"],
                "outputs": ["out/room-map.json"], "checks": mp_chk, "constraints": mp_con,
            },
            {
                "id": "qualify-candidate", "source_heading": "4. Qualify Candidate",
                "mission": "Join the reviewed source hash, security vet and complete room-map array in "
                           "out/module-blueprint.json. Write module_name, source_sha256, risk_flags, rooms, room_count, "
                           "zero_distill_gaps=true, owner_approval_required=true, and auto_deployed=false.",
                "inputs": [selected_source, "out/candidates.json", "out/security-vet.json", "out/room-map.json"],
                "depends_on": ["map-rooms"],
                "outputs": ["out/module-blueprint.json"], "checks": ql_chk, "constraints": ql_con,
                "goldfish_preflight": goldfish,
            },
        ],
    }
    if line_store:
        # These rooms are built: each has its own page. The section of the module text a room came from is
        # kept in the run's record for checking, not handed to the room on every run.
        binding["source_sections"] = "record"
        # Which room comes next follows from the declared dependencies: a script's job, not a model's.
        binding["room_order"] = "script"
        binding["steps"] = _with_line_store(binding["steps"], selected_source, mp_chk, mp_con,
                                            binding["planner"] if reviewer is None else reviewer)
    return binding


def _with_line_store(steps, selected_source, map_checks, map_constraints, reviewer):
    """Script first: a model room answers one small question; everything else is a script.

    Owner, 2026-11-28: store the text and copy and paste it; the smaller and simpler the room, the faster the
    run and the easier it is to pass the gate; review as small parallel questions by different workers; the
    final reviewer only makes sure the pre-reviews were verified. So:
      scout-candidates   script  copies the candidate whose hash matches the pinned text
      vet-security       script  lists risk flags from fixed patterns
      index-lines        script  cuts the text into numbered sentences
      map-rooms          MODEL   which sentences are steps; "none" when the part has no steps
      review-kit         script  cuts out the picked sentences, each with its lead-in: the judge's whole kit
      review-picks       MODEL   one yes/no per sentence in its kit: is it a step? One judge, or two
                                 (review-picks-a / -b) who do not wait for each other
      check-reviews      script  counts the answers and, with two judges, compares them
      qualify-candidate  script  builds the blueprint: names from the sentences, order, files, counts,
                                 what each room produces and the gate type that goes with it, and one
                                 room per item when a sentence lists several things to check
    The picker does not choose a gate type and no model is asked whether a sentence "asks for one thing":
    both are decided by script from the sentence itself (owner, 2026-11-28: "No room should have a
    checklist. Each item on a checklist should be a room.").
    Text is never retyped and names are never invented: rooms carry sentence ids, a script names each room
    from its sentence, and skill_sections.join_blueprints pastes the sentences.
    """
    by_id = {step["id"]: step for step in steps}
    # Layered lock (owner, 2026-11-28: "If none is the answer it doesn't need to be checked right?"). First
    # layer: the answer is "steps" or "none". "none" clears with an empty list and nothing else is asked;
    # "steps" must prove itself: every pick points at a real sentence id. Headings and code carry no id in
    # the store, so they cannot be picked at all. One pick is allowed: a small part may hold a single step.
    # A whole skill still needs two rooms; join_blueprints enforces that at the join.
    picker = build("layered_answer", "out/picks.json", layers={
        "steps": [
            {"kind": "json_values_in_input",
             "expected": {"input": "out/source-lines.json", "array_key": "picks", "value_key": "source_line"}},
            {"kind": "json_array_item_keys", "expected": {
                "array_key": "picks", "required_keys": ["source_line"],
                "forbidden_keys": ["unapproved_tool"], "min_items": 1}},
        ],
        "none": [{"kind": "json_subset", "expected": {"picks": []}}],
    })
    # The judge's kit: only the picked sentences. A script cuts it, and its gate checks it cut nothing else.
    # Its answer word is "sentences", not "steps": the judge is asked whether each one is a step, and
    # its kit must not answer that for it.
    kit = build("layered_answer", "out/review-lines.json", layers={
        "sentences": [
            {"kind": "json_values_in_input",
             "expected": {"input": "out/picks.json", "array_key": "lines", "value_key": "source_line"}},
            {"kind": "json_array_item_keys",
             "expected": {"array_key": "lines", "required_keys": ["source_line", "text"], "min_items": 1}}],
        "none": [{"kind": "json_subset", "expected": {"lines": []}}],
    })
    # The count of the review answers follows the picker: nothing picked, nothing to count.
    receipt = build("layered_answer", "out/review-receipt.json", layers={
        "counted": [{"kind": "json_values_in_input",
                     "expected": {"input": "out/picks.json", "array_key": "answers", "value_key": "source_line"}}],
        "none": [{"kind": "json_subset", "expected": {"answers": [], "picks": 0}}],
    })
    reviews = _review_rooms("Review", reviewer)
    qualify = by_id["qualify-candidate"]
    own_answer = {"path": "out/module-blueprint.json", "key": "picker_answer"}
    ql_con = [c for c in qualify.get("constraints", []) if c["id"] != "verified-room-map"] + [
        {"id": "blueprint-says-what-was-dropped", "check": {
            "path": "out/module-blueprint.json", "kind": "json_type_map",
            "expected": {"dropped": "array", "unreviewed": "array", "flagged": "array", "unpicked": "array",
                         "reviews_complete": "boolean"}}},
        # every pick the blueprint considered (kept or dropped) is a sentence the picker really picked
        {"id": "considered-are-the-picked-sentences", "when": {**own_answer, "equals": "steps"}, "check": {
            "path": "out/module-blueprint.json", "kind": "json_values_in_input",
            "expected": {"input": "out/picks.json", "array_key": "considered", "value_key": "source_line"}}},
        # a part with no steps makes a blueprint with no rooms, and says so
        {"id": "no-steps-no-rooms", "when": {**own_answer, "equals": "none"}, "check": {
            "path": "out/module-blueprint.json", "kind": "json_subset",
            "expected": {"rooms": [], "room_count": 0, "considered": []}}},
    ]
    return [
        {**by_id["scout-candidates"], "station_id": "convert-scout", "source_heading": "Scout",
         "mission": "Copy the candidate whose SHA-256 matches the pinned text from the discovery bundle.",
         "inputs": ["in/discovery-bundle.json", selected_source]},
        {**by_id["vet-security"], "station_id": "convert-vet", "source_heading": "Vet",
         "mission": "List the risk flags found in the pinned text by fixed patterns. Nothing is installed or run.",
         "inputs": [selected_source, "out/candidates.json"]},
        {"id": "index-lines", "source_heading": "Index", "station_id": "source-line-index",
         "mission": "Cut the selected source into numbered sentences in out/source-lines.json.",
         "inputs": [selected_source], "depends_on": ["vet-security"],
         "outputs": ["out/source-lines.json"],
         # Evidence lock: every stored sentence must appear word for word in the text it was read from.
         "checks": [{"path": "out/source-lines.json", "kind": "json_values_in_input",
                     "expected": {"input": selected_source, "array_key": "lines", "value_key": "text"}}],
         "constraints": [{"id": "line-count-is-a-number", "check": {
             "path": "out/source-lines.json", "kind": "json_type_map",
             "expected": {"line_count": "integer", "lines": "array"}}}]},
        # The page states only this room's job: nothing about what the picks are for or who reads them next.
        {"id": "map-rooms", "source_heading": "Pick",
         "mission": "out/source-lines.json holds one part of a document as lines in order. A line with an "
                    "\"id\" is a sentence you may pick; a line without one (a heading, code) is context. Pick "
                    "the sentences that tell the reader to do, check or produce something, in order; skip "
                    "examples and background. A bullet belongs with the line its \"under\" names (an id, or the "
                    "\"at\" number of a heading): bullets under an instruction count. Write out/picks.json as "
                    "one JSON object. With such sentences: {\"answer\":\"steps\",\"picks\":[{\"source_line\":"
                    "\"<id>\"}]}. With none (only background, examples or a template): {\"answer\":\"none\","
                    "\"picks\":[]}. source_line: the sentence's id copied from the file, never its text; each id "
                    "once. Pick every such sentence, to the last one.",
         "inputs": ["out/source-lines.json"],
         "depends_on": ["index-lines"],
         "outputs": ["out/picks.json"],
         "checks": picker["checks"], "constraints": picker["constraints"]},
        # Fog of war: the judge is handed only the picked sentences, cut out by this script.
        *([{"id": "review-kit", "source_heading": "Kit", "station_id": "convert-review-kit",
            "mission": "Cut out the picked sentences, each with the line that introduces it. Nothing else.",
            "inputs": ["out/picks.json", "out/source-lines.json"], "depends_on": ["map-rooms"],
            "outputs": ["out/review-lines.json"], "checks": kit["checks"], "constraints": kit["constraints"]}]
          if reviews else []),
        # Review, decomposed (owner, 2026-11-28): not one reviewer judging everything, but small yes/no
        # questions per pick, side by side, each answered by a different worker than the one that picked.
        *reviews,
        # "The final reviewer just needs to make sure the prereviews were verified": counting, so a script.
        *([{"id": "check-reviews", "source_heading": "Count",
            "station_id": "convert-review-check" if len(reviews) == 2 else "convert-review-check-1",
            "mission": "Count the yes/no answers: one per picked sentence for every review question. Judges nothing.",
            "inputs": ["out/picks.json", *(room["outputs"][0] for room in reviews)],
            "depends_on": [room["id"] for room in reviews], "outputs": ["out/review-receipt.json"],
            "checks": receipt["checks"],
            "constraints": receipt["constraints"] + [{"id": "receipt-shape", "check": {
                "path": "out/review-receipt.json", "kind": "json_type_map",
                "expected": {"complete": "boolean", "picks": "integer", "answers": "array", "questions": "object"}}}]}]
          if reviews else []),
        # with no review the blueprint is built straight from the picks: nothing is judged, nothing dropped
        {"id": "qualify-candidate", "source_heading": "Blueprint",
         "station_id": "convert-qualify" if reviews else "convert-qualify-0",
         "mission": "Build the blueprint from the picks: room names, order, file names, counts, flags. Never deployed.",
         # the caller's options (in/convert-options.json) say whether rooms come from the picks or the piles
         "inputs": ["in/convert-options.json", "out/picks.json", "out/candidates.json", "out/security-vet.json",
                    "out/source-lines.json", *(["out/review-receipt.json"] if reviews else [])],
         "depends_on": ["check-reviews" if reviews else "map-rooms"], "outputs": ["out/module-blueprint.json"],
         "checks": qualify["checks"], "constraints": ql_con},
    ]


# room, answer key, file, the one question. A review room asks exactly one yes/no per picked sentence.
# Questions that are not here, and why:
#   "does the name fit"      a script names each room from its sentence, so it always fits
#   "asks for one thing"     two careful readers agreed on it only 66% of the time, so no judge can score well;
#                            a sentence that lists several things to check is cut into its items by script
#   "is the gate type right" the picker no longer guesses a gate type; a script reads it off the sentence
_REVIEWS = (
    ("review-picks", "is_step", "out/pick-review.json",
     "does that sentence tell the reader to do, check or produce something? A bullet in a list of things to "
     "do or check is true, also when the list sits directly under a heading. A heading itself, an example, a "
     "template line or background is false."),
)


def _review_rooms(heading, reviewer):
    """One model room per question, or two: "two judges for one result" is a choice, not a rule (owner,
    2026-11-28: "It doesn't always need two judges. I'm saying let's try it").

    `reviewer` is one worker (one judge for every question), {answer key: worker or [judge a, judge b]},
    or False for no review at all ({answer key: []} switches one question off).
    Two judges of a question should be different models on different cards; who really played is read from
    the run record. With one judge a "no" drops the room; with two, only when both say no.
    """
    if isinstance(reviewer, dict) and set(reviewer) - {row[1] for row in _REVIEWS}:
        raise ValueError("Reviewers are named by question: " + ", ".join(row[1] for row in _REVIEWS))
    rooms = []
    for room_id, key, path, question in _REVIEWS:
        who = reviewer.get(key) if isinstance(reviewer, dict) else reviewer
        # none, one or two judges. None (reviewer False, or an empty list for the question): no model
        # decides whether a picked sentence stays. Owner, 2026-11-28: "Why do we care if it's a step? Why do
        # they get to decide?" / "A model can't decide why it's there in a fog of war". Every pick becomes
        # a room; a room with nothing to do answers "none" when it runs.
        if who is False or who is None and isinstance(reviewer, dict):
            continue
        judges = [who] if isinstance(who, str) else list(who) if isinstance(who, (list, tuple)) else None
        if judges == []:
            continue
        if judges is None or len(judges) not in (1, 2) or any(not isinstance(worker, str) or not worker for worker in judges):
            raise ValueError(f"The review question {key} needs no judge, one worker, or two judges")
        for judge, worker in zip(("a", "b"), judges):
            tail = f"-{judge}" if len(judges) == 2 else ""
            out = path.replace(".json", tail + ".json")
            # The gate tests the premise of this one question and nothing else: one answer per sentence,
            # each about a sentence that is in the room's own kit. An empty kit clears on "none".
            # The answer field is "review", not "answer": a judge once copied the word in its input's
            # "answer" field into its own (run conv20, web-crawl part 3).
            gate = build("layered_answer", out, answer_key="review", layers={
                "done": [
                    {"kind": "json_values_in_input",
                     "expected": {"input": "out/review-lines.json", "array_key": "reviews", "value_key": "source_line"}},
                    {"kind": "json_array_item_keys",
                     "expected": {"array_key": "reviews", "required_keys": ["source_line", key], "min_items": 1}}],
                "none": [{"kind": "json_subset", "expected": {"reviews": []}}]})
            # Fog of war: the page does not say where the sentences came from, who chose them or what
            # happens to the answers. The example shows both answers: with only "true" in it, a judge
            # answered true 93 times out of 94 (run conv21).
            rooms.append({
                "id": room_id + tail, "source_heading": heading, "model": worker,
                "mission": "out/review-lines.json lists sentences from one document: \"source_line\" is the "
                           "sentence's id, \"text\" the sentence. \"lead_in\", when present, is the heading or "
                           "sentence the sentence sits under as a bullet: read the two together. For each "
                           "sentence answer ONE question: " + question +
                           " Write " + out + " as one JSON object: {\"review\":\"done\",\"reviews\":[{"
                           "\"source_line\":\"<id>\",\"" + key + "\":true},{\"source_line\":\"<id>\",\"" + key +
                           "\":false}]}. One entry per sentence, same order, ids copied from the file; " + key +
                           " is true or false, nothing else. If the file lists no sentences: "
                           "{\"review\":\"none\",\"reviews\":[]}.",
                "inputs": ["out/review-lines.json"], "depends_on": ["review-kit"],
                "outputs": [out], "checks": gate["checks"], "constraints": gate["constraints"]})
    return rooms
