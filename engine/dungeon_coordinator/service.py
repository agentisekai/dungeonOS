"""Thin Hermes coordinator service: persistent queue, local Fox front desk, bounded drain."""
from __future__ import annotations

from contextvars import copy_context
from dataclasses import asdict
import json
import os
import re
import shlex
import shutil
from pathlib import Path
import threading
import uuid

from dsh.dispatcher import parse_mission_card, plan_waves
from .queue_lanes import QueueLanes, worker_lane_count
from .coordinator import ThinDungeonCoordinator
from .models import load_config, inference_route_status, front_desk_model
from .model_routes import configured_models
from .store import RunnerStore
from .worker import ModelRoomRunner, gate_fingerprints, station_fingerprints, source_input_fingerprints
from .designer import DungeonDesigner
from .library import CapabilityLibrary
from .phase_bridge import PhaseLibraryBridge
from .conversions import ConversionLedger
from .dungeon_map import DungeonMapStore
from .skill_compiler import decompose_library_skill
from .stations import classify_determinism, get_station, list_stations
from .topologies import list_topologies
from .pathfinder_runner import PathfinderOrchestrator
from .decision_web import find_goal_directions
from .prompt_router import route_prompt
from .module_library import ModuleLibrary
from .room_web import RoomWeb
from .request_intake import RequestIntake
from .doctor_sessions import DoctorWorkbench
from .grill_sessions import GrillSessions


from .install_defaults import approved_roots as _approved_roots

_APPROVED_CARD_ROOTS = _approved_roots()


def _work_roots(config, runtime_root):
    from .kernel_bootstrap import require_fast_mount
    extra = config.get('approved_work_roots', _APPROVED_CARD_ROOTS)
    if not isinstance(extra, (list, tuple)) or any(not isinstance(path, (str, Path)) or not str(path).strip() for path in extra):
        raise ValueError('approved_work_roots must be a list of nonempty paths')
    roots = [Path(runtime_root), *[Path(path) for path in extra]]
    require_fast_mount(roots)
    roots = tuple(dict.fromkeys(path.resolve() for path in roots))
    require_fast_mount(roots)
    return roots


def _validate_queue_permit(service, context, paths, purpose, models, souls, modes, stations, admission, *, frozen_paths=None):
    from .room_qualification import validate_submission_permit
    validate_submission_permit(service, context, paths, execution_purpose=purpose,
        room_models=models or {}, room_souls=souls or {}, room_modes=modes or {},
        room_stations=stations or {}, admission=admission, frozen_paths=frozen_paths)


