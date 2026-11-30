"""Standardized, reusable DungeonOS Gate Packs built on declarative_gates primitives."""
from __future__ import annotations


def intake_freeze(path: str, *, input_path: str | None = None, required_keys: list[str] | None = None,
                  forbidden_keys: list[str] | None = None, forbidden_tokens: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Freeze raw inputs without mutation or fabrication."""
    checks, constraints = [], []
    if input_path is not None:
        checks.append({"path": path, "kind": "bytes_equal_input", "expected": {"input": input_path}})
    elif required_keys:
        checks.append({"path": path, "kind": "json_required_keys", "expected": list(required_keys)})
    else:
        raise ValueError("intake_freeze requires input_path or required_keys")
    if forbidden_keys:
        constraints.append({"id": "freeze-no-mutation", "check": {"path": path, "kind": "json_forbidden_keys", "expected": list(forbidden_keys)}})
    if forbidden_tokens:
        constraints.append({"id": "freeze-no-forbidden-tokens", "check": {"path": path, "kind": "not_contains", "expected": list(forbidden_tokens)}})
    return checks, constraints


def boundary_safety(path: str, *, invariants: dict, required_keys: list[str] | None = None,
                    forbidden_tokens: list[str] | None = None, forbidden_keys: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Enforce hard boolean/scope safety invariants and block forbidden paths/tools."""
    checks = [{"path": path, "kind": "json_subset", "expected": dict(invariants)}]
    constraints = []
    if required_keys:
        constraints.append({"id": "boundary-required-keys", "check": {"path": path, "kind": "json_required_keys", "expected": list(required_keys)}})
    if forbidden_tokens:
        constraints.append({"id": "boundary-no-forbidden-tokens", "check": {"path": path, "kind": "not_contains", "expected": list(forbidden_tokens)}})
    if forbidden_keys:
        constraints.append({"id": "boundary-no-forbidden-keys", "check": {"path": path, "kind": "json_forbidden_keys", "expected": list(forbidden_keys)}})
    return checks, constraints


def structured_graph(path: str, *, array_key: str, id_key: str, refs_key: str,
                     item_required_keys: list[str], item_forbidden_keys: list[str] | None = None,
                     min_items: int = 1, acyclic: bool = True) -> tuple[list[dict], list[dict]]:
    """Enforce per-item schema and acyclic referential integrity on dynamic graphs."""
    item_spec = {"array_key": array_key, "required_keys": list(item_required_keys), "min_items": min_items}
    if item_forbidden_keys:
        item_spec["forbidden_keys"] = list(item_forbidden_keys)
    checks = [{"path": path, "kind": "json_ref_integrity",
               "expected": {"array_key": array_key, "id_key": id_key, "refs_key": refs_key, "acyclic": acyclic}}]
    constraints = [{"id": "graph-item-schema", "check": {"path": path, "kind": "json_array_item_keys", "expected": item_spec}}]
    return checks, constraints


def evidence_grounded(path: str, *, input_path: str, list_key: str | None = None,
                      array_key: str | None = None, value_key: str | None = None,
                      invariants: dict | None = None, type_map: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Mechanically bind cited IDs/URLs/paths in output to verbatim occurrences in declared input."""
    spec = {"input": input_path}
    if list_key is not None:
        spec["key"] = list_key
    else:
        spec["array_key"] = array_key
        spec["value_key"] = value_key
    checks = [{"path": path, "kind": "json_values_in_input", "expected": spec}]
    constraints = []
    if invariants:
        constraints.append({"id": "evidence-invariants", "check": {"path": path, "kind": "json_subset", "expected": dict(invariants)}})
    if type_map:
        constraints.append({"id": "evidence-type-map", "check": {"path": path, "kind": "json_type_map", "expected": dict(type_map)}})
    return checks, constraints


def release_authority(path: str, *, invariants: dict, required_keys: list[str] | None = None,
                      type_map: dict | None = None, forbidden_tokens: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Enforce owner/review authority flags and typed release receipts."""
    checks = [{"path": path, "kind": "json_subset", "expected": dict(invariants)}]
    constraints = []
    if required_keys:
        constraints.append({"id": "release-required-keys", "check": {"path": path, "kind": "json_required_keys", "expected": list(required_keys)}})
    if type_map:
        constraints.append({"id": "release-type-map", "check": {"path": path, "kind": "json_type_map", "expected": dict(type_map)}})
    if forbidden_tokens:
        constraints.append({"id": "release-no-forbidden-tokens", "check": {"path": path, "kind": "not_contains", "expected": list(forbidden_tokens)}})
    return checks, constraints


def layered_answer(path: str, *, answer_key: str = 'answer', layers: dict) -> tuple[list[dict], list[dict]]:
    """A layered lock. The first layer: the answer is one of the named answers. Each later layer applies only
    to its own answer: `layers` maps an answer to the locks ({'kind', 'expected'}) that answer must also clear.
    An answer with no locks of its own ("no, nothing here") clears on the first layer alone."""
    if not isinstance(layers, dict) or not layers:
        raise ValueError('layered_answer needs at least one answer')
    checks = [{"path": path, "kind": "json_one_of", "expected": {"key": answer_key, "allowed": list(layers)}}]
    constraints = []
    for answer, locks in layers.items():
        for n, lock in enumerate(locks or [], 1):
            constraints.append({"id": f"layer-{answer}-{n}".lower().replace('_', '-').replace(' ', '-')[:64],
                                "when": {"path": path, "key": answer_key, "equals": answer},
                                "check": {"path": path, "kind": lock["kind"], "expected": lock["expected"]}})
    return checks, constraints


GATE_TYPES = {'intake_freeze': intake_freeze, 'boundary_safety': boundary_safety, 'structured_graph': structured_graph,
              'evidence_grounded': evidence_grounded, 'release_authority': release_authority,
              'layered_answer': layered_answer}


def build(name: str, path: str, **settings) -> dict:
    """The gate fields for a room from a gate type name: {'gate_type', 'checks', 'constraints'}.

    The main lock becomes the room's check on `path`; the extra locks become its constraints."""
    if name not in GATE_TYPES:
        raise ValueError('Unknown gate type: ' + repr(name))
    checks, constraints = GATE_TYPES[name](path, **settings)
    return {'gate_type': name, 'checks': checks, 'constraints': constraints}
