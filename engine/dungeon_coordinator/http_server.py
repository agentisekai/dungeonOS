"""Loopback-only Hermes runner console. No inherited skill/plugin surface."""
from __future__ import annotations
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from pathlib import Path
import signal
import threading
from urllib.parse import urlparse

from .models import PACKAGE
from .room_assist import new_room_from_description, room_assist, station_source
from .model_connections import local_model_preflight, model_connections
from .pathfinder_andon import preview_andon, request_andon
from .run_privacy import run_privacy_status
from .module_audit import audit_library
from .decision_web import build_decision_web, find_goal_directions, materialize_route_to_board, next_logical_rooms
from .prompt_router import route_prompt


def _front_door(service, payload):
    """A message with its files, straight to Fox's front door: check, start, say which run has it."""
    from .front_door import front_door
    message = payload.get('message')
    if not isinstance(message, str) or not message.strip():
        raise ValueError('Enter a message for Fox')
    started = front_door(service, message.strip(), payload.get('attachments') or None)
    return started or {'reply': 'No module is close enough to that yet.', 'source': 'owl-front-door', 'front_door': {'fit': 'none'}}
from .skill_compiler import decompose_library_skill, decompose_skill_markdown
from .stations import list_stations
from .topologies import list_topologies, reconfigure_topology
from .room_categories import PURPOSE_CATEGORIES
from .handoff_specs import propose_handoffs, apply_handoff_proposal
from .level_api import add_module_level, bind_entry
from .part_api import change_part, part_candidates
from .room_tester import inspect_room_test
from .contract_search import find_contract_pieces
from .interview_coach import coach_interview
from .scout_progress import start_prepared_scout, prepared_scout_status


_TS_HOST_RE = re.compile(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.ts\.net(?::\d{2,5})?')

_UI_SCRIPTS = ('app.js', 'designer.js', 'phases.js', 'topologies.js', 'graph_wires.js', 'library_search.js', 'sprites.js', 'board.js', 'model_connections.js', 'board_rooms.js', 'room_overview.js', 'modules.js', 'pathfinder.js', 'hud.js', 'handoff_editor.js', 'doctor_ui.js', 'levels.js', 'level_board.js', 'parts.js', 'request_routes.js', 'module_intake_ui.js', 'request_desk.js', 'room_tester.js', 'readiness.js', 'output_finder.js', 'room_workshop.js', 'module_builder_ui.js', 'chat_ui.js', 'starter_tasks.js')


class DungeonHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True


_STATIC_ASSETS = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/pull': ('pull_ui.html', 'text/html; charset=utf-8'),
    '/pull_ui.css': ('pull_ui.css', 'text/css; charset=utf-8'),
    '/pull_ui.js': ('pull_ui.js', 'text/javascript; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript'),
    '/python_viewer.js': ('python_viewer.js', 'text/javascript'),
    '/chat_ui.js': ('chat_ui.js', 'text/javascript'),
    '/chat_ui.css': ('chat_ui.css', 'text/css'),
    '/designer.js': ('designer.js', 'text/javascript'),
    '/phases.js': ('phases.js', 'text/javascript'),
    '/topologies.js': ('topologies.js', 'text/javascript'),
    '/graph_wires.js': ('graph_wires.js', 'text/javascript'),
    '/board.js': ('board.js', 'text/javascript'),
    '/board_rooms.js': ('board_rooms.js', 'text/javascript'),
    '/modules.js': ('modules.js', 'text/javascript'),
    '/pathfinder.js': ('pathfinder.js', 'text/javascript'),
    '/style.css': ('style.css', 'text/css'),
    '/hud.css': ('hud.css', 'text/css'),
    '/levels.css': ('levels.css', 'text/css'),
    '/readiness.css': ('readiness.css', 'text/css'),
    '/room_tester.css': ('room_tester.css', 'text/css'),
    '/output_finder.css': ('output_finder.css', 'text/css'),
    '/room_workshop.css': ('room_workshop.css', 'text/css'),
    '/request_routes.css': ('request_routes.css', 'text/css'),
    '/request_routes.js': ('request_routes.js', 'text/javascript'),
    '/hud.js': ('hud.js', 'text/javascript'),
    '/starter_active_priorities.json': ('starter_active_priorities.json', 'application/json; charset=utf-8'),
}


