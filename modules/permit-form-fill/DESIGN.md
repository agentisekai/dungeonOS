# Permit Form Fill: design

Built 2026-12-04 for Lex. Rockville first (Lex, 10:18 UTC), then DC and PG County web permits, then fillable PDFs.

## Shape

1. **Interview** (`engine/dungeon_coordinator/permit_interview.py`, no model, deterministic). Purpose first
   (fill / check / something else), then place, then permit kind, then the form's own facts one at a time. A fact whose
   condition is off is never asked (contractor licence only when a contractor is chosen). Facts already in a project
   file are prefilled and skipped; applicant details come from a profile on the owner's machine. A doubtful answer is
   asked once more with the reason, then kept and marked. It ends with a full read-back the owner confirms or changes.
   Anything it cannot serve ends as a module-candidate row (purpose, place, kind only; no typed answer).
2. **Level** `permit_form_fill_v1` (26 rooms, 8 of them one-question model rooms). Readiness per field
   (PASS / MISSING / SUSPECT), a page-by-page fill plan, a guard, a quote check, a fill sheet and a receipt.
3. **Filling** happens outside the engine: the owner, or an agent in the owner's own signed-in browser, types the plan.
   The engine's rooms are sealed and cannot browse.
4. **Learning a form** (`permit_learn.py`). The first time a portal is used, someone walks the pages without typing
   and records each page's labels. The script matches them to the profile and proposes: matched, unmatched (new
   interview questions), unseen, and owner-only labels. The owner approves before the profile changes.

## Hard rules and where they are enforced

| Rule | Enforced by |
|---|---|
| Never submit, pay, sign or certify | `pmt-guard` lock `{"ok": true, "submits": 0, "pays": 0}`; owner-only labels become `leave_for_owner`; the plan ends in exactly one STOP; the receipt lock `{"submit": false, "pay": false}` |
| Only the owner's facts | `pmt-facts-store` refuses a value that is not in the facts file byte for byte; `pmt-plan-quoted` holds every plan value to a piece or a form option |
| Model answers are marks only | `pmt-scope-marks` lock `{"changes_made": 0}` |
| No personal data in the module | samples are made up; the applicant profile stays on the owner's machine |

## What is verified and what is not (Rockville)

Read 2026-12-04 from public City pages: the portal is MGO Connect; the application is the Residential Construction
Permit Application; the submittal checklist (Rev. 10-16-2024) and the Homeowner Authorization Letter fields; the
documents; TBD for an unknown contractor; HOA, five-bedroom, stormwater and drive-apron rules. **Not read:** the MGO
Connect wizard itself (behind a login). Every portal label in the plan is marked unverified until a walk-through.
Whether the fee is charged at application or at issuance was not found on the public pages.
