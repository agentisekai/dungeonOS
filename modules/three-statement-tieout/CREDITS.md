# Credits

The rules this level checks come from the skill **3-statement-model** of **NousResearch/hermes-agent**,
`optional-skills/finance/3-statement-model/SKILL.md` (fetched 2026-11-29 with `gh api`;
copy in `vendor/SKILL.md`).

- Author line of the skill: "Anthropic (adapted by Nous Research)".
- Licences. The repository NousResearch/hermes-agent is MIT, (c) 2025 Nous Research (copy in `vendor/LICENSE`). The skill's
  own header says `license: Apache-2.0`, and its Attribution section says it is adapted from Anthropic's Claude for
  Financial Services plugin suite (Apache-2.0). Both are named here because both are stated at the source.
- Original the skill gives: https://github.com/anthropics/financial-services (not fetched).
- The text of the Apache License 2.0 itself is NOT in this folder: it was not in what was fetched, and nothing was
  downloaded for this pack. Whoever redistributes this pack should add it.
- No code was taken: the skill has none (it describes how to fill an Excel workbook). What was used are its rules:
  "Step 4: Quality Checks by Sheet", "Step 5: Cross-Statement Integrity Checks", "Core Linkages (Must Always Hold)",
  "Sign Convention Reference" and "Check Categories" sections 1 to 9. `COVERAGE.md` maps each to a room or says why it
  was left out.

All code in this folder was written for DungeonOS on 2026-11-29. The frame (spec.py as one table of rooms, the figures
sheet, paste by id under the quote lock, "no digit outside a pasted line", the receipt) is copied from
`packs/contractor-1099/` and `packs/financial-analyst/` of this work folder.

One statement of the skill was checked on irs.gov on 2026-11-29 and is worded more exactly in every report: the 80 percent
limit on the net operating loss deduction (see NOTES.md).
