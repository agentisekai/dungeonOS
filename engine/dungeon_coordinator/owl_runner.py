"""Fox's runners: work no dungeon covers yet, sent out and brought back into the chat (owner, 2026-11-27).

- image: a picture made by local ComfyUI (local machine; allowed in privacy mode).
- research: a question answered by Codex with live web search. Only the question leaves, never project
  files, so projects in privacy mode may research too. The exact text sent is kept in the run record.
- task: a job no dungeon covers. Done locally first: Fox's local model writes the files (CSV, Markdown,
  HTML, JSON, text) and they are also turned into real .xlsx / .docx here. Only if that fails, and only on a
  project not in privacy mode, the job goes to Codex in its own empty folder.

Each run lives in <runtime_root>/owl-runs/<run_id>/ with record.json and the files it produced.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import threading
import time
import uuid
from urllib.parse import urlencode
from urllib.request import Request, urlopen

KINDS = ('image', 'research', 'task')
ENGINES = ('localgpu', 'codex')
SHAPES = {'square': (1024, 1024), 'wide': (1344, 768), 'tall': (768, 1344)}
_RUN_ID = re.compile(r'run_[a-f0-9]{16}')
_FILE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._ -]{0,120}')
_MAX_FILES = 24
_MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_COMFY = 'http://127.0.0.1:8188'
DEFAULT_CHECKPOINT = 'Juggernaut-XL_v9.safetensors'


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def _json_object(text):
    """The first JSON object in a model reply, ignoring thinking blocks and code fences."""
    text = re.sub(r'<think>.*?</think>', '', str(text), flags=re.DOTALL)
    text = re.sub(r'```(?:json)?', '', text)
    start = text.find('{')
    while start != -1:
        depth, in_string, escaped = 0, False, False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                escaped = (char == '\\' and not escaped)
                if char == '"' and not escaped:
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == '{':
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:index + 1])
                    except ValueError:
                        break
        start = text.find('{', start + 1)
    raise ValueError('The local model reply had no JSON object')


def comfy_workflow(prompt, *, checkpoint=DEFAULT_CHECKPOINT, seed=None, width=1024, height=1024, steps=30):
    """Plain SDXL text-to-image graph in ComfyUI's API format."""
    seed = random.randrange(2**31) if seed is None else seed
    return {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': checkpoint}},
        '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['1', 1]}},
        '3': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'blurry, low quality, watermark, text artifacts', 'clip': ['1', 1]}},
        '4': {'class_type': 'EmptyLatentImage', 'inputs': {'width': width, 'height': height, 'batch_size': 1}},
        '5': {'class_type': 'KSampler', 'inputs': {'model': ['1', 0], 'positive': ['2', 0], 'negative': ['3', 0],
              'latent_image': ['4', 0], 'seed': seed, 'steps': steps, 'cfg': 6.0,
              'sampler_name': 'dpmpp_2m', 'scheduler': 'karras', 'denoise': 1.0}},
        '6': {'class_type': 'VAEDecode', 'inputs': {'samples': ['5', 0], 'vae': ['1', 2]}},
        '7': {'class_type': 'SaveImage', 'inputs': {'images': ['6', 0], 'filename_prefix': 'dungeonos/owl'}},
    }


