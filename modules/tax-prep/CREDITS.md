# Credits

The workflow, the table of Schedule C lines as a starting point, and the notes come from **openaccountant/skills**,
`shared/tax-prep/SKILL.md` (MIT, Copyright (c) 2026 Open Accountant; fetched 2026-11-29 with `gh api`). That skill is a
description of a spreadsheet and has no script. A copy of the skill file and of the repository's LICENSE is in `vendor/`,
unmodified.

All code in this folder was written for DungeonOS on 2026-11-29. The frame (one table of rooms in `spec.py`, every row
one fate, two tallies tied out, figures pasted by id) is that of `packs/contractor-1099/` in this workspace.

The skill's facts were checked on irs.gov on 2026-11-29 (`TAX-FACTS.md`). Where the skill and the forms differ, every
report says so: other expenses are line 27b, not 27a; the skill's table has no line 12, 14, 21, 26 or 27b; software
subscriptions are listed by the 2025 instructions under other expenses, not office expense. Not tax advice.
