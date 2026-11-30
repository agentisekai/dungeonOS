"""Source-grounded phase candidates and conservative relation analysis.

Grounding proves the source bytes/spans and catalog integrity, not that a model
interpreted them correctly. Match groups are proposals, never qualified aliases.
No fetched skill code is imported, executed, installed or granted capabilities.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any

SCHEMA = 'dungeon-phase-catalog/v1'
MAX_TEXT_BYTES = 256 * 1024
MAX_CANDIDATES = 256
MAX_CATALOG_BYTES = 8 * 1024 * 1024
TOKEN = re.compile(r'^[a-z][a-z0-9-]{0,63}$')
REFERENCE = re.compile(r'^[A-Za-z0-9_.:@-]{1,160}$')
PROPOSAL_FIELDS = {'start_line', 'end_line', 'operation', 'input_type', 'output_type',
                   'scope', 'constraints', 'proposed_check', 'unresolved'}
SOURCE_FIELDS = {'source_id', 'source_version', 'repository', 'revision', 'path', 'author',
                 'license_id', 'license_text', 'text', 'text_sha256'}


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def _constant(value):
    raise ValueError('Nonfinite JSON value: ' + value)


def read_json(path: Path):
    with path.open('rb') as handle:
        raw = handle.read(MAX_CATALOG_BYTES + 1)
    if len(raw) > MAX_CATALOG_BYTES:
        raise ValueError('JSON byte budget exceeded')
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_constant)


def _text(value, label, max_bytes=4096):
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError(label + ' must be nonempty text')
    if len(value.encode()) > max_bytes:
        raise ValueError(label + ' exceeds byte budget')
    return value


def _token(value, label):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError(label + ' must be a lowercase operation/type token')
    return value


def _strings(value, label):
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError(label + ' must be a bounded string list')
    for item in value:
        _text(item, label, 2048)
    if len(set(value)) != len(value):
        raise ValueError(label + ' contains duplicates')
    return value


def source_record(*, repository: str, revision: str, path: str, author: str,
                  license_id: str, license_text: str, text: str) -> dict:
    for name, value in [('repository', repository), ('revision', revision), ('path', path),
                        ('author', author), ('license_id', license_id)]:
        _text(value, name)
        if '\n' in value or '\r' in value:
            raise ValueError(name + ' must be a single line')
    for value, name in [(text, 'source'), (license_text, 'license text')]:
        _text(value, name, MAX_TEXT_BYTES)
    if path.startswith(('/', '\\')) or '\\' in path or any(p in ('', '.', '..') for p in path.split('/')):
        raise ValueError('Source path must be repository relative')
    body = dict(repository=repository, revision=revision, path=path, author=author,
                license_id=license_id, license_text=license_text, text=text,
                text_sha256=sha(text.encode()))
    return {'source_id': 'src_' + sha(canonical([repository, path])),
            'source_version': 'sv_' + sha(canonical(body)), **body}


def validate_source(source: dict) -> None:
    if not isinstance(source, dict) or set(source) != SOURCE_FIELDS:
        raise ValueError('Source record has missing or unknown fields')
    expected = source_record(**{k:source[k] for k in
        ('repository','revision','path','author','license_id','license_text','text')})
    if canonical(source) != canonical(expected):
        raise ValueError('Source identity, version or byte digest mismatch')


def ground_candidate(source: dict, proposal: dict) -> dict:
    """Bind model-proposed line ranges to controller-owned source bytes."""
    validate_source(source)
    if not isinstance(proposal, dict) or set(proposal) != PROPOSAL_FIELDS:
        raise ValueError('Phase proposal has missing or unknown fields')
    start, end = proposal['start_line'], proposal['end_line']
    lines = source['text'].splitlines(keepends=True)
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
        raise ValueError('Invalid source line range')
    for field in ('operation', 'input_type', 'output_type'):
        _token(proposal[field], field)
    _text(proposal['scope'], 'scope')
    _text(proposal['proposed_check'], 'proposed_check')
    _strings(proposal['constraints'], 'constraints')
    _strings(proposal['unresolved'], 'unresolved')
    quote = ''.join(lines[start-1:end])
    if not quote.strip():
        raise ValueError('Empty source span')
    body = {'source_version':source['source_version'], **proposal, 'quote':quote}
    # A stable source occurrence can have multiple interpretations/versions.
    logical = [source['source_id'], start, end]
    return {'occurrence_id':'occ_' + sha(canonical(logical)),
            'occurrence_version':'ov_' + sha(canonical(body)),
            'status':'GROUNDED_UNREVIEWED', **body}


def match_proposals(occurrences: list[dict], sources: list[dict]) -> list[dict]:
    """Group exact declared contracts across different skills, as proposals only.

    Similar labels alone do not match. Unknowns exclude a candidate from this
    grouping. Even identical declarations still require semantic review.
    """
    source_ids = {s['source_version']:s['source_id'] for s in sources}
    groups = {}
    for item in occurrences:
        if item['unresolved']:
            continue
        contract = {k:item[k] for k in ('operation', 'input_type', 'output_type', 'scope')}
        contract['constraints'] = sorted(item['constraints'])
        key = sha(canonical(contract))
        groups.setdefault(key, {'contract':contract, 'members':[]})['members'].append(item)
    result = []
    for key, group in sorted(groups.items()):
        members = group['members']
        if len({source_ids[m['source_version']] for m in members}) < 2:
            continue
        result.append({'match_id':'match_' + key, 'status':'PROPOSAL_ONLY',
                       'contract':group['contract'],
                       'occurrence_versions':sorted(m['occurrence_version'] for m in members),
                       'equivalence_qualified':False})
    return result


def build_catalog(sources: list[dict], proposals: list[dict], *, derivation=None) -> dict:
    """proposals: [{source_version, proposal}]. All candidates remain unreviewed."""
    if not isinstance(sources, list) or not sources or len(sources) > 128:
        raise ValueError('A bounded nonempty source list is required')
    if derivation is None:
        derivation = {'author':'UNRECORDED', 'method':'unspecified', 'evidence_id':'not-provided'}
    if not isinstance(derivation,dict) or set(derivation) != {'author','method','evidence_id'}:
        raise ValueError('Invalid extraction attribution')
    for key,value in derivation.items():
        _text(value,'derivation '+key)
    by_version = {}
    for source in sources:
        validate_source(source)
        if source['source_version'] in by_version:
            raise ValueError('Duplicate source version')
        by_version[source['source_version']] = source
    if not isinstance(proposals, list) or len(proposals) > MAX_CANDIDATES:
        raise ValueError('Phase proposal budget exceeded')
    occurrences = []
    for item in proposals:
        if not isinstance(item, dict) or set(item) != {'source_version', 'proposal'}:
            raise ValueError('Invalid source/proposal envelope')
        version = item['source_version']
        if not isinstance(version, str) or version not in by_version:
            raise ValueError('Unknown source version in proposal')
        occurrences.append(ground_candidate(by_version[version], item['proposal']))
    ids = [o['occurrence_version'] for o in occurrences]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate phase candidate')
    sources = sorted(sources, key=lambda s:s['source_version'])
    occurrences.sort(key=lambda o:o['occurrence_version'])
    credits = [{k:s[k] for k in ('source_id','source_version','repository','revision',
                                 'path','author','license_id')} for s in sources]
    body = {'schema':SCHEMA, 'status':'CANDIDATE_LIBRARY', 'derivation':dict(derivation), 'sources':sources,
            'occurrences':occurrences, 'match_proposals':match_proposals(occurrences,sources),
            'credits':credits}
    if len(canonical(body)) > MAX_CATALOG_BYTES:
        raise ValueError('Catalog byte budget exceeded')
    return {'catalog_id':'cat_' + sha(canonical(body)), **body}


def validate_catalog(catalog: dict) -> None:
    if not isinstance(catalog, dict) or set(catalog) != {
        'catalog_id','schema','status','derivation','sources','occurrences','match_proposals','credits'}:
        raise ValueError('Catalog has missing or unknown fields')
    proposals = []
    if not isinstance(catalog['occurrences'], list):
        raise ValueError('Occurrences must be a list')
    for item in catalog['occurrences']:
        if not isinstance(item, dict) or not PROPOSAL_FIELDS <= set(item) or 'source_version' not in item:
            raise ValueError('Malformed occurrence')
        proposals.append({'source_version':item['source_version'],
                          'proposal':{k:item[k] for k in PROPOSAL_FIELDS}})
    expected = build_catalog(catalog['sources'],proposals,derivation=catalog['derivation'])
    if canonical(expected) != canonical(catalog):
        raise ValueError('Catalog or source-span evidence changed')


def write_catalog(root: Path, catalog: dict) -> Path:
    validate_catalog(catalog)
    dest = root / catalog['catalog_id']
    root.mkdir(parents=True, exist_ok=True)
    dest.mkdir(exist_ok=True)
    credits = 'Extraction: '+catalog['derivation']['author']+'\nMethod: '+catalog['derivation']['method']+'\nEvidence: '+catalog['derivation']['evidence_id']+'\n\n' + '\n\n'.join(
        'Author: '+c['author']+'\nRepository: '+c['repository']+'\nPath: '+c['path']+
        '\nRevision: '+c['revision']+'\nLicense: '+c['license_id']+
        '\nSource version: '+c['source_version'] for c in catalog['credits'])+'\n'
    # Source and complete license text live in catalog.json. No current/head
    # pointer is mutated. Existing content is checked and never overwritten.
    # Pin the directory descriptor and reject symlink destinations/files.
    directory = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name, raw in [('CREDITS.txt',credits.encode()), ('catalog.json',canonical(catalog)+b'\n')]:
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o444, dir_fd=directory)
            except FileExistsError:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                with os.fdopen(fd, 'rb') as handle:
                    if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                        raise ValueError('Catalog evidence is not a regular file: '+name)
                    if handle.read(MAX_CATALOG_BYTES + 1) != raw:
                        raise ValueError('Existing immutable catalog differs: '+name)
            else:
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(raw)
                    handle.flush()
                    os.fsync(handle.fileno())
        os.fsync(directory)
    finally:
        os.close(directory)
    return dest


def affected_dependencies(graph: dict[str,list[str]], changed: list[str]) -> dict:
    """Conservative reverse reachability on a pinned graph, not causal proof."""
    if not isinstance(graph, dict) or len(graph) > 4096:
        raise ValueError('Invalid dependency graph')
    for node, deps in graph.items():
        if not isinstance(node,str) or not REFERENCE.fullmatch(node):
            raise ValueError('Invalid node identity')
        if not isinstance(deps,list) or any(not isinstance(d,str) for d in deps):
            raise ValueError('Dependency identities must be strings')
        if len(set(deps)) != len(deps) or any(d not in graph for d in deps):
            raise ValueError('Duplicate or unknown dependency')
    # Iterative topological check avoids recursion limits on a large valid chain.
    reverse = {node:[] for node in graph}
    degrees = {node:len(deps) for node,deps in graph.items()}
    for node,deps in graph.items():
        for dep in deps:
            reverse[dep].append(node)
    ready = [n for n,d in degrees.items() if not d]
    visited = 0
    while ready:
        node = ready.pop();visited += 1
        for child in reverse[node]:
            degrees[child] -= 1
            if not degrees[child]:ready.append(child)
    if visited != len(graph):
        raise ValueError('Cyclic dependency graph')
    if not isinstance(changed,list) or any(not isinstance(n,str) or n not in graph for n in changed):
        raise ValueError('Unknown changed node')
    paths = {n:[n] for n in sorted(set(changed))}
    queue = list(paths)
    for node in queue:
        for child in sorted(reverse[node]):
            if child not in paths:
                paths[child] = paths[node]+[child]
                queue.append(child)
    return {'graph_sha256':sha(canonical(graph)), 'changed':sorted(set(changed)),
            'affected':sorted(paths), 'paths':paths, 'claim':'DEPENDENCY_REACHABILITY_ONLY'}


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == 'extract-trial':
        from .phase_extraction import main as extract_main
        return extract_main(argv[1:])
    parser = argparse.ArgumentParser(prog='dos phases')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('extract-trial',help='Replay source-bound line/contract references or run fresh local inference')
    build = sub.add_parser('build',help='Build a source-grounded candidate catalog; no semantic qualification')
    build.add_argument('input',type=Path,help='JSON {sources, proposals}; controller-owned source records')
    build.add_argument('--out',type=Path,required=True)
    verify = sub.add_parser('verify',help='Verify catalog bytes and source grounding only')
    verify.add_argument('catalog',type=Path)
    impact = sub.add_parser('impact',help='Compute conservative dependency reachability')
    impact.add_argument('graph',type=Path)
    impact.add_argument('changed',nargs='+')
    args = parser.parse_args(argv)
    try:
        if args.command == 'build':
            payload = read_json(args.input)
            if not isinstance(payload,dict) or not {'sources','proposals'} <= set(payload) or set(payload)-{'sources','proposals','derivation'}:
                raise ValueError('Expected sources/proposals input')
            catalog = build_catalog(payload['sources'],payload['proposals'],derivation=payload.get('derivation'))
            output = {'status':'CANDIDATE_LIBRARY', 'path':str(write_catalog(args.out,catalog)),
                      'occurrences':len(catalog['occurrences']), 'matches':len(catalog['match_proposals'])}
        elif args.command == 'verify':
            validate_catalog(read_json(args.catalog))
            output = {'grounding_valid':True,'semantic_qualification':False}
        else:
            output = affected_dependencies(read_json(args.graph),args.changed)
    except (ValueError,OSError,TypeError,KeyError,RecursionError) as exc:
        print(json.dumps({'status':'ERROR','error':str(exc)}))
        return 1
    print(json.dumps(output,indent=2,sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
