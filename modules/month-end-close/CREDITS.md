# Credits

The arithmetic of this module is third-party work, used unmodified under the MIT licence.

| What | Author and source | Licence | Where it is here |
|---|---|---|---|
| `close_calendar_planner.py`, `reconciliation_matcher.py`, `flux_analyzer.py`, the skill text and its example files | Alireza Rezvani, `alirezarezvani/claude-skills`, `finance/skills/month-end-close` (fetched 2026-11-29) | MIT, (c) 2025 Alireza Rezvani: `vendor/LICENSE` | `vendor/scripts/`, `vendor/assets/`, `vendor/SKILL.md`, byte for byte. The same three files are carried inside `month_end_close_steps.py` as base64 with their sha256, because a script room is one self-contained file; `embed_vendor.py` writes that block and `test_steps.py` proves it equals `vendor/scripts/`. |
| `month-end-close` skill text (no scripts), used as a checklist of what a close should cover | `openaccountant/skills`, `skills/business/month-end-close` (fetched 2026-11-29) | MIT: `vendor/openaccountant-LICENSE` | `vendor/openaccountant-month-end-close-SKILL.md` |

Nothing in `vendor/` was changed. Everything outside `vendor/` (the room wrappers, the slices, the gates, the
report, the sample pack, the tests) was written for this module on 2026-11-29. The sample pack is made up and is
not derived from the example files except in its column layout.