class OwlRunners:
    def __init__(self, service):
        self.service = service
        self.root = Path(service.root) / 'owl-runs'
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._threads = {}

    # ---------- records
    def _dir(self, run_id):
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            raise ValueError('Invalid runner id')
        return self.root / run_id

    def recent(self, limit=8):
        """Newest runner records across all conversations: Fox's delegated threads."""
        records = []
        for path in sorted(self.root.glob('run_*/record.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            try:
                records.append(json.loads(path.read_text()))
            except (OSError, ValueError):
                continue
        return records

    def _write(self, record):
        folder = self._dir(record['run_id'])
        tmp = folder / 'record.json.new'
        tmp.write_text(json.dumps(record, indent=1))
        tmp.replace(folder / 'record.json')

    def get(self, run_id):
        path = self._dir(run_id) / 'record.json'
        if not path.is_file():
            raise ValueError('Runner not found')
        return json.loads(path.read_text())

    def file(self, run_id, name):
        if not isinstance(name, str) or not _FILE.fullmatch(name) or '..' in name:
            raise ValueError('Invalid file name')
        record = self.get(run_id)
        if name not in [f['name'] for f in record.get('files', [])]:
            raise ValueError('File is not part of this runner result')
        path = self._dir(run_id) / 'out' / name
        kind = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        return path.read_bytes(), kind

    # ---------- start
    def start(self, kind, prompt, *, conversation_id=None, engine=None, shape=None):
        from .run_privacy import private_project
        if kind not in KINDS:
            raise ValueError('Runner kind must be image, research or task')
        engine, shape = engine or 'localgpu', shape or 'square'
        if engine not in ENGINES or shape not in SHAPES or (kind != 'image' and (engine != 'localgpu' or shape != 'square')):
            raise ValueError('Picture engine must be localgpu or codex and shape square, wide or tall')
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 4096:
            raise ValueError('Runner prompt must contain 1–4096 bytes')
        from .data_policy import assert_public_content
        assert_public_content(prompt)  # never send credentials anywhere
        board = self.service.dungeon_map.load()
        gapped = private_project(self.service.config, board)
        if gapped and engine != 'localgpu':
            raise ValueError('Privacy mode is on for this project, so pictures are made locally only')
        run_id = 'run_' + uuid.uuid4().hex[:16]
        folder = self._dir(run_id)
        (folder / 'out').mkdir(parents=True)
        record = {'run_id': run_id, 'kind': kind, 'prompt': prompt.strip(), 'state': 'RUNNING', 'started_at': _now(),
                  'board_id': board.get('dungeon_id'), 'private': gapped, 'conversation_id': conversation_id,
                  'sent': None, 'answer': '', 'files': [], 'error': None, 'runner': None,
                  'options': {'engine': engine, 'shape': shape} if kind == 'image' else None}
        self._write(record)
        thread = threading.Thread(target=self._run, args=(record,), daemon=True, name='owl-runner-' + run_id)
        with self._lock:
            self._threads[run_id] = thread
        thread.start()
        return record

    def _run(self, record):
        try:
            handler = {'image': self._image, 'research': self._research, 'task': self._task}[record['kind']]
            handler(record)
            record['state'] = 'DONE'
        except Exception as error:  # report every failure into the chat instead of losing the run
            record['state'] = 'FAILED'
            record['error'] = (type(error).__name__ + ': ' + str(error))[:800]
        record['finished_at'] = _now()
        self._write(record)
        self._remember(record)

    def _collect(self, record):
        out = self._dir(record['run_id']) / 'out'
        files = []
        for path in sorted(out.rglob('*')):
            if path.is_file() and len(files) < _MAX_FILES and path.stat().st_size <= _MAX_FILE_BYTES:
                name = path.name if _FILE.fullmatch(path.name) else 'file_' + hashlib.sha256(path.name.encode()).hexdigest()[:8]
                if path.parent != out:
                    target = out / name
                    if target.exists():
                        target = out / (path.stem[:60] + '_' + hashlib.sha256(str(path).encode()).hexdigest()[:6] + path.suffix)
                        name = target.name
                    shutil.copyfile(path, target)
                if name not in [f['name'] for f in files]:
                    files.append({'name': name, 'bytes': (out / name).stat().st_size,
                                  'type': mimetypes.guess_type(name)[0] or 'application/octet-stream'})
        record['files'] = files

    # ---------- image: local ComfyUI
    def _comfy(self):
        return str(self.service.config.get('image_comfy_url') or DEFAULT_COMFY).rstrip('/')

    def _image(self, record):
        options = record.get('options') or {}
        if options.get('engine') == 'codex':
            return self._image_codex(record, options.get('shape', 'square'))
        base = self._comfy()
        checkpoint = self.service.config.get('image_checkpoint') or DEFAULT_CHECKPOINT
        width, height = SHAPES[options.get('shape', 'square')]
        graph = comfy_workflow(record['prompt'], checkpoint=checkpoint, width=width, height=height)
        record['runner'] = {'tool': 'comfyui', 'host': base, 'checkpoint': checkpoint}
        record['sent'] = {'to': base, 'text': record['prompt']}
        self._write(record)
        body = json.dumps({'prompt': graph, 'client_id': record['run_id']}).encode()
        with urlopen(Request(base + '/prompt', data=body, headers={'Content-Type': 'application/json'}), timeout=30) as response:
            prompt_id = json.loads(response.read())['prompt_id']
        deadline = time.monotonic() + float(self.service.config.get('image_timeout_sec', 600))
        outputs = None
        while time.monotonic() < deadline:
            with urlopen(base + '/history/' + prompt_id, timeout=30) as response:
                history = json.loads(response.read())
            entry = history.get(prompt_id)
            if entry and entry.get('outputs'):
                outputs = entry['outputs']
                break
            if entry and (entry.get('status') or {}).get('status_str') == 'error':
                raise RuntimeError('ComfyUI reported an error for this picture')
            time.sleep(2)
        if outputs is None:
            raise TimeoutError('ComfyUI did not finish the picture in time')
        out = self._dir(record['run_id']) / 'out'
        for node in outputs.values():
            for image in node.get('images', []):
                query = urlencode({'filename': image['filename'], 'subfolder': image.get('subfolder', ''), 'type': image.get('type', 'output')})
                with urlopen(base + '/view?' + query, timeout=60) as response:
                    data = response.read(_MAX_FILE_BYTES + 1)
                if len(data) <= _MAX_FILE_BYTES:
                    (out / Path(image['filename']).name).write_bytes(data)
        self._collect(record)
        record['answer'] = f"Made locally with {checkpoint.rsplit('.', 1)[0]}."

    def _image_codex(self, record, shape):
        """Codex's own image tool; the description goes through Presidio like every cloud call."""
        record['sent'] = {'to': 'codex (image generation)', 'text': (
            'Generate one image with your image generation tool and save it as picture.png in the current folder. '
            f'Do not create any other files. Shape: {shape} ({ {"square": "1:1", "wide": "16:9", "tall": "9:16"}[shape] }). '
            'The image: ' + record['prompt'])}
        self._codex(record, search=False, writable=True)
        record['files'] = [f for f in record['files'] if str(f.get('type', '')).startswith('image/')]
        if not record['files']:
            raise RuntimeError('Codex finished without saving a picture')
        record['answer'] = 'Made with Codex.'

    # ---------- research and task: Codex
    def _codex(self, record, *, search, writable):
        exe = shutil.which('codex', path=os.environ.get('PATH', '') + os.pathsep + str(Path.home() / '.local/bin'))
        if not exe:
            raise RuntimeError('Codex CLI is not installed on this machine')
        folder = self._dir(record['run_id'])
        work = folder / 'out'
        answer_file = folder / 'answer.md'
        # Every cloud call goes through Presidio first; without it nothing is sent.
        scope = 'owl/' + record['run_id']
        draft, record['sent'] = record['sent'], None  # nothing counts as sent until the filter has run
        text = draft['text'] + '\n\n' + self.service.cloud_filter.note
        redacted, receipt, hidden = self.service.cloud_filter.sanitize(text, scope_id=scope, worker_root=work)
        record['sent'] = {**draft, 'text': redacted, 'hidden_details': hidden, 'filter': 'presidio'}
        record['privacy_receipt'] = receipt
        argv = [exe] + (['--search'] if search else []) + [
            'exec', '--skip-git-repo-check', '--ephemeral', '--color', 'never',
            '--sandbox', 'workspace-write' if writable else 'read-only',
            '-C', str(work), '-o', str(answer_file), redacted]
        record['runner'] = {'tool': 'codex', 'search': search, 'writable': writable}
        self._write(record)
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                timeout=float(self.service.config.get('runner_timeout_sec', 900)))
        if result.returncode != 0 and not answer_file.is_file():
            raise RuntimeError('Codex stopped: ' + (result.stderr or result.stdout).strip()[-600:])
        answer = answer_file.read_text(errors='replace')[:20000] if answer_file.is_file() else result.stdout[-20000:]
        restore = lambda value: self.service.cloud_filter.restore(value, receipt, scope_id=scope, worker_root=work)
        record['answer'] = restore(answer)
        for path in work.rglob('*'):
            if path.is_file() and path.suffix.lower() in ('.csv', '.md', '.txt', '.json', '.html') and path.stat().st_size < 2_000_000:
                content = path.read_text(errors='replace')
                if '[[DPII:' in content:
                    path.write_text(restore(content))
        self._collect(record)

    def _research(self, record):
        question = record['prompt']
        record['sent'] = {'to': 'codex (web search)', 'text': (
            'Research this fully and answer plainly: the governing rule or answer, exceptions, any local amendments or '
            'jurisdiction differences, and what it means in practice. Cite every source with a link. '
            'Do not create or change any files.\n\n' + question)}
        self._codex(record, search=True, writable=False)
        self._save_knowledge(record)

    def _save_knowledge(self, record):
        """Researched once, kept: the answer goes into Fox's local knowledge store for follow-ups."""
        if not record.get('answer'):
            return
        mind = getattr(self.service, 'owl_mind', None)
        if mind is not None and getattr(mind, 'memory_writable', False):
            mind.memory.save_research({'id': record['run_id'], 'when': _now(), 'question': record['prompt'],
                                       'answer': record['answer'][:6000], 'conversation_id': record.get('conversation_id'),
                                       'sources': re.findall(r'https?://[^\s)\]>"]+', record['answer'])[:20]})
            return
        path = Path(self.service.root) / 'owl-mind' / 'knowledge.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a') as fh:
            fh.write(json.dumps({'id': record['run_id'], 'when': _now(), 'question': record['prompt'],
                                 'answer': record['answer'][:6000], 'board_id': record.get('board_id'),
                                 'conversation_id': record.get('conversation_id')}) + '\n')

    _LOCAL_EXT = ('.csv', '.md', '.txt', '.json', '.html')

    def _task(self, record):
        local_error = None
        if self.service.config.get('runner_local_first', True):
            try:
                return self._local_task(record)
            except Exception as error:  # fall through to Codex below when allowed
                local_error = (type(error).__name__ + ': ' + str(error))[:300]
        if record.get('private'):
            raise RuntimeError('Could not do it locally (' + str(local_error) + ') and this project is in privacy mode, so it was not sent outside.')
        record['local_attempt'] = local_error
        self._codex_task(record)

    def _local_task(self, record):
        from .models import front_desk_model
        from .owl_docs import csv_to_xlsx, markdown_to_docx
        alias = front_desk_model(self.service.config)
        instruction = (
            'You are a DungeonOS runner working fully on this machine. Do the task by writing files.\n'
            'Reply with ONLY one JSON object, no other text:\n'
            '{"summary": "<one or two plain sentences>", "files": [{"name": "<short-name>.<csv|md|txt|json|html>", "content": "<full file text>"}]}\n'
            'Use .csv for any table or spreadsheet (first row = column headers), .md for documents and reports, '
            '.html for web pages. Fill in real content; no placeholders.\n\nTask: ' + record['prompt'])
        record['sent'] = {'to': alias + ' (local)', 'text': instruction}
        record['runner'] = {'tool': 'local-model', 'model': alias}
        self._write(record)
        event = self.service.models.generate(alias, 'owl', instruction)
        data = _json_object(event.get('text', ''))
        files = data.get('files') if isinstance(data, dict) else None
        if not isinstance(files, list) or not files:
            raise ValueError('The local model did not return any files')
        out = self._dir(record['run_id']) / 'out'
        written = 0
        for item in files[:12]:
            if not isinstance(item, dict) or not isinstance(item.get('content'), str):
                continue
            name = re.sub(r'[^A-Za-z0-9._ -]+', '_', str(item.get('name') or 'result.txt')).strip(' ._')[:80] or 'result.txt'
            if not name.lower().endswith(self._LOCAL_EXT):
                name += '.txt'
            content = item['content']
            (out / name).write_text(content, encoding='utf-8')
            written += 1
            stem = name.rsplit('.', 1)[0]
            try:
                if name.lower().endswith('.csv'):
                    (out / (stem + '.xlsx')).write_bytes(csv_to_xlsx(content, sheet=stem))
                elif name.lower().endswith('.md'):
                    (out / (stem + '.docx')).write_bytes(markdown_to_docx(content))
            except ValueError:
                pass  # keep the text file even when it cannot be converted
        if not written:
            raise ValueError('The local model returned no usable files')
        self._collect(record)
        record['answer'] = str(data.get('summary') or 'Done locally.').strip()[:2000] + '\n\nMade locally on ' + alias + '.'

    def _codex_task(self, record):
        record['sent'] = {'to': 'codex', 'text': (
            'You are a runner for DungeonOS. Do this task in the current folder. Put every result file '
            '(documents, images, data) in this folder. Finish with a short plain summary of what you made.\n\n'
            + record['prompt'])}
        self._codex(record, search=True, writable=True)

    # ---------- memory
    def _remember(self, record):
        chats = getattr(self.service, 'chats', None)
        if not record.get('conversation_id') or chats is None:
            return
        try:
            chats.record_runner_result(record['conversation_id'], record)
        except (OSError, ValueError, RuntimeError, KeyError):
            pass  # the run record on disk stays; the page still shows it
