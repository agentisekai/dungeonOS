"""Offline deterministic steps of the Month-End Close level. One file, all its script rooms; no model.

The arithmetic is third-party and unmodified: three stdlib scripts by Alireza Rezvani (MIT, see CREDITS.md and
vendor/LICENSE). A script room is one self-contained file, so the three files are carried here byte for byte as base64
with their sha256 (the VENDOR block, written by embed_vendor.py, proven equal to vendor/scripts/ by test_steps.py).
The rooms call the original functions; nothing of their arithmetic is rewritten here.

Owner, 2026-11-28/29: "script first"; one room, one thing; "we want quotes that are accurate numbers that are right
and failures known"; a model answers one small question by pointing at stored text.

How the originals are called (said plainly, per job):
  reconciliation_matcher.read_rows, split_opening, match    callable per job: used directly by the rows and match rooms
  reconciliation_matcher.reconcile                           one function for items, proof, aging, findings, verdict:
                                                             called ONCE (mec-reconcile); each later room takes one part
  flux_analyzer.analyse                                      one function: called once with zero thresholds to list every
                                                             account's change (mec-variances) and once with the stated
                                                             thresholds (mec-flux); later rooms take one part each
  close_calendar_planner.topo_order                          callable per job (mec-plan-order)
  close_calendar_planner.plan                                one function: called ONCE (mec-plan); later rooms take one part

Stations (all `mec-...`):
  cut-settings, cut-gl, cut-bank, cut-flux, cut-plan   one part of the close pack each, word for word
  gl-store, bank-store, flux-store, accounts-store     fingerprinted pieces cut out of the pack (ids G2.., B2.., X<account>, A2..)
  cut-quoted, cut-gate                                 the cut read back for the quote lock; quest gate
  rows-gl, rows-bank, match, fates-gl, fates-bank, reconcile, matched-ref, matched-date, transposed, gl-only, bank-only,
  aging, aged, proof, rec-findings, rec-review, duplicates-gl, duplicates-bank, cash-summary, rec-gate
  variances, flux, material, not-material, flux-fates, lint, self-review, flux-slot-01..08, flux-slots-quoted,
  flux-collect, flux-gate
  entry-slot-01..06, entry-slots-quoted, entry-collect
  plan, plan-order, plan-schedule, plan-critical, plan-finding-c1..c6, plan-gate
  figures-rec, figures-flux, figures-plan, figures-check-rec/-flux/-plan, figures-join, figures-store, open-items,
  known-failures, report, report-quoted, report-gate, receipt

Money: the originals compute in binary floats rounded to cents. The gates written here recompute in Decimal.
"""

from __future__ import annotations

import base64
import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import math
import re
import types
from decimal import Decimal
from pathlib import Path

FLUX_SLOTS = 8      # material accounts whose explanation one model room each is asked about
ENTRY_SLOTS = 6     # bank lines missing from the books that one model room each is asked about
EMPTY_SLOT = 'EMPTY-SLOT'
EMPTY_EXPLAINS = '{"explanation_is": "none"}'
EMPTY_ENTRY = '{"fits": "none", "accounts": []}'
SLOT_BYTES = 2600   # a model room's inputs must stay under the engine's limit (4096 with the page)
SCRIPT_FAILS = ('MISSING', 'BOILERPLATE', 'NO_DRIVER')   # the original lint's refusals: no model may overturn them
ASKED = ('OK', 'NO_EVIDENCE')                             # what the original lint let through: a model looks again
BUCKETS = ('0-30', '31-60', '61-90', '>90')
PLAN_CHECKS = ('C1', 'C2', 'C3', 'C4', 'C5', 'C6')

