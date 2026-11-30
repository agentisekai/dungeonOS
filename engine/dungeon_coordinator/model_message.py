"""Render a room packet after inspecting actual source fields, before JSON escaping."""
import json


def _duplicate_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('External JSON source has duplicate keys; repair it locally first')
        result[key] = value
    return result


def _nonfinite(_value):
    raise ValueError('External JSON source has nonfinite values; repair it locally first')


def room_message_parts(mission, inputs, outputs, feedback='', *, decode_json=False):
    from .source_fidelity import CREDENTIAL_PATTERN
    if CREDENTIAL_PATTERN.search(mission + '\n' + feedback):
        raise ValueError('Credential-like material must be removed from room instructions')
    fields = []
    for name, raw in inputs:
        text = raw.decode('utf-8')
        if CREDENTIAL_PATTERN.search(text):
            raise ValueError('Credential-like material must be removed from room inputs')
        structured = decode_json and name.lower().endswith('.json')
        failed = False
        try:
            value = json.loads(text, object_pairs_hook=_duplicate_pairs, parse_constant=_nonfinite) if structured else text
        except (ValueError, RecursionError):
            failed = True
        if failed:
            raise ValueError('External JSON source needs local repair before privacy inspection')
        fields.append([name, structured, value])
    # Structural slots are positional: the detector sees only actual source
    # names/values, never renderer control labels that it could rename.
    return [mission, fields, list(outputs), feedback[-400:]]


def render_room_message(parts):
    mission, fields, outputs, feedback = parts
    inputs = {name: json.dumps(value, ensure_ascii=False, allow_nan=False) if structured else value
              for name, structured, value in fields}
    return ('Complete this mission and return JSON with a files object. Each declared file path maps to its complete text content.\n\n'
            + mission + '\nREAD-ONLY INPUTS:\n' + json.dumps(inputs, ensure_ascii=False)
            + '\nOUTPUT FILES: ' + json.dumps(outputs)
            + ('\nRETRY FEEDBACK (fix this gate error): ' + feedback if feedback else ''))


def second_ask_line(detail):
    """What a refused room is told on its next try: the check's own sentence, without the traceback around it."""
    import re
    text = str(detail or '').strip()
    if not text:
        return ''
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    said = lines[-1]
    if 'Traceback (most recent call last)' in text:
        # the last line of a traceback is "<Error class>: <what the check said>"
        said = re.sub(r'^[A-Za-z_.]*(Error|Exception|Exit)\s*:?\s*', '', said) or (lines[-2] if len(lines) > 1 else said)
    for lead in ('Offline gate rejected outputs:', 'Executor failed:', 'Artifact protocol rejected:'):
        if said.startswith(lead):
            said = said[len(lead):].strip()
    if 'JSONDecodeError' in said or said in ('', 'JSONDecodeError'):
        said = 'the answer was not one valid JSON object with a files object'
    elif said == 'timed out' or 'timed out' in said.lower():
        said = 'no answer arrived in time; answer more briefly'
    said = re.sub(r'\s+', ' ', said)[:240].rstrip('. ')
    return ('Your last answer to this room was refused. The check said: ' + said
            + '. Answer the same question again so that this check passes.')
