# Credits

Converted 2026-11-28, quality rounds 2026-11-29, from the executive-assistant pack. Starter file in/inbox.md: one item per line, "[channel] sender: text", optionally "(due YYYY-MM-DD)". The request (in/task.txt) may name a horizon (daily, weekly), a date ("today is YYYY-MM-DD"), focus topics ("focus on ..."), "no draft", and words to hide ("hide these words: a, b"). Writes out/brief.md and out/receipt.json. Nothing is sent, replied to or booked. Rooms B_ask_01..16, B_dec_01..16, F_miss_01..16, C_draft, F_commits and F_about use the EMPTY-SLOT convention. See DESIGN.md. Quote lock (json_pieces_match_store), 2026-11-29: the inbox is cut into fingerprinted pieces by item, every place a script pastes inbox text forward is read back and held to the inbox byte for byte, and a reply line the second look points at is held to the draft.

This module carries no third-party code or text: its rooms, scripts and sample were written for dungeonOS.