# ---- the third-party scripts, byte for byte (written by embed_vendor.py; do not edit by hand) -----------------------
# <<VENDOR
VENDOR = {
    'close_calendar_planner': ('05657e7aacd7f6030d8f6f799b1d8fcbd68373e62c84e91b2b8f73536ce55b88',
        'IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMwoiIiJUdXJuIGEgY2xvc2UgY2hlY2tsaXN0IGludG8gYSBkZXBlbmRlbmN5LW9yZGVyZWQgY2FsZW5kYXIgd2l0aCBh'
        'IGNyaXRpY2FsIHBhdGguCgpNb3N0IGNsb3NlIGNoZWNrbGlzdHMgYXJlIGEgZmxhdCBsaXN0IHNvcnRlZCBieSBoYWJpdC4gVGhlIGNsb3NlIGFjdHVhbGx5'
        'IHJ1bnMKYXMgYSBkZXBlbmRlbmN5IGdyYXBoOiBhY2NydWFscyB3YWl0IG9uIHRoZSBzdWItbGVkZ2VyIGN1dC1vZmYsIGNvbnNvbGlkYXRpb24Kd2FpdHMg'
        'b24gaW50ZXJjb21wYW55LCBmbHV4IHJldmlldyB3YWl0cyBvbiBldmVyeXRoaW5nLiBBIGZsYXQgbGlzdCBoaWRlcyB0aGUKb25lIGNoYWluIG9mIHRhc2tz'
        'IHRoYXQgc2V0cyB0aGUgY2xvc2UgZGF0ZSwgc28gdGVhbXMgc3BlZWQgdXAgdGhlIHdyb25nIHdvcmsuCgpJbnB1dCBKU09OOgogIHsicGVyaW9kIjogIjIw'
        'MjYtMTAiLCAiY2xvc2Vfc3RhcnQiOiAiMjAyNi0xMS0wMiIsICJ0YXJnZXRfd2QiOiA1LCAiaG9saWRheXMiOiBbIjIwMjYtMTEtMTEiXSwKICAgInRhc2tz'
        'IjogW3siaWQiOiAiYXAtY3V0b2ZmIiwgIm5hbWUiOiAiQVAgY3V0LW9mZiIsICJvd25lciI6ICJEYW5hIiwgInJldmlld2VyIjogIkxlZSIsCiAgICAgICAg'
        'ICAgICAgImR1cmF0aW9uX2RheXMiOiAxLCAiZGVwZW5kc19vbiI6IFtdLCAiZGVhZGxpbmVfd2QiOiAyLCAia2V5X2NvbnRyb2wiOiBmYWxzZX1dfQoKRHVy'
        'YXRpb25zIGFyZSBpbiB3b3JrZGF5cyAoMC41ID0gaGFsZiBhIGRheSkuIFdEMSBpcyB0aGUgZmlyc3QgYnVzaW5lc3MgZGF5IG9mCnRoZSBjbG9zZS4gU2No'
        'ZWR1bGluZyBhc3N1bWVzIGVhY2ggdGFzayBzdGFydHMgYXMgc29vbiBhcyBpdHMgcHJlZGVjZXNzb3JzCmZpbmlzaCwgdGhlbiBjaGVja3Mgd2hldGhlciB0'
        'aGUgcGVvcGxlIGNhbiBhY3R1YWxseSBjYXJyeSB0aGF0IGxvYWQuCgpDaGVja3M6CiAgQzEgW0JMT0NLRVJdIHRhc2sgd2l0aG91dCBhbiBvd25lcgogIEMy'
        'IFtCTE9DS0VSXSBwbGFubmVkIGNsb3NlIGZpbmlzaGVzIGFmdGVyIHRhcmdldF93ZCAodGhlIGNyaXRpY2FsIHBhdGggaXMgc2hvd24pCiAgQzMgW1dBUk5d'
        'ICAgIHRhc2sgZmluaXNoZXMgYWZ0ZXIgaXRzIG93biBkZWFkbGluZV93ZAogIEM0IFtXQVJOXSAgICBhbiBvd25lciBpcyBib29rZWQgZm9yIG1vcmUgdGhh'
        'biBvbmUgZGF5IG9mIHdvcmsgb24gdGhlIHNhbWUgd29ya2RheQogIEM1IFtCTE9DS0VSXSBrZXkgY29udHJvbCB3aXRoIG5vIHJldmlld2VyLCBvciByZXZp'
        'ZXdlZCBieSBpdHMgb3duIHByZXBhcmVyCiAgQzYgW1dBUk5dICAgIG9uZSBwZXJzb24gb3ducyBtb3JlIHRoYW4gaGFsZiBvZiB0aGUgY3JpdGljYWwgcGF0'
        'aCAoa2V5LXBlcnNvbiByaXNrKQpVbmtub3duIGRlcGVuZGVuY2llcyBhbmQgY3ljbGVzIGFyZSBpbnZhbGlkIGlucHV0IChleGl0IDMpLgoKRGV0ZXJtaW5p'
        'c3RpYywgc3RkbGliIG9ubHksIG5vIG5ldHdvcmsuCgpFeGl0IGNvZGVzOgogICAgMCAgb24gdHJhY2sKICAgIDIgIHdhcm5pbmdzCiAgICAzICBpbnZhbGlk'
        'IGlucHV0ICh1bmtub3duIGRlcGVuZGVuY3ksIGN5Y2xlLCBiYWQgZmllbGQpCiAgICA0ICBibG9ja2VyCiIiIgoKaW1wb3J0IGFyZ3BhcnNlCmltcG9ydCBk'
        'YXRldGltZSBhcyBkdAppbXBvcnQganNvbgppbXBvcnQgbWF0aAppbXBvcnQgc3lzCmZyb20gY29sbGVjdGlvbnMgaW1wb3J0IGRlZmF1bHRkaWN0CgpFUFMg'
        'PSAxZS05CgpTQU1QTEUgPSB7CiAgICAicGVyaW9kIjogIjIwMjYtMTAiLCAiY2xvc2Vfc3RhcnQiOiAiMjAyNi0xMS0wMiIsICJ0YXJnZXRfd2QiOiA1LCAi'
        'aG9saWRheXMiOiBbXSwKICAgICJ0YXNrcyI6IFsKICAgICAgICB7ImlkIjogImFwLWN1dG9mZiIsICJuYW1lIjogIkFQIGN1dC1vZmYgYW5kIGludm9pY2Ug'
        'YWNjcnVhbCIsICJvd25lciI6ICJEYW5hIiwgImR1cmF0aW9uX2RheXMiOiAxLCAiZGVwZW5kc19vbiI6IFtdfSwKICAgICAgICB7ImlkIjogImFyLWN1dG9m'
        'ZiIsICJuYW1lIjogIkFSIGN1dC1vZmYgYW5kIGJpbGxpbmciLCAib3duZXIiOiAiU2FtIiwgImR1cmF0aW9uX2RheXMiOiAxLCAiZGVwZW5kc19vbiI6IFtd'
        'fSwKICAgICAgICB7ImlkIjogInBheXJvbGwiLCAibmFtZSI6ICJQYXlyb2xsIGFjY3J1YWwiLCAib3duZXIiOiAiRGFuYSIsICJkdXJhdGlvbl9kYXlzIjog'
        'MC41LCAiZGVwZW5kc19vbiI6IFtdfSwKICAgICAgICB7ImlkIjogImJhbmstcmVjIiwgIm5hbWUiOiAiQmFuayByZWNvbmNpbGlhdGlvbnMiLCAib3duZXIi'
        'OiAiU2FtIiwgInJldmlld2VyIjogIkxlZSIsICJkdXJhdGlvbl9kYXlzIjogMSwKICAgICAgICAgImRlcGVuZHNfb24iOiBbImFyLWN1dG9mZiJdLCAia2V5'
        'X2NvbnRyb2wiOiBUcnVlLCAiZGVhZGxpbmVfd2QiOiAyfSwKICAgICAgICB7ImlkIjogImFjY3J1YWxzIiwgIm5hbWUiOiAiQWNjcnVhbHMgYW5kIHByZXBh'
        'aWRzIiwgIm93bmVyIjogIkRhbmEiLCAicmV2aWV3ZXIiOiAiRGFuYSIsICJkdXJhdGlvbl9kYXlzIjogMSwKICAgICAgICAgImRlcGVuZHNfb24iOiBbImFw'
        'LWN1dG9mZiIsICJwYXlyb2xsIl0sICJrZXlfY29udHJvbCI6IFRydWV9LAogICAgICAgIHsiaWQiOiAiZml4ZWQtYXNzZXRzIiwgIm5hbWUiOiAiRGVwcmVj'
        'aWF0aW9uIHJ1biIsICJvd25lciI6ICJQcml5YSIsICJkdXJhdGlvbl9kYXlzIjogMC41LCAiZGVwZW5kc19vbiI6IFsiYXAtY3V0b2ZmIl19LAogICAgICAg'
        'IHsiaWQiOiAiaW50ZXJjbyIsICJuYW1lIjogIkludGVyY29tcGFueSBtYXRjaGluZyBhbmQgZWxpbWluYXRpb25zIiwgIm93bmVyIjogIkRhbmEiLCAiZHVy'
        'YXRpb25fZGF5cyI6IDEuNSwKICAgICAgICAgImRlcGVuZHNfb24iOiBbImFjY3J1YWxzIiwgImJhbmstcmVjIl0sICJkZWFkbGluZV93ZCI6IDN9LAogICAg'
        'ICAgIHsiaWQiOiAiY29uc29saWRhdGlvbiIsICJuYW1lIjogIkNvbnNvbGlkYXRpb24gYW5kIEZYIHRyYW5zbGF0aW9uIiwgIm93bmVyIjogIkxlZSIsICJk'
        'dXJhdGlvbl9kYXlzIjogMSwKICAgICAgICAgImRlcGVuZHNfb24iOiBbImludGVyY28iLCAiZml4ZWQtYXNzZXRzIl19LAogICAgICAgIHsiaWQiOiAiZmx1'
        'eCIsICJuYW1lIjogIkZsdXggcmV2aWV3IiwgIm93bmVyIjogIkxlZSIsICJyZXZpZXdlciI6ICJDRk8iLCAiZHVyYXRpb25fZGF5cyI6IDEsCiAgICAgICAg'
        'ICJkZXBlbmRzX29uIjogWyJjb25zb2xpZGF0aW9uIl0sICJrZXlfY29udHJvbCI6IFRydWV9LAogICAgICAgIHsiaWQiOiAicmVwb3J0aW5nIiwgIm5hbWUi'
        'OiAiTWFuYWdlbWVudCByZXBvcnRpbmcgcGFjayIsICJvd25lciI6ICIiLCAiZHVyYXRpb25fZGF5cyI6IDAuNSwgImRlcGVuZHNfb24iOiBbImZsdXgiXX0s'
        'CiAgICBdLAp9CgoKZGVmIF9mYWlsKG1lc3NhZ2UpOgogICAgcHJpbnQoZiJlcnJvcjoge21lc3NhZ2V9IiwgZmlsZT1zeXMuc3RkZXJyKQogICAgcmFpc2Ug'
        'U3lzdGVtRXhpdCgzKQoKCmRlZiB0b3BvX29yZGVyKHRhc2tzKToKICAgIGlkcyA9IHt0WyJpZCJdIGZvciB0IGluIHRhc2tzfQogICAgZm9yIHQgaW4gdGFz'
        'a3M6CiAgICAgICAgZm9yIGQgaW4gdC5nZXQoImRlcGVuZHNfb24iLCBbXSk6CiAgICAgICAgICAgIGlmIGQgbm90IGluIGlkczoKICAgICAgICAgICAgICAg'
        'IF9mYWlsKGYidGFzayAne3RbJ2lkJ119JyBkZXBlbmRzIG9uIHVua25vd24gdGFzayAne2R9JyIpCiAgICBpbmRlZyA9IHt0WyJpZCJdOiBsZW4odC5nZXQo'
        'ImRlcGVuZHNfb24iLCBbXSkpIGZvciB0IGluIHRhc2tzfQogICAgY2hpbGRyZW4gPSBkZWZhdWx0ZGljdChsaXN0KQogICAgZm9yIHQgaW4gdGFza3M6CiAg'
        'ICAgICAgZm9yIGQgaW4gdC5nZXQoImRlcGVuZHNfb24iLCBbXSk6CiAgICAgICAgICAgIGNoaWxkcmVuW2RdLmFwcGVuZCh0WyJpZCJdKQogICAgcmVhZHkg'
        'PSBzb3J0ZWQoaSBmb3IgaSwgbiBpbiBpbmRlZy5pdGVtcygpIGlmIG4gPT0gMCkKICAgIG9yZGVyID0gW10KICAgIHdoaWxlIHJlYWR5OgogICAgICAgIGN1'
        'ciA9IHJlYWR5LnBvcCgwKQogICAgICAgIG9yZGVyLmFwcGVuZChjdXIpCiAgICAgICAgZm9yIGMgaW4gc29ydGVkKGNoaWxkcmVuW2N1cl0pOgogICAgICAg'
        'ICAgICBpbmRlZ1tjXSAtPSAxCiAgICAgICAgICAgIGlmIGluZGVnW2NdID09IDA6CiAgICAgICAgICAgICAgICByZWFkeS5hcHBlbmQoYykKICAgIGlmIGxl'
        'bihvcmRlcikgIT0gbGVuKHRhc2tzKToKICAgICAgICBfZmFpbCgiZGVwZW5kZW5jeSBjeWNsZSBhbW9uZzogIiArICIsICIuam9pbihzb3J0ZWQoaSBmb3Ig'
        'aSwgbiBpbiBpbmRlZy5pdGVtcygpIGlmIG4gPiAwKSkpCiAgICByZXR1cm4gb3JkZXIsIGNoaWxkcmVuCgoKZGVmIHdvcmtkYXlfZGF0ZXMoc3RhcnQsIGNv'
        'dW50LCBob2xpZGF5cyk6CiAgICBkYXRlcywgZGF5ID0gW10sIHN0YXJ0CiAgICB3aGlsZSBsZW4oZGF0ZXMpIDwgY291bnQ6CiAgICAgICAgaWYgZGF5Lndl'
        'ZWtkYXkoKSA8IDUgYW5kIGRheS5pc29mb3JtYXQoKSBub3QgaW4gaG9saWRheXM6CiAgICAgICAgICAgIGRhdGVzLmFwcGVuZChkYXkpCiAgICAgICAgZGF5'
        'ICs9IGR0LnRpbWVkZWx0YShkYXlzPTEpCiAgICByZXR1cm4gZGF0ZXMKCgpkZWYgcGxhbihzcGVjKToKICAgIHRhc2tzID0gc3BlYy5nZXQoInRhc2tzIikK'
        'ICAgIGlmIG5vdCBpc2luc3RhbmNlKHRhc2tzLCBsaXN0KSBvciBub3QgdGFza3M6CiAgICAgICAgX2ZhaWwoInNwZWMgbmVlZHMgYSBub24tZW1wdHkgJ3Rh'
        'c2tzJyBsaXN0IikKICAgIHNlZW4gPSBzZXQoKQogICAgZm9yIHQgaW4gdGFza3M6CiAgICAgICAgaWYgbm90IHQuZ2V0KCJpZCIpIG9yIHRbImlkIl0gaW4g'
        'c2VlbjoKICAgICAgICAgICAgX2ZhaWwoZiJldmVyeSB0YXNrIG5lZWRzIGEgdW5pcXVlIGlkIChwcm9ibGVtIGF0IHt0LmdldCgnaWQnKSFyfSkiKQogICAg'
        'ICAgIHNlZW4uYWRkKHRbImlkIl0pCiAgICAgICAgaWYgbm90IGlzaW5zdGFuY2UodC5nZXQoImR1cmF0aW9uX2RheXMiLCAwKSwgKGludCwgZmxvYXQpKSBv'
        'ciB0LmdldCgiZHVyYXRpb25fZGF5cyIsIDApIDwgMDoKICAgICAgICAgICAgX2ZhaWwoZiJ0YXNrICd7dFsnaWQnXX0nOiBkdXJhdGlvbl9kYXlzIG11c3Qg'
        'YmUgYSBub24tbmVnYXRpdmUgbnVtYmVyIikKICAgIGJ5X2lkID0ge3RbImlkIl06IHQgZm9yIHQgaW4gdGFza3N9CiAgICBvcmRlciwgY2hpbGRyZW4gPSB0'
        'b3BvX29yZGVyKHRhc2tzKQoKICAgIGVzLCBlZiA9IHt9LCB7fQogICAgZm9yIGkgaW4gb3JkZXI6CiAgICAgICAgdCA9IGJ5X2lkW2ldCiAgICAgICAgZXNb'
        'aV0gPSBtYXgoKGVmW2RdIGZvciBkIGluIHQuZ2V0KCJkZXBlbmRzX29uIiwgW10pKSwgZGVmYXVsdD0wLjApCiAgICAgICAgZWZbaV0gPSBlc1tpXSArIGZs'
        'b2F0KHQuZ2V0KCJkdXJhdGlvbl9kYXlzIiwgMCkpCiAgICBmaW5pc2ggPSBtYXgoZWYudmFsdWVzKCkpCiAgICBsZiwgbHMgPSB7fSwge30KICAgIGZvciBp'
        'IGluIHJldmVyc2VkKG9yZGVyKToKICAgICAgICBsZltpXSA9IG1pbigobHNbY10gZm9yIGMgaW4gY2hpbGRyZW5baV0pLCBkZWZhdWx0PWZpbmlzaCkKICAg'
        'ICAgICBsc1tpXSA9IGxmW2ldIC0gZmxvYXQoYnlfaWRbaV0uZ2V0KCJkdXJhdGlvbl9kYXlzIiwgMCkpCiAgICBjcml0aWNhbCA9IFtpIGZvciBpIGluIG9y'
        'ZGVyIGlmIGxzW2ldIC0gZXNbaV0gPCBFUFNdCiAgICAjIHRyYWNlIG9uZSBjcml0aWNhbCBjaGFpbiBmcm9tIHRoZSBsYXN0LWZpbmlzaGluZyB0YXNrIGJh'
        'Y2t3YXJkcwogICAgY2hhaW4sIGN1ciA9IFtdLCBtYXgoY3JpdGljYWwsIGtleT1sYW1iZGEgaTogZWZbaV0pCiAgICB3aGlsZSBjdXI6CiAgICAgICAgY2hh'
        'aW4uYXBwZW5kKGN1cikKICAgICAgICBwcmVkcyA9IFtkIGZvciBkIGluIGJ5X2lkW2N1cl0uZ2V0KCJkZXBlbmRzX29uIiwgW10pIGlmIGQgaW4gY3JpdGlj'
        'YWwgYW5kIGFicyhlZltkXSAtIGVzW2N1cl0pIDwgRVBTXQogICAgICAgIGN1ciA9IHByZWRzWzBdIGlmIHByZWRzIGVsc2UgTm9uZQogICAgY2hhaW4ucmV2'
        'ZXJzZSgpCgogICAgd2QgPSBsYW1iZGEgeDogbWF4KDEsIG1hdGguY2VpbCh4IC0gRVBTKSkKICAgIGZpbmRpbmdzID0gW10KICAgIHRhcmdldCA9IHNwZWMu'
        'Z2V0KCJ0YXJnZXRfd2QiKQogICAgY2xvc2Vfd2QgPSB3ZChmaW5pc2gpCiAgICBpZiB0YXJnZXQgaXMgbm90IE5vbmUgYW5kIGNsb3NlX3dkID4gdGFyZ2V0'
        'OgogICAgICAgIGZpbmRpbmdzLmFwcGVuZCgoIkMyIiwgIkJMT0NLRVIiLCBmImNsb3NlIGZpbmlzaGVzIFdEe2Nsb3NlX3dkfSwgdGFyZ2V0IFdEe3Rhcmdl'
        'dH07IGNyaXRpY2FsIHBhdGg6IHsnIC0+ICcuam9pbihjaGFpbil9IikpCiAgICBmb3IgaSBpbiBvcmRlcjoKICAgICAgICB0ID0gYnlfaWRbaV0KICAgICAg'
        'ICBpZiBub3Qgc3RyKHQuZ2V0KCJvd25lciIsICIiKSkuc3RyaXAoKToKICAgICAgICAgICAgZmluZGluZ3MuYXBwZW5kKCgiQzEiLCAiQkxPQ0tFUiIsIGYi'
        'J3tpfScgaGFzIG5vIG93bmVyIikpCiAgICAgICAgaWYgdC5nZXQoImRlYWRsaW5lX3dkIikgaXMgbm90IE5vbmUgYW5kIHdkKGVmW2ldKSA+IHRbImRlYWRs'
        'aW5lX3dkIl06CiAgICAgICAgICAgIGZpbmRpbmdzLmFwcGVuZCgoIkMzIiwgIldBUk4iLCBmIid7aX0nIGZpbmlzaGVzIFdEe3dkKGVmW2ldKX0sIGRlYWRs'
        'aW5lIFdEe3RbJ2RlYWRsaW5lX3dkJ119IikpCiAgICAgICAgaWYgdC5nZXQoImtleV9jb250cm9sIik6CiAgICAgICAgICAgIHJ2ID0gc3RyKHQuZ2V0KCJy'
        'ZXZpZXdlciIsICIiKSkuc3RyaXAoKQogICAgICAgICAgICBpZiBub3QgcnY6CiAgICAgICAgICAgICAgICBmaW5kaW5ncy5hcHBlbmQoKCJDNSIsICJCTE9D'
        'S0VSIiwgZiJrZXkgY29udHJvbCAne2l9JyBoYXMgbm8gcmV2aWV3ZXIiKSkKICAgICAgICAgICAgZWxpZiBydiA9PSBzdHIodC5nZXQoIm93bmVyIiwgIiIp'
        'KS5zdHJpcCgpOgogICAgICAgICAgICAgICAgZmluZGluZ3MuYXBwZW5kKCgiQzUiLCAiQkxPQ0tFUiIsIGYia2V5IGNvbnRyb2wgJ3tpfScgaXMgcmV2aWV3'
        'ZWQgYnkgaXRzIG93biBwcmVwYXJlciAoe3J2fSkiKSkKCiAgICBsb2FkID0gZGVmYXVsdGRpY3QobGFtYmRhOiBkZWZhdWx0ZGljdChmbG9hdCkpCiAgICBm'
        'b3IgaSBpbiBvcmRlcjoKICAgICAgICBvd25lciA9IHN0cihieV9pZFtpXS5nZXQoIm93bmVyIiwgIiIpKS5zdHJpcCgpCiAgICAgICAgaWYgbm90IG93bmVy'
        'OgogICAgICAgICAgICBjb250aW51ZQogICAgICAgIHMsIGUgPSBlc1tpXSwgZWZbaV0KICAgICAgICBkYXkgPSBtYXRoLmZsb29yKHMpCiAgICAgICAgd2hp'
        'bGUgZGF5IDwgZSAtIEVQUzoKICAgICAgICAgICAgb3ZlcmxhcCA9IG1pbihlLCBkYXkgKyAxKSAtIG1heChzLCBkYXkpCiAgICAgICAgICAgIGxvYWRbb3du'
        'ZXJdW2RheSArIDFdICs9IG92ZXJsYXAKICAgICAgICAgICAgZGF5ICs9IDEKICAgIGZvciBvd25lciwgZGF5cyBpbiBzb3J0ZWQobG9hZC5pdGVtcygpKToK'
        'ICAgICAgICBvdmVyID0gW2YiV0R7ZH0gKHt2Oi4xZn1kKSIgZm9yIGQsIHYgaW4gc29ydGVkKGRheXMuaXRlbXMoKSkgaWYgdiA+IDEgKyBFUFNdCiAgICAg'
        'ICAgaWYgb3ZlcjoKICAgICAgICAgICAgZmluZGluZ3MuYXBwZW5kKCgiQzQiLCAiV0FSTiIsIGYie293bmVyfSBpcyBvdmVyLWJvb2tlZCBvbiB7JywgJy5q'
        'b2luKG92ZXIpfTsgdGhlIHBsYW4gaXMgbm90IGFjaGlldmFibGUgYXMgc3RhZmZlZCIpKQoKICAgIGNyaXRfdG90YWwgPSBzdW0oZmxvYXQoYnlfaWRbaV0u'
        'Z2V0KCJkdXJhdGlvbl9kYXlzIiwgMCkpIGZvciBpIGluIGNoYWluKSBvciAxCiAgICBzaGFyZSA9IGRlZmF1bHRkaWN0KGZsb2F0KQogICAgZm9yIGkgaW4g'
        'Y2hhaW46CiAgICAgICAgc2hhcmVbc3RyKGJ5X2lkW2ldLmdldCgib3duZXIiLCAiIikpLnN0cmlwKCkgb3IgIihub25lKSJdICs9IGZsb2F0KGJ5X2lkW2ld'
        'LmdldCgiZHVyYXRpb25fZGF5cyIsIDApKQogICAgZm9yIG93bmVyLCBkIGluIHNoYXJlLml0ZW1zKCk6CiAgICAgICAgaWYgb3duZXIgIT0gIihub25lKSIg'
        'YW5kIGQgLyBjcml0X3RvdGFsID4gMC41OgogICAgICAgICAgICBmaW5kaW5ncy5hcHBlbmQoKCJDNiIsICJXQVJOIiwgZiJ7b3duZXJ9IG93bnMge2QgLyBj'
        'cml0X3RvdGFsOi4wJX0gb2YgdGhlIGNyaXRpY2FsIHBhdGgiKSkKCiAgICBkYXRlcyA9IFtdCiAgICBpZiBzcGVjLmdldCgiY2xvc2Vfc3RhcnQiKToKICAg'
        'ICAgICB0cnk6CiAgICAgICAgICAgIHN0YXJ0ID0gZHQuZGF0ZS5mcm9taXNvZm9ybWF0KHNwZWNbImNsb3NlX3N0YXJ0Il0pCiAgICAgICAgZXhjZXB0IFZh'
        'bHVlRXJyb3I6CiAgICAgICAgICAgIF9mYWlsKCJjbG9zZV9zdGFydCBtdXN0IGJlIFlZWVktTU0tREQiKQogICAgICAgIGRhdGVzID0gd29ya2RheV9kYXRl'
        'cyhzdGFydCwgbWF4KGNsb3NlX3dkLCB0YXJnZXQgb3IgMCkgKyAxLCBzZXQoc3BlYy5nZXQoImhvbGlkYXlzIiwgW10pKSkKCiAgICBzY2hlZHVsZSA9IFtd'
        'CiAgICBmb3IgaSBpbiBzb3J0ZWQob3JkZXIsIGtleT1sYW1iZGEgeDogKGVzW3hdLCB4KSk6CiAgICAgICAgdCA9IGJ5X2lkW2ldCiAgICAgICAgcm93ID0g'
        'eyJpZCI6IGksICJuYW1lIjogdC5nZXQoIm5hbWUiLCBpKSwgIm93bmVyIjogdC5nZXQoIm93bmVyIiwgIiIpLCAic3RhcnRfd2QiOiBtYXRoLmZsb29yKGVz'
        'W2ldICsgRVBTKSArIDEsCiAgICAgICAgICAgICAgICJmaW5pc2hfd2QiOiB3ZChlZltpXSksICJzbGFja19kYXlzIjogcm91bmQobHNbaV0gLSBlc1tpXSwg'
        'MiksICJjcml0aWNhbCI6IGkgaW4gY3JpdGljYWx9CiAgICAgICAgaWYgZGF0ZXM6CiAgICAgICAgICAgIHJvd1siZmluaXNoX2RhdGUiXSA9IGRhdGVzW3Jv'
        'd1siZmluaXNoX3dkIl0gLSAxXS5pc29mb3JtYXQoKQogICAgICAgIHNjaGVkdWxlLmFwcGVuZChyb3cpCgogICAgb3JkZXJfc2V2ID0geyJCTE9DS0VSIjog'
        'MCwgIldBUk4iOiAxfQogICAgZmluZGluZ3Muc29ydChrZXk9bGFtYmRhIGY6IChvcmRlcl9zZXZbZlsxXV0sIGZbMF0pKQogICAgc2V2ID0gW2ZbMV0gZm9y'
        'IGYgaW4gZmluZGluZ3NdCiAgICB2ZXJkaWN0LCBjb2RlID0gKCJCTE9DS0VEIiwgNCkgaWYgIkJMT0NLRVIiIGluIHNldiBlbHNlICgoIkFUX1JJU0siLCAy'
        'KSBpZiBzZXYgZWxzZSAoIk9OX1RSQUNLIiwgMCkpCiAgICByZXR1cm4geyJ2ZXJkaWN0IjogdmVyZGljdCwgInBlcmlvZCI6IHNwZWMuZ2V0KCJwZXJpb2Qi'
        'KSwgImNsb3NlX3dkIjogY2xvc2Vfd2QsICJ0YXJnZXRfd2QiOiB0YXJnZXQsCiAgICAgICAgICAgICJjbG9zZV9kYXRlIjogZGF0ZXNbY2xvc2Vfd2QgLSAx'
        'XS5pc29mb3JtYXQoKSBpZiBkYXRlcyBlbHNlIE5vbmUsICJjcml0aWNhbF9wYXRoIjogY2hhaW4sCiAgICAgICAgICAgICJmaW5kaW5ncyI6IFt7ImlkIjog'
        'aSwgInNldmVyaXR5IjogcywgIm1lc3NhZ2UiOiBtfSBmb3IgaSwgcywgbSBpbiBmaW5kaW5nc10sICJzY2hlZHVsZSI6IHNjaGVkdWxlfSwgY29kZQoKCmRl'
        'ZiByZW5kZXIocik6CiAgICBoZWFkID0gZiJDbG9zZSBwbGFuIHtyWydwZXJpb2QnXSBvciAnJ306IHtyWyd2ZXJkaWN0J119IC0gZmluaXNoZXMgV0R7clsn'
        'Y2xvc2Vfd2QnXX0iCiAgICBpZiByWyJ0YXJnZXRfd2QiXToKICAgICAgICBoZWFkICs9IGYiICh0YXJnZXQgV0R7clsndGFyZ2V0X3dkJ119KSIKICAgIGlm'
        'IHJbImNsb3NlX2RhdGUiXToKICAgICAgICBoZWFkICs9IGYiLCB7clsnY2xvc2VfZGF0ZSddfSIKICAgIG91dCA9IFtoZWFkLCBmIiAgY3JpdGljYWwgcGF0'
        'aDogeycgLT4gJy5qb2luKHJbJ2NyaXRpY2FsX3BhdGgnXSl9Il0KICAgIG91dCArPSBbZiIgIFt7Zlsnc2V2ZXJpdHknXX1dIHtmWydpZCddfToge2ZbJ21l'
        'c3NhZ2UnXX0iIGZvciBmIGluIHJbImZpbmRpbmdzIl1dCiAgICBvdXQuYXBwZW5kKGYiICB7J3Rhc2snOjwxNn0geydvd25lcic6PDh9IHsnc3RhcnQnOj41'
        'fSB7J2ZpbmlzaCc6PjZ9IHsnc2xhY2snOj42fSIpCiAgICBmb3IgcyBpbiByWyJzY2hlZHVsZSJdOgogICAgICAgIG91dC5hcHBlbmQoZiIgIHtzWydpZCdd'
        'OjwxNn0ge3NbJ293bmVyJ10gb3IgJy0nOjw4fSB7J1dEJyArIHN0cihzWydzdGFydF93ZCddKTo+NX0geydXRCcgKyBzdHIoc1snZmluaXNoX3dkJ10pOj42'
        'fSAiCiAgICAgICAgICAgICAgICAgICBmIntzWydzbGFja19kYXlzJ106PjZ9eycgICpjcml0aWNhbCcgaWYgc1snY3JpdGljYWwnXSBlbHNlICcnfSIpCiAg'
        'ICByZXR1cm4gIlxuIi5qb2luKG91dCkKCgpkZWYgbWFpbigpOgogICAgcCA9IGFyZ3BhcnNlLkFyZ3VtZW50UGFyc2VyKGRlc2NyaXB0aW9uPSJPcmRlciBj'
        'bG9zZSB0YXNrcyBieSBkZXBlbmRlbmNpZXMsIGZpbmQgdGhlIGNyaXRpY2FsIHBhdGgsIGFuZCBjaGVjayBvd25lcnMsIHJldmlld2VycywgZGVhZGxpbmVz'
        'IGFuZCBsb2FkLiIpCiAgICBwLmFkZF9hcmd1bWVudCgiLS1wbGFuIiwgaGVscD0iY2xvc2UgcGxhbiBKU09OIChzZWUgbW9kdWxlIGRvY3N0cmluZykiKQog'
        'ICAgcC5hZGRfYXJndW1lbnQoIi0tc2FtcGxlIiwgYWN0aW9uPSJzdG9yZV90cnVlIiwgaGVscD0icnVuIG9uIGFuIGVtYmVkZGVkIHNhbXBsZSBjbG9zZSBw'
        'bGFuIikKICAgIHAuYWRkX2FyZ3VtZW50KCItLXByaW50LXNhbXBsZSIsIGFjdGlvbj0ic3RvcmVfdHJ1ZSIsIGhlbHA9InByaW50IHRoZSBzYW1wbGUgcGxh'
        'biBKU09OIGFuZCBleGl0IikKICAgIHAuYWRkX2FyZ3VtZW50KCItLW91dHB1dCIsIGNob2ljZXM9WyJ0ZXh0IiwgImpzb24iXSwgZGVmYXVsdD0idGV4dCIp'
        'CiAgICBhID0gcC5wYXJzZV9hcmdzKCkKICAgIGlmIGEucHJpbnRfc2FtcGxlOgogICAgICAgIHByaW50KGpzb24uZHVtcHMoU0FNUExFLCBpbmRlbnQ9Mikp'
        'CiAgICAgICAgcmV0dXJuIDAKICAgIGlmIGEuc2FtcGxlOgogICAgICAgIHNwZWMgPSBTQU1QTEUKICAgIGVsaWYgYS5wbGFuOgogICAgICAgIHRyeToKICAg'
        'ICAgICAgICAgd2l0aCBvcGVuKGEucGxhbiwgZW5jb2Rpbmc9InV0Zi04IikgYXMgZmg6CiAgICAgICAgICAgICAgICBzcGVjID0ganNvbi5sb2FkKGZoKQog'
        'ICAgICAgIGV4Y2VwdCAoT1NFcnJvciwganNvbi5KU09ORGVjb2RlRXJyb3IpIGFzIGV4YzoKICAgICAgICAgICAgX2ZhaWwoZiJjYW5ub3QgcmVhZCB7YS5w'
        'bGFufToge2V4Y30iKQogICAgZWxzZToKICAgICAgICBwLmVycm9yKCJnaXZlIC0tcGxhbiwgb3IgLS1zYW1wbGUiKQogICAgcmVwb3J0LCBjb2RlID0gcGxh'
        'bihzcGVjKQogICAgcHJpbnQoanNvbi5kdW1wcyhyZXBvcnQsIGluZGVudD0yKSBpZiBhLm91dHB1dCA9PSAianNvbiIgZWxzZSByZW5kZXIocmVwb3J0KSkK'
        'ICAgIHJldHVybiBjb2RlCgoKaWYgX19uYW1lX18gPT0gIl9fbWFpbl9fIjoKICAgIHN5cy5leGl0KG1haW4oKSkK'),
    'reconciliation_matcher': ('c46d0787d3aae06bbebc4a2ae19dc78a5493fdbdd5915b23164bc4474553a124',
        'IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMwoiIiJSZWNvbmNpbGUgYSBiYW5rIHN0YXRlbWVudCAob3IgYW55IHN1Yi1sZWRnZXIpIHRvIHRoZSBnZW5lcmFsIGxl'
        'ZGdlciwgYW5kIHByb3ZlIGl0LgoKQSByZWNvbmNpbGlhdGlvbiBpcyBub3QgInRoZSBiYWxhbmNlcyBhZ3JlZSIuIEl0IGlzIGEgcHJvb2Y6IHRoZSBkaWZm'
        'ZXJlbmNlCmJldHdlZW4gdGhlIHR3byBiYWxhbmNlcyBpcyBmdWxseSBleHBsYWluZWQgYnkgbmFtZWQsIGRhdGVkLCBhZ2VkIGl0ZW1zLCBhbmQKc29tZW9u'
        'ZSBvdGhlciB0aGFuIHRoZSBwcmVwYXJlciBoYXMgcmV2aWV3ZWQgaXQuIFRoaXMgc2NyaXB0IGRvZXMgdGhlIG1hdGNoaW5nLApidWlsZHMgdGhlIHByb29m'
        'LCBhZ2VzIHdoYXQgaXMgbGVmdCwgYW5kIHJlZnVzZXMgdG8gY2FsbCBhIHJlY29uY2lsaWF0aW9uIGRvbmUKd2hlbiB0aGUgcHJvb2YgZG9lcyBub3QgY2xv'
        'c2Ugb3IgdGhlIHJldmlldyBpcyBtaXNzaW5nLgoKTWF0Y2hpbmcsIGluIG9yZGVyOgogIDEuIHNhbWUgcmVmZXJlbmNlIGFuZCBzYW1lIGFtb3VudAogIDIu'
        'IHNhbWUgYW1vdW50LCBkYXRlcyB3aXRoaW4gLS1kYXRlLXdpbmRvdyBkYXlzIChjbG9zZXN0IGRhdGUgd2lucykKICAzLiBzYW1lIGRhdGUgd2luZG93LCBz'
        'YW1lIHNpZ24sIGFtb3VudHMgdGhhdCBhcmUgYSBkaWdpdCB0cmFuc3Bvc2l0aW9uIG9mCiAgICAgZWFjaCBvdGhlciAoNyw5ODAgdnMgNyw4OTApOiBvbmUg'
        'Y29ycmVjdGluZyBlbnRyeSBmb3IgdGhlIGRpZmZlcmVuY2UKV2hhdGV2ZXIgaXMgbGVmdCBpcyBhIHJlY29uY2lsaW5nIGl0ZW06CiAgaW4gR0wsIG5vdCBp'
        'biBzb3VyY2UgICB0aW1pbmcgaXRlbXMgKGRlcG9zaXRzIGluIHRyYW5zaXQsIG91dHN0YW5kaW5nIHBheW1lbnRzKQogIGluIHNvdXJjZSwgbm90IGluIEdM'
        'ICAgaXRlbXMgdGhlIGJvb2tzIGFyZSBtaXNzaW5nIChmZWVzLCBpbnRlcmVzdCwgcmV0dXJuZWQKICAgICAgICAgICAgICAgICAgICAgICAgIHBheW1lbnRz'
        'KTogZWFjaCBuZWVkcyBhIGpvdXJuYWwgZW50cnkKCk9wZW5pbmctYmFsYW5jZSByb3dzICgiT3BlbmluZyBiYWxhbmNlIiwgIkJhbGFuY2UgZm9yd2FyZCIs'
        'ICJCcm91Z2h0IGZvcndhcmQiLAoiQmVnaW5uaW5nIGJhbGFuY2UiKSBhcmUgYmFsYW5jZXMsIG5vdCB0cmFuc2FjdGlvbnMsIHNvIHRoZXkgYXJlIG5ldmVy'
        'IG1hdGNoZWQKb3IgYm9va2VkLiBXaGVuIHRoZSB0d28gc2lkZXMgb3BlbiBhdCBkaWZmZXJlbnQgYW1vdW50cywgdGhhdCBkaWZmZXJlbmNlIHdhcwpjYXJy'
        'aWVkIGluIGZyb20gdGhlIHByaW9yIHBlcmlvZDogaXQgaXMgcmVwb3J0ZWQgYXMgc3VjaCBhbmQgYmxvY2tzIHNpZ24tb2ZmCnVudGlsIGl0IGlzIHRyYWNl'
        'ZCBpbiBsYXN0IHBlcmlvZCdzIHJlY29uY2lsaWF0aW9uLiBJdCBpcyBuZXZlciBhbiBlbnRyeSB0bwpib29rIGluIHRoaXMgcGVyaW9kLgoKUHJvb2YgKGFt'
        'b3VudHMgc2lnbmVkIGZyb20gdGhlIGNvbXBhbnkncyBzaWRlOiByZWNlaXB0cyArLCBwYXltZW50cyAtKToKICBhZGp1c3RlZCBzb3VyY2UgPSBzb3VyY2Ug'
        'YmFsYW5jZSArIEdMLW9ubHkgaXRlbXMKICBhZGp1c3RlZCBHTCAgICAgPSBHTCBiYWxhbmNlICsgc291cmNlLW9ubHkgaXRlbXMgKyB0cmFuc3Bvc2l0aW9u'
        'IGNvcnJlY3Rpb25zCiAgdW5leHBsYWluZWQgICAgID0gYWRqdXN0ZWQgc291cmNlIC0gYWRqdXN0ZWQgR0wgLSBvcGVuaW5nIGRpZmZlcmVuY2UKICAgICAg'
        'ICAgICAgICAgICAgICAobXVzdCBiZSAwIHdpdGhpbiAtLXRvbGVyYW5jZSkKCkFnaW5nIGJ1Y2tldHM6IDAtMzAsIDMxLTYwLCA2MS05MCwgPjkwIGRheXMg'
        'YmVmb3JlIC0tYXMtb2YuIFRoZSBlc2NhbGF0aW9uIGFuZApzdGFsZSB0aHJlc2hvbGRzIGFyZSBQT0xJQ1kgY2hvaWNlcyB3aXRoIGRlZmF1bHRzIG9mIDYw'
        'IGFuZCA5MCBkYXlzOyBzZXQgdGhlbQp0byB5b3VyIG93biByZWNvbmNpbGlhdGlvbiBwb2xpY3kuIE5vIHN0YW5kYXJkIHByZXNjcmliZXMgdGhlbS4KCkNT'
        'ViBjb2x1bW5zIChoZWFkZXIgcm93IHJlcXVpcmVkKTogZGF0ZSAoWVlZWS1NTS1ERCksIGFtb3VudCwgcmVmLCBkZXNjcmlwdGlvbgoob3IgbWVtbykuCkFt'
        'b3VudHMgbWF5IHVzZSB0aG91c2FuZHMgc2VwYXJhdG9ycyBvciAocGFyZW50aGVzZXMpIGZvciBuZWdhdGl2ZXMuCgpEZXRlcm1pbmlzdGljLCBzdGRsaWIg'
        'b25seSwgbm8gbmV0d29yay4KCkV4aXQgY29kZXM6CiAgICAwICBSRUNPTkNJTEVEIHdpdGggbm8gb3BlbiBpdGVtcyBuZWVkaW5nIGFjdGlvbgogICAgMiAg'
        'UkVDT05DSUxFRF9XSVRIX0lURU1TIChlbnRyaWVzIHRvIGJvb2ssIGl0ZW1zIHRvIGVzY2FsYXRlLCBvciByZXZpZXcgcGVuZGluZykKICAgIDMgIGludmFs'
        'aWQgaW5wdXQKICAgIDQgIFVOUkVDT05DSUxFRCAodW5leHBsYWluZWQgZGlmZmVyZW5jZSksIG9yIEJMT0NLRUQgKHN0YWxlIGl0ZW1zLCBhbiBvcGVuaW5n'
        'CiAgICAgICBkaWZmZXJlbmNlIGNhcnJpZWQgaW4gZnJvbSB0aGUgcHJpb3IgcGVyaW9kLCBvciBwcmVwYXJlciA9IHJldmlld2VyKQoiIiIKCmltcG9ydCBh'
        'cmdwYXJzZQppbXBvcnQgY3N2CmltcG9ydCBkYXRldGltZSBhcyBkdAppbXBvcnQgaW8KaW1wb3J0IGpzb24KaW1wb3J0IHJlCmltcG9ydCBzeXMKCk9QRU5J'
        'TkcgPSByZS5jb21waWxlKHIiXGIob3BlbmluZ3xiZWdpbm5pbmd8c3RhcnRpbmcpXHMrYmFsYW5jZVxifFxiYmFsYW5jZVxzKyhmb3J3YXJkfGIvP2YpXGJ8'
        'XGJicm91Z2h0XHMrZm9yd2FyZFxiIiwgcmUuSSkKClNBTVBMRV9HTCA9ICIiImRhdGUsYW1vdW50LHJlZixkZXNjcmlwdGlvbgoyMDI2LTEwLTAzLDEyNTAw'
        'LjAwLElOVi0xMDAxLEN1c3RvbWVyIHJlY2VpcHQgQWNtZQoyMDI2LTEwLTA3LC00MjAwLjAwLENISy01NTIxLE9mZmljZSBsZWFzZQoyMDI2LTEwLTE1LC04'
        'NjAuNDAsQ0hLLTU1MjIsVXRpbGl0aWVzCjIwMjYtMTAtMjgsLTE1MDAuMDAsQ0hLLTU1MzAsQ29udHJhY3RvciBwYXltZW50CjIwMjYtMTAtMzEsNzMwMC4w'
        'MCxERVAtMTAzMSxEZXBvc2l0IEJldGEgQ29ycAoyMDI2LTA3LTE0LC0yNDAuMDAsQ0hLLTUzOTAsVmVuZG9yIHJlZnVuZCBuZXZlciBjYXNoZWQKIiIiClNB'
        'TVBMRV9CQU5LID0gIiIiZGF0ZSxhbW91bnQscmVmLGRlc2NyaXB0aW9uCjIwMjYtMTAtMDQsMTI1MDAuMDAsSU5WLTEwMDEsQUNNRSBDT1JQIFdJUkUKMjAy'
        'Ni0xMC0wOSwtNDIwMC4wMCw1NTIxLENIRUNLIDU1MjEKMjAyNi0xMC0xNywtODYwLjQwLDU1MjIsQ0hFQ0sgNTUyMgoyMDI2LTEwLTMxLC0zNS4wMCwsTU9O'
        'VEhMWSBTRVJWSUNFIEZFRQoyMDI2LTEwLTMxLDQuMTIsLElOVEVSRVNUIFBBSUQKIiIiClNBTVBMRV9BUkdTID0geyJnbF9iYWxhbmNlIjogNTI3MDguNjAs'
        'ICJzb3VyY2VfYmFsYW5jZSI6IDQ3MTQ0LjcyLCAiYXNfb2YiOiAiMjAyNi0xMC0zMSIsCiAgICAgICAgICAgICAgICJwcmVwYXJlciI6ICJTYW0iLCAicmV2'
        'aWV3ZXIiOiAiIn0KCgpkZWYgX2ZhaWwobWVzc2FnZSk6CiAgICBwcmludChmImVycm9yOiB7bWVzc2FnZX0iLCBmaWxlPXN5cy5zdGRlcnIpCiAgICByYWlz'
        'ZSBTeXN0ZW1FeGl0KDMpCgoKZGVmIHBhcnNlX2Ftb3VudChyYXcpOgogICAgcyA9IHN0cihyYXcpLnN0cmlwKCkucmVwbGFjZSgiLCIsICIiKS5yZXBsYWNl'
        'KCIkIiwgIiIpLnJlcGxhY2UoIuKCrCIsICIiKQogICAgbmVnID0gcy5zdGFydHN3aXRoKCIoIikgYW5kIHMuZW5kc3dpdGgoIikiKQogICAgcyA9IHMuc3Ry'
        'aXAoIigpIikKICAgIHRyeToKICAgICAgICB2ID0gcm91bmQoZmxvYXQocyksIDIpCiAgICBleGNlcHQgVmFsdWVFcnJvcjoKICAgICAgICBfZmFpbChmIm5v'
        'dCBhbiBhbW91bnQ6IHtyYXchcn0iKQogICAgcmV0dXJuIC12IGlmIG5lZyBlbHNlIHYKCgpkZWYgcmVhZF9yb3dzKHRleHQsIGxhYmVsKToKICAgIHJlYWRl'
        'ciA9IGNzdi5EaWN0UmVhZGVyKGlvLlN0cmluZ0lPKHRleHQpKQogICAgbmVlZCA9IHsiZGF0ZSIsICJhbW91bnQifQogICAgaWYgbm90IHJlYWRlci5maWVs'
        'ZG5hbWVzIG9yIG5vdCBuZWVkIDw9IHtmLnN0cmlwKCkubG93ZXIoKSBmb3IgZiBpbiByZWFkZXIuZmllbGRuYW1lc306CiAgICAgICAgX2ZhaWwoZiJ7bGFi'
        'ZWx9OiBDU1YgbmVlZHMgYXQgbGVhc3QgZGF0ZSBhbmQgYW1vdW50IGNvbHVtbnMiKQogICAgcm93cyA9IFtdCiAgICBmb3IgbiwgciBpbiBlbnVtZXJhdGUo'
        'cmVhZGVyLCAyKToKICAgICAgICByID0ge2suc3RyaXAoKS5sb3dlcigpOiAodiBvciAiIikuc3RyaXAoKSBmb3IgaywgdiBpbiByLml0ZW1zKCkgaWYga30K'
        'ICAgICAgICB0cnk6CiAgICAgICAgICAgIGQgPSBkdC5kYXRlLmZyb21pc29mb3JtYXQoclsiZGF0ZSJdKQogICAgICAgIGV4Y2VwdCBWYWx1ZUVycm9yOgog'
        'ICAgICAgICAgICBfZmFpbChmIntsYWJlbH0gbGluZSB7bn06IGRhdGUgbXVzdCBiZSBZWVlZLU1NLUREIChnb3Qge3JbJ2RhdGUnXSFyfSkiKQogICAgICAg'
        'IGRlc2MgPSByLmdldCgiZGVzY3JpcHRpb24iKSBvciByLmdldCgibWVtbyIsICIiKQogICAgICAgIHJvd3MuYXBwZW5kKHsiZGF0ZSI6IGQsICJhbW91bnQi'
        'OiBwYXJzZV9hbW91bnQoclsiYW1vdW50Il0pLCAicmVmIjogci5nZXQoInJlZiIsICIiKSwKICAgICAgICAgICAgICAgICAgICAgImRlc2NyaXB0aW9uIjog'
        'ZGVzYywgImxpbmUiOiBuLCAib3BlbmluZyI6IGJvb2woT1BFTklORy5zZWFyY2goZGVzYykpfSkKICAgIHJldHVybiByb3dzCgoKZGVmIHNwbGl0X29wZW5p'
        'bmcocm93cyk6CiAgICAiIiJTZXBhcmF0ZSBvcGVuaW5nLWJhbGFuY2Ugcm93cyAoYmFsYW5jZXMsIG5vdCB0cmFuc2FjdGlvbnMpIGZyb20gdHJhbnNhY3Rp'
        'b25zLiIiIgogICAgcmV0dXJuIFtyIGZvciByIGluIHJvd3MgaWYgclsib3BlbmluZyJdXSwgW3IgZm9yIHIgaW4gcm93cyBpZiBub3Qgclsib3BlbmluZyJd'
        'XQoKCmRlZiBpc190cmFuc3Bvc2l0aW9uKGEsIGIpOgogICAgIiIiVHJ1ZSB3aGVuIHR3byBhbW91bnRzIGFyZSB0aGUgc2FtZSBkaWdpdHMgaW4gYSBkaWZm'
        'ZXJlbnQgb3JkZXIgKDcsOTgwIHZzIDcsODkwKS4iIiIKICAgIGRhLCBkYiA9IGYie2FicyhhKTouMmZ9Ii5yZXBsYWNlKCIuIiwgIiIpLCBmInthYnMoYik6'
        'LjJmfSIucmVwbGFjZSgiLiIsICIiKQogICAgcmV0dXJuIGEgIT0gYiBhbmQgKGEgPiAwKSA9PSAoYiA+IDApIGFuZCBzb3J0ZWQoZGEpID09IHNvcnRlZChk'
        'YikgYW5kIHJvdW5kKGFicyhhIC0gYikgKiAxMDApICUgOSA9PSAwCgoKZGVmIG5vcm1fcmVmKHJlZik6CiAgICByZXR1cm4gIiIuam9pbihjaCBmb3IgY2gg'
        'aW4gcmVmLnVwcGVyKCkgaWYgY2guaXNkaWdpdCgpKSBvciByZWYudXBwZXIoKQoKCmRlZiBtYXRjaChnbCwgc3JjLCB3aW5kb3cpOgogICAgZ2xfb3Blbiwg'
        'c3JjX29wZW4sIHBhaXJzID0gbGlzdChnbCksIGxpc3Qoc3JjKSwgW10KICAgIGZvciBnIGluIGxpc3QoZ2xfb3Blbik6CiAgICAgICAgaWYgbm90IGdbInJl'
        'ZiJdOgogICAgICAgICAgICBjb250aW51ZQogICAgICAgIGhpdCA9IG5leHQoKHMgZm9yIHMgaW4gc3JjX29wZW4gaWYgc1sicmVmIl0gYW5kIG5vcm1fcmVm'
        'KHNbInJlZiJdKSA9PSBub3JtX3JlZihnWyJyZWYiXSkgYW5kIHNbImFtb3VudCJdID09IGdbImFtb3VudCJdKSwgTm9uZSkKICAgICAgICBpZiBoaXQ6CiAg'
        'ICAgICAgICAgIHBhaXJzLmFwcGVuZCgoZywgaGl0LCAicmVmK2Ftb3VudCIpKQogICAgICAgICAgICBnbF9vcGVuLnJlbW92ZShnKQogICAgICAgICAgICBz'
        'cmNfb3Blbi5yZW1vdmUoaGl0KQogICAgZm9yIGcgaW4gc29ydGVkKGxpc3QoZ2xfb3BlbiksIGtleT1sYW1iZGEgcjogclsiZGF0ZSJdKToKICAgICAgICBj'
        'YW5kcyA9IFtzIGZvciBzIGluIHNyY19vcGVuIGlmIHNbImFtb3VudCJdID09IGdbImFtb3VudCJdIGFuZCBhYnMoKHNbImRhdGUiXSAtIGdbImRhdGUiXSku'
        'ZGF5cykgPD0gd2luZG93XQogICAgICAgIGlmIGNhbmRzOgogICAgICAgICAgICBoaXQgPSBtaW4oY2FuZHMsIGtleT1sYW1iZGEgczogYWJzKChzWyJkYXRl'
        'Il0gLSBnWyJkYXRlIl0pLmRheXMpKQogICAgICAgICAgICBwYWlycy5hcHBlbmQoKGcsIGhpdCwgImFtb3VudCtkYXRlIikpCiAgICAgICAgICAgIGdsX29w'
        'ZW4ucmVtb3ZlKGcpCiAgICAgICAgICAgIHNyY19vcGVuLnJlbW92ZShoaXQpCiAgICB0cmFuc3Bvc2VkID0gW10KICAgIGZvciBnIGluIHNvcnRlZChsaXN0'
        'KGdsX29wZW4pLCBrZXk9bGFtYmRhIHI6IHJbImRhdGUiXSk6CiAgICAgICAgY2FuZHMgPSBbcyBmb3IgcyBpbiBzcmNfb3BlbiBpZiBpc190cmFuc3Bvc2l0'
        'aW9uKGdbImFtb3VudCJdLCBzWyJhbW91bnQiXSkKICAgICAgICAgICAgICAgICBhbmQgYWJzKChzWyJkYXRlIl0gLSBnWyJkYXRlIl0pLmRheXMpIDw9IHdp'
        'bmRvd10KICAgICAgICBpZiBjYW5kczoKICAgICAgICAgICAgaGl0ID0gbWluKGNhbmRzLCBrZXk9bGFtYmRhIHM6IGFicygoc1siZGF0ZSJdIC0gZ1siZGF0'
        'ZSJdKS5kYXlzKSkKICAgICAgICAgICAgdHJhbnNwb3NlZC5hcHBlbmQoKGcsIGhpdCkpCiAgICAgICAgICAgIGdsX29wZW4ucmVtb3ZlKGcpCiAgICAgICAg'
        'ICAgIHNyY19vcGVuLnJlbW92ZShoaXQpCiAgICByZXR1cm4gcGFpcnMsIGdsX29wZW4sIHNyY19vcGVuLCB0cmFuc3Bvc2VkCgoKZGVmIGJ1Y2tldChkYXlz'
        'KToKICAgIHJldHVybiAiMC0zMCIgaWYgZGF5cyA8PSAzMCBlbHNlICIzMS02MCIgaWYgZGF5cyA8PSA2MCBlbHNlICI2MS05MCIgaWYgZGF5cyA8PSA5MCBl'
        'bHNlICI+OTAiCgoKZGVmIHJlY29uY2lsZShnbCwgc3JjLCBnbF9iYWxhbmNlLCBzcmNfYmFsYW5jZSwgYXNfb2YsIHdpbmRvdywgdG9sZXJhbmNlLCBlc2Nh'
        'bGF0ZSwgc3RhbGUsIHByZXBhcmVyLCByZXZpZXdlciwgbGFiZWwpOgogICAgZ2xfb3BlbmluZywgZ2wgPSBzcGxpdF9vcGVuaW5nKGdsKQogICAgc3JjX29w'
        'ZW5pbmcsIHNyYyA9IHNwbGl0X29wZW5pbmcoc3JjKQogICAgcGFpcnMsIGdsX29ubHksIHNyY19vbmx5LCB0cmFuc3Bvc2VkID0gbWF0Y2goZ2wsIHNyYywg'
        'd2luZG93KQogICAgaXRlbXMgPSBbXQogICAgZm9yIHNpZGUsIHJvd3MgaW4gKCgiaW4gR0wsIG5vdCBpbiAiICsgbGFiZWwsIGdsX29ubHkpLCAoImluICIg'
        'KyBsYWJlbCArICIsIG5vdCBpbiBHTCIsIHNyY19vbmx5KSk6CiAgICAgICAgZm9yIHIgaW4gcm93czoKICAgICAgICAgICAgYWdlID0gKGFzX29mIC0gclsi'
        'ZGF0ZSJdKS5kYXlzCiAgICAgICAgICAgIGFjdGlvbiA9ICJ0aW1pbmcgLSBjb25maXJtIGl0IGNsZWFycyBuZXh0IHBlcmlvZCIgaWYgc2lkZS5zdGFydHN3'
        'aXRoKCJpbiBHTCIpIGVsc2UgImJvb2sgYSBqb3VybmFsIGVudHJ5IgogICAgICAgICAgICBpdGVtcy5hcHBlbmQoeyJzaWRlIjogc2lkZSwgImRhdGUiOiBy'
        'WyJkYXRlIl0uaXNvZm9ybWF0KCksICJhbW91bnQiOiByWyJhbW91bnQiXSwgInJlZiI6IHJbInJlZiJdLAogICAgICAgICAgICAgICAgICAgICAgICAgICJk'
        'ZXNjcmlwdGlvbiI6IHJbImRlc2NyaXB0aW9uIl0sICJhZ2VfZGF5cyI6IGFnZSwgImJ1Y2tldCI6IGJ1Y2tldChhZ2UpLCAiYWN0aW9uIjogYWN0aW9ufSkK'
        'ICAgIGZvciBnLCBzciBpbiB0cmFuc3Bvc2VkOgogICAgICAgIGFnZSA9IChhc19vZiAtIGdbImRhdGUiXSkuZGF5cwogICAgICAgIGRpZmYgPSByb3VuZChz'
        'clsiYW1vdW50Il0gLSBnWyJhbW91bnQiXSwgMikKICAgICAgICBpdGVtcy5hcHBlbmQoeyJzaWRlIjogInRyYW5zcG9zaXRpb24iLCAiZGF0ZSI6IGdbImRh'
        'dGUiXS5pc29mb3JtYXQoKSwgImFtb3VudCI6IGRpZmYsCiAgICAgICAgICAgICAgICAgICAgICAicmVmIjogZ1sicmVmIl0gb3Igc3JbInJlZiJdLCAiZGVz'
        'Y3JpcHRpb24iOiBnWyJkZXNjcmlwdGlvbiJdIG9yIHNyWyJkZXNjcmlwdGlvbiJdLAogICAgICAgICAgICAgICAgICAgICAgImFnZV9kYXlzIjogYWdlLCAi'
        'YnVja2V0IjogYnVja2V0KGFnZSksCiAgICAgICAgICAgICAgICAgICAgICAiYWN0aW9uIjogZiJjb3JyZWN0IHRoZSBHTCBwb3N0aW5nOiB7bGFiZWx9IHNo'
        'b3dzIHtzclsnYW1vdW50J106LC4yZn0sIEdMIGhhcyB7Z1snYW1vdW50J106LC4yZn0ifSkKICAgIGZpbmRpbmdzID0gW10KICAgIHByb29mID0gTm9uZQoK'
        'ICAgICMgT3BlbmluZyBiYWxhbmNlczogZXhwbGljaXQgcm93cyB3aW47IGEgc2lkZSB3aXRob3V0IG9uZSBpcyBpbXBsaWVkIGZyb20KICAgICMgaXRzIGVu'
        'ZGluZyBiYWxhbmNlIG9ubHkgd2hlbiB0aGUgb3RoZXIgc2lkZSBzdGF0ZXMgaXRzIG9wZW5pbmcgZXhwbGljaXRseS4KICAgIG9wZW5pbmdfZGlmZiA9IDAu'
        'MAogICAgaWYgZ2xfb3BlbmluZyBvciBzcmNfb3BlbmluZzoKICAgICAgICBnbF9vcGVuX2JhbCA9IChzdW0oclsiYW1vdW50Il0gZm9yIHIgaW4gZ2xfb3Bl'
        'bmluZykgaWYgZ2xfb3BlbmluZwogICAgICAgICAgICAgICAgICAgICAgIGVsc2UgKGdsX2JhbGFuY2UgLSBzdW0oclsiYW1vdW50Il0gZm9yIHIgaW4gZ2wp'
        'IGlmIGdsX2JhbGFuY2UgaXMgbm90IE5vbmUgZWxzZSBOb25lKSkKICAgICAgICBzcmNfb3Blbl9iYWwgPSAoc3VtKHJbImFtb3VudCJdIGZvciByIGluIHNy'
        'Y19vcGVuaW5nKSBpZiBzcmNfb3BlbmluZwogICAgICAgICAgICAgICAgICAgICAgICBlbHNlIChzcmNfYmFsYW5jZSAtIHN1bShyWyJhbW91bnQiXSBmb3Ig'
        'ciBpbiBzcmMpIGlmIHNyY19iYWxhbmNlIGlzIG5vdCBOb25lIGVsc2UgTm9uZSkpCiAgICAgICAgaWYgZ2xfb3Blbl9iYWwgaXMgbm90IE5vbmUgYW5kIHNy'
        'Y19vcGVuX2JhbCBpcyBub3QgTm9uZToKICAgICAgICAgICAgb3BlbmluZ19kaWZmID0gcm91bmQoc3JjX29wZW5fYmFsIC0gZ2xfb3Blbl9iYWwsIDIpCiAg'
        'ICAgICAgICAgIGlmIGFicyhvcGVuaW5nX2RpZmYpID4gdG9sZXJhbmNlOgogICAgICAgICAgICAgICAgZmluZGluZ3MuYXBwZW5kKCgiUjUiLCAiQkxPQ0tF'
        'UiIsCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIGYib3BlbmluZyBiYWxhbmNlcyBkaWZmZXIgYnkge29wZW5pbmdfZGlmZjosLjJmfSAoe2xh'
        'YmVsfSB7c3JjX29wZW5fYmFsOiwuMmZ9LCBHTCB7Z2xfb3Blbl9iYWw6LC4yZn0pOiAiCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICJjYXJy'
        'aWVkIGluIGZyb20gdGhlIHByaW9yIHBlcmlvZCwgbm90IGFuIGVycm9yIGluIHRoaXMgb25lOyB0cmFjZSBpdCBpbiBsYXN0IHBlcmlvZCdzICIKICAgICAg'
        'ICAgICAgICAgICAgICAgICAgICAgICAgICAgInJlY29uY2lsaWF0aW9uIGJlZm9yZSBzaWduLW9mZiBhbmQgZG8gbm90IGJvb2sgaXQgYXMgYSBjdXJyZW50'
        'LXBlcmlvZCBlbnRyeSIpKQoKICAgIGlmIGdsX2JhbGFuY2UgaXMgbm90IE5vbmUgYW5kIHNyY19iYWxhbmNlIGlzIG5vdCBOb25lOgogICAgICAgIGFkal9z'
        'cmMgPSByb3VuZChzcmNfYmFsYW5jZSArIHN1bShyWyJhbW91bnQiXSBmb3IgciBpbiBnbF9vbmx5KSwgMikKICAgICAgICBhZGpfZ2wgPSByb3VuZChnbF9i'
        'YWxhbmNlICsgc3VtKHJbImFtb3VudCJdIGZvciByIGluIHNyY19vbmx5KQogICAgICAgICAgICAgICAgICAgICAgICsgc3VtKGl0WyJhbW91bnQiXSBmb3Ig'
        'aXQgaW4gaXRlbXMgaWYgaXRbInNpZGUiXSA9PSAidHJhbnNwb3NpdGlvbiIpLCAyKQogICAgICAgIHVuZXhwbGFpbmVkID0gcm91bmQoYWRqX3NyYyAtIGFk'
        'al9nbCAtIG9wZW5pbmdfZGlmZiwgMikKICAgICAgICBwcm9vZiA9IHsic291cmNlX2JhbGFuY2UiOiBzcmNfYmFsYW5jZSwgImdsX2JhbGFuY2UiOiBnbF9i'
        'YWxhbmNlLCAiYWRqdXN0ZWRfc291cmNlIjogYWRqX3NyYywKICAgICAgICAgICAgICAgICAiYWRqdXN0ZWRfZ2wiOiBhZGpfZ2wsICJvcGVuaW5nX2RpZmZl'
        'cmVuY2UiOiBvcGVuaW5nX2RpZmYsICJ1bmV4cGxhaW5lZF9kaWZmZXJlbmNlIjogdW5leHBsYWluZWR9CiAgICAgICAgaWYgYWJzKHVuZXhwbGFpbmVkKSA+'
        'IHRvbGVyYW5jZToKICAgICAgICAgICAgaGludCA9ICIiCiAgICAgICAgICAgIGNlbnRzID0gcm91bmQoYWJzKHVuZXhwbGFpbmVkKSAqIDEwMCkKICAgICAg'
        'ICAgICAgZ2xfb3BlbiA9IGdsX2JhbGFuY2UgLSBzdW0oclsiYW1vdW50Il0gZm9yIHIgaW4gZ2wpCiAgICAgICAgICAgIHNyY19vcGVuID0gc3JjX2JhbGFu'
        'Y2UgLSBzdW0oclsiYW1vdW50Il0gZm9yIHIgaW4gc3JjKQogICAgICAgICAgICBpZiBub3QgKGdsX29wZW5pbmcgb3Igc3JjX29wZW5pbmcpIGFuZCBhYnMo'
        'cm91bmQoc3JjX29wZW4gLSBnbF9vcGVuLCAyKSAtIHVuZXhwbGFpbmVkKSA8PSB0b2xlcmFuY2U6CiAgICAgICAgICAgICAgICBoaW50ID0gKGYiIChvcGVu'
        'aW5nIGJhbGFuY2VzIGFscmVhZHkgZGlmZmVyOiB7bGFiZWx9IGltcGxpZXMge3NyY19vcGVuOiwuMmZ9LCBHTCB7Z2xfb3BlbjosLjJmfTsiCiAgICAgICAg'
        'ICAgICAgICAgICAgICAgICIgc3RhcnQgZnJvbSBsYXN0IHBlcmlvZCdzIHJlY29uY2lsaWF0aW9uKSIpCiAgICAgICAgICAgIGVsaWYgY2VudHMgJSA5ID09'
        'IDA6CiAgICAgICAgICAgICAgICBoaW50ID0gIiAoZGl2aXNpYmxlIGJ5IDk6IGNoZWNrIGZvciBhIHRyYW5zcG9zZWQgZmlndXJlKSIKICAgICAgICAgICAg'
        'ZWxpZiBhbnkoYWJzKGFicyh1bmV4cGxhaW5lZCkgLSBhYnMoaXRbImFtb3VudCJdKSAqIGspIDw9IHRvbGVyYW5jZSBmb3IgaXQgaW4gaXRlbXMgZm9yIGsg'
        'aW4gKDEsIDIpKToKICAgICAgICAgICAgICAgIGhpbnQgPSAiIChlcXVhbHMgYW4gb3BlbiBpdGVtIG9yIHR3aWNlIG9uZTogY2hlY2sgZm9yIGEgbWlzc2lu'
        'ZyBvciBkb3VibGVkIHBvc3RpbmcpIgogICAgICAgICAgICBmaW5kaW5ncy5hcHBlbmQoKCJSMSIsICJCTE9DS0VSIiwgZiJ1bmV4cGxhaW5lZCBkaWZmZXJl'
        'bmNlIG9mIHt1bmV4cGxhaW5lZDosLjJmfXtoaW50fTsgdGhlIHJlY29uY2lsaWF0aW9uIGRvZXMgbm90IHByb3ZlIikpCiAgICBlbHNlOgogICAgICAgIGZp'
        'bmRpbmdzLmFwcGVuZCgoIlIxIiwgIldBUk4iLCAiYmFsYW5jZXMgbm90IHN1cHBsaWVkOyBtYXRjaGluZyBvbmx5LCBubyBwcm9vZiIpKQogICAgZm9yIGl0'
        'IGluIGl0ZW1zOgogICAgICAgIGlmIGl0WyJhZ2VfZGF5cyJdID4gc3RhbGU6CiAgICAgICAgICAgIGZpbmRpbmdzLmFwcGVuZCgoIlIyIiwgIkJMT0NLRVIi'
        'LCBmIntpdFsncmVmJ10gb3IgaXRbJ2Rlc2NyaXB0aW9uJ119ICh7aXRbJ2Ftb3VudCddOiwuMmZ9KSBpcyB7aXRbJ2FnZV9kYXlzJ119IGRheXMgb2xkOyB3'
        'cml0ZSBpdCBvZmYsIGNvcnJlY3QgaXQsIG9yIGRvY3VtZW50IHdoeSBpdCBzdGF5cyIpKQogICAgICAgIGVsaWYgaXRbImFnZV9kYXlzIl0gPiBlc2NhbGF0'
        'ZToKICAgICAgICAgICAgZmluZGluZ3MuYXBwZW5kKCgiUjIiLCAiV0FSTiIsIGYie2l0WydyZWYnXSBvciBpdFsnZGVzY3JpcHRpb24nXX0gKHtpdFsnYW1v'
        'dW50J106LC4yZn0pIGlzIHtpdFsnYWdlX2RheXMnXX0gZGF5cyBvbGQ7IGVzY2FsYXRlIHRvIHRoZSBjb250cm9sbGVyIikpCiAgICBlbnRyaWVzID0gW2l0'
        'IGZvciBpdCBpbiBpdGVtcyBpZiBpdFsiYWN0aW9uIl0gPT0gImJvb2sgYSBqb3VybmFsIGVudHJ5Il0KICAgIGlmIGVudHJpZXM6CiAgICAgICAgZmluZGlu'
        'Z3MuYXBwZW5kKCgiUjMiLCAiV0FSTiIsIGYie2xlbihlbnRyaWVzKX0ge2xhYmVsfSBpdGVtKHMpIG1pc3NpbmcgZnJvbSB0aGUgR0wgbmVlZCBqb3VybmFs'
        'IGVudHJpZXMgKHtzdW0oZVsnYW1vdW50J10gZm9yIGUgaW4gZW50cmllcyk6LC4yZn0pIikpCiAgICBmb3IgaXQgaW4gaXRlbXM6CiAgICAgICAgaWYgaXRb'
        'InNpZGUiXSA9PSAidHJhbnNwb3NpdGlvbiI6CiAgICAgICAgICAgIGZpbmRpbmdzLmFwcGVuZCgoIlIzIiwgIldBUk4iLCBmInByb2JhYmxlIHRyYW5zcG9z'
        'aXRpb24gb24ge2l0WydkYXRlJ119ICh7aXRbJ2Rlc2NyaXB0aW9uJ10gb3IgaXRbJ3JlZiddIG9yICdpdGVtJ30pOiAiCiAgICAgICAgICAgICAgICAgICAg'
        'ICAgICAgICAgICAgICAgICAgICAgICBmIntpdFsnYWN0aW9uJ119OyBjb3JyZWN0aW5nIGVudHJ5IHtpdFsnYW1vdW50J106LC4yZn0iKSkKICAgIGlmIG5v'
        'dCBwcmVwYXJlcjoKICAgICAgICBmaW5kaW5ncy5hcHBlbmQoKCJSNCIsICJXQVJOIiwgIm5vIHByZXBhcmVyIHJlY29yZGVkIikpCiAgICBpZiBub3QgcmV2'
        'aWV3ZXI6CiAgICAgICAgZmluZGluZ3MuYXBwZW5kKCgiUjQiLCAiV0FSTiIsICJub3QgeWV0IHJldmlld2VkOyBhIHJlY29uY2lsaWF0aW9uIHdpdGhvdXQg'
        'YW4gaW5kZXBlbmRlbnQgcmV2aWV3ZXIgaXMgbm90IGNvbXBsZXRlIikpCiAgICBlbGlmIHByZXBhcmVyIGFuZCByZXZpZXdlci5zdHJpcCgpLmxvd2VyKCkg'
        'PT0gcHJlcGFyZXIuc3RyaXAoKS5sb3dlcigpOgogICAgICAgIGZpbmRpbmdzLmFwcGVuZCgoIlI0IiwgIkJMT0NLRVIiLCBmInByZXBhcmVyIGFuZCByZXZp'
        'ZXdlciBhcmUgdGhlIHNhbWUgcGVyc29uICh7cmV2aWV3ZXJ9KTsgc2VncmVnYXRpb24gb2YgZHV0aWVzIGZhaWxzIikpCgogICAgc2V2ID0gW2ZbMV0gZm9y'
        'IGYgaW4gZmluZGluZ3NdCiAgICBpZiAiQkxPQ0tFUiIgaW4gc2V2OgogICAgICAgIHZlcmRpY3QsIGNvZGUgPSAiVU5SRUNPTkNJTEVEIiBpZiBhbnkoZlsw'
        'XSA9PSAiUjEiIGFuZCBmWzFdID09ICJCTE9DS0VSIiBmb3IgZiBpbiBmaW5kaW5ncykgZWxzZSAiQkxPQ0tFRCIsIDQKICAgIGVsaWYgc2V2OgogICAgICAg'
        'IHZlcmRpY3QsIGNvZGUgPSAiUkVDT05DSUxFRF9XSVRIX0lURU1TIiwgMgogICAgZWxzZToKICAgICAgICB2ZXJkaWN0LCBjb2RlID0gIlJFQ09OQ0lMRUQi'
        'LCAwCiAgICBhZ2luZyA9IHtiOiByb3VuZChzdW0oaVsiYW1vdW50Il0gZm9yIGkgaW4gaXRlbXMgaWYgaVsiYnVja2V0Il0gPT0gYiksIDIpIGZvciBiIGlu'
        'ICgiMC0zMCIsICIzMS02MCIsICI2MS05MCIsICI+OTAiKX0KICAgIHJldHVybiB7InZlcmRpY3QiOiB2ZXJkaWN0LCAiYXNfb2YiOiBhc19vZi5pc29mb3Jt'
        'YXQoKSwgIm1hdGNoZWQiOiBsZW4ocGFpcnMpLAogICAgICAgICAgICAibWF0Y2hfbWV0aG9kcyI6IHttOiBzdW0ocFsyXSA9PSBtIGZvciBwIGluIHBhaXJz'
        'KSBmb3IgbSBpbiAoInJlZithbW91bnQiLCAiYW1vdW50K2RhdGUiKX0sCiAgICAgICAgICAgICJwcm9vZiI6IHByb29mLCAiYWdpbmciOiBhZ2luZywgInJl'
        'Y29uY2lsaW5nX2l0ZW1zIjogaXRlbXMsCiAgICAgICAgICAgICJwcmVwYXJlciI6IHByZXBhcmVyIG9yIE5vbmUsICJyZXZpZXdlciI6IHJldmlld2VyIG9y'
        'IE5vbmUsCiAgICAgICAgICAgICJmaW5kaW5ncyI6IFt7ImlkIjogaSwgInNldmVyaXR5IjogcywgIm1lc3NhZ2UiOiBtfSBmb3IgaSwgcywgbSBpbiBzb3J0'
        'ZWQoZmluZGluZ3MsIGtleT1sYW1iZGEgZjogKGZbMV0gIT0gIkJMT0NLRVIiLCBmWzBdKSldfSwgY29kZQoKCmRlZiByZW5kZXIocik6CiAgICBvdXQgPSBb'
        'ZiJSZWNvbmNpbGlhdGlvbiBhcyBvZiB7clsnYXNfb2YnXX06IHtyWyd2ZXJkaWN0J119IiwKICAgICAgICAgICBmIiAgbWF0Y2hlZCB7clsnbWF0Y2hlZCdd'
        'fSAoe3JbJ21hdGNoX21ldGhvZHMnXVsncmVmK2Ftb3VudCddfSBieSByZWZlcmVuY2UsIHtyWydtYXRjaF9tZXRob2RzJ11bJ2Ftb3VudCtkYXRlJ119IGJ5'
        'IGFtb3VudCBhbmQgZGF0ZSkiXQogICAgaWYgclsicHJvb2YiXToKICAgICAgICBwID0gclsicHJvb2YiXQogICAgICAgIG9wZW5pbmcgPSBmIjsgb3Blbmlu'
        'ZyBkaWZmZXJlbmNlIHtwWydvcGVuaW5nX2RpZmZlcmVuY2UnXTosLjJmfSIgaWYgcC5nZXQoIm9wZW5pbmdfZGlmZmVyZW5jZSIpIGVsc2UgIiIKICAgICAg'
        'ICBvdXQuYXBwZW5kKGYiICBhZGp1c3RlZCBzb3VyY2Uge3BbJ2FkanVzdGVkX3NvdXJjZSddOiwuMmZ9IHZzIGFkanVzdGVkIEdMIHtwWydhZGp1c3RlZF9n'
        'bCddOiwuMmZ9e29wZW5pbmd9OyB1bmV4cGxhaW5lZCB7cFsndW5leHBsYWluZWRfZGlmZmVyZW5jZSddOiwuMmZ9IikKICAgIG91dC5hcHBlbmQoIiAgYWdp'
        'bmc6ICIgKyAiLCAiLmpvaW4oZiJ7Yn0ge3Y6LC4yZn0iIGZvciBiLCB2IGluIHJbImFnaW5nIl0uaXRlbXMoKSkpCiAgICBmb3IgaXQgaW4gclsicmVjb25j'
        'aWxpbmdfaXRlbXMiXToKICAgICAgICBvdXQuYXBwZW5kKGYiICAgIHtpdFsnZGF0ZSddfSB7aXRbJ2Ftb3VudCddOj4xMiwuMmZ9ICB7aXRbJ3JlZiddIG9y'
        'ICctJzo8OX0ge2l0WydkZXNjcmlwdGlvbiddWzoyOF06PDI4fSB7aXRbJ3NpZGUnXX07IHtpdFsnYWN0aW9uJ119ICh7aXRbJ2FnZV9kYXlzJ119ZCkiKQog'
        'ICAgb3V0ICs9IFtmIiAgW3tmWydzZXZlcml0eSddfV0ge2ZbJ2lkJ119OiB7ZlsnbWVzc2FnZSddfSIgZm9yIGYgaW4gclsiZmluZGluZ3MiXV0KICAgIG91'
        'dC5hcHBlbmQoZiIgIHByZXBhcmVyOiB7clsncHJlcGFyZXInXSBvciAnLSd9ICAgcmV2aWV3ZXI6IHtyWydyZXZpZXdlciddIG9yICctJ30iKQogICAgcmV0'
        'dXJuICJcbiIuam9pbihvdXQpCgoKZGVmIG1haW4oKToKICAgIHAgPSBhcmdwYXJzZS5Bcmd1bWVudFBhcnNlcihkZXNjcmlwdGlvbj0iTWF0Y2ggYSBiYW5r'
        'IHN0YXRlbWVudCBvciBzdWItbGVkZ2VyIHRvIHRoZSBHTCwgcHJvdmUgdGhlIHJlY29uY2lsaWF0aW9uLCBhZ2Ugb3BlbiBpdGVtcywgY2hlY2sgcmV2aWV3'
        'LiIpCiAgICBwLmFkZF9hcmd1bWVudCgiLS1nbCIsIGhlbHA9IkdMIGRldGFpbCBDU1YgKGRhdGUsIGFtb3VudCwgcmVmLCBkZXNjcmlwdGlvbikiKQogICAg'
        'cC5hZGRfYXJndW1lbnQoIi0tc291cmNlIiwgaGVscD0iYmFuayBzdGF0ZW1lbnQgb3Igc3ViLWxlZGdlciBDU1YsIHNhbWUgY29sdW1ucyIpCiAgICBwLmFk'
        'ZF9hcmd1bWVudCgiLS1zb3VyY2UtbGFiZWwiLCBkZWZhdWx0PSJiYW5rIiwgaGVscD0ibmFtZSBmb3IgdGhlIHNvdXJjZSBzaWRlIChkZWZhdWx0IGJhbmsp'
        'IikKICAgIHAuYWRkX2FyZ3VtZW50KCItLWdsLWJhbGFuY2UiLCB0eXBlPWZsb2F0LCBoZWxwPSJHTCBlbmRpbmcgYmFsYW5jZSIpCiAgICBwLmFkZF9hcmd1'
        'bWVudCgiLS1zb3VyY2UtYmFsYW5jZSIsIHR5cGU9ZmxvYXQsIGhlbHA9InN0YXRlbWVudCBvciBzdWItbGVkZ2VyIGVuZGluZyBiYWxhbmNlIikKICAgIHAu'
        'YWRkX2FyZ3VtZW50KCItLWFzLW9mIiwgaGVscD0icGVyaW9kLWVuZCBkYXRlIFlZWVktTU0tREQgKGRlZmF1bHQgdG9kYXkpIikKICAgIHAuYWRkX2FyZ3Vt'
        'ZW50KCItLWRhdGUtd2luZG93IiwgdHlwZT1pbnQsIGRlZmF1bHQ9NSwgaGVscD0iZGF5cyBhbGxvd2VkIGJldHdlZW4gbWF0Y2hlZCBkYXRlcyAoZGVmYXVs'
        'dCA1KSIpCiAgICBwLmFkZF9hcmd1bWVudCgiLS10b2xlcmFuY2UiLCB0eXBlPWZsb2F0LCBkZWZhdWx0PTAuMDA1LCBoZWxwPSJ1bmV4cGxhaW5lZCBkaWZm'
        'ZXJlbmNlIHRvbGVyYXRlZCAoZGVmYXVsdCAwLjAwNSkiKQogICAgcC5hZGRfYXJndW1lbnQoIi0tZXNjYWxhdGUtZGF5cyIsIHR5cGU9aW50LCBkZWZhdWx0'
        'PTYwLCBoZWxwPSJwb2xpY3k6IGFnZSB0aGF0IHRyaWdnZXJzIGVzY2FsYXRpb24gKGRlZmF1bHQgNjApIikKICAgIHAuYWRkX2FyZ3VtZW50KCItLXN0YWxl'
        'LWRheXMiLCB0eXBlPWludCwgZGVmYXVsdD05MCwgaGVscD0icG9saWN5OiBhZ2UgdGhhdCBibG9ja3Mgc2lnbi1vZmYgKGRlZmF1bHQgOTApIikKICAgIHAu'
        'YWRkX2FyZ3VtZW50KCItLXByZXBhcmVyIiwgZGVmYXVsdD0iIiwgaGVscD0id2hvIHByZXBhcmVkIHRoZSByZWNvbmNpbGlhdGlvbiIpCiAgICBwLmFkZF9h'
        'cmd1bWVudCgiLS1yZXZpZXdlciIsIGRlZmF1bHQ9IiIsIGhlbHA9IndobyByZXZpZXdlZCBpdCAobXVzdCBkaWZmZXIgZnJvbSBwcmVwYXJlcikiKQogICAg'
        'cC5hZGRfYXJndW1lbnQoIi0tc2FtcGxlIiwgYWN0aW9uPSJzdG9yZV90cnVlIiwgaGVscD0icnVuIG9uIGFuIGVtYmVkZGVkIHNhbXBsZSBiYW5rIHJlY29u'
        'Y2lsaWF0aW9uIikKICAgIHAuYWRkX2FyZ3VtZW50KCItLW91dHB1dCIsIGNob2ljZXM9WyJ0ZXh0IiwgImpzb24iXSwgZGVmYXVsdD0idGV4dCIpCiAgICBh'
        'ID0gcC5wYXJzZV9hcmdzKCkKCiAgICBpZiBhLnNhbXBsZToKICAgICAgICBnbCwgc3JjID0gcmVhZF9yb3dzKFNBTVBMRV9HTCwgImdsIiksIHJlYWRfcm93'
        'cyhTQU1QTEVfQkFOSywgImJhbmsiKQogICAgICAgIHMgPSBTQU1QTEVfQVJHUwogICAgICAgIGdsX2JhbCwgc3JjX2JhbCwgYXNfb2YsIHByZXAsIHJldiA9'
        'IHNbImdsX2JhbGFuY2UiXSwgc1sic291cmNlX2JhbGFuY2UiXSwgZHQuZGF0ZS5mcm9taXNvZm9ybWF0KHNbImFzX29mIl0pLCBzWyJwcmVwYXJlciJdLCBz'
        'WyJyZXZpZXdlciJdCiAgICBlbGlmIGEuZ2wgYW5kIGEuc291cmNlOgogICAgICAgIHRyeToKICAgICAgICAgICAgZ2wgPSByZWFkX3Jvd3Mob3BlbihhLmds'
        'LCBlbmNvZGluZz0idXRmLTgtc2lnIikucmVhZCgpLCBhLmdsKQogICAgICAgICAgICBzcmMgPSByZWFkX3Jvd3Mob3BlbihhLnNvdXJjZSwgZW5jb2Rpbmc9'
        'InV0Zi04LXNpZyIpLnJlYWQoKSwgYS5zb3VyY2UpCiAgICAgICAgZXhjZXB0IE9TRXJyb3IgYXMgZXhjOgogICAgICAgICAgICBfZmFpbChmImNhbm5vdCBy'
        'ZWFkIGlucHV0OiB7ZXhjLnN0cmVycm9yfSIpCiAgICAgICAgZ2xfYmFsLCBzcmNfYmFsLCBwcmVwLCByZXYgPSBhLmdsX2JhbGFuY2UsIGEuc291cmNlX2Jh'
        'bGFuY2UsIGEucHJlcGFyZXIsIGEucmV2aWV3ZXIKICAgICAgICB0cnk6CiAgICAgICAgICAgIGFzX29mID0gZHQuZGF0ZS5mcm9taXNvZm9ybWF0KGEuYXNf'
        'b2YpIGlmIGEuYXNfb2YgZWxzZSBkdC5kYXRlLnRvZGF5KCkKICAgICAgICBleGNlcHQgVmFsdWVFcnJvcjoKICAgICAgICAgICAgcC5lcnJvcigiLS1hcy1v'
        'ZiBtdXN0IGJlIFlZWVktTU0tREQiKQogICAgZWxzZToKICAgICAgICBwLmVycm9yKCJnaXZlIC0tZ2wgYW5kIC0tc291cmNlLCBvciAtLXNhbXBsZSIpCiAg'
        'ICByZXBvcnQsIGNvZGUgPSByZWNvbmNpbGUoZ2wsIHNyYywgZ2xfYmFsLCBzcmNfYmFsLCBhc19vZiwgYS5kYXRlX3dpbmRvdywgYS50b2xlcmFuY2UsIGEu'
        'ZXNjYWxhdGVfZGF5cywKICAgICAgICAgICAgICAgICAgICAgICAgICAgICBhLnN0YWxlX2RheXMsIHByZXAsIHJldiwgYS5zb3VyY2VfbGFiZWwpCiAgICBw'
        'cmludChqc29uLmR1bXBzKHJlcG9ydCwgaW5kZW50PTIpIGlmIGEub3V0cHV0ID09ICJqc29uIiBlbHNlIHJlbmRlcihyZXBvcnQpKQogICAgcmV0dXJuIGNv'
        'ZGUKCgppZiBfX25hbWVfXyA9PSAiX19tYWluX18iOgogICAgc3lzLmV4aXQobWFpbigpKQo='),
    'flux_analyzer': ('20fca4a92fc29e5209e9162955374dd32a236342598d214da49737bfb9455081',
        'IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMwoiIiJGbGFnIGV2ZXJ5IG1hdGVyaWFsIGFjY291bnQgZmx1Y3R1YXRpb24gYW5kIHJlZnVzZSBleHBsYW5hdGlvbnMg'
        'dGhhdCBleHBsYWluIG5vdGhpbmcuCgpGbHV4IHJldmlldyBpcyB3aGVyZSBhIGNsb3NlIGVpdGhlciBjYXRjaGVzIHRoZSBtaXNwb3N0aW5nIG9yIHJ1YmJl'
        'ci1zdGFtcHMgaXQuClRoZSBmYWlsdXJlIGlzIHJhcmVseSBtaXNzaW5nIGEgdmFyaWFuY2U7IGl0IGlzIGFjY2VwdGluZyAidGltaW5nIiBvciAiaW4gbGlu'
        'ZQp3aXRoIGV4cGVjdGF0aW9ucyIgYXMgdGhlIHJlYXNvbi4gQXVkaXRpbmcgc3RhbmRhcmRzIG9uIGFuYWx5dGljYWwgcHJvY2VkdXJlcwooUENBT0IgQVMg'
        'MjMwNSkgc2F5IHRoZSB0aHJlc2hvbGQgZm9yIGludmVzdGlnYXRpbmcgYSBkaWZmZXJlbmNlIGlzIGRyaXZlbiBieQptYXRlcmlhbGl0eSwgYW5kIHRoYXQg'
        'bWFuYWdlbWVudCdzIGV4cGxhbmF0aW9uIHNob3VsZCBvcmRpbmFyaWx5IGJlCmNvcnJvYm9yYXRlZCB3aXRoIG90aGVyIGV2aWRlbmNlLiBUaGlzIHNjcmlw'
        'dCBhcHBsaWVzIHRoYXQgdG8gdGhlIGNsb3NlLgoKQW4gYWNjb3VudCBpcyBNQVRFUklBTCB3aGVuIGl0cyBjaGFuZ2UgdmVyc3VzIHRoZSBjb21wYXJpc29u'
        'IGNvbHVtbiBwYXNzZXMgdGhlCnRocmVzaG9sZCBydWxlIChib3RoIC0tcGN0IGFuZCAtLWFicyBieSBkZWZhdWx0OyAtLXJ1bGUgb3IgbWFrZXMgZWl0aGVy'
        'IG9uZQplbm91Z2gpLCB3aGVuIGl0IGZsaXBzIHNpZ24sIG9yIHdoZW4gaXQgaXMgbmV3IG9yIGdvbmUgYW5kIGFib3ZlIC0tYWJzLgpUaHJlc2hvbGRzIGFy'
        'ZSB5b3VyIHBvbGljeTsgbm8gc3RhbmRhcmQgcHJlc2NyaWJlcyBhIHBlcmNlbnRhZ2Ugb3IgYW1vdW50LgoKRXZlcnkgbWF0ZXJpYWwgbGluZSBuZWVkcyBh'
        'biBleHBsYW5hdGlvbiwgYW5kIHRoZSBleHBsYW5hdGlvbiBpcyBsaW50ZWQ6CiAgTUlTU0lORyAgICAgIGVtcHR5CiAgQk9JTEVSUExBVEUgIGEgc3RvY2sg'
        'cGhyYXNlICgidGltaW5nIiwgIm4vYSIsICJpbiBsaW5lIHdpdGggZXhwZWN0YXRpb25zIiwKICAgICAgICAgICAgICAgImJ1c2luZXNzIGFzIHVzdWFsIiwg'
        'InZhcmlvdXMiLCAibm9ybWFsIGZsdWN0dWF0aW9uIikgd2l0aCBubyBudW1iZXIKICBOT19EUklWRVIgICAgbm8gcXVhbnRpZmllZCBkcml2ZXIgKG5vIGZp'
        'Z3VyZSBhdCBhbGwpIC0gc2F5cyB0aGF0IGl0IG1vdmVkLCBub3Qgd2h5CiAgTk9fRVZJREVOQ0UgIGV4cGxhbmF0aW9uIHByZXNlbnQgYnV0IG5vIGV2aWRl'
        'bmNlIHJlZmVyZW5jZSAoYSBzaWduLW9mZiBhbG9uZSBpcwogICAgICAgICAgICAgICBub3QgZXZpZGVuY2Ugb2YgcmV2aWV3KSAtIHdhcm5pbmcgb25seQoK'
        'V2l0aCAtLXJldmlld2VyLCBhIG1hdGVyaWFsIGxpbmUgd2hvc2Ugb3duZXIgaXMgdGhlIHJldmlld2VyIGlzIFNFTEZfUkVWSUVXIGFuZApibG9ja3M6IG5v'
        'Ym9keSByZXZpZXdzIHRoZWlyIG93biBleHBsYW5hdGlvbi4gTmFtZSBhIHNlY29uZCByZXZpZXdlciBmb3IgdGhvc2UgbGluZXMuCgpDU1YgY29sdW1ucyAo'
        'aGVhZGVyIHJvdyByZXF1aXJlZCk6IGFjY291bnQsIG5hbWUsIGN1cnJlbnQsIHByaW9yLCBhbmQgb3B0aW9uYWxseQpidWRnZXQsIGV4cGxhbmF0aW9uLCBl'
        'dmlkZW5jZSwgb3duZXIuIC0tY29tcGFyZSBidWRnZXQgdXNlcyB0aGUgYnVkZ2V0IGNvbHVtbi4KCkRldGVybWluaXN0aWMsIHN0ZGxpYiBvbmx5LCBubyBu'
        'ZXR3b3JrLgoKRXhpdCBjb2RlczoKICAgIDAgIENPTVBMRVRFIC0gZXZlcnkgbWF0ZXJpYWwgbGluZSBoYXMgYSBxdWFudGlmaWVkLCBldmlkZW5jZWQgZXhw'
        'bGFuYXRpb24KICAgIDIgIE5FRURTX0VWSURFTkNFIC0gZXhwbGFuYXRpb25zIGFyZSBhZGVxdWF0ZSBidXQgc29tZSBsYWNrIGV2aWRlbmNlIHJlZmVyZW5j'
        'ZXMKICAgIDMgIGludmFsaWQgaW5wdXQKICAgIDQgIElOQ09NUExFVEUgLSBtYXRlcmlhbCBsaW5lcyB3aXRoIG1pc3NpbmcsIGJvaWxlcnBsYXRlIG9yIHVu'
        'cXVhbnRpZmllZCBleHBsYW5hdGlvbnMsCiAgICAgICAgICAgICAgICAgICAgb3IgbGluZXMgdGhlIHJldmlld2VyIG93bnMKIiIiCgppbXBvcnQgYXJncGFy'
        'c2UKaW1wb3J0IGNzdgppbXBvcnQgaW8KaW1wb3J0IGpzb24KaW1wb3J0IHJlCmltcG9ydCBzeXMKCkJPSUxFUlBMQVRFID0gcmUuY29tcGlsZShyIl5ccyoo'
        'dGltaW5nKCBkaWZmZXJlbmNlKT98bi8/YXxub25lfHRiZHxzZWUgKGFib3ZlfGJlbG93fHByaW9yKXxpbiBsaW5lIHdpdGggKGV4cGVjdGF0aW9uc3xidWRn'
        'ZXR8cGxhbikiCiAgICAgICAgICAgICAgICAgICAgICAgICByInxidXNpbmVzcyBhcyB1c3VhbHxiYXV8dmFyaW91c3xtaXNjKGVsbGFuZW91cyk/fG5vcm1h'
        'bCAoZmx1Y3R1YXRpb258YWN0aXZpdHl8Y291cnNlKXxpbW1hdGVyaWFsIgogICAgICAgICAgICAgICAgICAgICAgICAgciJ8YXMgZXhwZWN0ZWR8bm8gKGlz'
        'c3VlfGNvbmNlcm4pcz98b2t8ZmluZXxyZXZpZXdlZClcVyokIiwgcmUuSSkKSEFTX05VTUJFUiA9IHJlLmNvbXBpbGUociJcZCIpCgpTQU1QTEVfQ1NWID0g'
        'IiIiYWNjb3VudCxuYW1lLGN1cnJlbnQscHJpb3IsZXhwbGFuYXRpb24sZXZpZGVuY2Usb3duZXIKNDAwMCxTdWJzY3JpcHRpb24gcmV2ZW51ZSwxMjUwMDAw'
        'LDExMjAwMDAsIk5ldCBuZXcgQVJSIDE0MGsgZnJvbSA2IGVudGVycHJpc2UgZGVhbHMgY2xvc2VkIFNlcDsgY2h1cm4gLTEwayAoMiBTTUIgbG9nb3MpIixD'
        'Uk0gZXhwb3J0IG9jdC1hcnIueGxzeCxTYW0KNTEwMCxIb3N0aW5nIGNvc3RzLDE4MjAwMCwxNDEwMDAsdGltaW5nLCxQcml5YQo2MjAwLENvbnRyYWN0b3Jz'
        'LDY0MDAwLDYxMDAwLCwsRGFuYQo2MzAwLFRyYXZlbCwxODUwMCw5MjAwLCJUd28gb2Zmc2l0ZXMgKEJlcmxpbiA2LjFrLCBMaXNib24gMy40aykgYnVkZ2V0'
        'ZWQgaW4gUTQiLFRFIHJlcG9ydCAxMC8yMDI2LERhbmEKMjEwMCxBY2NydWVkIGxpYWJpbGl0aWVzLC05NjAwMCwtMTUwMDAwLCJSZWxlYXNlZCA2MGsgbGVn'
        'YWwgYWNjcnVhbCBhZnRlciBzZXR0bGVtZW50IHNpZ25lZCAxNCBPY3Q7IG5ldyA2ayBhdWRpdCBmZWUgYWNjcnVhbCIsU2V0dGxlbWVudCBhZ3JlZW1lbnQs'
        'TGVlCjE1MDAsUHJlcGFpZCBleHBlbnNlcywtNDAwMCwyMjAwMCxSZWNsYXNzIGVycm9yIHN1c3BlY3RlZCwsTGVlCjY5MDAsQmFuayBjaGFyZ2VzLDI0MDAs'
        'MTEwMCwiSGlnaGVyIGNoYXJnZXMiLCxTYW0KIiIiCgoKZGVmIF9mYWlsKG1lc3NhZ2UpOgogICAgcHJpbnQoZiJlcnJvcjoge21lc3NhZ2V9IiwgZmlsZT1z'
        'eXMuc3RkZXJyKQogICAgcmFpc2UgU3lzdGVtRXhpdCgzKQoKCmRlZiBudW0ocmF3LCB3aGVyZSk6CiAgICBzID0gc3RyKHJhdykuc3RyaXAoKS5yZXBsYWNl'
        'KCIsIiwgIiIpCiAgICBuZWcgPSBzLnN0YXJ0c3dpdGgoIigiKSBhbmQgcy5lbmRzd2l0aCgiKSIpCiAgICBzID0gcy5zdHJpcCgiKCkiKSBvciAiMCIKICAg'
        'IHRyeToKICAgICAgICB2ID0gZmxvYXQocykKICAgIGV4Y2VwdCBWYWx1ZUVycm9yOgogICAgICAgIF9mYWlsKGYie3doZXJlfTogbm90IGEgbnVtYmVyICh7'
        'cmF3IXJ9KSIpCiAgICByZXR1cm4gLXYgaWYgbmVnIGVsc2UgdgoKCmRlZiBsaW50X2V4cGxhbmF0aW9uKHRleHQsIGV2aWRlbmNlKToKICAgIHQgPSAodGV4'
        'dCBvciAiIikuc3RyaXAoKQogICAgaWYgbm90IHQ6CiAgICAgICAgcmV0dXJuICJNSVNTSU5HIgogICAgaWYgQk9JTEVSUExBVEUubWF0Y2godCk6CiAgICAg'
        'ICAgcmV0dXJuICJCT0lMRVJQTEFURSIKICAgIGlmIG5vdCBIQVNfTlVNQkVSLnNlYXJjaCh0KToKICAgICAgICByZXR1cm4gIk5PX0RSSVZFUiIKICAgIGlm'
        'IG5vdCAoZXZpZGVuY2Ugb3IgIiIpLnN0cmlwKCk6CiAgICAgICAgcmV0dXJuICJOT19FVklERU5DRSIKICAgIHJldHVybiAiT0siCgoKZGVmIGFuYWx5c2Uo'
        'dGV4dCwgcGN0LCBhYnNfdGhyLCBydWxlLCBjb21wYXJlLCByZXZpZXdlcj1Ob25lKToKICAgIHJlYWRlciA9IGNzdi5EaWN0UmVhZGVyKGlvLlN0cmluZ0lP'
        'KHRleHQpKQogICAgY29scyA9IHtjLnN0cmlwKCkubG93ZXIoKSBmb3IgYyBpbiAocmVhZGVyLmZpZWxkbmFtZXMgb3IgW10pfQogICAgbmVlZCA9IHsiYWNj'
        'b3VudCIsICJjdXJyZW50IiwgY29tcGFyZX0KICAgIGlmIG5vdCBuZWVkIDw9IGNvbHM6CiAgICAgICAgX2ZhaWwoZiJDU1YgbmVlZHMgY29sdW1ucyB7c29y'
        'dGVkKG5lZWQpfTsgaGFzIHtzb3J0ZWQoY29scyl9IikKICAgIGxpbmVzID0gW10KICAgIGZvciBuLCByYXcgaW4gZW51bWVyYXRlKHJlYWRlciwgMik6CiAg'
        'ICAgICAgciA9IHtrLnN0cmlwKCkubG93ZXIoKTogKHYgb3IgIiIpLnN0cmlwKCkgZm9yIGssIHYgaW4gcmF3Lml0ZW1zKCkgaWYga30KICAgICAgICBjdXIs'
        'IGJhc2UgPSBudW0oclsiY3VycmVudCJdLCBmImxpbmUge259IGN1cnJlbnQiKSwgbnVtKHJbY29tcGFyZV0sIGYibGluZSB7bn0ge2NvbXBhcmV9IikKICAg'
        'ICAgICBkZWx0YSA9IGN1ciAtIGJhc2UKICAgICAgICByZWwgPSBhYnMoZGVsdGEpIC8gYWJzKGJhc2UpIGlmIGJhc2UgZWxzZSBOb25lCiAgICAgICAgcmVh'
        'c29ucyA9IFtdCiAgICAgICAgb3Zlcl9hYnMgPSBhYnMoZGVsdGEpID49IGFic190aHIKICAgICAgICBvdmVyX3BjdCA9IHJlbCBpcyBOb25lIG9yIHJlbCAq'
        'IDEwMCA+PSBwY3QKICAgICAgICBpZiAob3Zlcl9hYnMgYW5kIG92ZXJfcGN0KSBpZiBydWxlID09ICJhbmQiIGVsc2UgKG92ZXJfYWJzIG9yIG92ZXJfcGN0'
        'IGFuZCBhYnMoZGVsdGEpID4gMCk6CiAgICAgICAgICAgIHJlYXNvbnMuYXBwZW5kKGYie2RlbHRhOissLjBmfSAoeyduZXcnIGlmIHJlbCBpcyBOb25lIGVs'
        'c2UgZm9ybWF0KGRlbHRhIC8gYWJzKGJhc2UpLCAnKy4wJScpfSkiKQogICAgICAgIGlmIGJhc2UgYW5kIGN1ciBhbmQgKGJhc2UgPiAwKSAhPSAoY3VyID4g'
        'MCk6CiAgICAgICAgICAgIHJlYXNvbnMuYXBwZW5kKCJzaWduIGZsaXAiKQogICAgICAgIGlmIChiYXNlID09IDApICE9IChjdXIgPT0gMCkgYW5kIGFicyhk'
        'ZWx0YSkgPj0gYWJzX3RociBhbmQgInNpZ24gZmxpcCIgbm90IGluIHJlYXNvbnMgYW5kIG5vdCByZWFzb25zOgogICAgICAgICAgICByZWFzb25zLmFwcGVu'
        'ZCgibmV3IG9yIGNsb3NlZCBiYWxhbmNlIikKICAgICAgICBtYXRlcmlhbCA9IGJvb2wocmVhc29ucykKICAgICAgICBzdGF0dXMgPSBsaW50X2V4cGxhbmF0'
        'aW9uKHIuZ2V0KCJleHBsYW5hdGlvbiIpLCByLmdldCgiZXZpZGVuY2UiKSkgaWYgbWF0ZXJpYWwgZWxzZSAiTk9UX01BVEVSSUFMIgogICAgICAgIGxpbmVz'
        'LmFwcGVuZCh7ImFjY291bnQiOiByWyJhY2NvdW50Il0sICJuYW1lIjogci5nZXQoIm5hbWUiLCAiIiksICJjdXJyZW50IjogY3VyLCBjb21wYXJlOiBiYXNl'
        'LAogICAgICAgICAgICAgICAgICAgICAgImRlbHRhIjogcm91bmQoZGVsdGEsIDIpLCAicGN0IjogTm9uZSBpZiByZWwgaXMgTm9uZSBlbHNlIHJvdW5kKGRl'
        'bHRhIC8gYWJzKGJhc2UpICogMTAwLCAxKSwKICAgICAgICAgICAgICAgICAgICAgICJtYXRlcmlhbCI6IG1hdGVyaWFsLCAid2h5X21hdGVyaWFsIjogcmVh'
        'c29ucywgImV4cGxhbmF0aW9uX3N0YXR1cyI6IHN0YXR1cywKICAgICAgICAgICAgICAgICAgICAgICJvd25lciI6IHIuZ2V0KCJvd25lciIsICIiKSwgImV4'
        'cGxhbmF0aW9uIjogci5nZXQoImV4cGxhbmF0aW9uIiwgIiIpfSkKICAgIGlmIG5vdCBsaW5lczoKICAgICAgICBfZmFpbCgibm8gYWNjb3VudCByb3dzIikK'
        'ICAgIG1hdGVyaWFsID0gW2wgZm9yIGwgaW4gbGluZXMgaWYgbFsibWF0ZXJpYWwiXV0KICAgIGZhaWxpbmcgPSBbbCBmb3IgbCBpbiBtYXRlcmlhbCBpZiBs'
        'WyJleHBsYW5hdGlvbl9zdGF0dXMiXSBpbiAoIk1JU1NJTkciLCAiQk9JTEVSUExBVEUiLCAiTk9fRFJJVkVSIildCiAgICB1bmV2aWRlbmNlZCA9IFtsIGZv'
        'ciBsIGluIG1hdGVyaWFsIGlmIGxbImV4cGxhbmF0aW9uX3N0YXR1cyJdID09ICJOT19FVklERU5DRSJdCiAgICBzZWxmX3JldmlldyA9IFtsWyJhY2NvdW50'
        'Il0gZm9yIGwgaW4gbWF0ZXJpYWwKICAgICAgICAgICAgICAgICAgIGlmIHJldmlld2VyIGFuZCBsWyJvd25lciJdLnN0cmlwKCkubG93ZXIoKSA9PSByZXZp'
        'ZXdlci5zdHJpcCgpLmxvd2VyKCldCiAgICB2ZXJkaWN0LCBjb2RlID0gKCJJTkNPTVBMRVRFIiwgNCkgaWYgZmFpbGluZyBvciBzZWxmX3JldmlldyBlbHNl'
        'ICgoIk5FRURTX0VWSURFTkNFIiwgMikgaWYgdW5ldmlkZW5jZWQgZWxzZSAoIkNPTVBMRVRFIiwgMCkpCiAgICByZXR1cm4geyJ2ZXJkaWN0IjogdmVyZGlj'
        'dCwgImNvbXBhcmUiOiBjb21wYXJlLCAidGhyZXNob2xkIjogeyJwY3QiOiBwY3QsICJhYnMiOiBhYnNfdGhyLCAicnVsZSI6IHJ1bGV9LAogICAgICAgICAg'
        'ICAiYWNjb3VudHMiOiBsZW4obGluZXMpLCAibWF0ZXJpYWwiOiBsZW4obWF0ZXJpYWwpLCAiZmFpbGluZyI6IGxlbihmYWlsaW5nKSwgInVuZXZpZGVuY2Vk'
        'IjogbGVuKHVuZXZpZGVuY2VkKSwKICAgICAgICAgICAgInJldmlld2VyIjogcmV2aWV3ZXIsICJzZWxmX3JldmlldyI6IHNlbGZfcmV2aWV3LAogICAgICAg'
        'ICAgICAibWF0ZXJpYWxfbGluZXMiOiBzb3J0ZWQobWF0ZXJpYWwsIGtleT1sYW1iZGEgbDogLWFicyhsWyJkZWx0YSJdKSksCiAgICAgICAgICAgICJub3Rf'
        'bWF0ZXJpYWwiOiBbbFsiYWNjb3VudCJdIGZvciBsIGluIGxpbmVzIGlmIG5vdCBsWyJtYXRlcmlhbCJdXX0sIGNvZGUKCgpkZWYgcmVuZGVyKHIpOgogICAg'
        'dCA9IHJbInRocmVzaG9sZCJdCiAgICBvdXQgPSBbZiJGbHV4IHJldmlldyB2cyB7clsnY29tcGFyZSddfToge3JbJ3ZlcmRpY3QnXX0iLAogICAgICAgICAg'
        'IGYiICB0aHJlc2hvbGQ6ID49IHt0WydwY3QnXX0lIHt0WydydWxlJ10udXBwZXIoKX0gPj0ge3RbJ2FicyddOiwuMGZ9ICh5b3VyIHBvbGljeSk7ICIKICAg'
        'ICAgICAgICBmIntyWydtYXRlcmlhbCddfSBvZiB7clsnYWNjb3VudHMnXX0gYWNjb3VudHMgbWF0ZXJpYWwsIHtyWydmYWlsaW5nJ119IGZhaWxpbmcsIHty'
        'Wyd1bmV2aWRlbmNlZCddfSB3aXRob3V0IGV2aWRlbmNlIl0KICAgIGZvciBsIGluIHJbIm1hdGVyaWFsX2xpbmVzIl06CiAgICAgICAgbWFyayA9ICJvayAi'
        'IGlmIGxbImV4cGxhbmF0aW9uX3N0YXR1cyJdID09ICJPSyIgZWxzZSAiISEgIgogICAgICAgIG91dC5hcHBlbmQoZiIgIHttYXJrfXtsWydhY2NvdW50J106'
        'PDZ9IHtsWyduYW1lJ11bOjI0XTo8MjR9IHsnLCAnLmpvaW4obFsnd2h5X21hdGVyaWFsJ10pOjwyMn0gIgogICAgICAgICAgICAgICAgICAgZiJ7bFsnZXhw'
        'bGFuYXRpb25fc3RhdHVzJ106PDEyfSBvd25lciB7bFsnb3duZXInXSBvciAnLSd9IikKICAgIGlmIHJbInNlbGZfcmV2aWV3Il06CiAgICAgICAgb3V0LmFw'
        'cGVuZChmIiAgISEge3JbJ3Jldmlld2VyJ119IG93bnMgeycsICcuam9pbihyWydzZWxmX3JldmlldyddKX0gYW5kIGNhbm5vdCByZXZpZXcgdGhlbTsgbmFt'
        'ZSBhIHNlY29uZCByZXZpZXdlci4iKQogICAgaWYgclsiZmFpbGluZyJdOgogICAgICAgIG91dC5hcHBlbmQoIiAgRXZlcnkgJyEhJyBsaW5lIG5lZWRzIGEg'
        'cXVhbnRpZmllZCBkcml2ZXIgKHdoYXQgbW92ZWQsIGJ5IGhvdyBtdWNoLCB3aHkpIGJlZm9yZSB0aGUgY2xvc2UgaXMgc2lnbmVkLiIpCiAgICByZXR1cm4g'
        'IlxuIi5qb2luKG91dCkKCgpkZWYgbWFpbigpOgogICAgcCA9IGFyZ3BhcnNlLkFyZ3VtZW50UGFyc2VyKGRlc2NyaXB0aW9uPSJGbHV4IGFuYWx5c2lzOiBm'
        'bGFnIG1hdGVyaWFsIGFjY291bnQgY2hhbmdlcyBhbmQgbGludCB0aGVpciBleHBsYW5hdGlvbnMuIikKICAgIHAuYWRkX2FyZ3VtZW50KCItLWlucHV0Iiwg'
        'aGVscD0idHJpYWwgYmFsYW5jZSBjb21wYXJpc29uIENTViAoYWNjb3VudCwgbmFtZSwgY3VycmVudCwgcHJpb3JbLCBidWRnZXQsIGV4cGxhbmF0aW9uLCBl'
        'dmlkZW5jZSwgb3duZXJdKSIpCiAgICBwLmFkZF9hcmd1bWVudCgiLS1wY3QiLCB0eXBlPWZsb2F0LCBkZWZhdWx0PTEwLjAsIGhlbHA9InBlcmNlbnRhZ2Ug'
        'dGhyZXNob2xkIChkZWZhdWx0IDEwOyBwb2xpY3ksIG5vdCBhIHN0YW5kYXJkKSIpCiAgICBwLmFkZF9hcmd1bWVudCgiLS1hYnMiLCBkZXN0PSJhYnNfdGhy'
        'IiwgdHlwZT1mbG9hdCwgZGVmYXVsdD0xMDAwMC4wLCBoZWxwPSJhYnNvbHV0ZSB0aHJlc2hvbGQgKGRlZmF1bHQgMTAwMDA7IHBvbGljeSwgbm90IGEgc3Rh'
        'bmRhcmQpIikKICAgIHAuYWRkX2FyZ3VtZW50KCItLXJ1bGUiLCBjaG9pY2VzPVsiYW5kIiwgIm9yIl0sIGRlZmF1bHQ9ImFuZCIsIGhlbHA9Im1hdGVyaWFs'
        'IHdoZW4gYm90aCB0aHJlc2hvbGRzIHBhc3MgKGFuZCkgb3IgZWl0aGVyIChvcikiKQogICAgcC5hZGRfYXJndW1lbnQoIi0tY29tcGFyZSIsIGNob2ljZXM9'
        'WyJwcmlvciIsICJidWRnZXQiXSwgZGVmYXVsdD0icHJpb3IiLCBoZWxwPSJjb21wYXJpc29uIGNvbHVtbiAoZGVmYXVsdCBwcmlvcikiKQogICAgcC5hZGRf'
        'YXJndW1lbnQoIi0tcmV2aWV3ZXIiLCBoZWxwPSJuYW1lIG9mIHRoZSBmbHV4IHJldmlld2VyOyBtYXRlcmlhbCBsaW5lcyB0aGV5IG93biBibG9jayBhcyBz'
        'ZWxmLXJldmlldyIpCiAgICBwLmFkZF9hcmd1bWVudCgiLS1zYW1wbGUiLCBhY3Rpb249InN0b3JlX3RydWUiLCBoZWxwPSJydW4gb24gYW4gZW1iZWRkZWQg'
        'c2FtcGxlIikKICAgIHAuYWRkX2FyZ3VtZW50KCItLW91dHB1dCIsIGNob2ljZXM9WyJ0ZXh0IiwgImpzb24iXSwgZGVmYXVsdD0idGV4dCIpCiAgICBhID0g'
        'cC5wYXJzZV9hcmdzKCkKICAgIGlmIGEuc2FtcGxlOgogICAgICAgIHRleHQgPSBTQU1QTEVfQ1NWCiAgICBlbGlmIGEuaW5wdXQ6CiAgICAgICAgdHJ5Ogog'
        'ICAgICAgICAgICB0ZXh0ID0gb3BlbihhLmlucHV0LCBlbmNvZGluZz0idXRmLTgtc2lnIikucmVhZCgpCiAgICAgICAgZXhjZXB0IE9TRXJyb3IgYXMgZXhj'
        'OgogICAgICAgICAgICBfZmFpbChmImNhbm5vdCByZWFkIHthLmlucHV0fToge2V4Yy5zdHJlcnJvcn0iKQogICAgZWxzZToKICAgICAgICBwLmVycm9yKCJn'
        'aXZlIC0taW5wdXQsIG9yIC0tc2FtcGxlIikKICAgIHJlcG9ydCwgY29kZSA9IGFuYWx5c2UodGV4dCwgYS5wY3QsIGEuYWJzX3RociwgYS5ydWxlLCBhLmNv'
        'bXBhcmUsIGEucmV2aWV3ZXIpCiAgICBwcmludChqc29uLmR1bXBzKHJlcG9ydCwgaW5kZW50PTIpIGlmIGEub3V0cHV0ID09ICJqc29uIiBlbHNlIHJlbmRl'
        'cihyZXBvcnQpKQogICAgcmV0dXJuIGNvZGUKCgppZiBfX25hbWVfXyA9PSAiX19tYWluX18iOgogICAgc3lzLmV4aXQobWFpbigpKQo='),
}
# VENDOR>>

