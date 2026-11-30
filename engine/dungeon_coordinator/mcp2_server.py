"""DungeonOS MCP 2.0: one stdio MCP server for building, converting, gating and running dungeons.

Combines the coordinator MCP (run/results) and the older kernel MCP (dsh-mcp) behind one name.

Rules this server keeps:
- Anything that changes a board, module or run goes through the coordinator HTTP API only, so the
  coordinator's own admission and gates stay the authority. No file writes into the coordinator.
- Before every change it appends an audit record, and before every board change it saves a copy of
  the current board (non-destructive; nothing is deleted).
- Gate selection runs the coordinator's own declarative gate code locally (pure checks, temp folder).
- Kernel tools (dsh-mcp) are proxied unchanged under a ``kernel_`` prefix when ``--kernel-cmd`` is given.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import threading
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from . import declarative_gates as gates
from .mcp_server import MCPHold, _NoRedirect, _validate

SERVER_NAME = 'dungeon-os'
SERVER_VERSION = '2.0.0'
PROTOCOLS = ('2025-06-18', '2025-03-26', '2024-11-05')
_BODY_LIMIT = 4 * 1024 * 1024
_REPLY_LIMIT = 8 * 1024 * 1024
_ID = re.compile(r'[A-Za-z0-9_.:-]{1,200}\Z')

ANY = {}


def obj(properties=None, required=(), extra=False):
    return {'type': 'object', 'properties': properties or {}, 'required': list(required),
            'additionalProperties': ANY if extra else False}


def text(limit=16384):
    return {'type': 'string', 'minLength': 1, 'maxLength': limit}


def opt_text(limit=16384):
    return {'type': 'string', 'minLength': 0, 'maxLength': limit}


ID = text(200)
FLAG = {'type': 'boolean'}
LIST = {'type': 'array', 'maxItems': 256, 'items': ANY}
PAYLOAD = obj(extra=True)

MODULE_BUILDER_OPS = ('start', 'draft', 'seed', 'propose', 'answer', 'source-fact', 'confirm', 'packet', 'use-for-room',
                      'question-context', 'question-proposal', 'accept-questions', 'dismiss-questions',
                      'evidence', 'remove-evidence', 'evidence-fact',
                      'workflow-context', 'workflow-proposal', 'workflow-apply', 'workflow-dismiss')
WORKSHOP_OPS = ('start', 'answer', 'preview', 'apply', 'prepare-test', 'coach', 'interpret')
GRILL_OPS = ('start', 'answer', 'confirm', 'run')
DOCTOR_OPS = ('start', 'answer', 'run', 'repair')

# name: (group, description, method, path, schema, mutates, board_change)
# A path containing {op} takes its value from args['op']; {x} from args['x']. Remaining args are the JSON body,
# except for tools whose schema has a 'payload' property: then args['payload'] is the body.
ROUTES = {
    # Status
    'dungeon_status': ('status', 'Coordinator queue, worker and station status.', 'GET', '/api/status', obj(), False, False),
    'dungeon_models': ('status', 'Models the coordinator can route to.', 'GET', '/api/models', obj(), False, False),
    'dungeon_model_connections': ('status', 'Configured model connections and their state.', 'GET', '/api/model-connections', obj(), False, False),
    'dungeon_run_privacy': ('status', 'Current run privacy mode.', 'GET', '/api/run-privacy', obj(), False, False),
    'dungeon_stations': ('status', 'Deterministic stations (script rooms) and their inputs/outputs.', 'GET', '/api/stations', obj(), False, False),
    'gates_proofs': ('status', 'Which saved modules have their gates proven, when, and whether the module changed since. Read-only.', 'GET', '/api/gate-proofs', obj(), False, False),
    'gates_prove_installed': ('status', 'Prove the gates of the named saved modules, or of every saved module, once, so no run waits for it. Runs nothing else. Pass wait: false for more than a few dozen rooms and read gates_proofs afterwards.', 'POST', '/api/gate-proofs/prove', obj({'modules': LIST, 'wait': FLAG}), False, False),
    'dungeon_room_categories': ('status', 'Room purpose categories.', 'GET', '/api/room-categories', obj(), False, False),
    'dungeon_topologies': ('status', 'Board topology presets.', 'GET', '/api/topologies', obj(), False, False),
    # Board (the dungeon map)
    'board_get': ('board', 'Read the current board: rooms, edges, revision.', 'GET', '/api/dungeon-map', obj(), False, False),
    'board_list': ('board', 'List saved boards.', 'GET', '/api/dungeon-map/boards', obj(), False, False),
    'board_room': ('board', 'Inspect one room on the current board.', 'GET', '/api/dungeon-map/room/{room_id}', obj({'room_id': ID}, ('room_id',)), False, False),
    'board_open': ('board', 'Make a saved board the current board.', 'POST', '/api/dungeon-map/open', obj({'board_id': ID}, ('board_id',)), True, True),
    'board_save': ('board', 'Save a whole board object (as returned by board_get, edited).', 'POST', '/api/dungeon-map', obj({'payload': PAYLOAD}, ('payload',)), True, True),
    'board_fork': ('board', 'Copy the current board (or a given board) under a new label.', 'POST', '/api/dungeon-map/fork', obj({'label': text(200), 'board': PAYLOAD}, ('label',)), True, True),
    'board_preset': ('board', 'Apply a topology preset to the board.', 'POST', '/api/dungeon-map/preset', obj({'profile_id': ID}, ('profile_id',)), True, True),
    'board_layout': ('board', 'Auto-layout the board (optionally a given map with rooms).', 'POST', '/api/dungeon-map/layout', obj({'rooms': LIST}, extra=True), True, True),
    'board_compile': ('board', 'Compile the board into a run draft (sealed room cards).', 'POST', '/api/dungeon-map/compile', obj({'rooms': LIST}, extra=True), True, False),
    'board_edge_meta': ('board', 'Set purpose/explanation on a board edge.', 'POST', '/api/dungeon-map/edge-meta', obj({'edge_key': ID, 'purpose': opt_text(2000), 'explanation': opt_text(4000)}, ('edge_key',)), True, True),
    'board_test_room': ('board', 'Test one room alone with a task input and one check.', 'POST', '/api/dungeon-map/test-room', obj({'room_id': ID, 'task_input': opt_text(), 'check_kind': text(64), 'check_expected': ANY}, ('room_id',)), True, False),
    'board_from_module': ('board', 'Start a board from a library module.', 'POST', '/api/dungeon-map/from-module', obj({'module_id': ID, 'room_id': ID}, ('module_id',)), True, True),
    'board_add_module_room': ('board', 'Add a library module to the board as a room.', 'POST', '/api/dungeon-map/add-module-room', obj({'module_id': ID, 'room_id': ID, 'after_room_id': ID}, ('module_id',)), True, True),
    'board_from_skill': ('board', 'Start a board from a library skill (optionally attach suggested gates).', 'POST', '/api/dungeon-map/from-skill', obj({'item_id': ID, 'attach_gates': FLAG}, ('item_id',)), True, True),
    'board_fork_room': ('board', 'Copy one room on the board.', 'POST', '/api/dungeon-map/fork-room', PAYLOAD, True, True),
    # Rooms
    'room_new': ('rooms', 'Add a room from a plain-language description.', 'POST', '/api/rooms/new', obj({'description': text(), 'after_room_id': ID}, ('description',)), True, True),
    'room_customize': ('rooms', 'Ask the room assistant to change a room (may use a model, per coordinator routes).', 'POST', '/api/rooms/assist', obj({'room_id': ID, 'message': text(), 'history': LIST}, ('room_id', 'message')), True, True),
    'room_part_candidates': ('rooms', 'List parts that could replace a room part.', 'POST', '/api/parts/candidates', PAYLOAD, False, False),
    'room_part_change': ('rooms', 'Swap a part in a room.', 'POST', '/api/parts/change', PAYLOAD, True, True),
    'room_workshop': ('rooms', 'Room workshop interview: start, answer, preview, apply, prepare-test, coach, interpret.', 'POST', '/api/room-workshop/{op}', obj({'op': {'type': 'string', 'enum': list(WORKSHOP_OPS)}, 'payload': PAYLOAD}, ('op', 'payload')), True, True),
    'room_doctor': ('rooms', 'Room doctor (guided repair): start, answer, run, repair.', 'POST', '/api/doctors/{op}', obj({'op': {'type': 'string', 'enum': list(DOCTOR_OPS)}, 'payload': PAYLOAD}, ('op', 'payload')), True, True),
    'room_doctor_get': ('rooms', 'Read a room doctor / workshop session.', 'GET', '/api/doctors/{session_id}', obj({'session_id': ID}, ('session_id',)), False, False),
    'room_tester_inspect': ('rooms', 'Inspect a room test result.', 'POST', '/api/room-tester/inspect', PAYLOAD, False, False),
    'room_reports_status': ('rooms', 'Status of room qualification reports.', 'GET', '/api/room-reports/status', obj(), False, False),
    'levels_add': ('rooms', 'Add a module as a level of the board.', 'POST', '/api/levels/add', PAYLOAD, True, True),
    'levels_bind_entry': ('rooms', 'Bind a level entry.', 'POST', '/api/levels/bind-entry', PAYLOAD, True, True),
    'handoffs_propose': ('rooms', 'Propose room-to-room handoffs (outputs to inputs).', 'POST', '/api/handoffs/propose', PAYLOAD, False, False),
    'handoffs_apply': ('rooms', 'Apply a handoff proposal.', 'POST', '/api/handoffs/apply', PAYLOAD, True, True),
    'pieces_find': ('rooms', 'Find contract pieces that fit a room.', 'POST', '/api/pieces/find', PAYLOAD, False, False),
    # Module building
    'module_library': ('modules', 'List library modules.', 'GET', '/api/module-library', obj(), False, False),
    'module_get': ('modules', 'Describe one library module.', 'GET', '/api/module-library/{module_id}', obj({'module_id': ID}, ('module_id',)), False, False),
    'module_audit': ('modules', 'Audit the module library against the board.', 'GET', '/api/module-audit', obj(), False, False),
    'module_builder': ('modules', 'Module builder interview: ' + ', '.join(MODULE_BUILDER_OPS) + '.', 'POST', '/api/module-builder/{op}', obj({'op': {'type': 'string', 'enum': list(MODULE_BUILDER_OPS)}, 'payload': PAYLOAD}, ('op', 'payload')), True, False),
    'module_questions': ('modules', 'Questioning (grill) loop for a module or chat: start, answer, confirm, run.', 'POST', '/api/grill/{op}', obj({'op': {'type': 'string', 'enum': list(GRILL_OPS)}, 'payload': PAYLOAD}, ('op', 'payload')), True, False),
    'module_questions_get': ('modules', 'Read a questioning session.', 'GET', '/api/grill/{session_id}', obj({'session_id': ID}, ('session_id',)), False, False),
    'module_question_sets': ('modules', 'Modules that have questioning sets.', 'GET', '/api/grill/modules', obj(), False, False),
    'module_import_markdown': ('modules', 'Import a module from Markdown.', 'POST', '/api/module-library/import-markdown', PAYLOAD, True, False),
    'module_from_board_room': ('modules', 'Save a board room as a library module.', 'POST', '/api/module-library/from-board-room', PAYLOAD, True, False),
    'module_fork': ('modules', 'Fork a module with room edits.', 'POST', '/api/module-library/fork', obj({'module_id': ID, 'label': text(200), 'room_edits': ANY}, ('module_id', 'label', 'room_edits')), True, False),
    'module_fork_room': ('modules', 'Fork one room of a module.', 'POST', '/api/module-library/fork-room', PAYLOAD, True, False),
    'module_presentation': ('modules', 'Update how a module is presented (name, card text).', 'POST', '/api/module-library/presentation', PAYLOAD, True, False),
    'module_refresh': ('modules', 'Re-scan the module library.', 'POST', '/api/module-library/refresh', obj(), True, False),
    'module_support_tools': ('modules', 'Register support-tool modules.', 'POST', '/api/module-library/support-tools', obj(), True, False),
    # Skill to module
    'skill_to_module': ('skills', 'Convert a library skill into a module.', 'POST', '/api/module-library/convert-skill', obj({'item_id': ID}, ('item_id',)), True, False),
    'skill_decompose': ('skills', 'Break a skill (library item, or pasted SKILL.md text) into rooms/steps.', 'POST', '/api/skills/decompose', obj({'item_id': ID, 'markdown_text': text(262144), 'skill_name': text(200)}), True, False),
    'skill_conversions': ('skills', 'Conversion records and coverage.', 'GET', '/api/conversions', obj(), False, False),
    'skill_conversion_templates': ('skills', 'Approved conversion templates.', 'GET', '/api/conversions/templates', obj(), False, False),
    'skill_conversion_record': ('skills', 'Record a conversion result.', 'POST', '/api/conversions', PAYLOAD, True, False),
    'skill_conversion_rule_review': ('skills', 'Approve or reject a conversion rule (with its check).', 'POST', '/api/conversions/rules/review', obj({'rule_id': ID, 'decision': text(64), 'check_kind': opt_text(64), 'check_expected': ANY, 'notes': opt_text(4000)}, ('rule_id', 'decision')), True, False),
    # Phases (reusable steps)
    'phases_search': ('skills', 'Search reusable phases/steps.', 'POST', '/api/phases/search', obj({'query': opt_text(2000), 'operation': opt_text(200), 'catalog_id': opt_text(200), 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}}), False, False),
    'phases_catalogs': ('skills', 'List phase catalogs.', 'GET', '/api/phases/catalogs', obj(), False, False),
    'phases_compose': ('skills', 'Compose a draft from phases.', 'POST', '/api/phases/compose', PAYLOAD, True, False),
    'phases_impact': ('skills', 'Which boards a phase change affects.', 'POST', '/api/phases/impact', obj({'changed': LIST}), False, False),
    'phases_register': ('skills', 'Register a phase catalog by path.', 'POST', '/api/phases/register', obj({'path': text(1000)}, ('path',)), True, False),
    # Library
    'library_search': ('library', 'Search the library (skills, modules, sources).', 'POST', '/api/library/search', obj({'query': opt_text(2000), 'kind': opt_text(64)}), False, False),
    'library_retrievals': ('library', 'Retrieval events and discoveries.', 'GET', '/api/retrievals', obj(), False, False),
    'library_promote': ('library', 'Promote a discovery into the library.', 'POST', '/api/retrievals/promote', obj({'event_id': ID, 'title': opt_text(500), 'topic_tags': opt_text(500), 'content': opt_text(262144)}, ('event_id',)), True, False),
    'route_prompt': ('library', 'Ask the front door how it would route a prompt.', 'POST', '/api/prompt/route', obj({'prompt': text(), 'mode': opt_text(32)}, ('prompt',)), False, False),
    'web_next': ('library', 'Next logical rooms in the decision web.', 'POST', '/api/web/next', PAYLOAD, False, False),
    'web_directions': ('library', 'Find routes through the decision web toward a goal.', 'POST', '/api/web/directions', PAYLOAD, False, False),
    'web_materialize': ('library', 'Turn a decision-web route into a board.', 'POST', '/api/web/materialize', PAYLOAD, True, True),
    # Drafts and runs
    'draft_create': ('runs', 'Plan a draft from a goal (and optional input, library ids).', 'POST', '/api/drafts', obj({'goal': text(), 'input_text': opt_text(262144), 'query': opt_text(2000), 'library_ids': LIST}, ('goal',)), True, False),
    'draft_get': ('runs', 'Read a draft.', 'GET', '/api/drafts/{draft_id}', obj({'draft_id': ID}, ('draft_id',)), False, False),
    'draft_save': ('runs', 'Save an edited draft.', 'POST', '/api/drafts/save', obj({'draft_id': ID, 'draft': PAYLOAD}, ('draft_id', 'draft')), True, False),
    'draft_admit': ('runs', 'Admit a reviewed draft for test or use.', 'POST', '/api/drafts/admit', obj({'draft_id': ID, 'review_digest': text(200), 'execution_purpose': {'type': 'string', 'enum': ['test', 'use']}}, ('draft_id', 'review_digest')), True, False),
    'gates_calibration_demo': ('gates', 'Create the coordinator gate-calibration demo draft (optionally poisoned).', 'POST', '/api/topologies/demo-gates', obj({'poisoned': FLAG}), True, False),
    'dungeon_prepare': ('runs', 'Prepare a Test or Use run of the current (or given) board. Does not run it.', 'POST', '/api/requests/prepare', obj({'prompt': opt_text(), 'mode': {'type': 'string', 'enum': ['test', 'use']}, 'attachments': LIST, 'attachment_bindings': PAYLOAD, 'test_room_ids': LIST, 'input_values': PAYLOAD, 'board_id': ID, 'board_revision_id': ID, 'reuse_request_id': ID, 'privacy_mode': opt_text(32), 'pathfinder': FLAG}, ('mode',)), True, False),
    'dungeon_run': ('runs', 'Run a prepared request. The coordinator gates decide what passes.', 'POST', '/api/requests/run', obj({'request_id': ID}, ('request_id',)), True, False),
    'dungeon_request': ('runs', 'Read a request receipt.', 'GET', '/api/requests/{request_id}', obj({'request_id': ID}, ('request_id',)), False, False),
    'dungeon_results': ('runs', 'Read verified results of a request (file content only with include_content).', 'GET', '/api/requests/{request_id}/results', obj({'request_id': ID, 'include_content': FLAG}, ('request_id',)), False, False),
    'dungeon_jobs': ('runs', 'List jobs.', 'GET', '/api/jobs', obj(), False, False),
    'dungeon_job': ('runs', 'Read a job and its room events.', 'GET', '/api/jobs/{job_id}', obj({'job_id': ID}, ('job_id',)), False, False),
    'dungeon_pause': ('runs', 'Pause a job.', 'POST', '/api/pause', obj({'job_id': ID}, ('job_id',)), True, False),
    'dungeon_resume': ('runs', 'Resume a paused job.', 'POST', '/api/resume', obj({'job_id': ID}, ('job_id',)), True, False),
    'pathfinder_run': ('runs', 'Run Pathfinder on the board.', 'POST', '/api/pathfinder/run', PAYLOAD, True, False),
    'pathfinder_runs': ('runs', 'List Pathfinder runs.', 'GET', '/api/pathfinder/runs', obj(), False, False),
    'program_run': ('runs', 'Run a Python program on the engine (setting python_programs). Body: program (the text of the file) or program_path (a file under an approved work folder); name; request (text); files ({"in/<name>": text}, the starter files); mode ("test" or "auto"). A program written with the dungeon library either calls rooms (each call runs that one room in its sandbox with its gate and records, and hands back a typed result) or prints a map that the engine runs whole. Answers at once with a run_id.', 'POST', '/api/programs/run', PAYLOAD, True, False),
    'program_get': ('runs', 'Read one program run: its state, every room call with the fingerprints of what went in and came out and the engine run that holds its records, the map of what ran, and the records summed up (sandboxed attempts, gates, level store rows, ledgers).', 'GET', '/api/programs/runs/{run_id}', obj({'run_id': ID}, ('run_id',)), False, False),
    'program_runs': ('runs', 'The program runs this engine holds, newest first.', 'GET', '/api/programs/runs', obj(), False, False),
    'pathfinder_get': ('runs', 'Read a Pathfinder run.', 'GET', '/api/pathfinder/runs/{run_id}', obj({'run_id': ID}, ('run_id',)), False, False),
    'pathfinder_crystallize': ('runs', 'Turn a Pathfinder run into board rooms.', 'POST', '/api/pathfinder/crystallize', obj({'run_id': ID, 'board_id': ID}, ('run_id',)), True, True),
    'room_handed': ('runs', "Player 2: the refused rooms that are waiting for YOU. A room comes here only after the local model was refused twice by the room's gate. Each row: question_id, the files to write, the failed check, and the run and room it belongs to. Call it while a run is going.", 'GET', '/api/rooms/handed', obj(), False, False),
    'room_handed_get': ('runs', 'Player 2: one waiting room in full: its page, the files it was handed, the files to write, the failed check, the shape an answer must have.', 'GET', '/api/rooms/handed/{question_id}', obj({'question_id': ID}, ('question_id',)), False, False),
    'room_answer': ('runs', "Player 2: answer ONE handed room. Body: question_id, files ({each file to write: its complete content; a .json file may be an object}). The room's own gate judges the answer like any player's; the run goes on from that room. You answer the room; you do not edit the module, the page or the gate.", 'POST', '/api/rooms/answer', obj({'question_id': ID, 'files': {'type': 'object', 'additionalProperties': ANY}}, ('question_id', 'files')), True, False),
    'pathfinder_menu': ('runs', 'What Pathfinder may pick from: every installed module (result, starter files, piece, rooms, script families, whether a stand-in with known answers exists). No model.', 'GET', '/api/pathfinder/menu', obj(), False, False),
    'pathfinder_path': ('runs', 'Ask Pathfinder (scout-run design) for a path for one request. Body: request (text; material under it after a blank line; an example as BEFORE: and AFTER: blocks), plan_only (true = finish line, plan, ghost split and predictions only). Answers at once with a path_id.', 'POST', '/api/pathfinder/path', obj({'request': {'type': 'string', 'maxLength': 70000}, 'plan_only': FLAG}, ('request',)), True, False),
    'pathfinder_path_get': ('runs', 'Read one Pathfinder path: its log so far and, when ended, its result (finish line, tracer score, stop report, what it kept, what is untested).', 'GET', '/api/pathfinder/paths/{path_id}', obj({'path_id': ID}, ('path_id',)), False, False),
    'andon_preview': ('runs', 'Preview an andon cord request (ask for different info, context or a skill).', 'POST', '/api/pathfinder/andon/preview', PAYLOAD, False, False),
    'andon_request': ('runs', 'Pull an andon cord.', 'POST', '/api/pathfinder/andon/request', PAYLOAD, True, False),
    # Fox's runners: pictures locally, research with web search, jobs no dungeon covers (Codex)
    'runner_start': ('runners', 'Send a runner: kind image (local ComfyUI), research (Codex + web; only the question leaves) or task (Codex in its own folder; local first; Codex only for projects not in privacy mode).', 'POST', '/api/owl-runs', obj({'kind': {'type': 'string', 'enum': ['image', 'research', 'task']}, 'prompt': text(4096), 'conversation_id': ID}, ('kind', 'prompt')), True, False),
    'runner_get': ('runners', 'Read a runner: state, answer, files, and exactly what was sent.', 'GET', '/api/owl-runs/{run_id}', obj({'run_id': ID}, ('run_id',)), False, False),
}

GATE_TOOLS = {
    'gates_catalogue': ('gates', 'Every declarative gate kind, what it checks and the shape of its expected value.',
                        obj(), False),
    'gates_suggest': ('gates', 'Suggest one gate per declared room output from what you know about it. Suggestion only: confirm the expected values, then gates_validate.',
                      obj({'outputs': {'type': 'array', 'maxItems': 32, 'items': obj({
                          'path': text(500), 'format': {'type': 'string', 'enum': ['json', 'text', 'html', 'any']},
                          'required_keys': LIST, 'must_contain': LIST, 'must_not_contain': LIST,
                          'copy_of_input': text(500), 'pattern': text(256), 'sample': opt_text(4096),
                          'exact_text': opt_text(4096), 'exact_json': ANY, 'min_bytes': {'type': 'integer', 'minimum': 1, 'maximum': 65536},
                      }, ('path',))}, 'inputs': LIST}, ('outputs',)), False),
    'gates_validate': ('gates', 'Prove gates: each check must accept a right output and reject a wrong one. Uses built-in fixtures or your samples {path: {pass, fail, input}}; a lock that reads two files takes inputs: {input path: text}.',
                       obj({'checks': LIST, 'inputs': LIST, 'samples': PAYLOAD}, ('checks',)), False),
}

GATE_NOTES = {
    'csv_cells_in_input': ('Every value cell of the table (after the first column) is the word unknown or text that is really in the input, for example looked-up evidence.', 'object: input'),
    'csv_table': ('A well-formed table: a header of two or more named columns, at least min_rows rows, every row with the same number of cells.', 'object: min_rows'),
    'text_has_lines_of_input': ('Every line of the input (for example the names the owner gave) appears in the output; letter case does not matter.', 'object: input'),
    'json_line_ids_in_input': ('A list of line labels, each of which really starts a line of the input (the room points at stored text instead of retyping it).', 'object: input, key'),
    'json_one_of': ('One named field holds one of the allowed answers (the first layer of a layered lock).', 'object: key, allowed (list of 1-32 strings)'),
    'json_pieces_match_store': ('Each pick names a piece of a fingerprinted store by its id and pastes its text byte for byte (ids_only: names it only); the store is sound and, with source, was made from that very file.',
                                'object: store, key; optional source, ids_only, min, max, id_key, text_key'),
    'non_empty': ('Output has at least N bytes.', 'integer 1..65536'),
    'text_equals': ('Output text equals exactly.', 'string'),
    'numeric_equals': ('Output is this number.', 'numeric string'),
    'json_equals': ('Output JSON equals exactly.', 'any JSON (up to 64 KB)'),
    'contains_all': ('Output contains every token.', 'list of 1-20 strings'),
    'not_contains': ('Output contains none of the tokens.', 'list of 1-20 strings'),
    'regex_match': ('Output matches a pattern.', '{pattern, sample} (sample must match)'),
    'json_required_keys': ('Output JSON object has these keys.', 'list of 1-32 keys'),
    'json_forbidden_keys': ('Output JSON object lacks these keys.', 'list of 1-32 keys'),
    'json_subset': ('Output JSON contains these key/values.', 'object with 1-32 keys'),
    'bytes_equal_input': ('Output is a byte copy of a declared input.', '{input: "in/..."}'),
    'archify_html_matches_spec': ('Archify HTML matches its input spec.', '{input: "in/..."}'),
    'json_array_item_keys': ('Every item in a list has the required fields, none forbidden, and a minimum count.',
                             '{array_key, required_keys, min_items?, forbidden_keys?}'),
    'json_ref_integrity': ('Every reference points to a real item; optionally no loops.', '{array_key, id_key, refs_key, acyclic}'),
    'json_type_map': ('Fields have the right JSON type.', 'object: field -> string|integer|number|boolean|array|object'),
    'json_values_in_input': ('Each listed value appears word for word in a declared input.',
                             '{input, key} or {input, array_key, value_key}'),
    'json_counted_array_matches_input': ('A list and its stated count agree with the input.', '{input, array_key, count_key}'),
    'json_distinct_origins': ('Sources come from at least N different origins.', '{array_key, origin_key, min_distinct}'),
    'json_scope_parity': ("A summary keeps the source's qualifiers (only, estimated, ...).", '{summary_key, source_key, qualifiers}'),
    'json_recompute_check': ('A total or percent change recomputes from its parts.',
                             '{op: sum_field|pct_change, ...keys, result_key, tolerance}'),
    'json_reconcile_records': ('Each record matches the input by id and amount.', '{input, array_key, id_key, amount_key}'),
    'json_approval_binding': ('Preparer and approver differ and the approval is bound to the exact payload by its digest.',
                              '{preparer_key, approver_key, payload_key, digest_key}'),
    'json_effective_date_check': ('Each cited rule was in effect on the event date.', '{array_key, event_date_key, effective_key}'),
    'json_authority_weight': ('Each authority is labelled for the forum it is used in.', '{array_key, target_forum_key}'),
    'json_custody_reconcile': ('Every source item is accounted for, in order, or omitted with an allowed reason.',
                               '{input, array_key, id_key, status_key, allowed_omission_statuses, ...}'),
    'json_version_lineage': ('Work, revision and copy ids are unique; corrections append and never overwrite.',
                             '{array_key, id_key, work_key, revision_key, copy_key, date_key}'),
    'json_certainty_and_access': ('Certainty labels match their sources; restricted items go only to authorized routes.',
                                  '{claims_key, source_certainty_key, label_certainty_key, restricted_ids_key, routes_key, authorized_routes}'),
}


def _now():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


class KernelProxy:
    """Runs the kernel dsh-mcp as a child and forwards its tools under kernel_ names."""

    def __init__(self, command):
        self.command = command
        self.proc = None
        self.lock = threading.Lock()
        self.next_id = 0
        self.tools = []

    def _rpc(self, method, params=None):
        self.next_id += 1
        message = {'jsonrpc': '2.0', 'id': self.next_id, 'method': method, 'params': params or {}}
        self.proc.stdin.write((json.dumps(message) + '\n').encode())
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline(_REPLY_LIMIT + 1)
            if not line:
                raise MCPHold('Kernel MCP stopped')
            reply = json.loads(line)
            if reply.get('id') == self.next_id:
                if 'error' in reply:
                    raise MCPHold('Kernel MCP error: ' + str(reply['error'].get('message', ''))[:500])
                return reply.get('result', {})

    def start(self):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL)
                self._rpc('initialize', {'protocolVersion': '2024-11-05', 'capabilities': {},
                                         'clientInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION}})
                self.tools = self._rpc('tools/list').get('tools', [])
            return self.tools

    def call(self, name, args):
        self.start()
        with self.lock:
            return self._rpc('tools/call', {'name': name, 'arguments': args})


class DungeonOSMCP:
    def __init__(self, url, *, audit_dir, kernel_cmd=None):
        parsed = urlsplit(url)
        try:
            port = parsed.port
        except ValueError:
            raise MCPHold('Coordinator URL needs a numeric port') from None
        if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', '::1', 'localhost') or not port \
                or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
            raise MCPHold('Coordinator URL must be http://127.0.0.1:<port> (this machine)')
        self.url = url.rstrip('/')
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())
        self.audit_dir = Path(audit_dir).expanduser()
        self.kernel = KernelProxy(kernel_cmd) if kernel_cmd else None
        self.kernel_error = None

    # ---- transport
    def http(self, method, path, payload=None):
        raw = None if method == 'GET' else json.dumps(payload or {}, allow_nan=False).encode()
        if raw is not None and len(raw) > _BODY_LIMIT:
            raise MCPHold('Request body exceeds 4 MB')
        headers = {'Content-Type': 'application/json'}
        if raw is not None:
            headers['X-Dungeon-Request'] = '1'
        request = Request(self.url + path, data=raw, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=120) as response:
                content = response.read(_REPLY_LIMIT + 1)
                kind = str(response.headers.get('Content-Type', ''))
        except HTTPError as error:
            try:
                detail = json.loads(error.read(4096)).get('error', '')
            except (ValueError, AttributeError):
                detail = ''
            error.close()
            raise MCPHold(f'Coordinator refused (HTTP {error.code}) {detail}'.strip()) from None
        except (URLError, OSError, TimeoutError, HTTPException):
            raise MCPHold(f'Coordinator not reachable at {self.url}') from None
        if len(content) > _REPLY_LIMIT:
            raise MCPHold('Coordinator reply exceeds 8 MB')
        if not kind.startswith('application/json'):
            return {'content_type': kind, 'text': content.decode('utf-8', 'replace')}
        return json.loads(content)

    # ---- safety record
    def _audit(self, record):
        self.audit_dir.mkdir(parents=True, exist_ok=True)
        with (self.audit_dir / 'audit.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, default=str) + '\n')

    def _backup_board(self):
        board = self.http('GET', '/api/dungeon-map')
        folder = self.audit_dir / 'board-backups'
        folder.mkdir(parents=True, exist_ok=True)
        name = '{}-{}-{}.json'.format(_now(), re.sub(r'[^A-Za-z0-9_.-]', '_', str(board.get('dungeon_id', 'board')))[:80],
                                       re.sub(r'[^A-Za-z0-9_.-]', '_', str(board.get('revision_id', 'rev')))[:80])
        path = folder / name
        path.write_text(json.dumps(board, indent=1), encoding='utf-8')
        return {'backup': str(path), 'board_id': board.get('dungeon_id'), 'revision_before': board.get('revision_id')}

    # ---- tools
    def tool_list(self):
        tools = []
        for name, (group, description, _m, _p, schema, mutates, _b) in ROUTES.items():
            tools.append(_describe(name, group, description, schema, mutates))
        for name, (group, description, schema, mutates) in GATE_TOOLS.items():
            tools.append(_describe(name, group, description, schema, mutates))
        tools.append(_describe('dungeon_capabilities', 'status', 'What this server offers, where it points, audit folder and kernel status.', obj(), False))
        if self.kernel:
            try:
                for tool in self.kernel.start():
                    tools.append({**tool, 'name': 'kernel_' + tool['name'],
                                  'description': '[kernel dsh] ' + tool.get('description', '')})
            except (OSError, MCPHold, ValueError) as error:
                self.kernel_error = str(error)[:300]
        return tools

    def capabilities(self):
        groups = {}
        for name, row in ROUTES.items():
            groups.setdefault(row[0], []).append(name)
        for name, row in GATE_TOOLS.items():
            groups.setdefault(row[0], []).append(name)
        return {'server': SERVER_NAME, 'version': SERVER_VERSION, 'coordinator': self.url, 'groups': groups,
                'audit_dir': str(self.audit_dir), 'kernel': bool(self.kernel), 'kernel_error': self.kernel_error,
                'rules': ['Changes go through the coordinator API; its gates decide what passes.',
                          'Every change is logged to audit.jsonl; every board change saves a board backup first.',
                          'Model use follows the coordinator model routes; this server adds none.']}

    def call(self, name, args):
        if not isinstance(args, dict):
            raise MCPHold('Tool arguments must be an object')
        if name == 'dungeon_capabilities':
            return self.capabilities()
        if name in GATE_TOOLS:
            _validate(args, GATE_TOOLS[name][2])
            return {'gates_catalogue': gates_catalogue, 'gates_suggest': gates_suggest,
                    'gates_validate': gates_validate}[name](**args)
        if name.startswith('kernel_') and self.kernel:
            return self._kernel(name, args)
        if name not in ROUTES:
            raise MCPHold('Unknown tool: ' + str(name)[:100])
        _group, _desc, method, template, schema, mutates, board_change = ROUTES[name]
        _validate(args, schema)
        body = dict(args)
        include_content = body.pop('include_content', False) if name == 'dungeon_results' else False
        path = template
        for key in re.findall(r'\{(\w+)\}', template):
            value = body.pop(key)
            if not isinstance(value, str) or not _ID.fullmatch(value):
                raise MCPHold('Invalid ' + key)
            path = path.replace('{' + key + '}', quote(value, safe=''))
        if 'payload' in (schema.get('properties') or {}):
            body = body.get('payload', {})
        record = None
        if mutates:
            record = {'time': _now(), 'tool': name, 'path': path, 'args_sha256': _sha(args)}
            if board_change:
                record.update(self._backup_board())
        try:
            result = self.http(method, path, body if method == 'POST' else None)
        except MCPHold as error:
            if record:
                self._audit({**record, 'ok': False, 'error': str(error)[:500]})
            raise
        if record:
            after = {}
            if board_change:
                try:
                    after = {'revision_after': self.http('GET', '/api/dungeon-map').get('revision_id')}
                except MCPHold:
                    after = {'revision_after': None}
            self._audit({**record, **after, 'ok': True, 'result_sha256': _sha(result)})
        if name == 'dungeon_results':
            result = _results_view(result, include_content)
        return result

    def _kernel(self, name, args):
        inner = name.removeprefix('kernel_')
        record = {'time': _now(), 'tool': name, 'args_sha256': _sha(args)}
        try:
            reply = self.kernel.call(inner, args)
        except (OSError, ValueError) as error:
            self._audit({**record, 'ok': False, 'error': str(error)[:300]})
            raise MCPHold('Kernel MCP unavailable: ' + str(error)[:300]) from None
        self._audit({**record, 'ok': not reply.get('isError', False)})
        return {'_kernel_reply': reply}


def _describe(name, group, description, schema, mutates):
    return {'name': name, 'description': f'[{group}] {description}', 'inputSchema': schema,
            'annotations': {'readOnlyHint': not mutates, 'destructiveHint': False, 'openWorldHint': False}}


def _results_view(value, include_content):
    if not isinstance(value, dict):
        return value
    files = []
    for item in value.get('files', ()) or ():
        row = {k: item[k] for k in ('room_id', 'role', 'path', 'bytes', 'sha256') if k in item}
        if include_content and 'base64' in item:
            import base64
            raw = base64.b64decode(item['base64'])
            if hashlib.sha256(raw).hexdigest() != item.get('sha256'):
                raise MCPHold('Result file content differs from its digest')
            row['base64'] = item['base64']
        files.append(row)
    return {**{k: v for k, v in value.items() if k != 'files'}, 'files': files}


# ---- gate selection (pure, runs the coordinator's own gate code)

def _input_kinds():
    # Older coordinator builds have no _INPUT_EVALUATORS table; their only input-based check is a byte copy.
    return set(getattr(gates, '_INPUT_EVALUATORS', ())) or {'bytes_equal_input'}


def gates_catalogue():
    kinds = []
    for kind in sorted(gates._GATE_KINDS):
        what, shape = GATE_NOTES.get(kind, ('Domain JSON check; see declarative_gates.py validator.', 'object, see validator'))
        kinds.append({'kind': kind, 'checks': what, 'expected': shape,
                      'needs_input': kind in _input_kinds()})
    return {'kinds': kinds,
            'rules': ['Every declared output gets exactly one check.',
                      'Pick the cheapest deterministic check that rejects a wrong answer.',
                      'Expected values are operator data, never code.',
                      'Input-based checks may only reference declared inputs that no output overlaps.',
                      'Prove each check with gates_validate before using it.']}


def gates_suggest(outputs, inputs=None):
    checks, notes = [], []
    for out in outputs:
        path, fmt = out['path'], out.get('format', 'any')
        if out.get('copy_of_input'):
            check = {'kind': 'bytes_equal_input', 'expected': {'input': out['copy_of_input']}}
            why = 'Output must be a byte copy of a declared input.'
        elif 'exact_json' in out:
            check = {'kind': 'json_equals', 'expected': out['exact_json']}
            why = 'Exact JSON known in advance.'
        elif out.get('exact_text'):
            check = {'kind': 'text_equals', 'expected': out['exact_text']}
            why = 'Exact text known in advance.'
        elif fmt == 'json' and out.get('required_keys'):
            check = {'kind': 'json_required_keys', 'expected': list(out['required_keys'])}
            why = 'JSON output with known keys.'
        elif out.get('must_contain'):
            check = {'kind': 'contains_all', 'expected': list(out['must_contain'])}
            why = 'Output must mention every token.'
        elif out.get('pattern') and out.get('sample'):
            check = {'kind': 'regex_match', 'expected': {'pattern': out['pattern'], 'sample': out['sample']}}
            why = 'Output shape fits a pattern.'
        elif out.get('must_not_contain'):
            check = {'kind': 'not_contains', 'expected': list(out['must_not_contain'])}
            why = 'Output must leave out these tokens.'
        else:
            check = {'kind': 'non_empty', 'expected': int(out.get('min_bytes') or 1)}
            why = 'Nothing more specific known: weakest gate. Add keys, tokens or an exact value to strengthen it.'
        checks.append({'path': path, **check})
        notes.append({'path': path, 'why': why})
    report = gates_validate(checks, inputs=inputs)
    return {'checks': checks, 'notes': notes, 'proof': report}


def _write(root, rel, data):
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data if isinstance(data, bytes) else str(data).encode())


def _accepts(check, files):
    with tempfile.TemporaryDirectory(prefix='dungeonos-gate-') as tmp:
        root = Path(tmp).resolve()  # macOS temp lives under the /var symlink; gates refuse symlinked roots
        for rel, data in files.items():
            _write(root, rel, data)
        try:
            gates.check_files([check], root)
            return True, ''
        except (ValueError, OSError, KeyError, TypeError, UnicodeError) as error:
            return False, str(error)[:300]


def gates_validate(checks, inputs=None, samples=None):
    samples = samples or {}
    if not isinstance(checks, list) or not checks:
        raise MCPHold('checks must be a non-empty list')
    try:
        gates.validate_checks(checks, [c.get('path') for c in checks if isinstance(c, dict)], inputs=inputs)
    except (ValueError, TypeError, KeyError) as error:
        return {'valid': False, 'error': str(error)[:500], 'results': []}
    results = []
    for check in checks:
        sample = samples.get(check['path']) or {}
        row = {'path': check['path'], 'kind': check['kind']}
        try:
            good = sample['pass'] if 'pass' in sample else gates.fixture_bytes(check)
            bad = sample['fail'] if 'fail' in sample else gates.wrong_fixture_bytes(check)
        except (AttributeError, KeyError, TypeError, ImportError):
            row.update(proven=False, hold='No built-in fixture for this kind: pass samples {path: {pass, fail, input}}')
            results.append(row)
            continue
        extra = dict(gates.input_fixtures(check))  # every file the lock reads
        if check['kind'] in _input_kinds():
            refs = gates._input_refs(check['kind'], check['expected'])
            if 'input' in sample:
                extra[refs[0]] = sample['input']
            if isinstance(sample.get('inputs'), dict):
                extra.update({ref: data for ref, data in sample['inputs'].items() if ref in refs})
        ok_good, why_good = _accepts(check, {check['path']: good, **extra})
        ok_bad, _ = _accepts(check, {check['path']: bad, **extra})
        row.update(accepts_right=ok_good, rejects_wrong=not ok_bad, proven=ok_good and not ok_bad)
        if not ok_good:
            row['right_rejected_because'] = why_good
        results.append(row)
    return {'valid': True, 'proven': all(r.get('proven') for r in results), 'results': results}


# ---- MCP envelope

def _tool_call(server, params):
    try:
        if not isinstance(params, dict):
            raise MCPHold('Invalid tool call')
        value = server.call(params.get('name'), params.get('arguments') or {})
        if isinstance(value, dict) and '_kernel_reply' in value:
            return value['_kernel_reply']
        return {'content': [{'type': 'text', 'text': json.dumps(value, allow_nan=False, default=str)}]}
    except MCPHold as error:
        return {'isError': True, 'content': [{'type': 'text', 'text': str(error)}]}
    except (KeyError, TypeError, ValueError, UnicodeError, AttributeError) as error:
        return {'isError': True, 'content': [{'type': 'text', 'text': 'Tool failed: ' + str(error)[:500]}]}


def dispatch(server, message):
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
    if 'id' not in message:
        return None
    identity, method, params = message['id'], message.get('method'), message.get('params') or {}
    if method == 'initialize':
        asked = params.get('protocolVersion') if isinstance(params, dict) else None
        result = {'protocolVersion': asked if asked in PROTOCOLS else PROTOCOLS[-1],
                  'capabilities': {'tools': {'listChanged': False}},
                  'serverInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION}}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': server.tool_list()}
    elif method == 'tools/call':
        result = _tool_call(server, params)
    else:
        return {'jsonrpc': '2.0', 'id': identity, 'error': {'code': -32601, 'message': 'Method not found'}}
    return {'jsonrpc': '2.0', 'id': identity, 'result': result}


def serve_stdio(server, source=None, sink=None):
    source, sink = source or sys.stdin.buffer, sink or sys.stdout
    while True:
        line = source.readline(_BODY_LIMIT + 1)
        if not line:
            return
        try:
            message = json.loads(line)
        except (ValueError, UnicodeError):
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        else:
            reply = dispatch(server, message)
        if reply is not None:
            sink.write(json.dumps(reply, allow_nan=False, default=str) + '\n')
            sink.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description='DungeonOS MCP 2.0 (stdio)')
    parser.add_argument('--url', default='http://127.0.0.1:8090', help='Coordinator on this machine (default the live service on 8090)')
    parser.add_argument('--audit-dir', default='~/.dungeonos-mcp', help='Where audit.jsonl and board backups go')
    parser.add_argument('--kernel-cmd', help='Command that starts the kernel dsh-mcp; its tools appear as kernel_*')
    parser.add_argument('--describe-tools', action='store_true')
    args = parser.parse_args(argv)
    try:
        server = DungeonOSMCP(args.url, audit_dir=args.audit_dir,
                              kernel_cmd=shlex.split(args.kernel_cmd) if args.kernel_cmd else None)
    except MCPHold as error:
        parser.error(str(error))
    if args.describe_tools:
        print(json.dumps({'tools': server.tool_list()}, indent=1))
        return 0
    serve_stdio(server)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
