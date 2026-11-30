"""The level store in shadow mode: one database per run, kept beside the files, checked against them.

Setting `level_store`: "off" (default; nothing here runs) or "shadow". In shadow mode the files stay the
authority and a room is handed exactly what it is handed today. Alongside, for each job:

- before rooms start: one cell per declared output of every room (writer = that room, readers = the rooms whose
  starter gear lists that file in the same workspace), one starter cell per input no room produces (writer
  "owner"), starter cells written, then the store is sealed;
- when a room is handed its inputs: each one is also read from the store as that room and the bytes compared;
- when a room's gate opens: each promoted output is written to its cell with the gate receipt;
- when a gate refuses: what the room produced is kept apart as a failed attempt;
- at the end: the store checks its own fingerprints and one summary line goes into the job's events.

Nothing here may fail a room. Every entry point catches its own faults, records one event and carries on.
The store file is <runtime_root>/jobs/<job id>/level-store.sqlite.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

STORE_FILE = 'level-store.sqlite'
OWNER = 'owner'
_OPEN_LOCK = threading.Lock()


def setting(config):
    """The owner's setting. Anything other than "shadow" is "off"."""
    return 'shadow' if (config or {}).get('level_store', 'off') == 'shadow' else 'off'


def store_path(root, job_id):
    return Path(root) / 'jobs' / job_id / STORE_FILE


# ---- which cells a level has -------------------------------------------------------------------------------

def workspace_keys(cards):
    """One short prefix per workspace. A level with one workspace (the usual case) needs none."""
    roots = sorted({str(Path(card.workspace_root).resolve()) for card in cards})
    if len(roots) <= 1:
        return {root: '' for root in roots}
    return {root: f'ws{index + 1}/' for index, root in enumerate(roots)}


def plan_cells(cards):
    """Work out every cell of a level from its cards. Returns (cells, problems, name_of).

    The engine says "room B reads room A's file" the same way its own checks do: the file's stored path is in
    A's declared loot and in B's starter gear, and both cards have the same workspace. A file in someone's
    starter gear that no room produces is a starter file, written by the owner."""
    keys = workspace_keys(cards)

    def name_of(card, rel):
        return keys[str(Path(card.workspace_root).resolve())] + rel

    cells, problems = {}, []
    for card in cards:
        for rel in card.declared_loot:
            cell = name_of(card, rel)
            if cell in cells:
                problems.append(f'{cell}: declared by {cells[cell]["writer"]} and by {card.room_id}; the first is kept')
                continue
            cells[cell] = {'cell': cell, 'writer': card.room_id, 'kind': 'output', 'readers': [],
                           'workspace': str(Path(card.workspace_root).resolve()), 'rel': rel}
    for card in cards:
        for rel in card.starter_gear:
            cell = name_of(card, rel)
            entry = cells.setdefault(cell, {'cell': cell, 'writer': OWNER, 'kind': 'starter', 'readers': [],
                                            'workspace': str(Path(card.workspace_root).resolve()), 'rel': rel})
            if entry['writer'] == card.room_id:
                problems.append(f'{cell}: {card.room_id} reads and writes it; not named as its reader')
            elif card.room_id not in entry['readers']:
                entry['readers'].append(card.room_id)
    return cells, problems, name_of


# ---- one running job ---------------------------------------------------------------------------------------

class Shadow:
    """The store of one running job plus the counts for its summary. Safe for rooms running side by side:
    the store guards its own connection, the counts have their own lock."""

    def __init__(self, store, job_id, log, cells, name_of):
        self.store, self.job_id, self.log = store, job_id, log
        self.cells, self.name_of = cells, name_of
        self.lock = threading.Lock()
        self.counts = {'reads_compared': 0, 'reads_matched': 0, 'mismatches': 0, 'cells_written_now': 0,
                       'failed_attempts_now': 0, 'refusals_without_output': 0, 'store_errors': 0,
                       'declaration_problems': 0, 'backfilled': 0}
        self.seconds = 0.0
        self.error_logged = False

    def count(self, key, by=1):
        with self.lock:
            self.counts[key] += by

    def spent(self, started):
        with self.lock:
            self.seconds += time.perf_counter() - started

    def mismatch(self, room_id, cell, kind, **more):
        self.count('mismatches')
        self.log(self.job_id, {'room_id': room_id, 'event': 'level_store_mismatch', 'cell': cell, 'kind': kind, **more})

    def error(self, where, exc, room_id=None):
        """One event for the first store fault of a job; later ones are only counted."""
        with self.lock:
            self.counts['store_errors'] += 1
            first, self.error_logged = not self.error_logged, True
        if first:
            try:
                self.log(self.job_id, {'room_id': room_id, 'event': 'level_store_error', 'where': where,
                                       'error': (type(exc).__name__ + ': ' + str(exc))[:500]})
            except Exception:
                pass


