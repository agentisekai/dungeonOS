"""Exact retained source references; selection is not independent semantic grounding."""
import hashlib


def selected_fragments(source):
    markdown = source['source_markdown']
    if hashlib.sha256(markdown.encode()).hexdigest() != source['source_sha256']:
        raise ValueError('Source reference bytes differ from their pinned original SHA256')
    lines = markdown.splitlines(keepends=True)
    start, end = source['start_line'], source['end_line']
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
        raise ValueError('Source references require valid selected original line bounds')
    return [{'id': 'L' + str(index + 1), 'text': lines[index]} for index in range(start - 1, end)]


def evidence_catalog(source):
    return {fragment['id']: fragment for fragment in selected_fragments(source) if fragment['text'].strip()}


def segment_text(segment):
    if 'fragments' in segment:
        if 'text' in segment:
            raise ValueError('Selected source cannot duplicate its text beside its fragments')
        return ''.join(fragment['text'] for fragment in segment['fragments'])
    return segment['text']


def reconstruct_segments(segments):
    return ''.join(segment_text(segments[name]) for name in ('before_selection', 'selected_task_only', 'after_selection'))


def resolve_evidence(ids, source):
    """Copy only explicitly selected existing lines, never repair model quotation."""
    if not isinstance(ids, list) or not 1 <= len(ids) <= 4:
        raise ValueError('Select one–four retained source evidence IDs')
    catalog = evidence_catalog(source)
    if any(not isinstance(reference, str) or reference not in catalog for reference in ids):
        raise ValueError('Evidence ID is not an eligible nonblank selected source line')
    anchors, metadata = [], []
    for reference in dict.fromkeys(ids):
        fragment = catalog[reference]
        line = fragment['text'].splitlines()[0]
        start = len(line) - len(line.lstrip()) if len(line.encode()) > 800 else 0
        quote = line[start:].encode()[:800].decode('utf-8', errors='ignore')
        number = int(reference[1:])
        anchors.append({'start_line': number, 'end_line': number, 'quote': quote})
        metadata.append({'reference_id': reference, 'reference_origin': 'DERIVED_SOURCE_REFERENCE',
                         'semantic_grounding': 'UNVERIFIED', 'start_line': number, 'end_line': number,
                         'raw_requested_ids': list(ids),
                         'request_positions_zero_based': [index for index, requested in enumerate(ids) if requested == reference],
                         'occurrence_count': ids.count(reference),
                         'normalization': 'ORDERED_DUPLICATE_REFERENCES_ONLY' if ids.count(reference) > 1 else 'UNCHANGED_REFERENCE',
                         'full_fragment_sha256': hashlib.sha256(fragment['text'].encode()).hexdigest(),
                         'full_fragment_bytes': len(fragment['text'].encode()), 'quote_bytes': len(quote.encode()),
                         'quote_excerpted': quote != line, 'quote_start_character': start,
                         'quote_end_character': start + len(quote)})
    return anchors, metadata