class DungeonService:
    def __init__(self, config=None, *, store=None, models=None, archive=None):
        self.config = config or load_config()
        from . import limits
        limits.configure(self.config)   # dungeon_room_limit, run_step_limit
        self.max_concurrent_dungeons = worker_lane_count(self.config)
        from .kernel_bootstrap import configure_kernel
        configure_kernel(self.config['kernel_root'])
        self.root = Path(self.config['runtime_root'])
        from .shared_archive import configure as configure_shared_archive
        configure_shared_archive(self.config.get('shared_archive_root'))
        self.approved_work_roots = _work_roots(self.config, self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        for folder in ('skills', 'plugins', 'jobs'):
            (self.root / folder).mkdir(exist_ok=True)
        self.store = store or RunnerStore(self.config)
        self.store.ensure_schema()
        self.coordinator = ThinDungeonCoordinator(store=self.store, work_root=self.root / 'cards')
        self.models = configured_models(self.config, models)
        self.runner = ModelRoomRunner(self.config, self.store, models=self.models)
        self.stop_event, self.wake_event = threading.Event(), threading.Event()
        self.worker = None
        self.review_lock = threading.Lock()
        self._privacy_lock, self._privacy_detectors = threading.RLock(), {}
        self.last_worker_error = None
        self._worker_admission_lock = threading.RLock()
        self._worker_lanes = QueueLanes(self.store, lambda job: self.runner(job),
            count=self.max_concurrent_dungeons, stop=self.stop_event, wake=self.wake_event,
            admission_lock=self._worker_admission_lock,
            error_changed=lambda value: setattr(self, 'last_worker_error', value))
        self._lease = None
        self.library = CapabilityLibrary(self.root)
        self.module_library = ModuleLibrary(self.root, self.library)
        self.module_library.register_support_tools()
        self.room_web = RoomWeb(self.module_library)
        catalog_roots = self.config.get('phase_catalog_roots')
        self.phases = PhaseLibraryBridge(
            self.root,
            [Path(p) for p in catalog_roots] if catalog_roots is not None else None,
            designer_root=self.root / 'designer',
            store=self.store,
            approved_roots=self.approved_work_roots,
        )
        self.conversions = ConversionLedger(self.root)
        self.dungeon_map = DungeonMapStore(self.root, conversions=self.conversions, store=self.store)
        self.designer = DungeonDesigner(self)
        self.pathfinder = PathfinderOrchestrator(self)
        self.requests = RequestIntake(self)
        from .gate_proof_at import attach as _gate_proof_attach
        _gate_proof_attach(self)
        from .room_qualification import board_qualification, validate_worker_job
        self._summary_kept = {}

        def _normal_use_summary_recent(board):
            """For display with a level. Reused for the owner's window for the same saved revision."""
            import time
            ttl = self.config.get('runtime_identity_ttl_seconds', 0)
            if type(ttl) not in (int, float) or not 0 < ttl <= 60:
                return board_qualification(self, board)
            key = (board.get('dungeon_id'), board.get('revision_id'))
            kept = self._summary_kept.get(key)
            if kept is not None and time.monotonic() - kept[0] < ttl:
                return kept[1]
            value = board_qualification(self, board)
            if len(self._summary_kept) > 64:
                self._summary_kept.clear()
            self._summary_kept[key] = (time.monotonic(), value)
            return value

        self.dungeon_map.normal_use_summary = _normal_use_summary_recent
        from .runtime_identity import execution_runtime_identity
        self.runner.runtime_identity = lambda room: execution_runtime_identity(self, room)
        self.runner.validate_normal_use = lambda job: validate_worker_job(self, job)
        from .run_privacy import issue_worker_context
        self.runner.privacy_context = lambda *args: issue_worker_context(self, *args)
        self.doctors = DoctorWorkbench(self)
        self.grills = GrillSessions(self)
        from .chat_archive import ProvenanceChatArchive
        from .chat_sessions import ChatSessions
        self.chats = ChatSessions(self, archive if archive is not None else ProvenanceChatArchive(self.config))
        from .privacy_filter import CloudFilter
        self.cloud_filter = CloudFilter(self)
        self.owl_mind = self._build_owl_mind()
        from .owl_runner import OwlRunners
        self.owl_runners = OwlRunners(self)

    def start(self):
        with self._worker_admission_lock:
            if self.stop_event.is_set():
                raise ValueError('This Dungeon OS service is closed; create a new service to restart')
            if self.worker and self.worker.is_alive():
                return
            import fcntl
            self._lease = (self.root / 'worker.lock').open('a')
            try:
                fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.store.recover_interrupted()
                context = copy_context()
                self.worker = threading.Thread(target=context.run, args=(self._work,),
                                               daemon=True, name='hermes-dungeon-worker')
                self.worker.start()
            except BlockingIOError:
                self._lease.close()
                self._lease = None
                raise ValueError('The Dungeon OS worker is already running') from None
            except BaseException:
                self._lease.close()
                self._lease = None
                raise

    def close(self):
        with self._worker_admission_lock:
            self.stop_event.set()
            self.wake_event.set()
            if self.worker:
                lanes = self._worker_lanes.snapshot()['lanes']
                active = {row[key] for row in lanes for key in ('job_id', 'error_job_id') if row[key]}
                active.update(job['job_id'] for job in self.store.list_jobs() if job['status'] == 'RUNNING')
                for job_id in sorted(active):
                    try:
                        self.store.request_checkpoint_pause(job_id)
                    except ValueError:
                        pass
        from .scout_progress import wait_for_scouts
        if not wait_for_scouts(self, timeout=240):
            raise RuntimeError('Scout has not reached a shutdown checkpoint; its retained receipt remains incomplete')
        if not self.chats.wait_for_idle(timeout=240):
            raise RuntimeError('Chat is still saving an active turn; shutdown is incomplete')
        if self.worker:
            self.worker.join()
        if self._lease:
            self._lease.close()
            self._lease = None

    def _work(self):
        try:
            self._worker_lanes.run()
        except (RuntimeError, OSError) as exc:
            self.last_worker_error = type(exc).__name__
            with self._worker_admission_lock:
                self.stop_event.set()
                self.wake_event.set()

    def queue_status(self):
        live = bool(self.worker and self.worker.is_alive())
        lock_path = self.root / 'worker.lock'
        if self.worker is None and lock_path.exists():
            import fcntl
            with lock_path.open('a') as lease:
                try:
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    live = True
        return {'queue': self.store.stats(), 'worker_running': live, 'worker_error': self.last_worker_error}

    def status(self):
        routing = inference_route_status(self.config)
        return {**self.queue_status(), 'pid': os.getpid(),
                'startup_owner': os.environ.get('XPC_SERVICE_NAME', 'session'),
                'worker_lanes': self._worker_lanes.snapshot(), 'cloud_enabled': bool(routing['permitted_remote_aliases']),
                'inference_routing': routing,
                'inherited_skills': [], 'inherited_plugins': [],
                'souls': ['fox', 'room-worker', 'room-reviewer', 'dungeon-designer'],
                'phase_catalogs': len(self.phases.list_catalogs()['catalogs']),
                'stations': [s['station_id'] for s in list_stations()],
                'topologies': [p['profile_id'] for p in list_topologies()['profiles']],
                'dungeon_map': self.dungeon_map.active_summary(),
                'tailscale_urls': [f'https://{h}' for h in (self.config.get('tailscale_hosts') or [])],
                'conversions': {
                    'total_records': self.conversions.summary(limit=1)['total_records'],
                    'pending_rules': self.conversions.summary(limit=1)['pending_rules'],
                },
                'pathfinder': {'total_runs': len(self.pathfinder.list_runs(limit=100)['runs'])},
                'retrievals': {'total': self.conversions.retrieval_summary(limit=1)['total_retrievals']},
                'decision_web': {
                    'reinforced_edges': self.conversions.path_telemetry_summary(limit=1)['total_edges'],
                    'tracked_skills': self.conversions.path_telemetry_summary(limit=1)['total_progressions'],
                },
                'determinism': {
                    'control_plane': 'deterministic',
                    'offline_gates': 'deterministic',
                    'station_rooms': 'deterministic',
                    'model_rooms': 'probabilistic_gated',
                    'production_hermes': 'separate_unchanged',
                }}

    def submit(self, card_paths, *, name='Dungeon', room_models=None, room_souls=None, room_modes=None, room_stations=None, admission=None, execution_purpose='use', qualification_context=None):
        if self.stop_event.is_set():
            raise ValueError('Dungeon OS is shutting down; no new jobs are admitted')
        from .room_qualification import public_permit_context
        _validate_queue_permit(self, qualification_context, card_paths, execution_purpose,
            room_models, room_souls, room_modes, room_stations, admission)
        if not isinstance(card_paths, list) or not 1 <= len(card_paths) <= __import__('dungeon_coordinator.limits', fromlist=['steps']).steps():
            raise ValueError('Provide 1–32 mission cards')
        if (
            (room_models is not None and not isinstance(room_models, dict))
            or (room_souls is not None and not isinstance(room_souls, dict))
            or (room_modes is not None and not isinstance(room_modes, dict))
            or (room_stations is not None and not isinstance(room_stations, dict))
        ):
            raise ValueError('Room model, soul, mode, and station assignments must be JSON objects')
        paths = [str(Path(p).resolve(strict=True)) for p in card_paths]
        if any(not any(Path(path).is_relative_to(root) for root in self.approved_work_roots) for path in paths):
            raise ValueError('Mission cards must live in an approved work root')
        if any(Path(p).stat().st_size > 65536 for p in paths):
            raise ValueError('Mission cards must be under 64 KiB')
        cards = [parse_mission_card(p) for p in paths]
        plan_waves(cards)
        for card in cards:
            if not any(Path(card.card_path).is_relative_to(root) and Path(card.workspace_root).resolve().is_relative_to(root) for root in self.approved_work_roots):
                raise ValueError('Mission cards and workspaces must live together in an approved work root')
        room_models = room_models or {}
        room_souls = room_souls or {}
        room_modes = room_modes or {}
        room_stations = room_stations or {}
        routes = {c.room_id: room_models.get(c.room_id, self.config['default_model']) for c in cards}
        roles = {c.room_id: room_souls.get(c.room_id, 'room-worker') for c in cards}
        modes = {c.room_id: room_modes.get(c.room_id, 'model') for c in cards}
        if any(r not in self.config['models'] for r in routes.values()):
            raise ValueError('Unknown model route')
        if any(r not in ('room-worker', 'room-reviewer') for r in roles.values()):
            raise ValueError('Legacy souls are not admitted')
        if any(m not in ('model', 'station') for m in modes.values()):
            raise ValueError('Room mode must be model or station')
        stations = {}
        for c in cards:
            if modes[c.room_id] == 'station':
                sid = room_stations.get(c.room_id)
                get_station(sid)
                stations[c.room_id] = sid
        st_fps = station_fingerprints(cards, modes, stations)
        job_dir = self.root / 'cards' / uuid.uuid4().hex
        job_dir.mkdir(parents=True)
        frozen = []
        for idx, path in enumerate(paths):
            copy = job_dir / f'{idx:02d}_{Path(path).name}'
            copy.write_bytes(Path(path).read_bytes())
            frozen.append(str(copy))
        gate_hashes = gate_fingerprints(cards)
        input_hashes = source_input_fingerprints(cards)
        _validate_queue_permit(self, qualification_context, paths, execution_purpose,
            routes, roles, modes, stations, admission, frozen_paths=frozen)
        with self._worker_admission_lock:
            if self.stop_event.is_set():
                raise ValueError('Dungeon OS is shutting down; no new jobs are admitted')
            job = self.coordinator.store.enqueue(str(name)[:120], frozen, backend='docker-local-model', max_workers=1,
                metadata={
                    'room_models': routes,
                    'room_souls': roles,
                    'room_modes': modes,
                    'room_stations': stations,
                    'station_fingerprints': st_fps,
                    'determinism_class': classify_determinism(modes),
                    'fresh_session': uuid.uuid4().hex,
                    'execution_mode': 'strict-local',
                    'skills': [],
                    'plugins': [],
                    'gate_fingerprints': gate_hashes,
                    'source_input_fingerprints': input_hashes,
                    'admission': admission,
                    'execution_purpose': execution_purpose,
                    'qualification_binding': public_permit_context(qualification_context),
                })
            from .run_privacy import bind_request_job
            bind_request_job(self, public_permit_context(qualification_context), job.job_id)
        self.wake_event.set()
        return asdict(job)

    def pause(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r'dng_[0-9a-f]{12}', job_id):
            raise ValueError('Invalid job ID')
        return asdict(self.store.request_checkpoint_pause(job_id))

    def resume(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r'dng_[0-9a-f]{12}', job_id):
            raise ValueError('Invalid job ID')
        from .room_qualification import validate_worker_job
        validate_worker_job(self, self.store.get_job(job_id))
        with self._worker_admission_lock:
            if self.stop_event.is_set():
                raise ValueError('Dungeon OS is shutting down; no jobs are resumed')
            result = asdict(self.store.resume_from_checkpoint(job_id))
        self.wake_event.set()
        return result

    def _chat_subsystem(self, text: str, low: str):
        if low.startswith('directions '):
            dirs = find_goal_directions(self, text[11:].strip())
            top = dirs['routes'][0]
            return {'reply': f"Best route ({top['label']}): {' -> '.join(top['nodes'])} (p_pass={top['estimated_pass_prob']}, cost={top['total_cost']})", 'source': 'decision-web', 'directions': dirs}
        if low.startswith('route '):
            routed = route_prompt(self, text[6:])
            return {'reply': f"Route: {routed['recommended_mode']} ({routed['confidence']}) — {routed['reason']}", 'source': 'prompt-router', 'routing': routed}
        if low in ('retrievals', 'retrieval') or low.startswith('retrievals '):
            ret = self.conversions.retrieval_summary(limit=20)
            return {'reply': f"Retrievals: {ret['total_retrievals']} logged ({ret['librarian_hits']} librarian, {ret['researcher_hits']} researcher, {ret['promoted_count']} promoted).", 'source': 'retrieval-ledger', 'retrievals': ret}
        if low == 'pathfinder' or low.startswith('pathfinder '):
            arg = text[10:].strip()
            if arg:
                routed = route_prompt(self, arg, mode='pathfinder')
                reply = ('This goal needs a dungeon plan first; no relevant saved board is ready.'
                         if routed.get('planning_required') else
                         f"Pathfinder seed ready on board {routed['pathfinder_seed']['board_id']}.")
                return {'reply': reply, 'source': 'pathfinder', 'routing': routed}
            runs = self.pathfinder.list_runs(limit=20)
            return {'reply': f"Pathfinder runs: {len(runs['runs'])} recorded.", 'source': 'pathfinder', 'pathfinder': runs}
        if low in ('board', 'dungeon map') or low.startswith('board '):
            board = self.dungeon_map.load()
            return {'reply': f"DungeonBoard {board['dungeon_id']}: {len(board['rooms'])} rooms synced with run_telemetry.sqlite.", 'source': 'dungeon-board', 'dungeon_map': board}
        if low == 'topologies' or low.startswith('topologies '):
            topos = list_topologies()
            reply = '\n'.join(f"{p['profile_id']}: {p['label']} ({p['room_count']} rooms, {p['wave_count']} waves)" for p in topos['profiles'])
            return {'reply': reply, 'source': 'topology-engine', 'topologies': topos}
        if low.startswith('decompose '):
            compiled_res = decompose_library_skill(self.library, text[10:].strip(), designer=self.designer)
            draft = compiled_res['draft']
            return {
                'reply': f"Compiled skill {compiled_res['compiled']['skill_name']} into {draft['draft_id']} ({len(compiled_res['compiled']['rooms'])} workflow steps, checks: [], installed: False).",
                'source': 'skill-compiler',
                'draft_id': draft['draft_id'],
                'draft': draft,
                'compiled': compiled_res['compiled'],
            }
        if low == 'conversions' or low.startswith('conversions '):
            summary = self.conversions.summary(limit=20)
            return {'reply': f"Conversions: {summary['total_records']} records, {summary['pending_rules']} candidate gate rules pending review.", 'source': 'conversion-ledger', 'conversions': summary}
        return None

    def chat(self, message, *, history=None):
        return self.chats.legacy(message, history=history)

    def _build_owl_mind(self):
        """Fox on the bounded mind (owner, 2026-11-27). Off only when owl_bounded_mind is false."""
        if self.config.get('owl_bounded_mind') is False:
            return None
        from .models import LocalModels
        from .owl_mind import ChronicleIndex, OwlMind, local_route
        from .bounded_mind.integration import PublicSkillDiscoveryAdapter
        alias = front_desk_model(self.config)
        route = (self.config.get('models') or {}).get(alias)
        if not (isinstance(self.models, LocalModels) and local_route(route)):
            return None  # the mind reads the owner's chronicle, so it runs only on a local model
        from .bounded_mind.ollama_adapter import OllamaBoundedModel
        model = OllamaBoundedModel(endpoint=route['endpoint'], model_name=route['model'], num_ctx=8192,
                                   num_predict=1200, timeout_seconds=90)
        index = self.config.get('owl_chronicle_index')
        memory = None
        if self.config.get('owl_memory_db'):
            from .owl_memory_pg import PgMemory
            memory = PgMemory(str(self.config['owl_memory_db']))
        return OwlMind(self.root / 'owl-mind', model=model, describe=self._owl_situation,
                       memory=memory, memory_writable=self.config.get('owl_memory_write') is True,
                       chronicle_search=ChronicleIndex(index).search if index else None,
                       library_lookup=PublicSkillDiscoveryAdapter(self.library), find_dungeons=self._owl_dungeons,
                       catalog=self._owl_catalog)

    def _owl_catalog(self):
        """What is already built: saved boards and how big the module library is."""
        boards = self.dungeon_map.list_boards().get('boards', [])
        return {'saved_dungeons': [b.get('label') or b.get('board_id') for b in boards][:40], 'saved_count': len(boards)}

    def _owl_dungeons(self, text):
        """Always check dungeons: saved boards that match this request, best first."""
        routed = route_prompt(self, text)
        labels = {m.get('board_id'): m.get('label') for m in self.dungeon_map.list_boards().get('boards', [])}
        boards = [{'dungeon': labels.get(b['board_id']) or b['board_id'], 'why': str(b.get('reason') or routed.get('reason') or '')[:160]}
                  for b in (routed.get('matched_boards') or [])[:3]]
        return {'dungeons': boards, 'note': 'none of the saved dungeons fit' if not boards else 'offer the best one with offer_dungeon'}

    def _owl_situation(self):
        """What Fox sees of the present: board, rooms, privacy, engines, recent turns and the owner's tone."""
        from .owl_mind import read_tone
        from .run_privacy import private_project
        import datetime as _dt
        context = getattr(self, '_owl_turn_context', None) or {}
        text = context.get('text', '')
        clock = _dt.datetime.now().astimezone()
        now = {'now': clock.strftime('%A %Y-%m-%d %H:%M'), 'tone': read_tone(text)['guidance']}
        try:
            board = self.dungeon_map.load()
            now['board'] = board.get('label') or board.get('dungeon_id')
            if re.search(r'\b(?:room|rooms|board|dungeon|level|map)\b', text, re.IGNORECASE) or context.get('room_id'):
                now['rooms'] = [str(r.get('label') or r.get('id'))[:40] for r in (board.get('rooms') or [])][:12]
            now['privacy_mode'] = private_project(self.config, board)
            room = next((r for r in board.get('rooms') or [] if r.get('id') == context.get('room_id')), None)
            if room is not None:
                now['open_room'] = {'label': room.get('label'), 'inputs': room.get('inputs'), 'outputs': room.get('outputs')}
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
            now['board'] = None
        from .owl_mind import continuity
        history = context.get('history') or []
        if context.get('timeline'):
            thread = continuity(text, context['timeline'], clock.astimezone(_dt.timezone.utc))
            if thread['state'] == 'same_thread':
                now['this_thread'] = thread['earlier_on_this']
            elif thread['state'] == 'check':
                now['continuity'] = thread['note']
        elif history and self._OWL_FOLLOW_UP.search(text.strip().lower()):
            now['last_exchange'] = [f"{t['role']}: {t['content'][:200]}" for t in history[-2:]]  # only for a follow-up
        if context.get('feedback'):
            now['gate_feedback'] = context['feedback']
        live = [t for t in self._owl_threads() if t['state'] in ('RUNNING', 'QUEUED', 'FAILED', 'ANDON', 'PAUSED_CHECKPOINT')]
        if live:
            now['threads'] = live[:5]
        mind = getattr(self, 'owl_mind', None)
        if mind is not None:
            soon = mind.profile.due(clock.date().isoformat(), days=1)  # a glance: later today and tomorrow only
            if soon:
                now['today_tomorrow'] = soon
        return now

    _OWL_FOLLOW_UP = re.compile(r"^(?:and|also|but|so|ok(?:ay)?|yes|yeah|no|nope|again|more|less|that|this|it|its|it's|those|them|"
                                r"same|another|what about|how about|make it|do it|try|why|then)\b|^\S+(?:\s+\S+){0,5}\??$")

    def _owl_threads(self, limit=8):
        """Everything Fox has handed off and is keeping track of: runner jobs and dungeon jobs, newest first."""
        import datetime as _dt
        def age(stamp):
            try:
                then = _dt.datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
                minutes = int((_dt.datetime.now(_dt.timezone.utc) - then).total_seconds() // 60)
                return f'{minutes}m ago' if minutes < 120 else f'{minutes // 60}h ago' if minutes < 2880 else f'{minutes // 1440}d ago'
            except (TypeError, ValueError):
                return ''
        threads = []
        try:
            for run in self.owl_runners.recent(limit):
                label = {'image': 'picture', 'research': 'research', 'task': 'document'}.get(run.get('kind'), run.get('kind'))
                threads.append({'thread': run['run_id'], 'who': label, 'what': str(run.get('prompt') or '')[:70],
                                'state': run.get('state'), 'when': age(run.get('started_at'))})
        except (OSError, ValueError, AttributeError):
            pass
        try:
            from .front_door import takeovers
            for row in takeovers(self):
                if row.get('path_made') or row.get('finished'):
                    # the result is the answer the owner is waiting for: shown whole, not cut to a line
                    threads.append({'thread': row.get('run_id') or 'pathfinder',
                                    'who': 'pathfinder made a path' if row.get('path_made') else 'pathfinder: a module finished',
                                    'what': (str(row.get('text') or '')[:50] + ' — ' + str(row.get('summary') or '')[:2400]).strip(' —'),
                                    'state': row.get('state'), 'when': age(row.get('at'))})
                    continue
                if row.get('orchestrated'):
                    threads.append({'thread': row.get('run_id') or 'pathfinder', 'who': 'pathfinder plan',
                                    'what': (str(row.get('text') or '')[:50] + ' — ' + str(row.get('summary') or '')[:300]).strip(' —'),
                                    'state': row.get('state'), 'when': age(row.get('at'))})
                    continue
                threads.append({'thread': row.get('run_id') or row['takeover_of'], 'who': 'pathfinder took over ' + str(row.get('module_id') or ''),
                                'what': (str(row.get('text') or '')[:50] + ' — ' + str(row.get('failure') or '')[:220]).strip(' —'),
                                'state': row.get('state'), 'when': age(row.get('at'))})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        try:
            for job in self.store.list_jobs()[:limit]:
                if job.get('status') in ('RUNNING', 'QUEUED', 'ANDON', 'PAUSED_CHECKPOINT', 'FAILED') or len(threads) < limit:
                    threads.append({'thread': job.get('job_id'), 'who': 'dungeon ' + str(job.get('dungeon_name') or ''),
                                    'what': str(job.get('name') or job.get('dungeon_name') or '')[:70],
                                    'state': job.get('status'), 'when': age(job.get('created_at'))})
        except (OSError, ValueError, AttributeError, RuntimeError, TypeError):
            pass
        # What the front door just did comes first: with many pictures and research runs in the list, the
        # plan the owner is waiting for used to fall off the end and was never shown.
        door = [t for t in threads if str(t.get("who") or "").startswith("pathfinder")][:3]
        return (door + [t for t in threads if t not in door])[:limit + 4]

    _OWL_THREADS_ASK = re.compile(r"^(?:ok(?:ay)?[, ]+)?(?:so[, ]+)?(?:what'?s|what is|whats) (?:running|going on|in flight|cooking|happening)|"
                                  r"^(?:what are you (?:working on|doing))|^(?:threads|where are we|anything running)\b")

    def _owl_threads_reply(self):
        threads = self._owl_threads()
        if not threads:
            return 'Nothing in flight right now.'
        mark = {'RUNNING': 'running', 'QUEUED': 'queued', 'DONE': 'done', 'CLEARED': 'done', 'FAILED': 'failed',
                'ANDON': 'stuck (andon)', 'PAUSED_CHECKPOINT': 'paused'}
        lines = [f"- {t['who']}: {t['what'] or t['thread']} · {mark.get(t['state'], str(t['state']).lower())}"
                 + (f" · {t['when']}" if t['when'] else '') for t in threads]
        busy = sum(t['state'] in ('RUNNING', 'QUEUED') for t in threads)
        return (f'{busy} running or queued. ' if busy else 'Nothing running right now. ') + 'Latest threads:\n' + '\n'.join(lines)

    def _pending_path(self, session_id):
        return self.root / 'owl-mind' / 'pending' / (re.sub(r'[^A-Za-z0-9_-]', '_', session_id)[:80] + '.json')

    def _owl_outbox(self, ids, runner, check, decision):
        """Archivist first: every job that would leave is written down before the librarian releases it, so nothing is lost."""
        import datetime as _dt
        row = {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'),
               'conversation': ids[0] if ids else None, 'turn': ids[1] if ids else None,
               'kind': runner.get('kind'), 'engine': runner.get('engine'), 'prompt': runner.get('prompt'),
               'tier': check['tier'], 'decision': decision}
        mind = getattr(self, 'owl_mind', None)
        if mind is not None and mind.memory_writable:
            mind.memory.save_outbox(row)
            return
        path = self.root / 'owl-mind' / 'outbox.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a') as fh:
            fh.write(json.dumps(row) + '\n')

    def _owl_guard_outgoing(self, result, ids, text):
        """Archivist, then librarian, then out (owner, 2026-11-27): record it, check secrets, release or ask."""
        from .owl_mind import discretion
        runner = result.get('runner') or {}
        leaves = runner.get('kind') == 'research' or (runner.get('kind') == 'image' and runner.get('engine') == 'codex')
        mind = getattr(self, 'owl_mind', None)
        if not leaves or mind is None:
            return result
        markers = [m for m in (os.environ.get('DSH_NDA_MARKERS', '') + ',' + ','.join(self.config.get('nda_markers') or [])).split(',') if m.strip()]
        check = discretion(runner['prompt'], profile=mind.profile.facts(), nda_markers=markers)
        self._owl_outbox(ids, runner, check, {'shareable': 'released', 'private': 'held: asked the owner', 'secret': 'kept home'}[check['tier']])
        if check['tier'] == 'shareable':
            return result
        if check['tier'] == 'secret':
            return {'reply': 'That would send something secret out (' + ', '.join(check['secret'][:3]) + '), so it stays home. '
                             'Ask it without that part, or tell me to do it locally.', 'source': 'owl-discretion',
                    'discretion': check}
        if ids:
            path = self._pending_path(ids[0])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'runner': runner, 'private': check['private']}))
        return {'reply': 'Before I send this out: it mentions ' + ', '.join(repr(v) for v in check['private'][:3]) +
                         '. Send it as is, send it without those, or not at all?', 'source': 'owl-discretion', 'discretion': check}

    def _owl_pending_answer(self, low, ids):
        """the owner's answer to "send it as is / without those / not at all?"."""
        if not ids:
            return None
        path = self._pending_path(ids[0])
        if not path.is_file():
            return None
        pending = json.loads(path.read_text())
        runner = pending['runner']
        if re.search(r'\bwithout\b|\bstrip\b|\bleave (?:it|them|that) out\b', low):
            prompt = runner['prompt']
            for value in pending['private']:
                prompt = re.sub(re.escape(value), '[withheld]', prompt, flags=re.IGNORECASE)
            path.unlink()
            self._owl_outbox(ids, {**runner, 'prompt': prompt}, {'tier': 'private'}, 'released without private parts (owner)')
            return {'reply': 'Sending it without those.', 'source': 'owl-discretion', 'runner': {**runner, 'prompt': prompt}}
        if re.search(r'^(?:yes|yeah|yep|sure|ok(?:ay)?|send it|as is|go)\b', low):
            path.unlink()
            self._owl_outbox(ids, runner, {'tier': 'private'}, 'released as is (owner said yes)')
            return {'reply': 'Sending it as is.', 'source': 'owl-discretion', 'runner': runner}
        if re.search(r'^(?:no|nope|nah|don.?t|not at all|cancel|stop)\b', low):
            path.unlink()
            self._owl_outbox(ids, runner, {'tier': 'private'}, 'not sent (owner said no)')
            return {'reply': "Okay, nothing sent.", 'source': 'owl-discretion'}
        path.unlink()  # anything else: drop the pending send and carry on with the new message
        return None

    def _mind_turn(self, text, ids, *, reflex=None, chat_only=False):
        """One Fox turn on the bounded mind, as a short path:
        look -> (gate rejected or claimed work it never ran: retry with that feedback)
             -> (still doesn't know: pathfinding pass with wider lookups) -> answer, act or ask the owner.
        Returns the final receipt with the steps taken, or None if the mind is unavailable."""
        from .owl_mind import answer_checks, claims_unrun_work, passes_checks, strip_unsupported, unsupported_specifics
        context = getattr(self, '_owl_turn_context', None) or {}
        steps = []
        try:
            receipt = self.owl_mind.turn(ids[0], ids[1], text, reflex=reflex, chat_only=chat_only)
            steps.append('look')
            if reflex is not None or receipt.get('replayed'):
                return {**receipt, 'path': steps}
            known = self.owl_mind.solutions.exact(text)
            if known and known.get('checks') and receipt['act'] == 'answer' and not passes_checks(receipt['reply'], known['checks']):
                context['feedback'] = ('Asked before; the checked answer contained ' + ', '.join(known['checks'][0]['expected'])
                                       + '. Your draft dropped some of it. Answer from the known solution.')
                receipt = self.owl_mind.turn(ids[0], ids[1] + '_known', text, chat_only=chat_only)
                steps.append('known-check')
            if not receipt['validation']['accepted'] or claims_unrun_work(receipt):
                context['feedback'] = ('Your last draft was refused: ' + ('; '.join(receipt['validation']['errors'])[:300]
                                       if not receipt['validation']['accepted'] else
                                       'it said work happened that never ran. Say what you would do, or dispatch it.'))
                receipt = self.owl_mind.turn(ids[0], ids[1] + '_retry', text, chat_only=chat_only)
                steps.append('retry')
            if receipt['validation']['accepted'] and receipt['act'] in ('insufficient_information', 'escalate'):
                context['feedback'] = ('Pathfinding pass: you did not know on the first look. Wider lookups are in this packet. '
                                       'Offer a dungeon, dispatch research for public facts, or ask the owner one short question '
                                       'about himself (or permission to learn it from a source).')
                receipt = self.owl_mind.turn(ids[0], ids[1] + '_path', text, chat_only=chat_only, wide=True)
                steps.append('pathfind')
            missing = unsupported_specifics(receipt, text)
            if missing and receipt['validation']['accepted']:
                context['feedback'] = ('Support gate: these specifics are not in your evidence, facts or the owner\'s message: '
                                       + ', '.join(missing[:6]) + '. Remove them, or dispatch research.')
                receipt = self.owl_mind.turn(ids[0], ids[1] + '_support', text, chat_only=chat_only)
                steps.append('support-retry')
                missing = unsupported_specifics(receipt, text)
                if missing:
                    kept = strip_unsupported(receipt['reply'], missing)
                    receipt = {**receipt, 'reply': (kept + '\n\n' if kept else '') +
                               "I don't have a sourced figure for that yet. Want me to research it?"}
                    steps.append('support-cut')
            if claims_unrun_work(receipt):
                receipt = {**receipt, 'reply': "I haven't done that yet. I can research it, offer a dungeon for it, "
                                               "or you can tell me what you know."}
                steps.append('claim-blocked')
            clean = receipt['validation']['accepted'] and not ({'support-cut', 'claim-blocked'} & set(steps))
            if clean and receipt['act'] in ('answer', 'dispatch'):
                self.owl_mind.solutions.remember(question=text, act=receipt['act'], reply=receipt['reply'],
                                                 dispatch=receipt.get('dispatch'), path=steps, when=receipt['trusted_utc_now'],
                                                 checks=answer_checks(receipt['reply']) if receipt['act'] == 'answer' else [])
            return {**receipt, 'path': steps}
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            self._owl_mind_error = type(error).__name__ + ': ' + str(error)[:200]
            return None
        finally:
            context.pop('feedback', None)

    def _mind_result(self, receipt, text, history, room_id):
        """Map the gated act onto what the page understands."""
        summary = {'act': receipt['act'], 'accepted': receipt['validation']['accepted'],
                   'state_version': receipt['state_after']['version'], 'path': receipt.get('path', []),
                   'evidence': [e.get('evidence_id') for e in receipt['packet'].get('retrieved_evidence', [])]}
        if not summary['accepted'] or (receipt['act'] == 'escalate' and 'Malformed model JSON' in (receipt['reply'] or '')):
            return None
        reply = receipt['reply']
        if receipt['act'] == 'ask' and receipt.get('question') and '?' not in reply:
            reply = reply.rstrip() + '\n\n' + receipt['question']  # show the question once
        result = {'reply': reply, 'source': 'owl-mind', 'mind': summary}
        dispatch = receipt.get('dispatch') or {}
        action, args = dispatch.get('action'), dispatch.get('arguments') or {}
        if receipt['act'] == 'dispatch' and action:
            if action == 'picture':
                brief = self._picture_brief(self._owl_subject(args.get('subject') or text), text)
                return {**brief, 'source': 'owl-mind', 'mind': summary}
            if action == 'research':
                result['runner'] = {'kind': 'research', 'prompt': str(args.get('question') or text)[:2000]}
            elif action == 'document':
                result['runner'] = {'kind': 'task', 'prompt': str(args.get('request') or text)[:2000]}
            elif action == 'open_room':
                room = self._owl_room('look at ' + str(args.get('room') or '').lower())
                if room is not None:
                    result['open_room'] = {'room_id': room['id'], 'label': room.get('label') or room['id']}
            elif action == 'pathfinder':
                goal = str(args.get('goal') or text)[:1000]
                try:
                    routed = route_prompt(self, goal, mode='pathfinder')
                    seed = routed.get('pathfinder_seed')
                    result['reply'] = (reply.rstrip() + '\n\nPathfinder seed ready on ' + str(seed['board_id']) + '; press Test to scout it.'
                                       if seed else reply.rstrip() + '\n\nThis needs a new dungeon plan first; the module builder can take it from here.')
                    result['pathfinder'] = {'goal': goal, 'seed': seed, 'planning_required': bool(routed.get('planning_required'))}
                except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as error:
                    result['reply'] = reply.rstrip() + '\n\n(Pathfinder could not start: ' + type(error).__name__ + ')'
            elif action == 'offer_dungeon':
                from .front_door import front_door
                started = front_door(self, str(args.get('task') or text))
                if started:
                    return {**started, 'mind': summary}
        return result

    def _chat_reply(self, message, *, history=None, chat_only=False, room_id=None, session_id=None, turn_id=None, timeline=None):
        from .chat_context import conversation_history, chat_payload
        history = conversation_history(history)
        if not isinstance(message, str) or not message.strip() or len(message.encode()) > 4096:
            raise ValueError('Message must contain 1–4096 bytes')
        text = message.strip()
        low = text.lower()
        ids = (session_id, turn_id) if session_id and turn_id and getattr(self, 'owl_mind', None) is not None else None
        self._owl_turn_context = {'text': text, 'history': history, 'room_id': room_id, 'timeline': timeline or []}
        answered = self._owl_pending_answer(low, ids) if not chat_only else None
        if answered is not None:
            return answered
        if not chat_only:
            first = self._front_door_first(text, low)
            if first is not None:
                return first
        if ids:
            receipt = self._mind_turn(text, ids, chat_only=chat_only) if chat_only else None
            mapped = self._mind_result(receipt, text, history, room_id) if receipt else None
            if mapped is not None:
                return mapped
        if chat_only:
            # Just chat: Fox only talks. No commands, drafts, jobs or board changes from this turn.
            event = self.models.generate(front_desk_model(self.config), 'owl', chat_payload(self, message, history, [], room_id))
            return {'reply': event.pop('text'), 'source': 'local-model', 'mode': 'chat', **event}
        sub = self._chat_subsystem(text, low)
        if sub is not None:
            return sub
        decided = self._owl_decide(text, low, history)
        if decided is not None:
            if ids:  # a reflex: gated, remembered and receipted by the same mind
                receipt = self._mind_turn(text, ids, reflex=decided)
                if receipt is not None:
                    decided = {**decided, 'mind': {'act': receipt['act'], 'accepted': receipt['validation']['accepted'],
                                                   'state_version': receipt['state_after']['version']}}
            return self._owl_guard_outgoing(decided, ids, text)
        if low.startswith('library '):
            result = self.library.search(text[8:])
            reply = '\n'.join(item['name']+' ['+item['id']+']: '+str(item['description'])[:160] for item in result['items'])
            return {'reply':reply or 'No matching library sources. Nothing was loaded.', 'source':'librarian', 'retrieval':result}
        if low.startswith('phases '):
            result = self.phases.search(text[7:])
            reply = '\n'.join(
                f"{item['operation']} ({item['input_type']} -> {item['output_type']}) [{item['occurrence_version'][:16]}] · {item['author']} · {item['status']}"
                for item in result['items']
            )
            return {'reply': reply or 'No matching grounded phase occurrences. Nothing was qualified or loaded.', 'source': 'phase-librarian', 'retrieval': result}
        if low.startswith('impact '):
            ids = shlex.split(text[7:])
            result = self.phases.impact(ids)
            reply = f"Dependency reachability only ({len(result['affected'])} affected): occ={len(result['affected_occurrences'])}, drafts={len(result['affected_drafts'])}, jobs={len(result['affected_jobs'])}"
            return {'reply': reply, 'source': 'phase-librarian', 'impact': result}
        if low.startswith('design '):
            draft = self.designer.create(message.strip()[7:])
            return {'reply':'Prepared '+draft['draft_id']+'. It is a draft, not a queued job. Review its rooms and add independent acceptance checks in Dungeon designer.', 'source':'local-designer', 'draft_id':draft['draft_id'], 'draft':draft}
        if low in ('run proof', 'run demo', 'run the two-model proof'):
            job = self.make_demo()
            return {'reply': 'Queued the two-model proof: ' + job['job_id'] + '. The worker will run it and record independent gate results.', 'source': 'coordinator', 'job_id': job['job_id']}
        if low.startswith('queue '):
            job = self.submit(shlex.split(message)[1:])
            return {'reply': 'Queued mission cards as ' + job['job_id'] + '.', 'source': 'coordinator', 'job_id': job['job_id']}
        if low.startswith(('pause ', 'resume ')):
            action, job_id = message.strip().split(maxsplit=1)
            job = self.pause(job_id) if action.lower() == 'pause' else self.resume(job_id)
            return {'reply': job['job_id'] + ': ' + job['status'], 'source': 'coordinator'}
        if low in ('status', 'queue', 'what is running?', 'what is running'):
            state = self.status()
            return {'reply': 'Queue: ' + ', '.join(f'{n} {s.lower()}' for s, n in sorted(state['queue'].items()) if n) + ('. Worker ready.' if state['worker_running'] else '. Worker stopped.'), 'source': 'coordinator', 'state': state}
        if ids:
            receipt = self._mind_turn(text, ids)
            mapped = self._mind_result(receipt, text, history, room_id) if receipt else None
            if mapped is not None:
                return self._owl_guard_outgoing(mapped, ids, text)
        catalog_path = self.root / 'triage/catalog.json'
        records = []
        if catalog_path.exists():
            words = set(low.replace('?', '').split())
            for item in json.loads(catalog_path.read_text())['items']:
                if item['name'].lower() in low or item['name'].lower() in words:
                    records.append({key: item[key] for key in ('name', 'description', 'pros', 'cons', 'proposal', 'source')})
                    if len(records) == 4:
                        break
        event = self.models.generate(front_desk_model(self.config), 'owl',
            chat_payload(self, message, history, records, room_id))
        return {'reply': event.pop('text'), 'source': 'local-model', **event}

    _OWL_QUESTION = re.compile(r'^(what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|could|should|would|will|has|have|tell me|explain|show me)\b')
    _OWL_DIRECT = re.compile(r'^(?:ok(?:ay)?[, ]+)?(?:please\s+)?(test|run|use|crawl)\s*(?:it|this|that|the dungeon|this dungeon|now)?\s*(?:please|now)?[.!]*$')

    _OWL_AIRGAP = re.compile(r"\b(?:(turn off|disable|remove|stop|un|no more|drop)\s*-?\s*)?air[\s-]?gap(?:ped|ping)?\b(?:\s+(?:this|the)\s+(?:project|dungeon|board))?")
    _OWL_IMAGE = re.compile(r"^(?:(?:ok(?:ay)?|oh|so|now|and|hey)[, ]+)?(?:please\s+)?(?:(?:can|could|would|will) you\s+)?(?:please\s+)?(?:make|draw|generate|create|render|paint|do|give)\s+(?:me\s+|us\s+)?(?:a|an|some|the|another)?\s*(?:[a-z-]+\s+){0,2}?(?:picture|image|photo|illustration|drawing|rendering|render|painting|sketch|concept art)s?\b"
                            r"|^(?:(?:ok(?:ay)?|oh|so|now|and|hey)[, ]+)?(?:(?:i want|i'd like|i would like|give me|show me|how about|what about|maybe)\s+)?(?:a|an|another)\s+(?:[a-z-]+\s+){0,2}?(?:picture|image|photo|illustration|drawing|painting|sketch|render(?:ing)?)\s+of\s+\S")
    _OWL_PICTURE_FILLER = re.compile(r"\b(?:ok(?:ay)?|oh|so|now|and|hey|please|can|could|would|will|you|make|draw|generate|create|render|paint|do|give|me|us|for|a|an|some|the|another|new|picture|image|photo|illustration|drawing|rendering|painting|sketch|concept|art|i|want|like|show|how|what|about|maybe|of|it|one|thing)\b|[^a-z0-9]+")
    _OWL_PICTURE_SAID = re.compile(r"^Making (?:that|a new) picture (?:on|with) (local|Codex|Nano Banana): (.+?)\. It will show up here\.$", re.DOTALL)
    _OWL_PICTURE_ASK = 'Sure. What should the picture show?'
    _OWL_PICTURE_MAKE = re.compile(r"^Make the picture: (.+?)(?: \(engine: (localgpu|codex|nano-banana), shape: (square|wide|tall)\))?$", re.DOTALL)
    _PICTURE_ENGINE_NAMES = {'localgpu': 'local', 'codex': 'Codex', 'nano-banana': 'Nano Banana'}
    _PICTURE_STYLES = (('Photo', r'photo|photograph|photoreal|realistic|camera'), ('Illustration', r'illustrat'),
                       ('Watercolor', r'watercolou?r'), ('Painting', r'painting|oil paint'), ('3D render', r'\b3d\b|\brender'),
                       ('Sketch', r'sketch|pencil|line drawing'), ('Cartoon', r'cartoon|comic|anime'))

    def _picture_engines(self):
        """Where a picture can be made right now. Privacy mode keeps pictures locally."""
        from .run_privacy import private_project
        private = private_project(self.config, self.dungeon_map.load())
        codex = shutil.which('codex', path=os.environ.get('PATH', '') + os.pathsep + str(Path.home() / '.local/bin'))
        return [{'id': 'localgpu', 'label': 'Local', 'available': True, 'note': 'Stays on your machines'},
                {'id': 'codex', 'label': 'Codex', 'available': bool(codex) and not private,
                 'note': 'Privacy mode is on' if private else ('Codex is not installed' if not codex else 'Cloud; Presidio hides personal details')},
                {'id': 'nano-banana', 'label': 'Nano Banana', 'available': False, 'note': 'Needs a Google Gemini API key'}]

    def _picture_brief(self, subject, said=''):
        """The question card: Fox's guesses from the request; the owner picks the rest."""
        low = (said or subject).lower()
        style = next((name for name, pattern in self._PICTURE_STYLES if re.search(pattern, low)), None)
        realism = 'Photo-real' if style == 'Photo' else None
        shape = ('wide' if re.search(r'\b(?:wide|landscape|banner|panorama)\b', low) else
                 'tall' if re.search(r'\b(?:tall|portrait|phone|poster)\b', low) else 'square')
        return {'reply': 'A few quick choices, then press Make it.' if subject else 'What should the picture show? Fill in what you like, then press Make it.',
                'source': 'owl-router',
                'picture_brief': {'subject': subject, 'style': style, 'realism': realism, 'shape': shape, 'engines': self._picture_engines()}}
    _OWL_PICTURE_CHANGE = re.compile(r"^(?:oh|no|nah|nope|actually|but|instead|again|another|redo|retry|try again|one more|make it|make him|make her|make them|can you make it|now make|i (?:wanted|meant|said|asked for)|it should|change|without|with|more|less|darker|lighter|brighter|bigger|smaller|closer|wider|not)\b")

    def _last_turn(self, history, role):
        return next((turn['content'] for turn in reversed(history or []) if turn.get('role') == role), '')

    _OWL_PICTURE_LEAD = re.compile(r"^.*?\b(?:picture|image|photo|illustration|drawing|rendering|render|painting|sketch|concept art)s?\s+(?:of|showing)\s+", re.IGNORECASE | re.DOTALL)

    def _owl_subject(self, text):
        prompt = ' '.join(str(text).split())[:600]
        subject = self._OWL_PICTURE_LEAD.sub('', prompt, count=1).strip()
        return subject if len(subject) >= 3 else prompt  # "make a picture of a fox" -> "a fox"

    def _owl_picture(self, prompt, *, again=False, engine='localgpu', shape='square'):
        prompt = ' '.join(str(prompt).split())[:600]
        if not any(e['id'] == engine and e['available'] for e in self._picture_engines()):
            engine = 'localgpu'
        said = prompt if len(prompt) <= 300 else prompt[:297] + '...'
        runner = {'kind': 'image', 'prompt': prompt}
        if engine != 'localgpu' or shape != 'square':
            runner.update(engine=engine, shape=shape)
        verb = 'on' if engine == 'localgpu' else 'with'
        return {'reply': f"Making {'a new' if again else 'that'} picture {verb} {self._PICTURE_ENGINE_NAMES[engine]}: {said.rstrip('.')}. It will show up here.",
                'source': 'owl-router', 'runner': runner}

    def _owl_picture_rewrite(self, previous, change):
        """One picture description from the last picture and the owner's change; plain joining if the model can't."""
        if re.fullmatch(r"(?:again|another(?: one)?|one more|redo(?: it)?|retry|try again)[.!]*", change.lower().strip()):
            return previous
        fallback = f'{previous}; {change}'
        try:
            event = self.models.generate(front_desk_model(self.config), 'owl', json.dumps({
                'task': 'Rewrite the previous picture request with the owner\'s change applied. Reply with only the new picture description, one sentence, no commentary.',
                'previous_picture': previous, 'change': change}))
            text = ' '.join(str(event.get('text') or '').split()).strip('"\' ')
        except Exception:  # a picture still gets made from the plain wording
            return fallback
        words = len(text.split())
        return text if 3 <= words <= 80 and '\n' not in text and not text.lower().startswith(('i ', "i'm", 'sorry', 'sure')) else fallback
    _OWL_RESEARCH = re.compile(r"^\s*(?:please\s+)?(?:research|look up|search(?: the web)? for|google|find out about|find out)\s+(.+)$", re.IGNORECASE | re.DOTALL)
    _OWL_JOB = re.compile(r"^(?:ok(?:ay)?[, ]+)?(?:please\s+)?(?:can you\s+|could you\s+)?(?:make|build|write|draft|create|generate|design|plan|find|gather|collect|compare|summari[sz]e|analy[sz]e|convert|translate|outline|prepare|produce|list|calculate|estimate|check|review|fix)\b")

    _OWL_EXAMINE = re.compile(r"^(?:ok(?:ay)?[, ]+)?(?:please\s+)?(?:can you\s+|could you\s+)?(?:review|check|audit|verify|validate|"
                              r"inspect|test|compare|analy[sz]e|diagnose|steelman|challenge)\b")
    # A request for a piece of writing is a job too, now that a request no module does gets a path made for
    # it (path_maker). Found 2026-11-28 on the preview: "Write a polite reply ..." was answered by the chat
    # model itself and the front door never saw it. Not "list": that is as often a look-up as a piece of writing.
    _OWL_WRITE = re.compile(r"^(?:ok(?:ay)?[, ]+)?(?:please\s+)?(?:can you\s+|could you\s+)?(?:write|draft|rewrite|reword|"
                            r"rephrase|summari[sz]e|compose|shorten|turn (?:this|these|that|the)\b|put (?:this|these|that)\b)")
    _OWL_CLAIMS_RUN = re.compile(
        r"\b(?:i(?:'m| am)\s+(?:now\s+)?(?:running|starting|launching|kicking off)|(?:^|[.!]\s+)(?:running|starting|launching|"
        r"kicking off)\s+\w|i(?:'ve| have)\s+(?:started|launched|kicked off|queued)|(?:has|have) been (?:started|launched|queued))",
        re.IGNORECASE)

    # A message that asks for a named kind of thing is a job (setting fox_chat_fixes). Found 2026-11-29: "Give me a
    # packing checklist for ..." was answered by the chat model itself and no dungeon was made or reused.
    _FOX_ASKS_FOR = re.compile(
        r"^(?:ok(?:ay)?[, ]+)?(?:please\s+)?(?:can you\s+|could you\s+)?(?:give me|get me|make me|i need|i want|i'd like|i would like|"
        r"put together|come up with|make|create|build|prepare|produce|plan|list|outline)\s+(?:(?:a|an|the|some|my|our|me)\s+)?"
        r"(?:[a-z0-9'-]+\s+){0,4}?(?:checklist|list|table|plan|schedule|summary|outline|draft|note|letter|email|memo|report|agenda|"
        r"template|comparison|description|post|message|itinerary|budget|estimate|spreadsheet)\b")

    def _front_door_first(self, text, low):
        """The front door goes first (owner, 2026-11-28: "owl is the front door and routes the dungeon every
        instance"). A request that names a saved module, or asks to examine something, is routed before Fox's
        memory or the chat model can answer it. Found 2026-11-28: a remembered "known solution" from an
        earlier turn answered a review request with "dispatching research" and the front door never saw it.
        Questions and plain talk are not touched here."""
        from .front_door import answer_choice, check, front_door
        fixes = self.config.get('fox_chat_fixes') is True
        if fixes:
            conversation = getattr(getattr(self, '_fox_turn', None), 'conversation_id', None)
            if conversation and conversation in getattr(self, '_fox_pending', {}):
                # Fox asked something in this conversation: the next message is the answer, whatever it looks like
                return front_door(self, text, launch_pathfinder=True)
        try:
            answered = answer_choice(self, text)  # the reply to "which module?" starts the one named
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
            answered = None
        if answered is not None:
            return answered
        try:
            if self.config.get('front_door_picker') == 'module':
                from .module_picker import likely as picker_likely
                likely = picker_likely(self, text)  # by script from the modules' cards, in milliseconds
            else:
                from .front_door import likely_module
                likely = likely_module(self, text)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
            likely = False
        if likely:
            # the message plainly matches a saved module: the picker decides, not the chat model
            return front_door(self, text, launch_pathfinder=True)
        if text.endswith('?') or self._OWL_QUESTION.match(low):
            return None
        try:
            named = check(self, text)['fit'] == 'exact'
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
            return None
        # with the module picker on, any message that opens with a job word ("find", "compare", "translate" ...)
        # reaches it: its room says whether a module, a quick answer or nothing installed fits
        examine = (bool(self._OWL_EXAMINE.match(low) or self._OWL_WRITE.match(low) or (fixes and self._FOX_ASKS_FOR.match(low))
                        or (self.config.get('front_door_picker') == 'module' and self._OWL_JOB.match(low)))
                   and len(low.split()) >= 4)
        if not named and not examine:
            return None
        launch = False
        if examine:
            from .run_privacy import private_project
            try:
                launch = not private_project(self.config, self.dungeon_map.load())
            except (OSError, ValueError, KeyError, RuntimeError):
                launch = False
        return front_door(self, text, launch_pathfinder=launch)

    def _honest_about_runs(self, result):
        """Fox may only say something is running when this turn really started it. A reply that claims a run
        while the turn carries no run, runner, job or action gets the claim corrected in plain words."""
        if not isinstance(result, dict) or not isinstance(result.get('reply'), str):
            return result
        door = result.get('front_door') or {}
        real = any(result.get(key) for key in ('job_id', 'runner', 'action', 'pathfinder', 'threads')) or bool(
            door.get('job_id') or door.get('state') == 'PATHFINDER_STARTED')
        if real or not self._OWL_CLAIMS_RUN.search(result['reply']):
            return result
        return {**result, 'claimed_run_corrected': True,
                'reply': result['reply'].rstrip() + '\n\n(Correction: nothing was started by that message. No run exists '
                                                    'for it yet. Name the module to run, or attach its file, and I will start it.)'}

    def _owl_no_skill(self, text, low):
        """No dungeon has this skill: send a runner for a clear job, otherwise just answer."""
        if not self._OWL_JOB.match(low) or not self._OWL_ARTIFACT.search(low) or len(low.split()) < 4:
            return None  # talk, questions and plain writing stay with Fox
        from .run_privacy import private_project
        if private_project(self.config, self.dungeon_map.load()):
            return {'reply': 'No dungeon covers that yet. Doing it locally (privacy mode is on, so nothing leaves); results will show up here.',
                    'source': 'owl-router', 'runner': {'kind': 'task', 'prompt': text}}
        return {'reply': 'No dungeon covers that yet. Doing it locally first (Codex only if that fails); results will show up here.',
                'source': 'owl-router', 'runner': {'kind': 'task', 'prompt': text}}

    _OWL_ARTIFACT = re.compile(r"\b(?:files?|documents?|docs?|pdfs?|spreadsheets?|csv|excel|xlsx|reports?|decks?|slides?|presentations?|websites?|web ?pages?|sites?|apps?|scripts?|code|programs?|datasets?|data|charts?|graphs?|diagrams?|tables?|lists? of|comparison|spec sheets?|renders?|models?|videos?|audio)\b")
    _OWL_PRIVACY = re.compile(r"\b(?:(turn off|switch off|disable|stop|exit|leave|end|no more|drop)\s+(?:the\s+)?)?privacy mode\b(?:\s+(on|off))?")
    _OWL_CURRENT = re.compile(r"\b(?:work on|use|stay on|stick with|focus on|go with|on)\s+(?:the\s+)?(?:current|this|open|same)\s+(?:dungeon|board|map)\b")
    _OWL_LOOK = re.compile(r"^(?:ok(?:ay)?[, ]+)?(?:let'?s|lets|can we|could we|please)?\s*(?:look at|open|show me|show|go to|inspect|check out|work on|talk about|open up)\s+(?:the\s+)?(.+?)(?:\s+room)?[.!?]*$")

    def _owl_room(self, low):
        """The room on the open board that a 'look at <room>' message names, if any."""
        match = self._OWL_LOOK.match(low)
        if not match:
            return None
        norm = lambda value: re.sub(r'[^a-z0-9]+', ' ', str(value).lower()).strip()
        target = norm(match.group(1))
        if len(target) < 3:
            return None
        try:
            rooms = self.dungeon_map.load().get('rooms') or []
        except (OSError, ValueError, KeyError, RuntimeError):
            return None
        exact = [r for r in rooms if target in (norm(r.get('label')), norm(r.get('id')))]
        if exact:
            return exact[0]
        loose = [r for r in rooms if target in norm(r.get('label')) or norm(r.get('label')) in target]
        return loose[0] if len(loose) == 1 else None

    def _owl_decide(self, text, low, history):
        """Fox's choice for a dungeon-mode turn. A job that a saved module fits starts its run at once through
        the front door (normal admission and gates still apply); directions about the open dungeon stay
        suggestions to the page."""
        privacy = self._OWL_PRIVACY.search(low)
        gap = None if privacy else self._OWL_AIRGAP.search(low)
        if privacy or gap:
            on = (not privacy.group(1) and privacy.group(2) != 'off') if privacy else not gap.group(1)
            board = self.dungeon_map.load()
            label = board.get('label') or board['dungeon_id']
            return {'reply': (f'Privacy mode on for {label}: its data stays on your machines. Research can still ask outside questions without project data.'
                              if on else f'Privacy mode off for {label}: rooms may use outside AI.'),
                    'source': 'owl-router', 'private': on}
        here = self._OWL_CURRENT.search(low)
        if here:
            board = self.dungeon_map.load()
            label = board.get('label') or board['dungeon_id']
            return {'reply': f'Okay, working on {label}. Ask about any room, or say "test it" or "crawl it".',
                    'source': 'owl-router', 'focus_board': {'board_id': board['dungeon_id'], 'label': label}}
        room = self._owl_room(low)
        if room is not None:
            ins = ', '.join(room.get('inputs') or []) or 'nothing declared'
            outs = ', '.join(room.get('outputs') or []) or 'nothing declared'
            label = room.get('label') or room['id']
            return {'reply': f'Opened {label}. It takes in {ins} and produces {outs}. What do you want to look at?',
                    'source': 'owl-router', 'open_room': {'room_id': room['id'], 'label': label}}
        if self._OWL_THREADS_ASK.search(low):
            return {'reply': self._owl_threads_reply(), 'source': 'owl-router', 'threads': self._owl_threads()}
        last_said = self._last_turn(history, 'assistant')
        make = self._OWL_PICTURE_MAKE.match(text)
        if make:  # sent by the picture card's Make it button
            return self._owl_picture(make.group(1), engine=make.group(2) or 'localgpu', shape=make.group(3) or 'square')
        if last_said == self._OWL_PICTURE_ASK and not self._OWL_QUESTION.match(low):
            return self._picture_brief(text)  # the answer to "what should the picture show?"
        if self._OWL_IMAGE.search(low):
            if not self._OWL_PICTURE_FILLER.sub(' ', low).strip():
                return self._picture_brief('')
            return self._picture_brief(self._owl_subject(text), text)
        made = self._OWL_PICTURE_SAID.match(last_said)
        if made and self._OWL_PICTURE_CHANGE.match(low) and len(low.split()) <= 30:
            engine = {v: k for k, v in self._PICTURE_ENGINE_NAMES.items()}[made.group(1)]
            return self._owl_picture(self._owl_picture_rewrite(made.group(2), text), again=True, engine=engine)
        research = self._OWL_RESEARCH.match(text)
        if research:
            return {'reply': 'Researching that. Only your question goes out, never project files.', 'source': 'owl-router',
                    'runner': {'kind': 'research', 'prompt': research.group(1).strip()}}
        direct = self._OWL_DIRECT.match(low)
        if direct:
            verb = 'test' if direct.group(1) == 'test' else 'use'
            return {'reply': 'Testing it.' if verb == 'test' else 'Crawling it.',
                    'source': 'owl-router', 'action': {'do': verb}}
        if text.endswith('?') or self._OWL_QUESTION.match(low):
            return None  # a question: Fox answers it with the model below
        from .front_door import front_door
        # Check, then start the run at once (owner, 2026-11-28). A job no saved module has goes to Pathfinder
        # ("they should launch into pathfinder"); plain talk is still answered. A private project keeps its
        # local-only runner, because a direct Pathfinder run has no privacy boundary of its own yet.
        fallback = self._owl_no_skill(text, low)
        launch = False
        # Any plain job ("review this change ...") goes to the Request Processor when no module is named,
        # not only one that mentions a file or a document. Found 2026-11-28: without this the chat model
        # answered such a request itself and once said a review was running when nothing had been started.
        # Requests to examine something (review, check, verify, compare ...) and requests for a piece of
        # writing (write, draft, summarise ...): a saved module does it, or Pathfinder makes a path for it.
        is_job = bool(self._OWL_EXAMINE.match(low) or self._OWL_WRITE.match(low)) and len(low.split()) >= 4
        if fallback is not None or is_job:
            from .run_privacy import private_project
            try:
                launch = not private_project(self.config, self.dungeon_map.load())
            except (OSError, ValueError, KeyError, RuntimeError):
                launch = False
        started = front_door(self, text, launch_pathfinder=launch)
        return started if started is not None else fallback

    def make_demo(self, first='local-worker', second='local-reviewer'):
        root = self.root / 'examples' / uuid.uuid4().hex
        (root / 'in').mkdir(parents=True)
        (root / 'guards').mkdir()
        (root / 'in/numbers.txt').write_text('17 + 25\n')
        tasks = [
            ('Calculate 17 + 25. Write only the integer answer to out/sum.txt.', ('in/numbers.txt',), 'out/sum.txt', "assert int(Path('out/sum.txt').read_text().strip()) == 42"),
            ('Recompute the addition using the input numbers and check the prior answer. Write one numeric equation to out/review.txt. For example, different inputs 1 and 2 would produce 1+2=3. For the actual inputs use the actual numbers and their calculated sum. No prose or variables.', ('in/numbers.txt', 'out/sum.txt'), 'out/review.txt', r"import re; equation = re.fullmatch(r'(\d+)\+(\d+)=(\d+)', ''.join(Path('out/review.txt').read_text().split())); assert equation, 'Review must contain the checked equation'; a,b,c=map(int,equation.groups()); assert (a,b)==(17,25) and a+b==c==int(Path('out/sum.txt').read_text().strip()), 'Independent numeric check failed'")]
        paths = []
        for n, (mission, inputs, output, check) in enumerate(tasks, 1):
            (root / f'guards/check{n}.py').write_text('from pathlib import Path\n' + check + "\nprint('PASS independent arithmetic gate')\n")
            card = root / f'ROOM_0{n}.md'
            gear = '\n'.join(f'{i}. `{v}`' for i, v in enumerate(inputs, 1))
            dep = 'none' if n == 1 else 'room_01'
            card.write_text(f'# ROOM {n}: New Dungeon OS multi-model proof\n\n- **Workspace Root:** `{root}`\n- **Depends On:** `{dep}`\n\n## Mission\n{mission}\n\n## 1. Starter Gear\n{gear}\n\n## 2. Declared Loot\n### A. `{output}`\n\n## 3. The Guard\n```bash\npython3 -I guards/check{n}.py\n```\n')
            paths.append(str(card))
        return self.submit(paths, execution_purpose='test', name='Two-model arithmetic proof', room_models={'room_01': first, 'room_02': second}, room_souls={'room_01': 'room-worker', 'room_02': 'room-reviewer'})
