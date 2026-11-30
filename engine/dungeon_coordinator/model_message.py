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