def _shadows(runner):
    return runner.__dict__.setdefault('_level_stores', {})


def _sealed(store):
    return bool(store.connection.execute('SELECT sealed FROM settings WHERE id = 1').fetchone()[0])


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def begin(runner, job_id, job, cards):
    """Before rooms start: open the job's store, declare every cell, write the starter cells, seal."""
    if setting(runner.config) != 'shadow':
        return None
    from .level_store import LevelStore
    started = time.perf_counter()
    path = store_path(runner.root, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _OPEN_LOCK:
        old = _shadows(runner).pop(job_id, None)
        if old is not None:  # left open by an interrupted earlier pass over this job
            try:
                old.store.close()
            except Exception:
                pass
        store = LevelStore(path)
        # Shadow mode: the files are the authority, so the store need not force every single read and write to
        # disk before going on (measured 27 ms per room when it does). The file stays consistent; after a power
        # cut the last few entries may be missing, which the next comparison would report.
        store.connection.execute('PRAGMA synchronous = NORMAL')
        cells, problems, name_of = plan_cells(cards)
        shadow = Shadow(store, job_id, runner.log, cells, name_of)
        _shadows(runner)[job_id] = shadow
    try:
        resumed = _sealed(store)
        if resumed:
            kept = {info['name']: (info['writer'], info['kind'], sorted(info['readers'])) for info in store.all_cells()}
            wanted = {name: (c['writer'], c['kind'], sorted(c['readers'])) for name, c in cells.items()}
            if kept != wanted:
                problems.append('the level has changed since its store was sealed; the sealed cells are kept')
        else:
            for entry in cells.values():
                try:
                    store.declare_cell(entry['cell'], entry['writer'], entry['readers'], kind=entry['kind'])
                except ValueError as exc:
                    problems.append(f'{entry["cell"]}: {exc}')
        from .worker import checked_path
        for entry in cells.values():
            try:
                if entry['kind'] != 'starter' or store.cell_info(entry['cell'])['written']:
                    continue
            except KeyError:
                continue  # not declared (reported above)
            try:
                source = checked_path(Path(entry['workspace']), entry['rel'])
                store.write_cell(entry['cell'], OWNER, source.read_bytes())
            except (OSError, ValueError) as exc:
                problems.append(f'{entry["cell"]}: starter file not stored: {exc}')
        if not resumed:
            store.seal()
        done = {r['room_id'] for r in ((job.result_summary or {}).get('results') or []) if r.get('cleared')}
        if done:
            _backfill(shadow, runner.root, cards, done, problems)
        shadow.count('declaration_problems', len(problems))
        infos = store.all_cells()
        runner.log(job_id, {'event': 'level_store_opened', 'mode': 'shadow', 'resumed': resumed,
                            'cells': len(infos), 'starter_cells': sum(1 for i in infos if i['kind'] == 'starter'),
                            'written': sum(1 for i in infos if i['written']), 'problems': problems[:20]})
    except Exception as exc:
        shadow.error('begin', exc)
    shadow.spent(started)
    return shadow


def passing_receipts(job_dir, room_id):
    """The gate receipts of one room that opened the gate, newest first, each with its attempt folder."""
    found = []
    room_dir = Path(job_dir) / room_id
    if room_dir.is_dir():
        for attempt in room_dir.iterdir():
            receipt_path = attempt / 'gate-receipt.json'
            if receipt_path.is_file():
                receipt = json.loads(receipt_path.read_text())
                if type(receipt.get('exit_code')) is int and receipt['exit_code'] == 0:
                    found.append((receipt_path.stat().st_mtime, attempt, receipt))
    return [(attempt, receipt) for _when, attempt, receipt in sorted(found, key=lambda item: item[0], reverse=True)]


def short_receipt(receipt, attempt, rel, **more):
    """What identifies one gate run, small enough to keep with every cell."""
    return {'exit_code': receipt['exit_code'], 'room_id': receipt.get('room_id'), 'attempt_id': Path(attempt).name,
            'stage': receipt.get('stage'), 'model': receipt.get('model'), 'gate_hashes': receipt.get('gate_hashes'),
            'input_hashes': receipt.get('input_hashes'),
            'artifact_sha256': (receipt.get('stored_artifact_hashes') or {}).get(rel),
            'receipt_file': f'{receipt.get("room_id")}/{Path(attempt).name}/gate-receipt.json',
            **({key: receipt.get(key) for key in ('sealed', 'checked_by', 'note')} if receipt.get('sealed') is False else {}),
            **more}


def _backfill(shadow, root, cards, done, problems):
    """Rooms that cleared before this store existed (a job resumed with the setting newly on): fill their cells
    from the engine's own record of the passing attempt, so later rooms are not reported as reading nothing."""
    job_dir = Path(root) / 'jobs' / shadow.job_id
    for card in cards:
        if card.room_id not in done:
            continue
        for rel in card.declared_loot:
            cell = shadow.name_of(card, rel)
            if cell not in shadow.cells or shadow.cells[cell]['writer'] != card.room_id:
                continue
            if shadow.store.cell_info(cell)['written']:
                continue
            for attempt, receipt in passing_receipts(job_dir, card.room_id):
                kept = attempt / 'verified' / rel
                want = (receipt.get('stored_artifact_hashes') or {}).get(rel)
                if want and kept.is_file() and _digest(kept.read_bytes()) == want:
                    shadow.store.write_cell(cell, card.room_id, kept.read_bytes(),
                                            gate_receipt=short_receipt(receipt, attempt, rel, backfilled=True,
                                                                       stored_at=time.time()))
                    shadow.count('backfilled')
                    break
            else:
                problems.append(f'{cell}: {card.room_id} cleared earlier but no passing attempt holds this file')


def handed(runner, job_id, card, scope_io, inputs):
    """A room is about to run with these input bytes: read each one from the store as that room and compare."""
    shadow = _shadows(runner).get(job_id)
    if shadow is None:
        return
    from .level_store import NotReadable, NotWrittenYet
    started = time.perf_counter()
    try:
        for local, data in inputs:
            rel = scope_io['inputs'].get(local)
            if rel is None:
                continue  # the engine's own files for the room (station script, contract), not a level input
            cell = shadow.name_of(card, rel)
            shadow.count('reads_compared')
            try:
                kept = shadow.store.read_cell(cell, card.room_id)
            except NotReadable:
                shadow.mismatch(card.room_id, cell, 'not_readable', handed_sha256=_digest(data))
                continue
            except NotWrittenYet:
                shadow.mismatch(card.room_id, cell, 'not_written_yet', handed_sha256=_digest(data))
                continue
            if kept == data:
                shadow.count('reads_matched')
            else:
                shadow.mismatch(card.room_id, cell, 'bytes_differ', handed_sha256=_digest(data),
                                cell_sha256=_digest(kept))
    except Exception as exc:
        shadow.error('handed', exc, card.room_id)
    shadow.spent(started)


def gated(runner, job_id, card, attempt, envelope, scope_io, ok, detail):
    """A room's gate has answered. Opened: write each promoted output to its cell with the gate receipt.
    Refused: keep what the room produced apart as a failed attempt."""
    shadow = _shadows(runner).get(job_id)
    if shadow is None:
        return
    started = time.perf_counter()
    try:
        produced = [(scope_io['outputs'].get(blob.rel_path), blob) for blob in (getattr(envelope, 'output_loot', None) or [])]
        produced = [(rel, blob) for rel, blob in produced if rel is not None]
        if not ok:
            if not produced:
                shadow.count('refusals_without_output')
            for rel, blob in produced:
                shadow.store.record_failed_attempt(shadow.name_of(card, rel), card.room_id, blob.decode_bytes(),
                                                   str(detail)[:2000])
                shadow.count('failed_attempts_now')
        else:
            receipt_path = Path(attempt) / 'gate-receipt.json'
            receipt = json.loads(receipt_path.read_text())
            from .worker import checked_path
            for rel, blob in produced:
                cell, data = shadow.name_of(card, rel), blob.decode_bytes()
                try:
                    info = shadow.store.cell_info(cell)
                except KeyError:
                    shadow.mismatch(card.room_id, cell, 'not_declared', new_sha256=_digest(data))
                    continue
                if info['written']:  # the room cleared before (the job was interrupted after promotion)
                    if info['sha256'] != _digest(data):
                        shadow.mismatch(card.room_id, cell, 'second_write_differs', new_sha256=_digest(data),
                                        cell_sha256=info['sha256'])
                    continue
                shadow.store.write_cell(cell, card.room_id, data,
                                        gate_receipt=short_receipt(receipt, attempt, rel, stored_at=time.time()))
                shadow.count('cells_written_now')
                promoted = checked_path(Path(card.workspace_root).resolve(), rel)
                if not promoted.is_file() or promoted.read_bytes() != data:
                    shadow.mismatch(card.room_id, cell, 'promoted_file_differs', cell_sha256=_digest(data))
    except Exception as exc:
        shadow.error('gated', exc, card.room_id)
    shadow.spent(started)


def finish(runner, job_id):
    """The job's pass is over (finished, stopped at a failed room, or paused): check, summarise, close."""
    with _OPEN_LOCK:
        shadow = _shadows(runner).pop(job_id, None)
    if shadow is None:
        return None
    started = time.perf_counter()
    summary = None
    try:
        problems = shadow.store.verify()
        infos = shadow.store.all_cells()
        attempts = shadow.store.connection.execute('SELECT count(*) FROM attempts').fetchone()[0]
        with shadow.lock:
            counts = dict(shadow.counts)
            seconds = shadow.seconds + time.perf_counter() - started
        summary = {'event': 'level_store_summary', 'mode': 'shadow', 'cells_declared': len(infos),
                   'cells_written': sum(1 for i in infos if i['written']),
                   'starter_cells': sum(1 for i in infos if i['kind'] == 'starter'),
                   'reads_compared': counts['reads_compared'], 'reads_matched': counts['reads_matched'],
                   'mismatches': counts['mismatches'], 'failed_attempts': attempts,
                   'refusals_without_output': counts['refusals_without_output'],
                   'verify_problems': len(problems), 'verify_problem_examples': problems[:5],
                   'declaration_problems': counts['declaration_problems'], 'backfilled': counts['backfilled'],
                   'store_errors': counts['store_errors'], 'store_seconds': round(seconds, 4)}
        runner.log(job_id, summary)
    except Exception as exc:
        shadow.error('finish', exc)
    try:
        shadow.store.close()
    except Exception:
        pass
    return summary


# ---- the owner's console -----------------------------------------------------------------------------------

def open_read_only(path):
    """Open a finished job's store for looking only: nothing is created and nothing can be written."""
    from .level_store import LevelStore
    store = LevelStore.__new__(LevelStore)
    store._lock = threading.RLock()
    # A store closed properly has no journal beside it and is opened as a fixed file (nothing at all is written,
    # not even a lock file). One left with a journal by an interrupted run is opened read-only instead.
    journal = Path(str(path) + '-wal')
    how = '?mode=ro' if journal.is_file() and journal.stat().st_size else '?immutable=1'
    store.connection = sqlite3.connect(Path(path).resolve().as_uri() + how, uri=True, isolation_level=None,
                                       check_same_thread=False)
    store.connection.row_factory = sqlite3.Row
    return store


def http_view(service, query):
    """GET /api/level-store?job_id=dng_...[&since=N][&cell=NAME]: every cell, the store's events after N, the
    refused answers (without their bytes) and, with cell, the chain from that result back to its sources.
    Read only. Returns (status, body, content type) like the other job views."""
    from urllib.parse import parse_qs
    kind = 'application/json'
    try:
        asked = parse_qs(query, keep_blank_values=True, strict_parsing=bool(query), max_num_fields=8)
    except ValueError:
        return 400, {'error': 'Invalid query'}, kind
    if set(asked) - {'job_id', 'since', 'cell'} or any(len(values) != 1 for values in asked.values()):
        return 400, {'error': 'Use job_id, and optionally since and cell, once each'}, kind
    jid = (asked.get('job_id') or [''])[0]
    if not jid.startswith('dng_') or not jid[4:].isalnum() or len(jid) > 64:
        return 400, {'error': 'Invalid job ID'}, kind
    since = (asked.get('since') or ['0'])[0]
    if not since.isdigit() or len(since) > 12:
        return 400, {'error': 'since must be a whole number'}, kind
    path = store_path(service.root, jid)
    shadow = (getattr(getattr(service, 'runner', None), '__dict__', {}).get('_level_stores') or {}).get(jid)
    if shadow is None and not path.is_file():
        return 404, {'error': 'This job has no level store'}, kind
    store = shadow.store if shadow is not None else open_read_only(path)
    try:
        events = store.events(int(since))
        body = {'job_id': jid, 'running': shadow is not None, 'cells': store.all_cells(),
                'events': events[:5000], 'more_events': len(events) > 5000,
                'failed_attempts': [{key: row[key] for key in ('id', 'cell', 'writer', 'sha256', 'reason', 'at')}
                                    | {'size': len(row['data'])} for row in store.failed_attempts()]}
        if 'cell' in asked:
            from .level_store import NotWrittenYet
            try:
                body['provenance'] = {'cell': asked['cell'][0], **store.provenance(asked['cell'][0])}
            except KeyError:
                return 404, {'error': 'This job has no such cell'}, kind
            except NotWrittenYet:
                body['provenance'] = {'cell': asked['cell'][0], 'written': False}
        return 200, body, kind
    except sqlite3.Error as exc:
        return 503, {'error': ('Level store could not be read: ' + str(exc))[:500]}, kind
    finally:
        if shadow is None:
            store.close()