_LOADED: dict = {}


def vendor(name: str):
    """The original script as a module. Its bytes must have the recorded fingerprint, or nothing runs."""
    if name not in _LOADED:
        sha, packed = VENDOR[name]
        raw = base64.b64decode(packed)
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError(f'the carried copy of {name}.py is not the recorded one')
        module = types.ModuleType('vendor_' + name)
        exec(compile(raw.decode('utf-8'), name + '.py', 'exec'), module.__dict__)   # noqa: S102 - pinned by sha256 above
        _LOADED[name] = module
    return _LOADED[name]


def _call(function, *args):
    """An original function. Its "invalid input" exit (a message on stderr, then SystemExit 3) becomes a ValueError,
    so the room stops with the script's own words."""
    said = io.StringIO()
    try:
        with contextlib.redirect_stderr(said):
            return function(*args)
    except SystemExit:
        raise ValueError('the original script refused its input: ' + (said.getvalue().strip() or 'no message')) from None


def D(value) -> Decimal:
    return Decimal(str(value))


def _total(values) -> float:
    return float(sum((D(v) for v in values), Decimal(0)))


def _summed(items: list, field: str = 'amount', **more) -> dict:
    """The frame of every slice: the items, how many, and their total; "any" says whether there is one at all."""
    return {'any': 'yes' if items else 'no', 'items': items, 'count': len(items), 'total': _total(i[field] for i in items), **more}


