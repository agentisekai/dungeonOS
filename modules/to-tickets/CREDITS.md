# Credits

The To Tickets level is a conversion of **to-tickets** by Matt Pocock, from his public skills collection,
used under the MIT License (copyright 2026 Matt Pocock). The original is kept byte for byte in
`source/SKILL.md` (sha256 `56ec23c5b2782785d4e65bff9e315b6d3aeb4ef977c174a219e99489fada1995`), and its licence in
`source/LICENSE`. Both are installed beside the level and the pin is checked at install and at every run.

What the conversion keeps from the original: tickets are tracer-bullet work items cut from the plan, each declares
the tickets that block it, numbering runs from 01 in dependency order (blockers first), and the local-file form of
the ticket template (title, What to build, Blocked by, Status ready-for-agent, acceptance criteria checkboxes).
What it changes and why is in DESIGN.md and COVERAGE.md.

Grill Me, which asks the questions before this level runs, is the engine's own question session
(`dungeon_coordinator/grill_sessions.py`); its interview method credits the grill-me skill in
`optional-skills/software-development/grill-me/`.
