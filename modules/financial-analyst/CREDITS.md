# Credits

The four scripts under `vendor/scripts/` (`ratio_calculator.py`, `dcf_valuation.py`, `budget_variance_analyzer.py`,
`forecast_builder.py`), `vendor/SKILL.md`, `vendor/assets/` and `vendor/references/` are from
**alirezarezvani/claude-skills**, `finance/skills/financial-analyst`, fetched 2026-11-29 from the default branch
with `gh api`. Licence: MIT, Copyright (c) 2025 Alireza Rezvani; the full text is `vendor/LICENSE`.

They are carried unmodified. `financial_steps.py` embeds the same bytes (zlib + base64, each with its sha256) because
a script room is one self-contained file; `embed_vendor.py` writes that block and `test_steps.py` proves the embedded
bytes equal the files here.

| File | sha256 |
|---|---|
| ratio_calculator.py | 64f8a8074ad235da54b13c73027661d2f58c8c7a1a3b5815e57f0ceecf45d82e |
| dcf_valuation.py | f2617ea1becb439a454001d9ff261f4d995e98c3fb96006ef54ccb1f3d618c81 |
| budget_variance_analyzer.py | e033cd7fdca26ce1dd0d85070e748c091eb2bb6eab974b75d70bee6829ac49c6 |
| forecast_builder.py | 5ea5b660747ad11ea7354fd6625e95c745cee0ef21497999e7079e816c1656d9 |

Everything else in this folder (the rooms, tie-outs, figure lines, gates, tests, the made-up sample) was written for
DungeonOS on 2026-11-29.