# ---- Quest 1: cut the pack -----------------------------------------------------------------------------------------

_HEADING = re.compile(r'^##\s+([A-Za-z][\w-]*)\s*$')
NEEDED = ('period', 'as_of', 'gl_balance', 'bank_balance', 'date_window_days', 'tolerance', 'escalate_days', 'stale_days',
          'flux_pct', 'flux_abs', 'flux_rule', 'flux_compare')
OPTIONAL = {'source_label': 'bank', 'preparer': '', 'reviewer': '', 'flux_reviewer': ''}


def sections(pack: str) -> dict:
    """{name: its non-empty lines, as they stand} for every "## name" part of the pack."""
    found, name = {}, None
    for line in pack.split('\n'):
        line = line.rstrip('\r')
        heading = _HEADING.match(line)
        if heading:
            name = heading.group(1).lower()
            if name in found:
                raise ValueError(f'the pack has two "## {name}" parts')
            found[name] = []
        elif line.startswith('# '):
            name = None
        elif name and line.strip():
            found[name].append(line)
    return found


def cut(pack: str, name: str) -> str:
    lines = sections(pack).get(name)
    if not lines:
        raise ValueError(f'the pack has no "## {name}" part, or it is empty')
    return '\n'.join(lines) + '\n'


def settings(pack: str) -> dict:
    """The stated policy and balances. Thresholds are policy: one that is not stated stops the room; none is assumed."""
    raw = {}
    for line in cut(pack, 'settings').splitlines():
        key, colon, value = line.partition(':')
        if not colon or not key.strip():
            raise ValueError(f'a settings line is not "key: value": {line!r}')
        if key.strip() in raw:
            raise ValueError(f'setting {key.strip()} is stated twice')
        raw[key.strip()] = value.strip()
    missing = [key for key in NEEDED if not raw.get(key)]
    if missing:
        raise ValueError('not stated in the pack (policy is never assumed): ' + ', '.join(missing))
    unknown = sorted(set(raw) - set(NEEDED) - set(OPTIONAL))
    if unknown:
        raise ValueError('unknown settings: ' + ', '.join(unknown))

    def number(key, kind):
        try:
            return kind(raw[key].replace(',', '')) if kind is float else kind(raw[key])
        except ValueError:
            raise ValueError(f'setting {key} is not a number: {raw[key]!r}') from None

    try:
        dt.date.fromisoformat(raw['as_of'])
    except ValueError:
        raise ValueError('as_of must be YYYY-MM-DD') from None
    out = {'period': raw['period'], 'as_of': raw['as_of'],
           'gl_balance': number('gl_balance', float), 'bank_balance': number('bank_balance', float),
           'date_window_days': number('date_window_days', int), 'tolerance': number('tolerance', float),
           'escalate_days': number('escalate_days', int), 'stale_days': number('stale_days', int),
           'flux_pct': number('flux_pct', float), 'flux_abs': number('flux_abs', float),
           'flux_rule': raw['flux_rule'].lower(), 'flux_compare': raw['flux_compare'].lower()}
    for key, default in OPTIONAL.items():
        out[key] = raw.get(key, default) or default
    out['stated'] = [key for key in raw if raw[key]]
    out['stated_values'] = [raw[key] for key in out['stated']]
    out['not_stated'] = [key for key in OPTIONAL if not raw.get(key)]
    return out


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _store(source: bytes, pieces: list, what: str) -> str:
    """The store file the lock json_pieces_match_store reads. Every piece must be in the source byte for byte: one
    that is not stops the room, with its id, so the failure is known here."""
    if not pieces:
        raise ValueError('there is nothing to store')
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('an id is used twice')
    rows = []
    for label, text in pieces:
        if not text or text.encode('utf-8') not in source:
            raise ValueError(f'{label} is not in {what} byte for byte; it cannot be quoted')
        rows.append({'id': label, 'text': text, 'sha256': _sha(text)})
    return json.dumps({'source_sha256': hashlib.sha256(source).hexdigest(), 'pieces': rows}, indent=1) + '\n'


