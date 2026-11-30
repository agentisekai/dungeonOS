"""Strict local Presidio detector. Optional imports; no downloads or regex fallback.

Detection is probabilistic, not HIPAA de-identification or absence-of-PII proof.
Model resources must be explicitly provisioned and pinned by their owning host.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.metadata
import inspect
import json
import logging
import math
import os
from pathlib import Path
import re
import sys

VERSIONS = {'presidio-analyzer': '2.2.366', 'spacy': '3.8.18', 'tldextract': '5.4.0'}
MODEL_VERSION = '3.8.0'
ENTITIES = ('CREDIT_CARD', 'DATE_TIME', 'EMAIL_ADDRESS', 'IP_ADDRESS', 'LOCATION',
            'ORGANIZATION', 'PERSON', 'PHONE_NUMBER', 'URL', 'US_SSN')
_MAX_MODEL_BYTES = 64 * 1024 * 1024
_MAX_TEXT_BYTES = 65536


class PresidioRuntimeError(ValueError):
    """Only a fixed content-free code crosses the detector boundary."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _private_logging():
    # The selected context enhancer logs source words at DEBUG. Do not change a
    # shared application's handlers/levels; refuse an unsafe owning process.
    if logging.getLogger('presidio-analyzer').getEffectiveLevel() <= logging.DEBUG:
        raise PresidioRuntimeError('UNSAFE_VENDOR_LOGGING')


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def model_resource_identity(model_path):
    """Hash only the explicit bounded model directory; never traverse symlinks."""
    root = Path(model_path)
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
        raise PresidioRuntimeError('MODEL_PATH_INVALID')
    rows, total = [], 0
    for directory, dirs, names in os.walk(root, followlinks=False):
        for name in dirs + names:
            if (Path(directory) / name).is_symlink():
                raise PresidioRuntimeError('MODEL_SYMLINK_REFUSED')
        for name in sorted(names):
            path = Path(directory) / name
            if not path.is_file():
                raise PresidioRuntimeError('MODEL_FILE_INVALID')
            size = path.stat().st_size
            total += size
            if len(rows) >= 256 or size > 32 * 1024 * 1024 or total > _MAX_MODEL_BYTES:
                raise PresidioRuntimeError('MODEL_RESOURCE_LIMIT')
            with path.open('rb') as stream:
                raw = stream.read(32 * 1024 * 1024 + 1)
            if len(raw) != size:
                raise PresidioRuntimeError('MODEL_CHANGED')
            rows.append({'path': path.relative_to(root).as_posix(), 'sha256': hashlib.sha256(raw).hexdigest()})
    if not rows:
        raise PresidioRuntimeError('MODEL_EMPTY')
    rows.sort(key=lambda row: row['path'])
    return {'sha256': _hash(rows), 'files': len(rows), 'bytes': total}


def _configuration(config):
    if not isinstance(config, dict) or set(config) - {'model_path', 'model_sha256', 'score_threshold'}:
        raise PresidioRuntimeError('CONFIG_INVALID')
    pin = config.get('model_sha256')
    if not isinstance(pin, str) or not re.fullmatch('[a-f0-9]{64}', pin):
        raise PresidioRuntimeError('MODEL_PIN_REQUIRED')
    threshold = config.get('score_threshold', 0.35)
    if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise PresidioRuntimeError('CONFIG_INVALID')
    path = config.get('model_path')
    if not isinstance(path, str):
        raise PresidioRuntimeError('MODEL_PATH_INVALID')
    return {'model_path': path, 'model_sha256': pin, 'score_threshold': float(threshold)}


def _packages():
    versions, records = {}, {}
    for name, required in VERSIONS.items():
        distribution = importlib.metadata.distribution(name)
        versions[name] = distribution.version
        if distribution.version != required:
            raise PresidioRuntimeError('PACKAGE_VERSION_MISMATCH')
        record = distribution.read_text('RECORD')
        if not record:
            raise PresidioRuntimeError('PACKAGE_RECORD_MISSING')
        records[name] = hashlib.sha256(record.encode()).hexdigest()
    return versions, records


def _metadata(config):
    config = _configuration(config)
    if not (3, 11) <= sys.version_info[:2] < (3, 15):
        raise PresidioRuntimeError('PYTHON_VERSION_UNSUPPORTED')
    resources = model_resource_identity(config['model_path'])
    if resources['sha256'] != config['model_sha256']:
        raise PresidioRuntimeError('MODEL_PIN_MISMATCH')
    meta = json.loads((Path(config['model_path']) / 'meta.json').read_text())
    if (meta.get('lang'), meta.get('name'), meta.get('version')) != ('en', 'core_web_sm', MODEL_VERSION):
        raise PresidioRuntimeError('MODEL_METADATA_MISMATCH')
    if 'ner' not in meta.get('pipeline', []) or not (Path(config['model_path']) / 'config.cfg').is_file():
        raise PresidioRuntimeError('MODEL_PIPELINE_INVALID')
    versions, records = _packages()
    return config, {'schema': 'presidio-local-detector-v1', 'packages': versions,
        'package_records': records, 'model': {'name': 'en_core_web_sm', 'version': MODEL_VERSION, **resources},
        'config_sha256': _hash({'entities': ENTITIES, 'language': 'en', 'score_threshold': config['score_threshold']}),
        'immutable_detection_guarantee': False}


def detector_status(config):
    """Metadata only; loading packages/model is required before claiming ready."""
    try:
        _, identity = _metadata(config)
        return {'ready': False, 'state': 'HOLD', 'code': 'ENGINE_NOT_INITIALIZED',
                'metadata_ready': True, 'identity': identity}
    except PresidioRuntimeError as error:
        code = error.code
    except (OSError, ValueError, TypeError, RuntimeError, importlib.metadata.PackageNotFoundError):
        code = 'RESOURCES_UNAVAILABLE'
    return {'ready': False, 'state': 'HOLD', 'code': code, 'metadata_ready': False}