def room_report_status(service):
    from .room_qualification import board_qualification
    board = service.dungeon_map.load()
    summary = board.get('normal_use_readiness') or board_qualification(service, board)
    return {'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'), **summary}


def _allowed_tailscale_hosts(config):
    raw_items = list((config or {}).get('tailscale_hosts') or [])
    hosts = []
    for item in raw_items:
        host = str(item).strip().lower()
        if not host:
            continue
        if not _TS_HOST_RE.fullmatch(host):
            raise ValueError('Invalid tailscale_hosts entry (must end in .ts.net[:port]): ' + repr(item))
        if host not in hosts:
            hosts.append(host)
    return tuple(hosts)


def save_review_decision(service, payload):
    catalog = json.loads((service.root / 'triage/catalog.json').read_text())
    if payload['id'] not in {i['id'] for i in catalog['items']} or payload['disposition'] not in ('unreviewed', 'keep', 'combine', 'replace', 'retire') or not isinstance(payload.get('notes', ''), str) or len(payload.get('notes', '')) > 4000:
        raise ValueError('Invalid triage decision')
    decisions_path = service.root / 'triage/decisions.json'
    with service.review_lock:
        decisions = json.loads(decisions_path.read_text()) if decisions_path.exists() else {}
        decisions[payload['id']] = {'disposition': payload['disposition'], 'notes': payload.get('notes', '')}
        tmp = decisions_path.with_suffix('.new')
        tmp.write_text(json.dumps(decisions, indent=2))
        tmp.replace(decisions_path)
    return {'saved': True, 'applied_to_runtime': False}


def _request_view(service, request_path):
    if request_path.endswith('/scout'):
        return prepared_scout_status(service, request_path.removesuffix('/scout'))
    if request_path.endswith('/results'):
        return service.requests.results(request_path.removesuffix('/results'))
    return service.requests.get(request_path)


def _requests_run(service, payload):
    """Run a prepared request. With "continue_from" (setting start_at_failed_room) the job takes over the
    unchanged cleared rooms of that earlier job; without it nothing here differs from before."""
    if payload.get('continue_from') is not None:
        from .unobstructed import note_restart
        note_restart(service, payload)
    return service.requests.run(payload['request_id'])