def _data_lines(csv_text: str) -> list:
    """[(line number, line)] of a cut CSV: the header is line 1, as the original scripts count."""
    return [(n, line) for n, line in enumerate(csv_text.splitlines()[1:], 2)]


def lines_store(source: bytes, csv_text: str, letter: str) -> str:
    """One piece per ledger line: id = letter + the line number the original script gives that row."""
    return _store(source, [(f'{letter}{n}', line) for n, line in _data_lines(csv_text)], 'in/close-pack.md')


def _flux_rows(csv_text: str) -> list:
    reader = csv.DictReader(io.StringIO(csv_text))
    return [{(k or '').strip().lower(): (v or '').strip() for k, v in row.items() if k} for row in reader]


def flux_store(source: bytes, flux_csv: str) -> str:
    """One piece per explanation given: id = X + the account. The header line is piece XHEAD, so the store is never empty."""
    pieces = [('XHEAD', flux_csv.splitlines()[0])]
    pieces += [('X' + row['account'], row['explanation']) for row in _flux_rows(flux_csv) if row.get('explanation')]
    return _store(source, pieces, 'in/close-pack.md')


def accounts_store(source: bytes, flux_csv: str) -> str:
    """One piece per account: id = A + its line number, text = "number,name" as it stands at the start of its line."""
    pieces = []
    for n, line in _data_lines(flux_csv):
        fields = next(csv.reader([line]))
        head = next((line[:i] for i, ch in enumerate(line) if ch == ',' and next(csv.reader([line[:i]]), None) == fields[:2]), None)
        if head is None:
            raise ValueError(f'flux line {n} has no account and name')
        pieces.append((f'A{n}', head))
    return _store(source, pieces, 'in/close-pack.md')


