"""Source-anchored workflow extraction; skill text is input data, never executed."""
from __future__ import annotations

import re

_HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*#*\s*$')
_STEP = re.compile(r'^( *)(\d+)[.)]\s+(.+)')
_NUMBERED_HEADING = re.compile(r'^(\d+)[.)]\s+(.+)')
_WORKFLOW = re.compile(r'workflow|procedure|process|steps', re.IGNORECASE)


def _scan_lines(lines):
    headings, numbered = [], []
    fence = None
    frontmatter_end = 0
    if lines and lines[0] == '---':
        frontmatter_end = next((i + 1 for i, line in enumerate(lines[1:], 1) if line == '---'), 0)
    for i, line in enumerate(lines):
        if i < frontmatter_end:
            continue
        marker = re.match(r'^\s*(`{3,}|~{3,})', line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        heading = _HEADING.match(line)
        if heading:
            headings.append((i, len(heading.group(1)), heading.group(2)))
        step = _STEP.match(line)
        if step:
            numbered.append((i, len(step.group(1)), step.group(3)))

    return headings, numbered, frontmatter_end


def _workflow_regions(headings, frontmatter_end, line_count):
    workflows = [h for h in headings if _WORKFLOW.search(h[2])]
    regions = []
    for start, depth, title in workflows:
        end = next((j for j, d, _ in headings if j > start and d <= depth), line_count)
        # Nested workflow headings belong to their own region.
        if not any(a < start < b for a, b, _ in regions):
            regions.append((start + 1, end, title))
    if not regions:
        regions = [(frontmatter_end, line_count, 'Skill procedure')]

    return regions


def _region_blocks(lines, headings, numbered, start, end, section):
    blocks = []
    candidates = [n for n in numbered if start <= n[0] < end]
    if candidates:
        min_indent = min(n[1] for n in candidates)
        boundaries = [(i, title) for i, indent, title in candidates if indent == min_indent]
        detailed = _outlined_sections(lines, headings, boundaries, start, end, section)
        if detailed:
            return detailed
    else:
        boundaries = [(i, title) for i, _, title in headings if start <= i < end]
    if not boundaries:
        boundaries = [(start, section)]
    for index, (line_start, title) in enumerate(boundaries):
        line_end = boundaries[index + 1][0] if index + 1 < len(boundaries) else end
        text = '\n'.join(lines[line_start:line_end]).rstrip()
        if text.strip():
            label = re.sub(r'^\*\*(.+?)\*\*.*$', r'\1', title).rstrip('.')
            blocks.append({'label': label[:120], 'instructions': text,
                           'source_line_start': line_start + 1, 'source_line_end': line_end,
                           'section': section})
    return blocks


def _title_extends(outline, heading):
    """Only allow added qualifiers, not fuzzy or reordered semantic matching."""
    words = re.findall(r'\w+', outline.casefold())
    candidates = iter(re.findall(r'\w+', heading.casefold()))
    return bool(words) and all(any(candidate == word for candidate in candidates) for word in words)


def _section_pairs(lines, headings, boundaries, start, end):
    sections = [(i, depth, match) for i, depth, title in headings
                if start <= i < end and (match := _NUMBERED_HEADING.match(title))]
    if not sections:
        return []
    depth = min(item[1] for item in sections)
    sections = [item for item in sections if item[1] == depth]
    outlines = [(i, title, int(_STEP.match(lines[i]).group(2))) for i, title in boundaries if i < sections[0][0]]
    if len(outlines) < 2 or len(outlines) != len(sections):
        return []
    numbers = [item[2] for item in outlines]
    section_numbers = [int(item[2].group(1)) for item in sections]
    if len(set(numbers)) != len(numbers) or numbers != section_numbers:
        return []
    pairs = list(zip(outlines, sections))
    if not all(_title_extends(outline[1], heading[2].group(2)) for outline, heading in pairs):
        return []
    return pairs


def _outlined_sections(lines, headings, boundaries, start, end, section):
    """Associate a complete explicit outline with its matching detailed headings."""
    pairs = _section_pairs(lines, headings, boundaries, start, end)
    blocks = []
    for index, ((outline_start, title, _number), (line_start, depth, _heading)) in enumerate(pairs):
        line_end = next((i for i, level, _title in headings if line_start < i < end and level <= depth), end)
        outline_end = pairs[index + 1][0][0] if index + 1 < len(pairs) else pairs[0][1][0]
        blocks.append({'label': re.sub(r'^\*\*(.+?)\*\*.*$', r'\1', title).rstrip('.')[:120],
                       'instructions': '\n'.join(lines[line_start:line_end]).rstrip(),
                       'source_line_start': line_start + 1, 'source_line_end': line_end,
                       'source_outline': '\n'.join(lines[outline_start:outline_end]).rstrip(),
                       'source_outline_line_start': outline_start + 1, 'source_outline_line_end': outline_end,
                       'section': section})
    return blocks


def extract_workflow_steps(markdown: str) -> dict:
    """Keep complete step blocks and original line anchors, including sublists/code."""
    lines = markdown.splitlines()
    headings, numbered, frontmatter_end = _scan_lines(lines)
    blocks = []
    for start, end, section in _workflow_regions(headings, frontmatter_end, len(lines)):
        blocks.extend(_region_blocks(lines, headings, numbered, start, end, section))
    if not blocks:
        raise ValueError('Skill contains no workflow text to decompose')
    return {'steps': blocks, 'source_markdown': markdown,
            'decomposition_status': 'DRAFT_REQUIRES_REVIEW'}


def workflow_section(markdown: str, title: str) -> tuple[str, int, int]:
    """Retrieve an exact, unambiguous heading range outside fenced examples."""
    lines = markdown.splitlines(keepends=True)
    headings, _, _ = _scan_lines(markdown.splitlines())
    matches = [(start, depth) for start, depth, heading in headings if heading == title]
    if len(matches) != 1:
        raise ValueError('Skill step must name a unique source section')
    start, depth = matches[0]
    end = next((index for index, level, _ in headings if index > start and level <= depth), len(lines))
    return ''.join(lines[start:end]), start + 1, end