def _job_response(service, jid):
    if not jid.startswith('dng_') or not jid[4:].isalnum():
        return 400, {'error': 'Invalid job ID'}, 'application/json'
    events = service.root / 'jobs' / jid / 'events.jsonl'
    try:
        job = service.store.get_job(jid)
    except KeyError:
        return 404, {'error': 'Job not found'}, 'application/json'
    return 200, {
        'job_id': jid,
        'status': job.status,
        'summary': job.result_summary,
        'events': [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else [],
    }, 'application/json'


def _get_prefix_response(path: str, service) -> tuple[int, object, str] | None:
    for prefix, getter in (('/api/doctors/', service.doctors.get), ('/api/module-library/', service.module_library.describe),
                           ('/api/conversations/', service.chats.get), ('/api/grill/', service.grills.get)):
        if path.startswith(prefix):
            try:
                return 200, getter(path.removeprefix(prefix)), 'application/json'
            except (ValueError, OSError, KeyError, RuntimeError) as exc:
                return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/foxbot/'):
        from .foxbot_bridge import get_response
        return get_response(service, path)  # None (so: not found) unless "foxbot_bridge" is on
    if path.startswith('/api/chat-door/'):
        from .chat_door import get_response as chat_door_get  # chat_door import get_response
        found = chat_door_get(service, path)  # None (so: not found) unless "chat_door" is on
        return found if found is not None else (404, {'error': 'Not found'}, 'application/json')
    if path.startswith('/api/drafts/'):
        try:
            return 200, service.designer.get(path.removeprefix('/api/drafts/')), 'application/json'
        except (ValueError, OSError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/front-door/why/'):
        try:
            from .front_door import what_went_wrong
            return 200, what_went_wrong(service, path.removeprefix('/api/front-door/why/')) or {}, 'application/json'
        except (ValueError, OSError, KeyError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/requests/'):
        try:
            return 200, _request_view(service, path.removeprefix('/api/requests/')), 'application/json'
        except (ValueError, OSError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/owl-runs/'):
        rest = path.removeprefix('/api/owl-runs/')
        try:
            if '/files/' in rest:
                run_id, name = rest.split('/files/', 1)
                from urllib.parse import unquote
                data, kind = service.owl_runners.file(run_id, unquote(name))
                return 200, data, kind
            return 200, service.owl_runners.get(rest), 'application/json'
        except (ValueError, OSError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/programs/runs/') and path.endswith('/view'):
        try:
            rid = path.removeprefix('/api/programs/runs/').removesuffix('/view')
            return 200, __import__('dungeon_coordinator.cross_run_recall', fromlist=['render_program_run_view']).render_program_run_view(service, rid), 'text/html; charset=utf-8'
        except (OSError, ValueError, KeyError) as exc:
            return 404, {'error': str(exc)[:300]}, 'application/json'
    if path.startswith('/api/programs/runs/'):
        try:
            return 200, __import__('dungeon_coordinator.program_runs', fromlist=['start']).get(service, path.removeprefix('/api/programs/runs/')), 'application/json'
        except (OSError, ValueError, KeyError) as exc:
            return 404, {'error': str(exc)[:300]}, 'application/json'
    if path.startswith('/api/jobs/'):
        return _job_response(service, path.removeprefix('/api/jobs/'))
    if path.startswith('/api/dungeon-map/room/'):
        try:
            return 200, service.dungeon_map.inspect_room(path.removeprefix('/api/dungeon-map/room/')), 'application/json'
        except (ValueError, OSError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/stations/source/'):
        try:
            return 200, station_source(path.removeprefix('/api/stations/source/')), 'application/json'
        except (ValueError, OSError, KeyError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/pathfinder/paths/'):
        try:
            from .scout_run import get as scout_path_get
            return 200, scout_path_get(service, path.removeprefix('/api/pathfinder/paths/')), 'application/json'
        except (ValueError, OSError, KeyError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/rooms/handed/'):
        try:
            from .handed_rooms import one as handed_one
            return 200, handed_one(service, path.removeprefix('/api/rooms/handed/')), 'application/json'
        except (ValueError, OSError, KeyError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/one-dungeon/runs/'):
        try:
            from .one_dungeon import get_run
            return 200, get_run(service, path.removeprefix('/api/one-dungeon/runs/')), 'application/json'
        except (ValueError, OSError, KeyError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/pathfinder/runs/'):
        rid = path.removeprefix('/api/pathfinder/runs/')
        try:
            result = (service.pathfinder.skill_artifacts(rid.removesuffix('/artifacts')) if rid.endswith('/artifacts')
                      else service.pathfinder.get_run(rid))
            return 200, result, 'application/json'
        except (ValueError, OSError) as exc:
            return 404, {'error': str(exc)[:500]}, 'application/json'
    if path.startswith('/api/triage/source/'):
        key = path.removeprefix('/api/triage/source/')
        catalog = json.loads((service.root / 'triage/catalog.json').read_text())
        item = next((i for i in catalog['items'] if i['id'] == key), None)
        if item is None:
            return 404, {'error': 'Unknown source'}, 'application/json'
        return 200, Path(item['source']).read_bytes(), 'text/plain; charset=utf-8'
    if path == '/api/triage':
        index = service.root / 'triage/catalog.json'
        data = json.loads(index.read_text()) if index.exists() else {'items': []}
        decisions_path = service.root / 'triage/decisions.json'
        decisions = json.loads(decisions_path.read_text()) if decisions_path.exists() else {}
        for item in data['items']:
            item['decision'] = decisions.get(item['id'])
        return 200, data, 'application/json'
    return None


_JOBS_KEPT = {}


def _recent_jobs(service):
    """The job list for the console, read from the database at most every two seconds."""
    import time
    kept = _JOBS_KEPT.get(id(service))
    if kept is not None and time.monotonic() - kept[0] < 2.0:
        return kept[1]
    jobs = service.store.list_jobs()
    _JOBS_KEPT.clear()
    _JOBS_KEPT[id(service)] = (time.monotonic(), jobs)
    return jobs


def _build_get_actions(service):
    return {
        '/api/conversations/status': lambda: service.chats.status(),
        '/api/conversations': lambda: service.chats.list_conversations(),
        '/api/phases/catalogs': lambda: service.phases.list_catalogs(),
        '/api/phases/stations': lambda: {'stations': list_stations()},
        '/api/room-web': lambda: service.room_web.summary(),
        '/api/module-library': lambda: service.module_library.summary(),
        '/api/module-audit': lambda: audit_library(service.module_library, service.dungeon_map),
        '/api/room-categories': lambda: {'purpose_categories': list(PURPOSE_CATEGORIES)},
        '/api/stations': lambda: {'stations': list_stations()},
        '/api/topologies': lambda: list_topologies(),
        '/api/conversions': lambda: service.conversions.summary(),
        '/api/conversions/templates': lambda: {'templates': service.conversions.list_approved_templates()},
        '/api/retrievals': lambda: service.conversions.retrieval_summary(),
        '/api/grill/modules': lambda: service.grills.chat_modules(),
        '/api/pathfinder/runs': lambda: service.pathfinder.list_runs(),
        '/api/one-dungeon': lambda: __import__('dungeon_coordinator.one_dungeon', fromlist=['summary']).summary(service),
        '/api/one-dungeon/routes': lambda: {'routes': __import__('dungeon_coordinator.one_dungeon', fromlist=['kept_routes']).kept_routes(service)},
        '/api/rooms/handed': lambda: __import__('dungeon_coordinator.handed_rooms', fromlist=['listed']).listed(service),
        '/api/pathfinder/menu': lambda: __import__('dungeon_coordinator.scout_run', fromlist=['menu_summary']).menu_summary(service),
        '/api/web/graph': lambda: build_decision_web(service),
        '/api/web/telemetry': lambda: service.conversions.path_telemetry_summary(),
        '/api/dungeon-map': lambda: service.dungeon_map.load(),
        '/api/room-reports/status': lambda: room_report_status(service),
        '/api/gate-proofs': lambda: __import__(__package__ + '.gate_proof_at', fromlist=['status']).status(service),
        '/api/lock-library': lambda: __import__(__package__ + '.lock_library', fromlist=['versions']).versions(service.root),
        '/api/dungeon-map/boards': lambda: __import__('dungeon_coordinator.cross_run_recall', fromlist=['filter_ephemeral_boards']).filter_ephemeral_boards(service, service.dungeon_map.list_boards()),
        '/api/graphrag/status': lambda: __import__('dungeon_coordinator.cross_run_recall', fromlist=['recall_status']).recall_status(service),
        '/api/status': lambda: service.status(),
        '/api/models': lambda: {'models': service.models.available()},
        '/api/model-connections': lambda: model_connections(service.config),
        '/api/run-privacy': lambda: run_privacy_status(service.config, service.dungeon_map.load()),
        '/api/jobs': lambda: {'jobs': _recent_jobs(service)},
        '/api/programs/runs': lambda: __import__('dungeon_coordinator.program_runs', fromlist=['start']).listed(service),
    }


def _build_post_actions(service):
    return {
        '/api/graphrag/query': lambda p: __import__('dungeon_coordinator.cross_run_recall', fromlist=['query_recall']).query_recall(service, p),
        '/api/model-connections/preflight': lambda p: local_model_preflight(service.config, p),
        '/api/conversations/start': lambda _p: service.chats.start(),
        '/api/owl-runs': lambda p: service.owl_runners.start(p.get('kind'), p.get('prompt'), conversation_id=p.get('conversation_id'),
                                                             engine=p.get('engine'), shape=p.get('shape')),
        '/api/conversations/message': lambda p: _conversation_message(service, p),
        '/api/requests/scout/start': lambda p: start_prepared_scout(service, **p),
        '/api/library/search': lambda p: service.library.search(p.get('query', ''), kind=p.get('kind')),
        '/api/phases/search': lambda p: service.phases.search(
            p.get('query', ''), operation=p.get('operation') or None,
            catalog_id=p.get('catalog_id') or None, limit=p.get('limit', 12),
        ),
        '/api/phases/register': lambda p: service.phases.register_catalog(p['path']),
        '/api/phases/compose': lambda p: service.designer.compose_from_phases(
            p.get('goal', ''), rooms=p.get('rooms'), starter_files=p.get('starter_files'), input_text=p.get('input_text', ''),
        ),
        '/api/phases/impact': lambda p: service.phases.impact(p.get('changed', [])),
        '/api/rooms/new': lambda p: new_room_from_description(service, p.get('description'), p.get('after_room_id')),
        '/api/rooms/assist': lambda p: room_assist(service, p.get('room_id'), p.get('message'), p.get('history') or []),
        '/api/phases/station-demo': lambda p: service.designer.create_station_demo(str(p.get('station_id') or '')),
        '/api/topologies/reconfigure': lambda p: reconfigure_topology(
            p['profile_id'], unplug_slots=p.get('unplug_slots'), inject_rooms=p.get('inject_rooms'),
            slot_overrides=p.get('slot_overrides'),
            custom_edges=[tuple(e) for e in p['custom_edges']] if p.get('custom_edges') is not None else None,
        ),
        '/api/topologies/demo-gates': lambda p: service.designer.create_gate_calibration_draft(poisoned=bool(p.get('poisoned', False))),
        '/api/skills/decompose': lambda p: (
            decompose_library_skill(service.library, p['item_id'], designer=service.designer)
            if p.get('item_id')
            else decompose_skill_markdown(p.get('markdown_text', ''), skill_name=p.get('skill_name', 'custom-skill'), designer=service.designer)
        ),
        '/api/conversions': lambda p: service.conversions.record(p),
        '/api/conversions/rules/review': lambda p: service.conversions.review_rule(
            p['rule_id'], p['decision'], check_kind=p.get('check_kind', ''), check_expected=p.get('check_expected'), notes=p.get('notes', ''),
        ),
        '/api/retrievals/promote': lambda p: service.conversions.promote_discovery(
            p['event_id'], title=p.get('title', ''), topic_tags=p.get('topic_tags', ''), content=p.get('content', ''),
        ),
        '/api/prompt/route': lambda p: route_prompt(service, p.get('prompt', ''), mode=p.get('mode', 'auto')),
        '/api/parts/change': lambda p: change_part(service, **p),
        '/api/gate-proofs/prove': lambda p: __import__(__package__ + '.gate_proof_at', fromlist=['http_prove']).http_prove(service, p),
        '/api/parts/candidates': lambda p: part_candidates(service, **p),
        '/api/levels/add': lambda p: add_module_level(service.dungeon_map, service.module_library, **p),
        '/api/levels/bind-entry': lambda p: bind_entry(service.dungeon_map, **p),
        '/api/handoffs/propose': lambda p: propose_handoffs(service.dungeon_map.load(), **p),
        '/api/handoffs/apply': lambda p: apply_handoff_proposal(service.dungeon_map, **p),
        '/api/doctors/start': lambda p: service.doctors.start(**p),
        '/api/doctors/answer': lambda p: service.doctors.answer(**p),
        '/api/doctors/run': lambda p: service.doctors.run(**p),
        '/api/doctors/repair': lambda p: service.doctors.repair(**p),
        '/api/requests/prepare': lambda p: service.requests.prepare(p.get('prompt', ''), attachments=p.get('attachments'), mode=p.get('mode', 'use'), reuse_request_id=p.get('reuse_request_id'), test_room_ids=p.get('test_room_ids'), attachment_bindings=p.get('attachment_bindings'), board_id=p.get('board_id'), board_revision_id=p.get('board_revision_id'), input_values=p.get('input_values'), privacy_mode=p.get('privacy_mode'), pathfinder=p.get('pathfinder', False), **({'route': p['route']} if p.get('route') is not None else {})),
        '/api/one-dungeon/run': lambda p: __import__('dungeon_coordinator.one_dungeon', fromlist=['start_run']).start_run(service, p),
        '/api/one-dungeon/build': lambda p: __import__('dungeon_coordinator.one_dungeon', fromlist=['build']).build(service, only=p.get('only'), which=p.get('modules')),
        '/api/room-tester/inspect': lambda p: inspect_room_test(service, **p),
        '/api/pieces/find': lambda p: find_contract_pieces(service, **p),
        **{'/api/module-builder/' + operation: (lambda p, op=operation: service.doctors.build_interview(op, **p))
           for operation in ('start', 'draft', 'seed', 'propose', 'answer', 'source-fact', 'confirm', 'packet', 'use-for-room',
                             'question-context', 'question-proposal', 'accept-questions', 'dismiss-questions',
                             'evidence', 'remove-evidence', 'evidence-fact',
                             'workflow-context', 'workflow-proposal', 'workflow-apply', 'workflow-dismiss',
                             'purpose-proposal', 'accept-purposes', 'dismiss-purposes',
                             'purpose-confirm', 'purpose-set', 'purpose-drop')},
        '/api/room-workshop/start': lambda p: service.doctors.start_interview(**p),
        '/api/room-workshop/answer': lambda p: service.doctors.revise_interview(**p),
        '/api/room-workshop/preview': lambda p: service.doctors.preview_interview(**p),
        '/api/room-workshop/apply': lambda p: service.doctors.apply_interview(**p),
        '/api/room-workshop/prepare-test': lambda p: service.doctors.prepare_interview_test(**p),
        '/api/room-workshop/coach': lambda p: coach_interview(service, **p),
        '/api/room-workshop/interpret': lambda p: service.doctors.interpret_source(p['session_id'], revision=p['revision'], goal=p.get('goal', '')),
        '/api/requests/run': lambda p: _requests_run(service, p),
        '/api/programs/run': lambda p: __import__('dungeon_coordinator.program_runs', fromlist=['start']).start(service, p),
        '/api/programs/call': lambda p: __import__('dungeon_coordinator.program_runs', fromlist=['start']).call(service, p),
        '/api/requests/scout': lambda p: service.requests.run_scout(**p),
        '/api/pathfinder/andon/preview': lambda p: preview_andon(service, p),
        '/api/pathfinder/andon/request': lambda p: request_andon(service, p),
        '/api/pathfinder/run': lambda p: service.pathfinder.run_from_board(p),
        '/api/rooms/answer': lambda p: __import__('dungeon_coordinator.handed_rooms', fromlist=['answer']).answer(service, p),
        '/api/pathfinder/path': lambda p: __import__('dungeon_coordinator.scout_run', fromlist=['start']).start(service, p),
        '/api/grill/start': lambda p: _grill_start(service, p),
        '/api/grill/answer': lambda p: service.grills.answer(**p),
        '/api/grill/confirm': lambda p: service.grills.confirm(**p),
        '/api/grill/run': lambda p: service.grills.run_downstream(**p),
        '/api/pathfinder/crystallize': lambda p: service.pathfinder.crystallize_run(p['run_id'], service.dungeon_map, board_id=p.get('board_id', '')),
        '/api/web/next': lambda p: next_logical_rooms(service, p['node_id'], outcome=p.get('outcome', 'pass'), goal=p.get('goal', ''), limit=int(p.get('limit', 8))),
        '/api/web/directions': lambda p: find_goal_directions(service, p.get('goal', ''), start_node=p.get('start_node', 'START'), use_system1_rerank=bool(p.get('use_system1_rerank', False))),
        '/api/web/materialize': lambda p: materialize_route_to_board(service, route_nodes=p['nodes'], goal=p.get('goal', ''), board_id=p.get('board_id', '')),
        '/api/module-library/refresh': lambda _p: service.module_library.refresh(),
        '/api/module-library/presentation': lambda p: service.module_library.update_presentation(**p),
        '/api/module-library/support-tools': lambda _p: {'modules': [
            {'module_id': m['module_id'], 'name': m['name']} for m in service.module_library.register_support_tools()]},
        '/api/room-web/next': lambda p: service.room_web.resolve(p['node_id'], outcome=p.get('outcome', 'pass'), visits=p.get('visits')),
        '/api/room-web/search': lambda p: service.room_web.search(p.get('query', '')),
        '/api/room-web/transition': lambda p: service.room_web.set_transition(**p),
        '/api/module-library/from-board-room': lambda p: service.module_library.room_from_board(service.dungeon_map.load(), **p),
        '/api/module-library/import-markdown': lambda p: service.module_library.import_markdown(**p),
        '/api/module-library/convert-skill': lambda p: service.module_library.convert_skill(p['item_id']),
        '/api/module-library/fork-room': lambda p: service.module_library.fork_room(**p),
        '/api/dungeon-map/from-module': lambda p: service.dungeon_map.from_module(service.module_library, p['module_id'], room_id=p.get('room_id')),
        '/api/dungeon-map/add-module-room': lambda p: service.dungeon_map.add_module_room(service.module_library, p['module_id'], room_id=p.get('room_id'), after_room_id=p.get('after_room_id')),
        '/api/dungeon-map/fork-room': lambda p: service.dungeon_map.fork_room(**p),
        '/api/module-library/fork': lambda p: service.module_library.fork(p['module_id'], label=p['label'], room_edits=p['room_edits']),
        '/api/dungeon-map': lambda p: service.dungeon_map.save(p),
        '/api/dungeon-map/preset': lambda p: service.dungeon_map.apply_preset(p['profile_id']),
        '/api/dungeon-map/center': lambda _p: service.dungeon_map.center(),
        '/api/dungeon-map/layout': lambda p: service.dungeon_map.auto_layout(p if p.get('rooms') else None),
        '/api/dungeon-map/compile': lambda p: service.dungeon_map.compile_to_draft(service.designer, map_override=p if p.get('rooms') else None),
        '/api/dungeon-map/fork': lambda p: service.dungeon_map.fork(p.get('label', ''), board_override=p.get('board')),
        '/api/dungeon-map/edge-meta': lambda p: service.dungeon_map.save_edge_meta(p['edge_key'], purpose=p.get('purpose', ''), explanation=p.get('explanation', '')),
        '/api/dungeon-map/open': lambda p: service.dungeon_map.load_board(p['board_id']),
        '/api/dungeon-map/from-skill': lambda p: service.dungeon_map.from_skill(service.library, p['item_id'], attach_gates=bool(p.get('attach_gates', False))),
        '/api/dungeon-map/test-room': lambda p: service.dungeon_map.test_single_room(
            service.designer, p['room_id'], task_input=p.get('task_input', ''),
            check_kind=p.get('check_kind', 'non_empty'), check_expected=p.get('check_expected'),
        ),
        '/api/drafts': lambda p: service.designer.create(p.get('goal'), p.get('input_text', ''), p.get('query', ''), p.get('library_ids')),
        '/api/drafts/save': lambda p: service.designer.save(p['draft_id'], p['draft']),
        '/api/drafts/admit': lambda p: service.designer.admit(p['draft_id'], p['review_digest'], execution_purpose=p.get('execution_purpose', 'use')),
        '/api/chat': lambda p: service.chat(p.get('message'), history=p.get('history')),
        '/api/front-door': lambda p: _front_door(service, p),
        **__import__(__package__ + '.chat_door', fromlist=['post_actions']).post_actions(service),  # chat_door import post_actions: {} unless "chat_door" is on
        **__import__(__package__ + '.foxbot_bridge', fromlist=['post_actions']).post_actions(service),  # foxbot_bridge import post_actions: {} unless "foxbot_bridge" is on
        '/api/jobs': lambda p: service.submit(
            p.get('cards'), name=p.get('name', 'Dungeon'), room_models=p.get('room_models'),
            room_souls=p.get('room_souls'), room_modes=p.get('room_modes'), room_stations=p.get('room_stations'),
            execution_purpose=p.get('execution_purpose', 'use'),
        ),
        '/api/triage/decision': lambda p: save_review_decision(service, p),
        '/api/demo': lambda p: service.make_demo(p.get('first', 'local-worker'), p.get('second', 'local-reviewer')),
        '/api/pause': lambda p: service.pause(p['job_id']),
        '/api/resume': lambda p: service.resume(p['job_id']),
    }


def _grill_start(service, payload):
    if "task" in payload:
        return service.grills.start_chat(**payload)
    return service.grills.start(**payload)


def _conversation_message(service, payload):
    allowed = {'conversation_id', 'turn_id', 'message', 'mode', 'room_id'}
    if not {'conversation_id', 'turn_id', 'message'} <= set(payload) <= allowed:
        raise ValueError('Chat turns accept only conversation_id, turn_id, message, mode and room_id')
    mode = payload.get('mode', 'dungeon')
    if mode not in ('dungeon', 'chat'):
        raise ValueError('Chat mode must be dungeon or chat')
    room_id = payload.get('room_id')
    if room_id is not None and (not isinstance(room_id, str) or not 0 < len(room_id) <= 200):
        raise ValueError('room_id must be a short room identifier')
    extra = {'room_id': room_id} if room_id else {}
    return service.chats.send(payload['conversation_id'], payload['turn_id'], payload['message'], mode=mode, **extra)


def handler_for(service):
    ts_hosts = _allowed_tailscale_hosts(getattr(service, 'config', {}) or {})
    get_actions = _build_get_actions(service)
    post_actions = _build_post_actions(service)
    # Freeze one coherent frontend generation with this backend's route table.
    assets = {path: ((PACKAGE / 'static' / name).read_bytes(), kind) for path, (name, kind) in _STATIC_ASSETS.items()}
    ui_bundle = ';\n'.join((PACKAGE / 'static' / name).read_text() for name in _UI_SCRIPTS).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def local_host(self):
            host = (self.headers.get('Host') or '').strip().lower()
            return host in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}', *ts_hosts)

        def send(self, status, value, content_type='application/json'):
            data = json.dumps(value).encode() if content_type == 'application/json' else value
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self.local_host():
                return self.send(403, {'error': 'Loopback host required'})
            path = urlparse(self.path).path
            if path == '/ui.js':
                return self.send(200, ui_bundle, 'text/javascript')
            if path == '/favicon.ico':
                return self.send(204, b'', 'image/x-icon')
            if path in _STATIC_ASSETS:
                content, kind = assets[path]
                return self.send(200, content, kind)
            if path in get_actions:
                try:
                    result = get_actions[path]()
                except (OSError, ValueError, KeyError, RuntimeError) as exc:
                    return self.send(503, {'error': str(exc)[:500]})
                return self.send(200, result)
            if path == '/api/level-store':
                from .level_store_shadow import http_view
                try:
                    return self.send(*http_view(service, urlparse(self.path).query))
                except (OSError, ValueError, KeyError, RuntimeError) as exc:
                    return self.send(503, {'error': str(exc)[:500]})
            prefixed = _get_prefix_response(path, service)
            if prefixed is not None:
                return self.send(*prefixed)
            return self.send(404, {'error': 'Not found'})

        def do_POST(self):
            origin = self.headers.get('Origin')
            own_origins = (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}', *(f'https://{h}' for h in ts_hosts))
            if not self.local_host() or self.headers.get('X-Dungeon-Request') != '1' or (origin and origin not in own_origins):
                return self.send(403, {'error': 'Same-origin local console request required'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                request_path = urlparse(self.path).path
                limit = 4 * 1024 * 1024 if request_path in ('/api/chat-door/run', '/api/requests/prepare', '/api/dungeon-map', '/api/dungeon-map/compile', '/api/dungeon-map/layout', '/api/dungeon-map/fork', '/api/programs/run', '/api/programs/call') else 65536
                if not 0 < length <= limit or self.headers.get_content_type() != 'application/json':
                    return self.send(400, {'error': f'JSON request under {limit} bytes required'})
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('JSON object required')
                action = post_actions.get(urlparse(self.path).path)
                if action is None:
                    return self.send(404, {'error': 'Not found'})
                self.send(200, action(payload))
            except (KeyError, ValueError, TypeError, OSError, RuntimeError) as exc:
                self.send(400, {'error': str(exc)[:500]})
    return Handler


def serve(service, port=8090):
    server = DungeonHTTPServer(('127.0.0.1', port), handler_for(service))
    service.http_port = server.server_port  # a Python program the engine starts is told where to ask (program_runs.py)
    print(f'Hermes Dungeon OS console: http://127.0.0.1:{server.server_port}', flush=True)
    def stop(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
    try:
        service.start()
        server.serve_forever()
    finally:
        server.server_close()
        service.close()