def _pieces(store: object) -> dict:
    pieces = store.get('pieces') if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError('the store was not read')
    return {p['id']: p['text'] for p in pieces if isinstance(p, dict) and isinstance(p.get('id'), str) and isinstance(p.get('text'), str)}


def _quoted(texts: list, store: object) -> list:
    """Each text as it stands in the file that was read, with the id of the stored piece that has exactly that text.
    A text that is no stored piece gets an id that is in no store, so the lock refuses it: this room reports what it
    read, the lock judges it. The same text read twice is one pick."""
    known = {}
    for label, text in _pieces(store).items():
        known.setdefault(text, label)
    picks, seen = [], set()
    for text in texts:
        if text in seen:
            continue
        seen.add(text)
        picks.append({'id': known.get(text, f'NOT-IN-STORE-{len(picks) + 1}'), 'text': text})
    return picks


def cut_quoted(gl_csv: str, bank_csv: str) -> dict:
    """The cut ledgers read back, line by line, each under the id its line number gives it."""
    return {'gl_lines': [{'id': f'G{n}', 'text': line} for n, line in _data_lines(gl_csv)],
            'bank_lines': [{'id': f'B{n}', 'text': line} for n, line in _data_lines(bank_csv)], 'read': 'out/gl.csv, out/bank.csv'}


def _gate(wrong: list, **counts) -> dict:
    return {'ok': not wrong, 'wrong': wrong, **counts}


def cut_gate(pack: str, gl_csv: str, bank_csv: str, flux_csv: str, plan_text: str, s: dict) -> dict:
    wrong = []
    for name, text in (('gl', gl_csv), ('bank', bank_csv), ('flux', flux_csv), ('plan', plan_text)):
        if text != cut(pack, name):
            wrong.append(f'out/{name} is not the "## {name}" part of the pack')
        wrong += [f'a line of the {name} part is not in the pack byte for byte' for line in text.splitlines() if line not in pack][:1]
    for name, text, need in (('gl', gl_csv, {'date', 'amount'}), ('bank', bank_csv, {'date', 'amount'}),
                             ('flux', flux_csv, {'account', 'current', s.get('flux_compare', 'prior')})):
        head = {c.strip().lower() for c in next(csv.reader([text.splitlines()[0]]))}
        if not need <= head:
            wrong.append(f'the {name} part lacks columns: ' + ', '.join(sorted(need - head)))
    accounts = [row.get('account', '') for row in _flux_rows(flux_csv)]
    if any(not a for a in accounts) or len(set(accounts)) != len(accounts):
        wrong.append('an account number is empty or used twice in the flux part')
    tasks = []
    try:
        plan = json.loads(plan_text)
        tasks = plan.get('tasks') if isinstance(plan, dict) else None
        if not isinstance(tasks, list) or not tasks:
            wrong.append('the plan part has no tasks')
            tasks = []
    except ValueError:
        wrong.append('the plan part is not JSON')
    return _gate(wrong, gl_rows=len(_data_lines(gl_csv)), bank_rows=len(_data_lines(bank_csv)), accounts=len(accounts), tasks=len(tasks))


# ---- Quest 2: reconcile --------------------------------------------------------------------------------------------

def _vrows(csv_text: str, label: str) -> list:
    rows = _call(vendor('reconciliation_matcher').read_rows, csv_text, label)
    if len(rows) != len(_data_lines(csv_text)):
        raise ValueError(f'{label}: a row spans more than one line; its lines cannot be given ids')
    return rows


def rows(csv_text: str, letter: str, label: str) -> dict:
    """The original read_rows, each row with an id (letter + its line number) and the amount as it was written."""
    cells = list(csv.DictReader(io.StringIO(csv_text)))
    out = []
    for row, raw in zip(_vrows(csv_text, label), cells):
        written = next((v or '').strip() for k, v in raw.items() if k and k.strip().lower() == 'amount')
        out.append({'id': f"{letter}{row['line']}", 'line': row['line'], 'date': row['date'].isoformat(), 'amount': row['amount'],
                    'amount_text': written, 'ref': row['ref'], 'description': row['description'], 'opening': row['opening']})
    return {'rows': out, 'count': len(out), 'total': _total(r['amount'] for r in out)}


def match(gl_csv: str, bank_csv: str, s: dict) -> dict:
    """The original split_opening and match, with ids. Its three passes are one function, so one room calls it."""
    v = vendor('reconciliation_matcher')
    gl_opening, gl = v.split_opening(_vrows(gl_csv, 'gl'))
    bank_opening, bank = v.split_opening(_vrows(bank_csv, s['source_label']))
    pairs, gl_only, bank_only, transposed = v.match(gl, bank, s['date_window_days'])
    gid, bid = (lambda r: f"G{r['line']}"), (lambda r: f"B{r['line']}")
    return {'pairs': [{'gl': gid(g), 'bank': bid(b), 'method': how, 'amount': g['amount']} for g, b, how in pairs],
            'transposed': [{'gl': gid(g), 'bank': bid(b), 'gl_amount': g['amount'], 'bank_amount': b['amount']} for g, b in transposed],
            'gl_only': [gid(r) for r in gl_only], 'bank_only': [bid(r) for r in bank_only],
            'gl_opening': [gid(r) for r in gl_opening], 'bank_opening': [bid(r) for r in bank_opening],
            'date_window_days': s['date_window_days']}


def fates(rows_file: dict, m: dict, side: str) -> dict:
    """What became of every row of one side: matched, transposed, open or an opening balance. A row with no fate, or
    with two, stops the room: nothing is dropped and nothing is counted twice."""
    other = 'bank' if side == 'gl' else 'gl'
    fate: dict = {}

    def put(row_id, what, partner=''):
        if row_id in fate:
            raise ValueError(f'{row_id} has two fates: {fate[row_id][0]} and {what}')
        fate[row_id] = (what, partner)

    for pair in m['pairs']:
        put(pair[side], 'matched by ' + pair['method'], pair[other])
    for pair in m['transposed']:
        put(pair[side], 'transposition', pair[other])
    for row_id in m[side + '_only']:
        put(row_id, 'open')
    for row_id in m[side + '_opening']:
        put(row_id, 'opening balance')
    out = []
    for row in rows_file['rows']:
        if row['id'] not in fate:
            raise ValueError(f"{row['id']} has no fate: it was dropped")
        out.append({'id': row['id'], 'amount': row['amount'], 'fate': fate[row['id']][0], 'with': fate[row['id']][1]})
    stray = sorted(set(fate) - {row['id'] for row in rows_file['rows']})
    if stray:
        raise ValueError('a fate names a row that is not in the ledger: ' + ', '.join(stray))
    return {'rows': out, 'count': len(out), 'open': sum(1 for r in out if r['fate'] == 'open')}


def reconcile(gl_csv: str, bank_csv: str, s: dict) -> dict:
    """The original reconcile(), called once: its report as it stands, with its exit code."""
    v = vendor('reconciliation_matcher')
    report, code = _call(v.reconcile, _vrows(gl_csv, 'gl'), _vrows(bank_csv, s['source_label']), s['gl_balance'], s['bank_balance'],
                         dt.date.fromisoformat(s['as_of']), s['date_window_days'], s['tolerance'], s['escalate_days'],
                         s['stale_days'], s['preparer'], s['reviewer'], s['source_label'])
    return {**report, 'exit_code': code}


def _items(report: dict, m: dict) -> list:
    """The report's reconciling items, each with the id of its ledger row. The original lists GL-only rows, then
    source-only rows, then transpositions, in the order match() returned them."""
    items = report['reconciling_items']
    ids = (m['gl_only'] + m['bank_only'] + [f"{t['gl']}~{t['bank']}" for t in m['transposed']])
    kinds = ['gl_only'] * len(m['gl_only']) + ['bank_only'] * len(m['bank_only']) + ['transposition'] * len(m['transposed'])
    if len(items) != len(ids):
        raise ValueError('the report and the match do not list the same number of open items')
    out = []
    for item, row_id, kind in zip(items, ids, kinds):
        side = item['side']
        is_kind = (side == 'transposition' if kind == 'transposition' else
                   side.startswith('in GL') if kind == 'gl_only' else side.endswith('not in GL'))
        if not is_kind:
            raise ValueError(f'{row_id}: the report calls it "{side}", the match calls it {kind}')
        out.append({'id': row_id, 'kind': kind, **item})
    return out


def matched(m: dict, method: str) -> dict:
    return _summed([{'gl': p['gl'], 'bank': p['bank'], 'amount': p['amount']} for p in m['pairs'] if p['method'] == method], method=method)


def transposed(report: dict, m: dict) -> dict:
    """The transposed pairs. The correcting amount is the original's (source amount minus GL amount)."""
    found = [i for i in _items(report, m) if i['kind'] == 'transposition']
    return _summed([{'id': i['id'], 'gl': t['gl'], 'bank': t['bank'], 'gl_amount': t['gl_amount'], 'bank_amount': t['bank_amount'],
                     'amount': i['amount'], 'date': i['date'], 'age_days': i['age_days'], 'bucket': i['bucket'], 'action': i['action']}
                    for i, t in zip(found, m['transposed'])])


def open_side(report: dict, m: dict, kind: str) -> dict:
    keep = ('id', 'date', 'amount', 'ref', 'description', 'age_days', 'bucket', 'action')
    return _summed([{k: i[k] for k in keep} for i in _items(report, m) if i['kind'] == kind], side=kind)


def aging(report: dict) -> dict:
    buckets = [{'bucket': b, 'amount': report['aging'][b]} for b in BUCKETS]
    return {'buckets': buckets, 'total': _total(b['amount'] for b in buckets)}


def aged(report: dict, m: dict, s: dict) -> dict:
    """Open items older than the stated escalation age; "stale" when older than the stated stale age."""
    found = [{'id': i['id'], 'amount': i['amount'], 'age_days': i['age_days'], 'level': 'stale' if i['age_days'] > s['stale_days'] else 'escalate'}
             for i in _items(report, m) if i['age_days'] > s['escalate_days']]
    return _summed(found, escalate_days=s['escalate_days'], stale_days=s['stale_days'])


def proof(report: dict, m: dict, s: dict) -> dict:
    """The original proof, laid out as three sums a lock can add up again."""
    p = report.get('proof')
    if not p:
        raise ValueError('the original script gave no proof: balances were not supplied')
    items = _items(report, m)
    side = lambda kind: _total(i['amount'] for i in items if i['kind'] == kind)
    return {'source_parts': [{'what': 'bank balance', 'amount': p['source_balance']},
                             {'what': 'items in the GL, not at the bank', 'amount': side('gl_only')}],
            'adjusted_source': p['adjusted_source'],
            'gl_parts': [{'what': 'GL balance', 'amount': p['gl_balance']},
                         {'what': 'items at the bank, not in the GL', 'amount': side('bank_only')},
                         {'what': 'transposition corrections', 'amount': side('transposition')}],
            'adjusted_gl': p['adjusted_gl'],
            'difference_parts': [{'what': 'adjusted bank balance', 'amount': p['adjusted_source']},
                                 {'what': 'less adjusted GL balance', 'amount': -p['adjusted_gl']},
                                 {'what': 'less opening difference', 'amount': -p['opening_difference']}],
            'opening_difference': p['opening_difference'], 'unexplained_difference': p['unexplained_difference'],
            'proves': 'yes' if abs(D(p['unexplained_difference'])) <= D(s['tolerance']) else 'no'}


def rec_findings(report: dict) -> dict:
    found = report['findings']
    return {'any': 'yes' if found else 'no', 'findings': found, 'count': len(found),
            'blockers': sum(1 for f in found if f['severity'] == 'BLOCKER'), 'warnings': sum(1 for f in found if f['severity'] == 'WARN')}


def rec_review(report: dict) -> dict:
    """Who prepared and who reviewed, read from the original's R4 findings."""
    said = [f['message'] for f in report['findings'] if f['id'] == 'R4']
    same = any('same person' in m for m in said)
    no_prep, no_rev = any(m.startswith('no preparer') for m in said), any(m.startswith('not yet reviewed') for m in said)
    status = ('same person' if same else 'no preparer and no reviewer' if no_prep and no_rev else
              'no preparer' if no_prep else 'no reviewer' if no_rev else 'ok')
    return {'segregation': status, 'preparer': report.get('preparer') or '', 'reviewer': report.get('reviewer') or '', 'said': said}


def duplicates(rows_file: dict) -> dict:
    """Rows of one ledger that share date, amount and reference (opening balances aside)."""
    groups: dict = {}
    for row in rows_file['rows']:
        if not row['opening']:
            groups.setdefault((row['date'], row['amount'], row['ref']), []).append(row['id'])
    found = [{'ids': ids, 'date': key[0], 'amount': key[1], 'ref': key[2]} for key, ids in groups.items() if len(ids) > 1]
    return {'any': 'yes' if found else 'no', 'groups': found, 'count': len(found)}


def cash_summary(gl_rows: dict) -> dict:
    """Money in, money out and the net of the GL cash rows (opening balances aside). Cash movement, not profit."""
    moved = [r['amount'] for r in gl_rows['rows'] if not r['opening']]
    receipts, payments = _total(a for a in moved if a > 0), _total(a for a in moved if a < 0)
    return {'parts': [{'what': 'receipts', 'amount': receipts}, {'what': 'payments', 'amount': payments}],
            'receipts': receipts, 'payments': payments, 'net': _total(moved), 'rows': len(moved)}


def _bucket(days: int) -> str:
    return '0-30' if days <= 30 else '31-60' if days <= 60 else '61-90' if days <= 90 else '>90'


def rec_gate(s, gl_rows, bank_rows, m, gl_fates, bank_fates, report, by_ref, by_date, trans, gl_only, bank_only, ages, old, prf, found) -> dict:
    """Quest gate: the parts add up to the whole, recomputed here in Decimal from the ledger rows, not from the
    original's own totals. "ok" says the arithmetic holds; whether the account reconciles is the verdict."""
    wrong = []
    gl = {r['id']: r for r in gl_rows['rows']}
    bank = {r['id']: r for r in bank_rows['rows']}
    for name, ledger, fate_file, only in (('GL', gl, gl_fates, 'gl_only'), ('bank', bank, bank_fates, 'bank_only')):
        side = 'gl' if name == 'GL' else 'bank'
        parts = len(m['pairs']) + len(m['transposed']) + len(m[only]) + len(m[side + '_opening'])
        if parts != len(ledger):
            wrong.append(f'{name}: matched + transposed + open + opening = {parts}, but the ledger has {len(ledger)} rows')
        if [r['id'] for r in fate_file['rows']] != list(ledger):
            wrong.append(f'{name}: the fates do not list every row once')
    if report['matched'] != len(m['pairs']) or by_ref['count'] + by_date['count'] != len(m['pairs']):
        wrong.append('the matched count of the report is not the number of pairs')
    if (report['match_methods'].get('ref+amount'), report['match_methods'].get('amount+date')) != (by_ref['count'], by_date['count']):
        wrong.append('the pairs per method are not those of the report')
    if any(D(gl[p['gl']]['amount']) != D(bank[p['bank']]['amount']) for p in m['pairs']):
        wrong.append('a matched pair has two different amounts')
    open_count = gl_only['count'] + bank_only['count'] + trans['count']
    if len(report['reconciling_items']) != open_count:
        wrong.append('the open items of the report are not GL-only + bank-only + transpositions')
    if [i['id'] for i in gl_only['items']] != m['gl_only'] or [i['id'] for i in bank_only['items']] != m['bank_only']:
        wrong.append('an open item is missing from its list')
    sum_gl_only = sum((D(gl[i]['amount']) for i in m['gl_only']), Decimal(0))
    sum_bank_only = sum((D(bank[i]['amount']) for i in m['bank_only']), Decimal(0))
    sum_trans = sum((D(bank[t['bank']]['amount']) - D(gl[t['gl']]['amount']) for t in m['transposed']), Decimal(0))
    cent = Decimal('0.005')
    for label, mine, theirs in (('GL-only total', sum_gl_only, gl_only['total']), ('bank-only total', sum_bank_only, bank_only['total']),
                                ('transposition total', sum_trans, trans['total']),
                                ('adjusted bank balance', D(s['bank_balance']) + sum_gl_only, prf['adjusted_source']),
                                ('adjusted GL balance', D(s['gl_balance']) + sum_bank_only + sum_trans, prf['adjusted_gl']),
                                ('unexplained difference', D(s['bank_balance']) + sum_gl_only - D(s['gl_balance']) - sum_bank_only - sum_trans
                                 - D(prf['opening_difference']), prf['unexplained_difference']),
                                ('aging total', sum_gl_only + sum_bank_only + sum_trans, ages['total'])):
        if abs(mine - D(theirs)) > cent:
            wrong.append(f'{label}: recomputed {mine:,.2f}, the report says {D(theirs):,.2f}')
    as_of = dt.date.fromisoformat(s['as_of'])
    by_bucket = {b: Decimal(0) for b in BUCKETS}
    dated = ([(i, gl[i]['date'], D(gl[i]['amount'])) for i in m['gl_only']] + [(i, bank[i]['date'], D(bank[i]['amount'])) for i in m['bank_only']]
             + [(f"{t['gl']}~{t['bank']}", gl[t['gl']]['date'], D(bank[t['bank']]['amount']) - D(gl[t['gl']]['amount'])) for t in m['transposed']])
    over = []
    for row_id, date, amount in dated:
        days = (as_of - dt.date.fromisoformat(date)).days
        by_bucket[_bucket(days)] += amount
        if days > s['escalate_days']:
            over.append(row_id)
    for entry in ages['buckets']:
        if abs(by_bucket[entry['bucket']] - D(entry['amount'])) > cent:
            wrong.append(f"aging {entry['bucket']}: recomputed {by_bucket[entry['bucket']]:,.2f}, the report says {D(entry['amount']):,.2f}")
    if sorted(over) != sorted(i['id'] for i in old['items']):
        wrong.append('the aged items are not the open items older than the stated escalation age')
    if old['count'] != sum(1 for f in report['findings'] if f['id'] == 'R2'):
        wrong.append('the aged items are not the R2 findings of the report')
    blocked = any(f['severity'] == 'BLOCKER' for f in report['findings'])
    if blocked != (report['verdict'] in ('UNRECONCILED', 'BLOCKED')) or found['count'] != len(report['findings']):
        wrong.append('the verdict does not follow from the findings')
    if (prf['proves'] == 'no') != any(f['id'] == 'R1' and f['severity'] == 'BLOCKER' for f in report['findings']):
        wrong.append('the proof and finding R1 disagree')
    return _gate(wrong, gl_rows=len(gl), bank_rows=len(bank), pairs=len(m['pairs']), open_items=open_count, aged=old['count'],
                 verdict=report['verdict'])


