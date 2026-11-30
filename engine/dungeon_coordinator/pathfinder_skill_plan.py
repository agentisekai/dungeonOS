"""Turn an operator-reviewed skill plan into a dependency-checked Scout board."""
import re
from graphlib import CycleError, TopologicalSorter

from .declarative_gates import validate_checks, validate_constraints
from .pathfinder_original_skill import _BASE, _paths, _sha, _valid_id
from .room_readiness import room_readiness
from .skill_steps import workflow_section
from .stations import station_paths_compatible


def _ancestors_by_room(steps):
    # Sixteen, not eight: small one-job rooms (owner, 2026-11-28: decompose) mean more of them per module.
    if not isinstance(steps, list) or not 2 <= len(steps) <= 256:
        raise ValueError('A skill frontier requires 2–256 reviewed steps')
    keys = {'id', 'source_heading', 'mission', 'inputs', 'depends_on', 'outputs', 'checks'}
    graph = {}
    for step in steps:
        if not isinstance(step, dict) or set(step) - {'constraints', 'goldfish_preflight', 'station_id', 'model'} != keys:
            raise ValueError('Review every skill step and declare its complete room contract')
        rid, needs = step['id'], step['depends_on']
        if not _valid_id(rid) or rid in graph:
            raise ValueError('Skill step IDs must be valid and unique')
        if not isinstance(needs, list) or any(not _valid_id(dep) for dep in needs) or len(set(needs)) != len(needs):
            raise ValueError('Skill step dependencies must contain unique step IDs')
        graph[rid] = needs
    if set().union(*graph.values()) - graph.keys():
        raise ValueError('Skill frontier has an unknown dependency')
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError:
        raise ValueError('Skill frontier contains a dependency cycle') from None
    ancestors = {}
    for rid in order:
        ancestors[rid] = set(graph[rid]).union(*(ancestors[dep] for dep in graph[rid]))
    return ancestors


def _artifact_producers(steps):
    owners = {}
    for step in steps:
        outputs = step['outputs']
        if not isinstance(outputs, list):
            raise ValueError('Skill step outputs must be an artifact path list')
        _paths(outputs, 'out/')
        for path in outputs:
            if path.casefold() in owners:
                raise ValueError('Skill frontier outputs require a unique producer')
            owners[path.casefold()] = path, step['id']
    if _overlapping_paths(owners):
        raise ValueError('Skill frontier output paths overlap')
    return {path: rid for path, rid in owners.values()}


def _step_inputs(raw, staged, producers, upstream):
    if not isinstance(raw, list) or len(raw) >= 16 or any(not isinstance(path, str) for path in raw):
        raise ValueError('Skill step inputs must declare at most 15 artifact paths')
    if len({path.casefold() for path in raw}) != len(raw):
        raise ValueError('Skill step input paths must be distinct')
    for path in raw:
        if path in staged:
            continue
        if not path.startswith('out/'):
            raise ValueError('Skill step references an undeclared staged input')
        _paths([path], 'out/')
        if producers.get(path) not in upstream:
            raise ValueError('Skill step output inputs need a declared upstream producer')
    return raw


def _section_path(heading, start, taken):
    """Where a handed section is put. Named after the section's own heading, never its line number:
    "step-16.md" told a room there were steps before it (fog of war, owner, 2026-11-28). Two sections whose
    names would collide fall back to the line number."""
    slug = '-'.join(re.findall(r'[a-z]+', str(heading).lower()))[:48]
    path = f'{_BASE}{slug}.md' if slug else f'{_BASE}section-{start}.md'
    if taken.get(path, start) != start:
        path = f'{_BASE}{slug}-{start}.md'
    taken[path] = start
    return path


def compile_frontier(binding, supplied, resources, source):
    """Bind ready-room contracts to verified source sections and reviewed artifact edges."""
    steps = binding['steps']
    ancestors = _ancestors_by_room(steps)
    producers = _artifact_producers(steps)
    available = {**supplied, **resources}
    staged = dict(resources)
    rooms, sections, taken = [], {}, {}
    # Owner, 2026-11-28: "I can see a skill as a way of quality assurance. But I don't like that it gets
    # given every time." A room that was built already has its own page. With source_sections "record" the
    # section a room came from is still cut, hashed and written into the run's record, so the run can be
    # checked against the reviewed skill afterwards; it is not handed to the room and the page does not
    # mention it. The default ("handed") is for a skill that has not been turned into rooms yet, where the
    # skill text is the instruction.
    mode = binding.get('source_sections', 'handed')
    if mode not in ('handed', 'record'):
        raise ValueError('source_sections is "handed" or "record"')
    for step in steps:
        rid = step['id']
        mission = step['mission']
        if not isinstance(mission, str) or not mission.strip() or len(mission.encode()) > 900:
            raise ValueError('Skill room requires a bounded mission')
        inputs = _step_inputs(step['inputs'], available, producers, ancestors[rid])
        validate_checks(step['checks'], step['outputs'], inputs=inputs)
        constraints = step.get('constraints', [])
        validate_constraints(constraints, step['outputs'], inputs)
        excerpt, start, end = workflow_section(source, step['source_heading'])
        path = _section_path(step['source_heading'], start, taken)
        if path in resources:
            raise ValueError('Skill source slice overlaps a reviewed resource')
        handed = mode == 'handed'
        if handed:
            staged[path] = excerpt
        sections[rid] = {'path': path, 'start_line': start, 'end_line': end, 'sha256': _sha(excerpt.encode()),
                         'handed_to_room': handed}
        room = {'id': rid, 'label': rid, 'depends_on': step['depends_on'],
                'mission': (f'{mission}\nRead {path}: it is part of your instructions. '
                            'Write only the declared output files.') if handed
                           else f'{mission}\nWrite only the declared output files.',
                'model': step.get('model', binding['model']), 'data_classification': 'local-only',
                'inputs': [*inputs, path] if handed else list(inputs), 'outputs': step['outputs'], 'checks': step['checks'],
                'constraints': constraints, 'goldfish_preflight': bool(step.get('goldfish_preflight', False))}
        if 'station_id' in step:
            station = step['station_id']
            if not station_paths_compatible(station, inputs, step['outputs']):
                raise ValueError('Skill station requires its registered input and output paths')
            room.update(station_id=station, inputs=inputs)
        blockers = room_readiness(room)['blockers']
        if blockers:
            raise ValueError(' '.join(blockers))
        rooms.append(room)
    prereqs = {dep for step in steps for dep in step['depends_on']}
    terminal = {path for path, rid in producers.items() if rid not in prereqs}
    if terminal != set(binding['outputs']):
        raise ValueError('Skill frontier terminal outputs must match the approved output list')
    files = supplied.keys() | staged.keys()
    names = {path.casefold() for path in files}
    if len(files) > 16 or len(names) != len(files) or _overlapping_paths(names):
        raise ValueError('Skill frontier exceeds its staged file limit or has overlapping sources')
    return rooms, staged, sections


def _overlapping_paths(paths):
    for path in paths:
        parts = path.split('/')
        if any('/'.join(parts[:index]) in paths for index in range(1, len(parts))):
            return True
    return False