def _construct_analyzer(config):
    # Explicit imports and nonempty offline registry avoid vendor default/config discovery.
    import spacy
    import tldextract
    from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
    from presidio_analyzer.nlp_engine import SpacyNlpEngine, NerModelConfiguration
    from presidio_analyzer.predefined_recognizers import (
        SpacyRecognizer, EmailRecognizer, PhoneRecognizer, UsSsnRecognizer,
        CreditCardRecognizer, IpRecognizer, UrlRecognizer)

    class NoDownloadSpacy(SpacyNlpEngine):
        @staticmethod
        def _download_spacy_model_if_needed(model_name):
            # Never call spacy.cli.download, even if resources disappear after preflight.
            if not Path(model_name).is_dir():
                raise PresidioRuntimeError('MODEL_DISAPPEARED')

    extractor = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, fallback_to_snapshot=True)

    class OfflineEmailRecognizer(EmailRecognizer):
        def validate_result(self, pattern_text):
            return extractor(pattern_text).fqdn != ''

    nlp = NoDownloadSpacy(models=[{'lang_code': 'en', 'model_name': config['model_path']}],
                         ner_model_configuration=NerModelConfiguration())
    nlp.load()
    if 'ner' not in nlp.get_nlp('en').pipe_names:
        raise PresidioRuntimeError('MODEL_PIPELINE_INVALID')
    recognizers = [SpacyRecognizer(), OfflineEmailRecognizer(), PhoneRecognizer(), UsSsnRecognizer(),
                   CreditCardRecognizer(), IpRecognizer(), UrlRecognizer()]
    registry = RecognizerRegistry(recognizers=recognizers, supported_languages=['en'])
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=nlp, supported_languages=['en'],
                              log_decision_process=False, default_score_threshold=config['score_threshold'])
    if not set(ENTITIES) <= set(analyzer.get_supported_entities(language='en')):
        raise PresidioRuntimeError('RECOGNIZER_COVERAGE_MISSING')
    manifest = []
    for recognizer in recognizers:
        source = Path(inspect.getfile(type(recognizer)))
        manifest.append({'class': type(recognizer).__name__, 'module': type(recognizer).__module__,
                         'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                         'configuration': recognizer.to_dict()})
    manifest.append({'offline_email_base_source_sha256': hashlib.sha256(
        Path(inspect.getfile(EmailRecognizer)).read_bytes()).hexdigest(),
        'suffix_list_urls': [], 'cache_dir': None, 'fallback_to_packaged_snapshot': True})
    # Pin effective NER defaults too; no caller-supplied recognizer or environment config.
    return analyzer, {'recognizers': manifest, 'ner': nlp.ner_model_configuration.model_dump(mode='json'),
                      'spacy_version': spacy.__version__}


class _Detector:
    def __init__(self, engine, config, identity):
        self._engine, self._config, self._identity = engine, config, identity
        self.ready = True

    @property
    def identity(self):
        return copy.deepcopy(self._identity)

    def detect(self, text):
        try:
            valid = isinstance(text, str) and len(text.encode()) <= _MAX_TEXT_BYTES
        except UnicodeError:
            valid = False
        if not valid:
            raise PresidioRuntimeError('TEXT_LIMIT_OR_TYPE')
        if not self.ready:
            raise PresidioRuntimeError('ENGINE_NOT_READY')
        failed = False
        try:
            _private_logging()
            if model_resource_identity(self._config['model_path'])['sha256'] != self._config['model_sha256']:
                raise PresidioRuntimeError('MODEL_CHANGED')
            results = self._engine.analyze(text=text, language='en', entities=list(ENTITIES),
                score_threshold=self._config['score_threshold'], return_decision_process=False)
            if not isinstance(results, (list, tuple)) or len(results) > 4096:
                raise PresidioRuntimeError('SPAN_LIMIT_OR_TYPE')
            spans = []
            for result in results:
                start, end, kind, score = result.start, result.end, result.entity_type, result.score
                if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                    or kind not in ENTITIES or type(score) not in (int, float)
                    or not math.isfinite(score) or not 0 <= score <= 1):
                    raise PresidioRuntimeError('SPAN_INVALID')
                spans.append({'start': start, 'end': end, 'entity_type': kind, 'score': float(score)})
            return sorted(spans, key=lambda span: (span['start'], span['end'], span['entity_type'], -span['score']))
        except PresidioRuntimeError:
            self.ready = False
            raise
        except Exception:  # Vendor/model errors may include input text; never expose exception objects or messages.
            self.ready = False
            failed = True
        if failed:
            # Raising outside except drops the retained raw __context__ as well.
            raise PresidioRuntimeError('DETECTION_FAILED')


def create_detector(config):
    """Strict production factory; no injected engines, fallback, downloads or cloud."""
    failed = False
    try:
        _private_logging()
        config, identity = _metadata(config)
        engine, manifest = _construct_analyzer(config)
        if model_resource_identity(config['model_path'])['sha256'] != config['model_sha256']:
            raise PresidioRuntimeError('MODEL_CHANGED')
        identity['recognizer_sha256'] = _hash(manifest)
        identity['adapter_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        return _Detector(engine, config, identity)
    except PresidioRuntimeError:
        raise
    except Exception:  # Strict optional vendor boundary: sanitized hold, never a weaker detector.
        failed = True
    if failed:
        raise PresidioRuntimeError('ENGINE_INITIALIZATION_FAILED')