# ---- Quest 3: flux -------------------------------------------------------------------------------------------------

def variances(flux_csv: str, s: dict) -> dict:
    """Every account's change, by the original analyse() with zero thresholds (so it lists all of them)."""
    compare = s['flux_compare']
    report, _code = _call(vendor('flux_analyzer').analyse, flux_csv, 0.0, 0.0, 'or', compare, None)
    by = {line['account']: line for line in report['material_lines']}
    order = [row['account'] for row in _flux_rows(flux_csv)]
    if len(by) != len(order) or set(by) != set(order):
        raise ValueError('an account number is used twice, or a line was lost')
    lines = [{'account': a, 'name': by[a]['name'], 'current': by[a]['current'], 'base': by[a][compare], 'delta': by[a]['delta'],
              'pct': by[a]['pct']} for a in order]
    current, base = _total(l['current'] for l in lines), _total(l['base'] for l in lines)
    return {'compare': compare, 'lines': lines, 'count': len(lines), 'total_current': current, 'total_base': base,
            'total_delta': _total(l['delta'] for l in lines),
            'parts': [{'what': 'total current', 'amount': current}, {'what': 'less total ' + compare, 'amount': -base}]}


def flux(flux_csv: str, s: dict) -> dict:
    """The original analyse() with the stated thresholds, called once: its report as it stands, with its exit code."""
    report, code = _call(vendor('flux_analyzer').analyse, flux_csv, s['flux_pct'], s['flux_abs'], s['flux_rule'], s['flux_compare'],
                         s['flux_reviewer'] or None)
    return {**report, 'exit_code': code}


def material(report: dict) -> dict:
    return _summed([{'account': l['account'], 'name': l['name'], 'amount': l['delta'], 'pct': l['pct'], 'why_material': l['why_material']}
                    for l in report['material_lines']])


def not_material(report: dict, var: dict) -> dict:
    by = {l['account']: l for l in var['lines']}
    return _summed([{'account': a, 'name': by[a]['name'], 'amount': by[a]['delta'], 'pct': by[a]['pct']} for a in report['not_material']])


def flux_fates(report: dict, var: dict) -> dict:
    """Every account once: material or not. The material ones carry the change the thresholded call gave them."""
    mat = {l['account']: l['delta'] for l in report['material_lines']}
    rest = set(report['not_material'])
    lines = []
    for line in var['lines']:
        a = line['account']
        if (a in mat) == (a in rest):
            raise ValueError(f'account {a} is ' + ('both material and not material' if a in mat else 'in neither list: it was dropped'))
        lines.append({'account': a, 'delta': mat[a] if a in mat else line['delta'], 'fate': 'material' if a in mat else 'not material'})
    return {'lines': lines, 'count': len(lines), 'material': len(mat)}


def lint(report: dict) -> dict:
    lines = [{'account': l['account'], 'status': l['explanation_status']} for l in report['material_lines']]
    return {'lines': lines, 'count': len(lines), 'failing': sum(1 for l in lines if l['status'] in SCRIPT_FAILS),
            'unevidenced': sum(1 for l in lines if l['status'] == 'NO_EVIDENCE'), 'ok': sum(1 for l in lines if l['status'] == 'OK')}


def self_review(report: dict) -> dict:
    return {'any': 'yes' if report['self_review'] else 'no', 'accounts': report['self_review'], 'reviewer': report.get('reviewer') or ''}


def _asked_lines(report: dict) -> list:
    return [l for l in report['material_lines'] if l['explanation_status'] in ASKED]


def flux_slot(number: int, report: dict, store: object) -> str:
    """The kit of ONE explanation room: the account, its change and the explanation as stored. No such line (or the
    original lint already refused it): EMPTY-SLOT and the answer, so no model is asked."""
    asked = _asked_lines(report)
    if number > len(asked):
        return f'{EMPTY_SLOT}\n{EMPTY_EXPLAINS}\n'
    line = asked[number - 1]
    return (f"Account: {line['account']} {line['name']}\nChange: {'; '.join(line['why_material'])}\n"
            f"Explanation: {_pieces(store)['X' + line['account']]}\n")


def _after(marker: str, text: str) -> list:
    return [line[len(marker):] for line in text.split('\n') if line.startswith(marker)]


def flux_slots_quoted(slots: list, store: object) -> dict:
    empty = [slot.startswith(EMPTY_SLOT + '\n') for slot in slots]
    picks = _quoted([t for slot, none in zip(slots, empty) if not none for t in _after('Explanation: ', slot)[:1]], store)
    return {'picks': picks, 'quotes': len(picks), 'empty_slots': sum(empty)}


def _said(answer: object, key: str) -> str:
    value = answer.get(key) if isinstance(answer, dict) else None
    return value.strip().lower() if isinstance(value, str) else ''


def flux_collect(report: dict, answers: list) -> dict:
    """One final word per material account. A refusal of the original lint stands whatever a model said; a model can
    only doubt what the lint let through, never pass what it refused. Anything not asked is "not reviewed"."""
    asked = [l['account'] for l in _asked_lines(report)]
    lines = []
    for line in report['material_lines']:
        status, account = line['explanation_status'], line['account']
        if status in SCRIPT_FAILS:
            review, final = 'not asked', 'refused'
        elif asked.index(account) >= FLUX_SLOTS:
            review, final = 'not asked', 'not reviewed'
        else:
            said = _said(answers[asked.index(account)], 'explanation_is')
            review = said if said in ('specific', 'boilerplate') else 'unknown'
            final = ('acceptable' if status == 'OK' else 'needs evidence') if review == 'specific' else 'doubted'
        lines.append({'account': account, 'script_status': status, 'review': review, 'final': final})
    count = lambda word: sum(1 for l in lines if l['final'] == word)
    return {'lines': lines, 'count': len(lines), 'asked': min(len(asked), FLUX_SLOTS), 'empty_slots': max(FLUX_SLOTS - len(asked), 0),
            'not_asked': asked[FLUX_SLOTS:], 'acceptable': count('acceptable'), 'needs_evidence': count('needs evidence'),
            'refused': count('refused'), 'doubted': count('doubted'), 'not_reviewed': count('not reviewed')}


def _material_again(current: Decimal, base: Decimal, s: dict) -> tuple:
    """(material, at a threshold): the stated rule, recomputed in Decimal, to hold the original's floats against."""
    delta = current - base
    pct, floor = D(s['flux_pct']), D(s['flux_abs'])
    over_abs = abs(delta) >= floor
    over_pct = base == 0 or abs(delta) / abs(base) * 100 >= pct
    by_rule = (over_abs and over_pct) if s['flux_rule'] == 'and' else (over_abs or (over_pct and delta != 0))
    flip = base != 0 and current != 0 and (base > 0) != (current > 0)
    new_or_closed = ((base == 0) != (current == 0)) and over_abs
    edge = abs(delta) == floor or (base != 0 and abs(delta) / abs(base) * 100 == pct)
    return bool(by_rule or flip or new_or_closed), edge


def flux_gate(s, var, report, mat, rest, fate_file, lint_file, own, final) -> dict:
    """Quest gate: every account is material or not, the changes add up, the stated rule gives the same material
    accounts when recomputed in Decimal, and no refusal of the original lint was turned into a pass."""
    wrong, at_threshold = [], []
    cent = Decimal('0.005')
    if mat['count'] + rest['count'] != var['count'] or fate_file['count'] != var['count']:
        wrong.append('material + not material is not the number of accounts')
    if abs(D(mat['total']) + D(rest['total']) - D(var['total_delta'])) > cent * var['count']:
        wrong.append('material change + not material change is not the total change')
    if abs(D(var['total_current']) - D(var['total_base']) - D(var['total_delta'])) > cent * var['count']:
        wrong.append('the sum of the changes is not total current less total ' + var['compare'])
    is_material = {l['account'] for l in report['material_lines']}
    for line in var['lines']:
        current, base = D(line['current']), D(line['base'])
        if abs(current - base - D(line['delta'])) > cent:
            wrong.append(f"account {line['account']}: change is not current less {var['compare']}")
        if base != 0 and line['pct'] is not None and abs((current - base) / abs(base) * 100 - D(line['pct'])) > Decimal('0.051'):
            wrong.append(f"account {line['account']}: the percentage is not the change over {var['compare']}")
        again, edge = _material_again(current, base, s)
        if again != (line['account'] in is_material):
            (at_threshold if edge else wrong).append(
                f"account {line['account']}: the original says {'material' if line['account'] in is_material else 'not material'}, "
                f"the stated rule recomputed says {'material' if again else 'not material'}")
    if (report['material'], report['failing'], report['unevidenced']) != (mat['count'], lint_file['failing'], lint_file['unevidenced']):
        wrong.append('the counts of the report are not those of its parts')
    if own['accounts'] != report['self_review']:
        wrong.append('the self-review list is not the report\'s')
    script = {l['account']: l['explanation_status'] for l in report['material_lines']}
    finals = {l['account']: l for l in final['lines']}
    if set(finals) != set(script):
        wrong.append('a material account has no final word, or a final word has no account')
    for account, line in finals.items():
        if script.get(account) in SCRIPT_FAILS and line['final'] != 'refused':
            wrong.append(f'account {account}: the lint refused its explanation ({script[account]}) and the final word is "{line["final"]}"')
        if script.get(account) == 'NO_EVIDENCE' and line['final'] == 'acceptable':
            wrong.append(f'account {account}: no evidence is named and the final word is "acceptable"')
    failing_verdict = bool(report['failing'] or report['self_review'])
    if failing_verdict != (report['verdict'] == 'INCOMPLETE'):
        wrong.append('the verdict does not follow from the failing lines')
    return _gate(wrong, accounts=var['count'], material=mat['count'], refused=final['refused'], doubted=final['doubted'],
                 not_reviewed=final['not_reviewed'], at_threshold=at_threshold, verdict=report['verdict'])


# ---- Entries: which account a bank line belongs to (marks only) -----------------------------------------------------

def entry_slot(number: int, bank_only: dict, bank_store: object, accounts: object) -> str:
    """The kit of ONE entry room: one bank line that is not in the books, and the accounts as labelled lines."""
    items = bank_only['items']
    if number > len(items):
        return f'{EMPTY_SLOT}\n{EMPTY_ENTRY}\n'
    text = (f"Bank line: {_pieces(bank_store)[items[number - 1]['id']]}\nAccounts:\n"
            + ''.join(f'{label}: {name}\n' for label, name in _pieces(accounts).items()))
    return text if len(text.encode('utf-8')) <= SLOT_BYTES else f'{EMPTY_SLOT}\n{EMPTY_ENTRY}\n'


def entry_slots_quoted(slots: list, bank_store: object, accounts: object) -> dict:
    full = [slot for slot in slots if not slot.startswith(EMPTY_SLOT + '\n')]
    lines = _quoted([t for slot in full for t in _after('Bank line: ', slot)[:1]], bank_store)
    shown = _quoted([m.group(1) for slot in full for m in re.finditer(r'(?m)^A\d+: (.*)$', slot)], accounts)
    return {'bank_lines': lines, 'accounts': shown, 'quotes': len(lines) + len(shown), 'empty_slots': len(slots) - len(full)}


def entry_collect(bank_only: dict, accounts: object, answers: list) -> dict:
    """Every bank-only line with what its room said. A suggestion is a mark for the preparer; nothing is booked."""
    known = _pieces(accounts)
    items, suggested = [], {}
    for n, item in enumerate(bank_only['items']):
        answer = answers[n] if n < ENTRY_SLOTS else None
        said = _said(answer, 'fits') if n < ENTRY_SLOTS else 'not asked'
        picks = answer.get('accounts') if isinstance(answer, dict) and isinstance(answer.get('accounts'), list) else []
        label = next((p for p in picks if isinstance(p, str) and p in known), None) if said == 'yes' else None
        said = 'not asked' if said == 'none' else said if said in ('yes', 'no', 'not asked') else 'unknown'
        if label:
            suggested[label] = known[label]
        items.append({'id': item['id'], 'amount': item['amount'], 'said': said if (said != 'yes' or label) else 'unknown', 'account': label or ''})
    return _summed(items, suggested=[{'id': k, 'text': v} for k, v in suggested.items()],
                   not_asked=[i['id'] for i in items if i['said'] == 'not asked'],
                   without_account=[i['id'] for i in items if not i['account']])


# ---- Quest 4: the close calendar ------------------------------------------------------------------------------------

def plan(plan_text: str) -> dict:
    """The original plan(), called once: its report as it stands, with its exit code."""
    report, code = _call(vendor('close_calendar_planner').plan, json.loads(plan_text))
    return {**report, 'exit_code': code}


def plan_order(plan_text: str) -> dict:
    """The original topo_order(): the tasks in an order in which every task comes after what it waits for."""
    tasks = json.loads(plan_text)['tasks']
    order, _children = _call(vendor('close_calendar_planner').topo_order, tasks)
    by = {t['id']: t for t in tasks}
    return {'tasks': [{'id': i, 'depends_on': list(by[i].get('depends_on', [])), 'position': n} for n, i in enumerate(order, 1)],
            'count': len(order)}


def plan_schedule(report: dict) -> dict:
    return {'rows': report['schedule'], 'count': len(report['schedule']), 'critical': sum(1 for r in report['schedule'] if r['critical'])}


def plan_critical(report: dict, plan_text: str) -> dict:
    by = {t['id']: t for t in json.loads(plan_text)['tasks']}
    path = [{'id': i, 'duration_days': by[i].get('duration_days', 0)} for i in report['critical_path']]
    target = report.get('target_wd')
    return {'path': path, 'total_days': _total(p['duration_days'] for p in path), 'close_wd': report['close_wd'], 'target_wd': target,
            'close_date': report.get('close_date'),
            'on_target': 'no target' if target is None else 'yes' if report['close_wd'] <= target else 'no'}


def plan_finding(report: dict, check: str) -> dict:
    found = [f for f in report['findings'] if f['id'] == check]
    return {'check': check, 'any': 'yes' if found else 'no', 'findings': [f['message'] for f in found], 'count': len(found),
            'severity': found[0]['severity'] if found else ''}


def plan_gate(plan_text: str, report: dict, order: dict, schedule: dict, critical: dict, slices: list) -> dict:
    """Quest gate: the order respects every dependency, the longest chain recomputed here ends where the report says
    the close ends, every task is scheduled once, and the six finding slices are all of the findings."""
    wrong = []
    tasks = json.loads(plan_text)['tasks']
    by = {t['id']: t for t in tasks}
    position = {t['id']: t['position'] for t in order['tasks']}
    if set(position) != set(by):
        wrong.append('the order does not list every task once')
    elif any(position[d] >= position[t['id']] for t in tasks for d in t.get('depends_on', [])):
        wrong.append('a task is ordered before something it waits for')
    else:
        finish: dict = {}
        for task_id in sorted(position, key=position.get):
            start = max((finish[d] for d in by[task_id].get('depends_on', [])), default=Decimal(0))
            finish[task_id] = start + D(by[task_id].get('duration_days', 0))
        end = max(finish.values())
        if abs(end - D(critical['total_days'])) > Decimal('0.000001'):
            wrong.append(f'the longest chain recomputed is {end} days, the critical path adds up to {critical["total_days"]}')
        if max(1, math.ceil(end - Decimal('0.000000001'))) != report['close_wd']:
            wrong.append('the close workday is not the end of the longest chain')
    path = [p['id'] for p in critical['path']]
    if any(a not in by.get(b, {}).get('depends_on', []) for a, b in zip(path, path[1:])):
        wrong.append('the critical path is not a chain of dependencies')
    if sorted(r['id'] for r in schedule['rows']) != sorted(by):
        wrong.append('the schedule does not list every task once')
    if sum(s['count'] for s in slices) != len(report['findings']) or [s['check'] for s in slices] != list(PLAN_CHECKS):
        wrong.append('the six finding slices are not all of the findings')
    blocked = any(f['severity'] == 'BLOCKER' for f in report['findings'])
    if report['verdict'] != ('BLOCKED' if blocked else 'AT_RISK' if report['findings'] else 'ON_TRACK'):
        wrong.append('the verdict does not follow from the findings')
    return _gate(wrong, tasks=len(tasks), findings=len(report['findings']), close_wd=report['close_wd'], verdict=report['verdict'])


# ---- Quest 5: figures, report, receipt ------------------------------------------------------------------------------

def money(value) -> str:
    return f'{D(value):,.2f}'


def signed(value) -> str:
    return f'{D(value):+,.2f}'


class _Lines:
    """Labelled lines: each `LABEL<n>: text`, the label letters saying what kind of line it is."""

    def __init__(self):
        self.out, self.n = [], {}

    def add(self, letters: str, text: str):
        self.n[letters] = self.n.get(letters, 0) + 1
        self.out.append(f'{letters}{self.n[letters]}: {text}')

    def text(self) -> str:
        return '\n'.join(self.out) + '\n'


def figures_rec(s, prf, ages, by_ref, by_date, trans, gl_only, bank_only, old, cash, review, report, dup_gl, dup_bank) -> str:
    """The figures of the reconciliation as labelled lines, each number taken from a script's output."""
    L = _Lines()
    label = s['source_label']
    L.add('RPER', f"Period {s['period']}, as of {s['as_of']}")
    L.add('RBAL', f"GL balance: {money(s['gl_balance'])}")
    L.add('RBAL', f"{label.capitalize()} balance: {money(s['bank_balance'])}")
    L.add('RADJ', f"Adjusted {label} balance ({label} balance plus items in the GL only): {money(prf['adjusted_source'])}")
    L.add('RADJ', f"Adjusted GL balance (GL balance plus items at the {label} only and transposition corrections): {money(prf['adjusted_gl'])}")
    L.add('ROPN', f"Opening difference carried in from the prior period: {money(prf['opening_difference'])}")
    L.add('RUNX', f"Unexplained difference: {money(prf['unexplained_difference'])} (the proof {'closes' if prf['proves'] == 'yes' else 'does NOT close'})")
    L.add('RVER', f"Verdict of the reconciliation script: {report['verdict']} (exit code {report['exit_code']})")
    L.add('RMAT', f"Matched by reference and amount, pairs: {by_ref['count']}")
    L.add('RMAT', f"Matched by amount and date, pairs: {by_date['count']}")
    L.add('RSUM', f"In the GL, not at the {label}, items: {gl_only['count']}, total {money(gl_only['total'])}")
    L.add('RSUM', f"At the {label}, not in the GL, items: {bank_only['count']}, total {money(bank_only['total'])}")
    L.add('RSUM', f"Transposition corrections, items: {trans['count']}, total {money(trans['total'])}")
    for entry in ages['buckets']:
        L.add('RAGE', f"Open items aged {entry['bucket']} days: {money(entry['amount'])}")
    L.add('RCSH', f"GL receipts {money(cash['receipts'])}, payments {money(cash['payments'])}, net movement {money(cash['net'])}")
    L.add('RREV', f"Preparer: {review['preparer'] or 'not named'}; reviewer: {review['reviewer'] or 'not named'}; segregation: {review['segregation']}")
    L.add('RDUP', f"Rows sharing date, amount and reference, groups: {dup_gl['count']} in the GL, {dup_bank['count']} at the {label}")
    level = {i['id']: i['level'] for i in old['items']}
    limits = {'stale': f"STALE: over the {s['stale_days']}-day limit", 'escalate': f"ESCALATE: over {s['escalate_days']} days"}
    for item in gl_only['items'] + bank_only['items']:
        flag = f" | {limits[level[item['id']]]}" if item['id'] in level else ''
        L.add('RI', f"{item['id']} | {'in the GL only' if item in gl_only['items'] else 'at the ' + label + ' only'} | "
                    f"age in days: {item['age_days']}, bucket {item['bucket']} | {item['action']}{flag}")
    for item in trans['items']:
        flag = f" | {limits[level[item['id']]]}" if item['id'] in level else ''
        L.add('RT', f"{item['id']} | transposition | {label} shows {money(item['bank_amount'])}, GL has {money(item['gl_amount'])} | "
                    f"correcting entry {money(item['amount'])} | age in days: {item['age_days']}{flag}")
    for group in dup_gl['groups'] + dup_bank['groups']:
        L.add('RD', f"Possible duplicate rows {', '.join(group['ids'])}: {group['date']}, {money(group['amount'])}")
    for finding in report['findings']:
        L.add('RF', f"[{finding['severity']}] {finding['id']}: {finding['message']}")
    return L.text()


def _pct(value) -> str:
    return 'new' if value is None else f'{D(value):+.1f}%'


def figures_flux(s, var, report, mat, rest, final, own) -> str:
    L = _Lines()
    compare = var['compare']
    L.add('VTOT', f"Accounts compared with {compare}: {var['count']}; total change {signed(var['total_delta'])}")
    L.add('VTHR', f"Materiality rule stated in the pack (policy): change of at least {D(s['flux_pct'])}% {s['flux_rule'].upper()} at least {money(s['flux_abs'])}")
    L.add('VSUM', f"Material accounts: {mat['count']}, total change {signed(mat['total'])}")
    L.add('VSUM', f"Not material accounts: {rest['count']}, total change {signed(rest['total'])}")
    L.add('VVER', f"Verdict of the flux script: {report['verdict']} (exit code {report['exit_code']})")
    word = {l['account']: l for l in final['lines']}
    for line in report['material_lines']:
        after = word[line['account']]
        L.add('VL', f"{line['account']} {line['name']}: current {money(line['current'])}, {compare} {money(line[compare])}, change "
                    f"{signed(line['delta'])} ({_pct(line['pct'])}); material because {'; '.join(line['why_material'])}; "
                    f"explanation {line['explanation_status']}; owner {line['owner'] or 'not named'}; second look: {after['review']}; "
                    f"final: {after['final']}")
    for item in rest['items']:
        L.add('VN', f"{item['account']} {item['name']}: change {signed(item['amount'])} ({_pct(item['pct'])}), not material")
    if own['accounts']:
        L.add('VSR', f"Reviewer {own['reviewer']} owns {', '.join(own['accounts'])} and cannot review them; a second reviewer is needed")
    return L.text()


