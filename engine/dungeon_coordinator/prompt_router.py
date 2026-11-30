"""Suggest a relevant saved board or explicitly require planning; never invent a seed."""

from __future__ import annotations

import re
from typing import Any

from .topologies import list_topologies

_ALLOWED_MODES = frozenset({"auto", "static_dungeon", "pathfinder"})
_MIN_BOARD_SCORE = 10
_NOVELTY_CUES = (
    "novel",
    "explore",
    "new approach",
    "first time",
    "investigate",
    "not sure",
    "prototype",
    "experiment",
    "research",
    "discover",
    "pathfinder",
    "scout",
)


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{2,}", text.lower()) if t not in {"the", "and", "for", "with", "this", "that"}}


def _score_board(terms: set[str], board_meta: dict[str, Any], full_board: dict[str, Any]) -> dict[str, Any]:
    bid = str(board_meta.get("board_id") or "")
    pid = str(full_board.get("profile_id") or "")
    notes = str(full_board.get("notes") or "")
    rooms = full_board.get("rooms") or []
    room_blob = " ".join(
        f"{r.get('id', '')} {r.get('label', '')} {r.get('skill', '')} {r.get('mission', '')}"
        for r in rooms
    )
    identity = f"{bid} {board_meta.get('label', '')} {full_board.get('label', '')}"
    bid_tokens = _tokens(identity.replace("_", " ").replace("-", " "))
    meta_tokens = _tokens(f"{pid} {notes} {room_blob}")
    score = 6 * len(terms & bid_tokens) + 2 * len(terms & meta_tokens)
    return {
        "board_id": bid,
        "label": str(board_meta.get("label") or full_board.get("label") or bid),
        "name_hits": len(terms & bid_tokens),
        "dungeon_id": str(full_board.get("dungeon_id") or bid),
        "profile_id": pid,
        "room_count": len(rooms),
        "score": score,
        "rooms": [{"id": r.get("id"), "label": r.get("label"), "depends_on": r.get("depends_on", [])} for r in rooms],
    }


def _score_topologies(terms: set[str]) -> list[dict[str, Any]]:
    scored = []
    for prof in list_topologies().get("profiles", []):
        blob = f"{prof.get('profile_id', '')} {prof.get('label', '')} {prof.get('description', '')}"
        toks = _tokens(blob.replace("_", " ").replace("-", " "))
        score = 3 * len(terms & toks)
        scored.append({
            "profile_id": prof["profile_id"],
            "label": prof["label"],
            "room_count": prof.get("room_count", 0),
            "score": score,
        })
    scored.sort(key=lambda x: (-x["score"], x["profile_id"]))
    return scored


def _build_decision(
    *,
    mode: str,
    novel_hits: list[str],
    top_board: dict[str, Any] | None,
) -> tuple[str, str, str]:
    if mode in ("static_dungeon", "pathfinder"):
        return mode, "explicit", f"Caller explicitly selected {mode} mode."

    best_board_score = top_board["score"] if top_board else 0
    if novel_hits:
        return (
            "pathfinder",
            "novel",
            f"Detected exploration/novelty cues ({', '.join(novel_hits[:3])}); electing Pathfinder Scout mode.",
        )
    if best_board_score >= _MIN_BOARD_SCORE:
        return (
            "static_dungeon",
            "high",
            f"Strong saved board match '{top_board['board_id']}' (score={best_board_score}); Pathfinder remains selectable.",
        )
    return (
        "pathfinder",
        "unmatched",
        "No sufficiently relevant saved board; plan a workflow or deliberately select a relevant board before running.",
    )


def route_prompt(service: Any, prompt: str, *, mode: str = "auto") -> dict[str, Any]:
    """Classify a prompt into static_dungeon vs pathfinder while preserving user election."""
    clean = str(prompt or "").strip()
    if not clean or len(clean.encode("utf-8")) > 4096:
        raise ValueError("Prompt must contain 1-4096 bytes")
    clean_mode = str(mode or "auto").strip().lower()
    if clean_mode not in _ALLOWED_MODES:
        raise ValueError(f"mode must be one of {sorted(_ALLOWED_MODES)}")

    terms = _tokens(clean)
    low = clean.lower()
    novel_hits = [cue for cue in _NOVELTY_CUES if re.search(r'\b' + re.escape(cue) + r'\b', low)]

    boards_listing = service.dungeon_map.list_boards().get("boards", [])
    scored_boards: list[dict[str, Any]] = []
    for meta in boards_listing:
        bid = str(meta.get("board_id") or "")
        if not bid:
            continue
        try:
            full = service.dungeon_map.read_board(bid)
        except (ValueError, OSError):
            continue
        scored_boards.append(_score_board(terms, meta, full))
    scored_boards.sort(key=lambda b: (-b["score"], b["board_id"]))

    topos = _score_topologies(terms)
    skills = service.library.search(clean, kind="skill", limit=5).get("items", [])

    matched_boards = [board for board in scored_boards if board['score'] >= _MIN_BOARD_SCORE]
    top_board = matched_boards[0] if matched_boards else None

    recommended, confidence, reason = _build_decision(
        mode=clean_mode,
        novel_hits=novel_hits,
        top_board=top_board,
    )

    planning_required = top_board is None
    if planning_required and confidence != 'unmatched':
        reason += ' No relevant saved board is selected; planning is required before execution.'
    return {
        "prompt": clean,
        "requested_mode": clean_mode,
        "recommended_mode": recommended,
        "confidence": confidence,
        "reason": reason,
        "novelty_cues": novel_hits,
        "state": 'PLANNING_REQUIRED' if planning_required else 'BOARD_CANDIDATE_UNVERIFIED',
        "planning_required": planning_required,
        "can_elect_pathfinder": not planning_required,
        "elect_pathfinder_reason": 'Plan or deliberately select a relevant workflow first.' if planning_required else 'Elect this board deliberately; routing similarity does not qualify its behavior or bypass execution gates.',
        "matched_boards": matched_boards[:5],
        "suggested_boards": [board for board in scored_boards if 0 < board['score'] < _MIN_BOARD_SCORE][:5],
        "candidate_note": 'Catalogue and topology matches are untested suggestions, not executable board selection or qualification.',
        "matched_skills": [{"id": s["id"], "name": s["name"], "description": str(s.get("description", ""))[:180]} for s in skills],
        "matched_topologies": [topo for topo in topos if topo['score'] > 0][:4],
        "pathfinder_seed": {
            "board_id": (top_board or {}).get('board_id'),
            "dungeon_id": (top_board or {}).get('dungeon_id'),
            "goal": clean,
            "profile_id": (top_board or {}).get('profile_id') or None,
            "max_steps": 12,
        },
    }