def figures_plan(report, critical, schedule) -> str:
    L = _Lines()
    L.add('CVER', f"Verdict of the calendar script: {report['verdict']} (exit code {report['exit_code']})")
    target = 'no target stated' if critical['target_wd'] is None else f"target workday {critical['target_wd']}"
    L.add('CEND', f"Close finishes on workday {critical['close_wd']}" + (f" ({critical['close_date']})" if critical['close_date'] else '') + f"; {target}")
    L.add('CPTH', f"Critical path, {D(critical['total_days'])} days: {' -> '.join(p['id'] for p in critical['path'])}")
    for row in schedule['rows']:
        L.add('CT', f"{row['id']} ({row['owner'] or 'NO OWNER'}): workday {row['start_wd']} to {row['finish_wd']}, slack {D(row['slack_days'])} days"
                    + (', critical' if row['critical'] else '') + (f", finishes {row['finish_date']}" if row.get('finish_date') else ''))
    for finding in report['findings']:
        L.add('CF', f"[{finding['severity']}] {finding['id']}: {finding['message']}")
    return L.text()


_NUMBER = re.compile(r'\d[\d,]*(?:\.\d+)?')
_LABELLED = re.compile(r'^([A-Z]{1,4}\d{1,4}): (.*)$')


def _numbers(text: str) -> set:
    found = set()
    for token in _NUMBER.findall(text):
        token = token.replace(',', '').rstrip('.')
        if token:
            found.add(D(token))
    return found


def _numbers_of(value) -> set:
    """Every number a script's output holds: as a value, inside a text, or in a key."""
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float)):
        return {abs(D(value))}
    if isinstance(value, str):
        return _numbers(value)
    if isinstance(value, dict):
        return set().union(*([_numbers(k) for k in value] + [_numbers_of(v) for v in value.values()])) if value else set()
    if isinstance(value, list):
        return set().union(*[_numbers_of(v) for v in value]) if value else set()
    return set()


def figures_check(figures: str, sources: list) -> dict:
    """Every number written in a figure line is a number of the script outputs the line was made from. A figure
    changed by a digit is named here. (That it stands under the right label is by construction, and tested.)"""
    known = set().union(*[_numbers_of(source) for source in sources]) if sources else set()
    wrong, checked, lines = [], 0, 0
    for line in figures.splitlines():
        labelled = _LABELLED.match(line)
        if not labelled:
            wrong.append('a line has no label: ' + line[:60])
            continue
        lines += 1
        for number in sorted(_numbers(labelled.group(2))):
            checked += 1
            if number not in known:
                wrong.append(f'{labelled.group(1)}: {number} is in no script output')
    labels = [m.group(1) for m in map(_LABELLED.match, figures.splitlines()) if m]
    if len(set(labels)) != len(labels):
        wrong.append('a label is used twice')
    return _gate(wrong, lines=lines, numbers_checked=checked)


def figures_join(rec: str, flux_lines: str, plan_lines: str) -> str:
    return rec + flux_lines + plan_lines


def figures_store(figures: bytes) -> str:
    pieces = [m.groups() for m in map(_LABELLED.match, figures.decode('utf-8').splitlines()) if m]
    return _store(figures, pieces, 'out/figures.md')


def open_items(gl_only: dict, bank_only: dict, trans: dict) -> dict:
    """Every open item of the reconciliation in one list. `records` is the same list with a control total, so a later
    room that carries it can be held to it by a lock even when there is no open item."""
    items = ([{'id': i['id'], 'amount': i['amount'], 'side': side} for side, part in (('GL only', gl_only), ('bank only', bank_only), ('transposition', trans))
              for i in part['items']])
    total = _total(i['amount'] for i in items)
    return {'any': 'yes' if items else 'no', 'items': items, 'count': len(items), 'total': total,
            'records': items + [{'id': 'CONTROL-TOTAL', 'amount': total, 'side': 'control'}]}


def known_failures(opened, old, final, plan_report, found, review, entries, own, dup_gl, dup_bank, prf) -> dict:
    """Everything that is open, aged, unexplained, refused, doubted or not reviewed, in one place. Nothing here is a
    judgement of this room: each entry is copied from the room that found it."""
    flux_open = [{'account': l['account'], 'final': l['final'], 'script_status': l['script_status'], 'review': l['review']}
                 for l in final['lines'] if l['final'] != 'acceptable']
    other = []
    if prf['proves'] != 'yes':
        other.append({'kind': 'unexplained difference', 'amount': prf['unexplained_difference']})
    if review['segregation'] != 'ok':
        other.append({'kind': 'reconciliation review', 'detail': review['segregation']})
    other += [{'kind': 'flux self-review', 'detail': a} for a in own['accounts']]
    other += [{'kind': 'possible duplicate rows', 'detail': ', '.join(g['ids'])} for g in dup_gl['groups'] + dup_bank['groups']]
    other += [{'kind': 'explanation not reviewed (no slot)', 'detail': a} for a in final['not_asked']]
    other += [{'kind': 'bank line with no account suggested', 'detail': i} for i in entries['without_account']]
    return {'records': opened['records'], 'open_items': opened['count'], 'open_total': opened['total'],
            'aged': [{'id': i['id'], 'age_days': i['age_days'], 'level': i['level']} for i in old['items']],
            'flux': flux_open, 'reconciliation_findings': found['findings'], 'calendar_findings': plan_report['findings'], 'other': other,
            'count': opened['count'] + len(flux_open) + found['count'] + len(plan_report['findings']) + len(other)}


FINAL_HEADINGS = (('refused', 'Refused: the owner must name the driver, the amount and the evidence'),
                  ('doubted', 'Doubted on a second look: the reviewer must read these'),
                  ('not reviewed', 'Not reviewed: there was no room for a second look'),
                  ('needs evidence', 'Explained, but no evidence is named'),
                  ('acceptable', 'Explained and evidenced'))


def report(figures: str, gl_store, bank_store, flux_store_file, accounts, opened, entries, final, trans) -> str:
    """The close report. Every line that carries a figure, a ledger row or an explanation is pasted from a store as
    `- [id] text`; the headings and notes between them are fixed words with no figure in them."""
    lines = [m.groups() for m in map(_LABELLED.match, figures.splitlines()) if m]
    gl, bank, said, acct = _pieces(gl_store), _pieces(bank_store), _pieces(flux_store_file), _pieces(accounts)
    out = ['# Month-end close report', '', 'Made by scripts. Nothing here is booked, sent or signed.', '']
    paste = lambda label, text: out.append(f'- [{label}] {text}')

    def section(title, *prefixes):
        out.extend(['## ' + title, ''])
        for label, text in lines:
            if label.rstrip('0123456789') in prefixes:
                paste(label, text)
        out.append('')

    def ledger(row_id):
        if row_id in gl:
            paste(row_id, gl[row_id])
        if row_id in bank:
            paste(row_id, bank[row_id])

    section('Reconciliation proof', 'RPER', 'RBAL', 'RADJ', 'ROPN', 'RUNX', 'RVER', 'RREV')
    section('Matched', 'RMAT', 'RSUM', 'RCSH', 'RDUP', 'RD')
    out.extend(['## Open items (every one is listed; none is dropped)', ''])
    suggestion = {i['id']: i for i in entries['items']}
    for label, text in lines:
        if label.rstrip('0123456789') == 'RI':
            row_id = text.split(' | ')[0]
            ledger(row_id)
            paste(label, text)
            hint = suggestion.get(row_id)
            if hint and hint['account']:
                out.append('  Account suggested by a model (a mark; confirm before booking):')
                paste(hint['account'], acct[hint['account']])
            elif hint:
                out.append('  No account suggested: ' + hint['said'] + '.')
    if not opened['count']:
        out.append('None.')
    out.extend(['', '## Corrections (transposed figures)', ''])
    for label, text in lines:
        if label.rstrip('0123456789') == 'RT':
            for row_id in text.split(' | ')[0].split('~'):
                ledger(row_id)
            paste(label, text)
    if not trans['count']:
        out.append('None.')
    out.append('')
    section('Aging of open items', 'RAGE')
    section('Findings of the reconciliation script', 'RF')
    section('Account changes', 'VTOT', 'VTHR', 'VSUM', 'VVER', 'VSR')
    word = {l['account']: l['final'] for l in final['lines']}
    for key, title in FINAL_HEADINGS:
        chosen = [(label, text) for label, text in lines if label.rstrip('0123456789') == 'VL' and word.get(text.split(' ')[0]) == key]
        if chosen:
            out.extend(['### ' + title, ''])
            for label, text in chosen:
                paste(label, text)
                account = text.split(' ')[0]
                if 'X' + account in said:
                    paste('X' + account, said['X' + account])
            out.append('')
    section('Not material', 'VN')
    section('Close calendar', 'CVER', 'CEND', 'CPTH', 'CT')
    section('Findings of the calendar script', 'CF')
    return '\n'.join(out).rstrip('\n') + '\n'


_PASTED = re.compile(r'^- \[([^\]]+)\] (.*)$')


def report_quoted(text: str) -> dict:
    """The report read back: every pasted line with the id it stands under, sorted by the store its id belongs to.
    This room reports what it read; five locks judge it. A line with a digit that is not a pasted line is counted."""
    out = {'figures': [], 'gl_lines': [], 'bank_lines': [], 'explanations': [], 'accounts': []}
    seen, loose = set(), 0
    for line in text.splitlines():
        pasted = _PASTED.match(line)
        if not pasted:
            loose += bool(re.search(r'\d', line))
            continue
        label, quote = pasted.groups()
        if (label, quote) in seen:
            continue
        seen.add((label, quote))
        key = ('gl_lines' if re.fullmatch(r'G\d+', label) else 'bank_lines' if re.fullmatch(r'B\d+', label) else
               'accounts' if re.fullmatch(r'A\d+', label) else 'explanations' if label.startswith('X') else 'figures')
        out[key].append({'id': label, 'text': quote})
    return {**out, 'pasted': len(seen), 'lines_with_digits_not_pasted': loose}


def report_gate(rec: str, flux_lines: str, plan_lines: str, figures: str, text: str, quoted: dict, checks: list, opened: dict, failures: dict) -> dict:
    """Quest gate: the figures file is the three parts, every figure line and every open item is in the report, and
    no figure stands in the report outside a pasted line."""
    wrong = []
    if figures != rec + flux_lines + plan_lines:
        wrong.append('out/figures.md is not the three figure files one after another')
    if not all(isinstance(c, dict) and c.get('ok') is True for c in checks):
        wrong.append('a figures check did not pass')
    pasted = {p['id'] for key in ('figures', 'gl_lines', 'bank_lines', 'explanations', 'accounts') for p in quoted[key]}
    labels = [m.group(1) for m in map(_LABELLED.match, figures.splitlines()) if m]
    missing = [label for label in labels if label not in pasted]
    if missing:
        wrong.append('figure lines missing from the report: ' + ', '.join(missing))
    for item in opened['items']:
        if any(part not in pasted for part in item['id'].split('~')):
            wrong.append(f"open item {item['id']} is not in the report with its ledger line")
    if [r['id'] for r in failures['records']] != [r['id'] for r in opened['records']]:
        wrong.append('the known failures do not carry every open item')
    if quoted['lines_with_digits_not_pasted']:
        wrong.append('a line of the report holds a figure and is not a pasted line')
    if quoted['pasted'] > len(re.findall(r'(?m)^- \[', text)):
        wrong.append('the read-back counted more pasted lines than the report has')
    return _gate(wrong, figure_lines=len(labels), pasted=quoted['pasted'], open_items=opened['count'])


def receipt(cut_check, rec_check, flux_check, plan_check, report_check, failures, opened, rec_report, flux_report, plan_report, final, entries, quoted) -> dict:
    """Level gate. `checks_hold` says the scripts' own sums and quotes hold; `sign_off` says whether the close can be
    signed, computed from the three verdicts and the second look, never declared. Nothing is posted."""
    gates = {'cut': cut_check, 'reconcile': rec_check, 'flux': flux_check, 'calendar': plan_check, 'report': report_check}
    holds = all(isinstance(g, dict) and g.get('ok') is True for g in gates.values())
    blockers = []
    if rec_report['verdict'] in ('UNRECONCILED', 'BLOCKED'):
        blockers.append(f"reconciliation: {rec_report['verdict']}")
    if flux_report['verdict'] == 'INCOMPLETE':
        blockers.append('flux: INCOMPLETE')
    if plan_report['verdict'] == 'BLOCKED':
        blockers.append('calendar: BLOCKED')
    for word, key in (('doubted on a second look', 'doubted'), ('not reviewed', 'not_reviewed'), ('refused', 'refused')):
        if final[key]:
            blockers.append(f'flux explanations {word}: {final[key]}')
    if not holds:
        blockers.append('a check of this level did not hold')
    warnings = (rec_report['verdict'] == 'RECONCILED_WITH_ITEMS' or flux_report['verdict'] == 'NEEDS_EVIDENCE' or plan_report['verdict'] == 'AT_RISK'
                or failures['count'] > 0)
    marks = ([f"account {l['account']}: a model called the explanation {l['review']}" for l in final['lines'] if l['review'] in ('boilerplate', 'unknown')]
             + [f"bank line {i['id']}: a model suggested account {i['account']}" for i in entries['items'] if i['account']]
             + flux_check.get('at_threshold', []))
    sign = 'no' if blockers else 'yes with items' if warnings else 'yes'
    return {'checks_hold': holds, 'sign_off': sign, 'blockers': blockers, 'auto_post': False,
            'verdicts': {'reconciliation': rec_report['verdict'], 'flux': flux_report['verdict'], 'calendar': plan_report['verdict']},
            'records': opened['records'], 'open_items': opened['count'], 'open_total': opened['total'],
            'known_failures': failures['count'], 'marks_for_the_reviewer': marks, 'quotes_held': quoted['pasted'],
            'gates': {name: bool(isinstance(g, dict) and g.get('ok') is True) for name, g in gates.items()},
            'summary': (f"Sign-off: {sign}. Open items: {opened['count']}. Known failures listed: {failures['count']}. "
                        + ('Blocked by: ' + '; '.join(blockers) + '.' if blockers else 'No blocker.'))}


# ---- dispatch -------------------------------------------------------------------------------------------------------

FIGURE_SOURCES = {
    'rec': ('out/settings.json', 'out/proof.json', 'out/aging.json', 'out/matched-ref.json', 'out/matched-date.json', 'out/transposed.json',
            'out/gl-only.json', 'out/bank-only.json', 'out/aged.json', 'out/cash-summary.json', 'out/rec-review.json',
            'out/reconcile-report.json', 'out/duplicates-gl.json', 'out/duplicates-bank.json'),
    'flux': ('out/settings.json', 'out/variances.json', 'out/flux-report.json', 'out/material.json', 'out/not-material.json',
             'out/flux-final.json', 'out/self-review.json'),
    'plan': ('out/plan-report.json', 'out/critical.json', 'out/schedule.json'),
}


def run(station: str, root) -> str:
    """What the room with this station id writes, read from the files under `root` (in/..., out/...)."""
    root = Path(root)

    def t(path: str) -> str:
        return (root / path).read_text(encoding='utf-8')

    def b(path: str) -> bytes:
        return (root / path).read_bytes()

    def j(path: str) -> object:
        try:
            return json.loads(t(path))
        except ValueError:
            return None

    def dump(value: dict) -> str:
        return json.dumps(value, indent=1) + '\n'

    pack = 'in/close-pack.md'
    name = (station or '')[4:] if (station or '').startswith('mec-') else ''
    if name == 'cut-settings':
        return dump(settings(t(pack)))
    if name in ('cut-gl', 'cut-bank', 'cut-flux', 'cut-plan'):
        return cut(t(pack), name[4:])
    if name == 'gl-store':
        return lines_store(b(pack), t('out/gl.csv'), 'G')
    if name == 'bank-store':
        return lines_store(b(pack), t('out/bank.csv'), 'B')
    if name == 'flux-store':
        return flux_store(b(pack), t('out/flux.csv'))
    if name == 'accounts-store':
        return accounts_store(b(pack), t('out/flux.csv'))
    if name == 'cut-quoted':
        return dump(cut_quoted(t('out/gl.csv'), t('out/bank.csv')))
    if name == 'cut-gate':
        return dump(cut_gate(t(pack), t('out/gl.csv'), t('out/bank.csv'), t('out/flux.csv'), t('out/plan.json'), j('out/settings.json')))

    if name == 'rows-gl':
        return dump(rows(t('out/gl.csv'), 'G', 'gl'))
    if name == 'rows-bank':
        return dump(rows(t('out/bank.csv'), 'B', 'bank'))
    if name == 'match':
        return dump(match(t('out/gl.csv'), t('out/bank.csv'), j('out/settings.json')))
    if name in ('fates-gl', 'fates-bank'):
        side = name[6:]
        return dump(fates(j(f'out/{side}-rows.json'), j('out/match.json'), side))
    if name == 'reconcile':
        return dump(reconcile(t('out/gl.csv'), t('out/bank.csv'), j('out/settings.json')))
    if name == 'matched-ref':
        return dump(matched(j('out/match.json'), 'ref+amount'))
    if name == 'matched-date':
        return dump(matched(j('out/match.json'), 'amount+date'))
    report_file, match_file = 'out/reconcile-report.json', 'out/match.json'
    if name == 'transposed':
        return dump(transposed(j(report_file), j(match_file)))
    if name == 'gl-only':
        return dump(open_side(j(report_file), j(match_file), 'gl_only'))
    if name == 'bank-only':
        return dump(open_side(j(report_file), j(match_file), 'bank_only'))
    if name == 'aging':
        return dump(aging(j(report_file)))
    if name == 'aged':
        return dump(aged(j(report_file), j(match_file), j('out/settings.json')))
    if name == 'proof':
        return dump(proof(j(report_file), j(match_file), j('out/settings.json')))
    if name == 'rec-findings':
        return dump(rec_findings(j(report_file)))
    if name == 'rec-review':
        return dump(rec_review(j(report_file)))
    if name in ('duplicates-gl', 'duplicates-bank'):
        return dump(duplicates(j(f'out/{name[11:]}-rows.json')))
    if name == 'cash-summary':
        return dump(cash_summary(j('out/gl-rows.json')))
    if name == 'rec-gate':
        return dump(rec_gate(*[j(f'out/{f}.json') for f in (
            'settings', 'gl-rows', 'bank-rows', 'match', 'gl-fates', 'bank-fates', 'reconcile-report', 'matched-ref', 'matched-date',
            'transposed', 'gl-only', 'bank-only', 'aging', 'aged', 'proof', 'rec-findings')]))

    if name == 'variances':
        return dump(variances(t('out/flux.csv'), j('out/settings.json')))
    if name == 'flux':
        return dump(flux(t('out/flux.csv'), j('out/settings.json')))
    if name == 'material':
        return dump(material(j('out/flux-report.json')))
    if name == 'not-material':
        return dump(not_material(j('out/flux-report.json'), j('out/variances.json')))
    if name == 'flux-fates':
        return dump(flux_fates(j('out/flux-report.json'), j('out/variances.json')))
    if name == 'lint':
        return dump(lint(j('out/flux-report.json')))
    if name == 'self-review':
        return dump(self_review(j('out/flux-report.json')))
    if re.fullmatch(r'flux-slot-\d\d', name):
        return flux_slot(int(name[-2:]), j('out/flux-report.json'), j('out/flux-store.json'))
    if name == 'flux-slots-quoted':
        return dump(flux_slots_quoted([t(f'out/flux-slot-{n:02d}.md') for n in range(1, FLUX_SLOTS + 1)], j('out/flux-store.json')))
    if name == 'flux-collect':
        return dump(flux_collect(j('out/flux-report.json'), [j(f'out/explains-{n:02d}.json') for n in range(1, FLUX_SLOTS + 1)]))
    if name == 'flux-gate':
        return dump(flux_gate(*[j(f'out/{f}.json') for f in ('settings', 'variances', 'flux-report', 'material', 'not-material', 'flux-fates',
                                                              'lint', 'self-review', 'flux-final')]))

    if re.fullmatch(r'entry-slot-\d\d', name):
        return entry_slot(int(name[-2:]), j('out/bank-only.json'), j('out/bank-store.json'), j('out/accounts-store.json'))
    if name == 'entry-slots-quoted':
        return dump(entry_slots_quoted([t(f'out/entry-slot-{n:02d}.md') for n in range(1, ENTRY_SLOTS + 1)], j('out/bank-store.json'),
                                       j('out/accounts-store.json')))
    if name == 'entry-collect':
        return dump(entry_collect(j('out/bank-only.json'), j('out/accounts-store.json'),
                                  [j(f'out/account-{n:02d}.json') for n in range(1, ENTRY_SLOTS + 1)]))

    if name == 'plan':
        return dump(plan(t('out/plan.json')))
    if name == 'plan-order':
        return dump(plan_order(t('out/plan.json')))
    if name == 'plan-schedule':
        return dump(plan_schedule(j('out/plan-report.json')))
    if name == 'plan-critical':
        return dump(plan_critical(j('out/plan-report.json'), t('out/plan.json')))
    if re.fullmatch(r'plan-finding-c[1-6]', name):
        return dump(plan_finding(j('out/plan-report.json'), name[-2:].upper()))
    if name == 'plan-gate':
        return dump(plan_gate(t('out/plan.json'), j('out/plan-report.json'), j('out/plan-order.json'), j('out/schedule.json'),
                              j('out/critical.json'), [j(f'out/plan-{c.lower()}.json') for c in PLAN_CHECKS]))

    if name == 'figures-rec':
        return figures_rec(*[j(path) for path in FIGURE_SOURCES['rec']])
    if name == 'figures-flux':
        return figures_flux(*[j(path) for path in FIGURE_SOURCES['flux']])
    if name == 'figures-plan':
        return figures_plan(*[j(path) for path in FIGURE_SOURCES['plan']])
    if name in ('figures-check-rec', 'figures-check-flux', 'figures-check-plan'):
        part = name.rsplit('-', 1)[1]
        return dump(figures_check(t(f'out/figures-{part}.md'), [j(path) for path in FIGURE_SOURCES[part]]))
    if name == 'figures-join':
        return figures_join(t('out/figures-rec.md'), t('out/figures-flux.md'), t('out/figures-plan.md'))
    if name == 'figures-store':
        return figures_store(b('out/figures.md'))
    if name == 'open-items':
        return dump(open_items(j('out/gl-only.json'), j('out/bank-only.json'), j('out/transposed.json')))
    if name == 'known-failures':
        return dump(known_failures(*[j(f'out/{f}.json') for f in ('open-items', 'aged', 'flux-final', 'plan-report', 'rec-findings', 'rec-review',
                                                                   'entries', 'self-review', 'duplicates-gl', 'duplicates-bank', 'proof')]))
    if name == 'report':
        return report(t('out/figures.md'), *[j(f'out/{f}.json') for f in ('gl-store', 'bank-store', 'flux-store', 'accounts-store', 'open-items',
                                                                             'entries', 'flux-final', 'transposed')])
    if name == 'report-quoted':
        return dump(report_quoted(t('out/close-report.md')))
    if name == 'report-gate':
        return dump(report_gate(t('out/figures-rec.md'), t('out/figures-flux.md'), t('out/figures-plan.md'), t('out/figures.md'),
                                t('out/close-report.md'), j('out/report-quoted.json'),
                                [j(f'out/figures-check-{part}.json') for part in ('rec', 'flux', 'plan')],
                                j('out/open-items.json'), j('out/known-failures.json')))
    if name == 'receipt':
        return dump(receipt(*[j(f'out/{f}.json') for f in ('cut-check', 'rec-check', 'flux-check', 'plan-check', 'report-check', 'known-failures',
                                                            'open-items', 'reconcile-report', 'flux-report', 'plan-report', 'flux-final', 'entries',
                                                            'report-quoted')]))
    raise ValueError('Station contract mismatch')


def main() -> int:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'))
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('each step writes one file')
    wrote = run(contract.get('station_id'), incoming)
    out_file = Path('/room/out') / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
