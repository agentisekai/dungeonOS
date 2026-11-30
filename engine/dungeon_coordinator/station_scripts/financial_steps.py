"""Offline deterministic steps of the Financial Analyst level. One file, all its script rooms; no model.

Converted 2026-11-29 from alirezarezvani/claude-skills, finance/skills/financial-analyst (MIT, (c) 2025 Alireza
Rezvani). The four third-party scripts are carried UNMODIFIED: their bytes are embedded below (zlib + base64,
each with its sha256) and are the same files as vendor/scripts/ in the pack; test_steps.py proves it. A "run"
room runs the script's own main() with `<file> --format json`, exactly as its command line does, and keeps
what it printed. Nothing here edits, patches or re-implements their arithmetic.

Owner (2026-11-29): "we want quotes that are accurate numbers that are right and failures known".
  numbers right     every result of a third-party script is recomputed here, independently, by a tie-out room;
                    a disagreement stops the level. Where the script's accounting is doubtful the tie-out says
                    so in a doubt line; it never corrects the figure in silence.
  quotes accurate   every figure becomes one line of a figures sheet (a script formats it), the sheet is cut
                    into fingerprinted pieces, and every line of the report is a piece pasted by id and read
                    back under the lock json_pieces_match_store. No model room types a figure.
  failures known    input problems, doubts, method notes, sections that did not run, variances without a
                    reason and notes nobody used all reach the end of the report as lines.

Script rooms (ids as registered; "GENERAL" = no finance in it, a candidate for the shared library):
  fin-check-input            is the starter file usable: per section, per field (private rules)
  fin-run-ratios|dcf|variance|forecast    run one embedded third-party script (GENERAL frame: run an embedded
                             script's main() with fixed arguments and keep stdout; the script is the setting)
  fin-tie-ratios|dcf|variance|forecast    independent recomputation + doubts (private)
  fin-fig-ratios|dcf|variance|forecast|known   one figure per labelled line (private formats; money() and
                             pct() are GENERAL)
  fin-figures-sheet          join labelled files into one sheet (GENERAL: join)
  fin-figures-store          labelled lines -> fingerprinted pieces (GENERAL: piece store)
  fin-figures-quoted         every line of the sheet read back as a quote (GENERAL: read-back)
  fin-figures-gate           every number written on the sheet is a number of the results (GENERAL:
                             "no figure without a source", settings = source files and rounding rule)
  fin-number-notes           a JSON list of strings -> labelled lines T1.. (GENERAL: label lines)
  fin-notes-store, fin-notes-gate       pieces of the notes; the labelled lines are the list (GENERAL)
  fin-line-names, fin-names-store   per budget line two plain sentences without figures (what it is; how it came
                             out), as pieces, so a blind room can be shown the first one only (private wording)
  fin-var-list               which lines are asked about: the material ones (private rule, GENERAL shape)
  fin-var-slot-01..12        slot k of n: one line; EMPTY-SLOT and the answer when there is none (GENERAL)
  fin-note-slot-01..14       slot k of n: one note (GENERAL)
  fin-var-slots-quoted, fin-note-slots-quoted    read the slots back as quotes (GENERAL: read-back)
  fin-collect-explained, fin-collect-about       numbered answers -> one list (GENERAL: collect)
  fin-candidates             the union of what two kinds of room pointed at, as pairs (GENERAL: join two pick lists)
  fin-pair-slot-01..24       pair k of n, each side pasted from its store by id; nothing else shown (GENERAL)
  fin-pairs-quoted-a/-b      read a dozen pairs back as quotes, two stores (GENERAL: read-back)
  fin-collect-effects-a/-b   a dozen answers by slot (GENERAL: collect)
  fin-decide                 a candidate counts only when the blind answer agrees with what happened (GENERAL:
                             compare a blind label with a known fact; the fact here is the sign of the variance)
  fin-explain-gate           every asked line has exactly one outcome and it follows from the answers (GENERAL shape)
  fin-report-ratios|dcf|variance|forecast|known|summary   paste pieces by id into a section (GENERAL:
                             paste-kit; which ids go where is the module's own)
  fin-report-join            join the sections, the asked-for one first (GENERAL: join)
  fin-report-quoted          read every pasted line of the report back (GENERAL: read-back)
  fin-report-gate            no digit outside a pasted line; every figure line is in; reasons match (GENERAL)
  fin-quotes-gate            count the quotes read back (GENERAL)
  fin-receipt                ready computed from the gates, never self-declared (GENERAL frame)
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import math
import re
import sys
import zlib
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

VAR_SLOTS = 12                     # material lines that get a line room; the same numbers as in spec.py
NOTE_SLOTS = 14                    # notes that get a note room
PAIR_SLOTS = 24                    # (line, note) candidates that get a blind room
EMPTY_SLOT = 'EMPTY-SLOT'
NO_LINE = '{"explained": "no-such-line"}'
NOT_ASKED = '{"effect": "not-asked"}'
SECTIONS = ('ratio_analysis', 'dcf_valuation', 'budget_variance', 'forecast')
TOOLS = {'ratios': ('ratio_calculator.py', 'ratio_analysis'), 'dcf': ('dcf_valuation.py', 'dcf_valuation'),
         'variance': ('budget_variance_analyzer.py', 'budget_variance'), 'forecast': ('forecast_builder.py', 'forecast')}
REVENUE_TYPES = ('revenue', 'income', 'sales')   # the third-party script's own list; everything else is an expense to it

# VENDOR-BEGIN (written by embed_vendor.py from vendor/scripts; do not edit by hand)
VENDOR = {
    'budget_variance_analyzer.py': (
        'e033cd7fdca26ce1dd0d85070e748c091eb2bb6eab974b75d70bee6829ac49c6',
        'eNrNG2tv20byO3/FHtvC4kWSH0XvAOFUQHWcwNfaCWKnuEIVCFpc2WwoUiApJzpX//1mdpf7piSnaXH90FjLmdl5z+zrq78dr+vq+C4rjmnxSF'
        'ab5qEsvg3CMAx+WKf3tCE/J1WWFHNKJkWSb/5LqyAQf9UkmTfrJCePNbnjwPDXqsrKimxoUpEVrRZltWTYH7PmgSyThgK1PGs2QfNQ0fqhzFOy'
        'yHIcLu77ZJE8llVyl9PjdSH/JvM8qetskc2TJiuLPkmKNEjpKqmaJS2aYxim92W1IXcVTT6k5cdiGATv6+SejgIC/3GhBIvxo5AnToQ8w9Wm/Z'
        'YmTTL8rS6Lz8UjgwGTuCF/kIrUzmA1b8h3xkiybMjZdycnJ8xMQbZclVVDkuoeNFLT9jdjQPxdb+pgUZVL0mxWoGcihifFpk9eZvOmT37Kavj/'
        'mxUqOMn75Ha9ymkQgJoXpE4WNE6zxyylvWK9pFXSlNWILPIyAZyUFuUyK6yxRbLOG/GbjMnJ8CQig+/5b24V4P0GCOcbwkmT5mNJgPwdreo+qW'
        'izrgrkVdAi2UKfimQ1Ae2VQ1QBkrM+j2FOAv9aKNdlIZwC/+OTtDME2pAUkxzrJIRCwBBl/kjjrFitm7imc9Raj+GjDUdMp9O6qfqo4lmfCJD4'
        'A92MCBtf5EmDP+sRVzWHHg6Hs4ApyqQgNcb+nczndNWQuxIiql6v0JQ0JYwZUj8kK1pz+NMheQXTjEjzQAn9tAImAA4nJXn2SAlYBr805Yrk9J'
        'HmpFywgX/fvLnGoKRDRuZsSK5pDaicEErI8GuyLlJakQTjfNCUZd7KiXNAlNbAU6trCGDa1Md1sgRh4wWos5hDItB8vvfxIZs/QCwUaU5rLk5N'
        'IJpIkuctmUW5rojEHrAgqkHqeZWtGkQiYGDGezQ0dAbukRSbHjCGQEwGJC1+S2tErnMAKBtrZRuzoSEEbE8za9TOktVZUTcY4u1nCAcwpktZfA'
        '7syYKA5TvC82+bftvsK11BDMjMK+BqJ9Oq/IqJ00qmLH6454Jjx+DSWRPHPclrTfNFX/7yerf8KjNUDDlLxf4pBL8PCNKYAsJ0JuFYBJih2toR'
        '/7sEHlE0EB4dUmbSQEJMqvta4SrORUlj5mdqyjNwl6yhy9qAtiS50pSpyhb4Nzj+HCoQVBrSa/PU6ck3UQcxJnEnsbTMcyiaybJcF42i9/V3Jz'
        '9GXj2gbYYoQcwkGLEkPjWtM9P9NVTAYZ9MZ5FJCqTJypQlKAOLjwNGeL6uKpCXvOUjFv68XK4gyFwC4gOjIP60UA2FA67xuwsU6+DYVK8JKmOi'
        'UzXTmYnRhk38fNR6vVwm1cYOD4B82qoIE9G3iUV3k6EfWOHGvDKGUk1FsVBNA/MNETUqVADIHynnYjZJAf1M9VWQALU2S4ufd1AOijVMXz5Cgh'
        'cZZqwwJeAFVJWiBkBeCnZA6mxBmpQiDvPyI616EabhXljxidFTsgLchv1VJ1AQwsgMaJExw1ftTCGStTRFvocugOY1JeF7JahiBD+ZZL8ir0Ar'
        'lIsFfYghV6+g95A1oXS280TYVLjCHs7gv/wMKn9J8vkaqhNVHtlDJ2F293mm4QjnLbZWHkRF1VLf0EkqCpr5ufyIuIiCxrKzjyF8kSwp4OIXng'
        'JwAG35vvhQQIMemilSeoOBgwOII6xh4agFgIGkhhH1NS2gj8stVLlg0BHbQUR7A3WlspDEWkdH4UOAcGKCyjBQoHzIBWWrpZitlnRwNQwoWAmj'
        'wHLTH8yy75kfPUbkSMH7QHzpAua5V2/3TUp9ARyRv0OZO7FZeqtWfjLf9LDxekyyHP3aEn2jcdiTLCrRIwwYTUEQakXZMHXwmMG/fCS5HD3jE/'
        'NtTTI1e9+YkktmY3Yy4kD6GbPMpyd/1Dirnt7KICOjb1nVopjVcVu7vKInd3XPtHREvh97iq+DienCRMbZPch6+fXILDNfRedllWJddObiaWLE'
        '0kff/coSwkhlCw+IFv4jLUV4IGW8j2Q+8ECJEB+JEPJAiMgeCft4ILRgHmlu1EkrtoqEpC09dj8mWBLQKkBPLbv3yVm0k0nP9FqwHIbJp3fdkB'
        'VGxpQKVWSIBZgK3v2RzhzMw4wePMCB/tMDrUUNAGu/TNit6clmiRwmKyhPac/yb837oadgKzC5KFPVeF/3ifX3kZXdR1lz1UfsJ6aGEDOtWMtl'
        'po6jOgsVHLFoXVVjoXqKXd3FDUPDZZhi6W6jETYaCzVcj7wTsKZ2pjfMbcvhkX1k9wKY8UEZWvzPAiuDMyj0K9wB0Lhx/EL7OEWkmTdZ8ZRUNm'
        'AvmSWMpa4HUCaLfYCtoDtBZcMYz0WgdkFqbf5eWJZedwBZ0eAoa2oqZUZeMMu0Pw9DFopqkdufhyFL5ZnoTmLbS05TBSN1arsU0DYyzgw3HrWW'
        '/wDfmjpm9EzlLlQ6aLmGFtS0bDRJU9WgqS0MI+SQHNucs4IFIjBfwxokcgOQgU9DowZg5PB8v7MZ8zqiRtM2a9/96PUQ3obYI6zFc/36rN/Vvs'
        'h9YqkGfYHGe4cvnERbskYKFYMZ/fIZdJ6IBCrbIid9IojInhojjhrVtyn8+f+aOp+Z5CyhnpPiOlAPSXAdqJ+X3hxibnIzXAaAZAJQuB3x3wJ/'
        'wfBXJN3ot7/9BcGvVKBi/57tLjQ0pp/ofI0bQ7uygDrIEaH/WqCTpCCSAhEU2sMYtXPHzjoyc7dGd0NcSK6XpjI1p9zTRbK11ezw3bjAVbFuiw'
        '5mpNf/RcyIraM/Q0MiFf5Bxv4EbT2XMc3TGbyMNNxc1/1rYFhYbaIKURw0S/kDr+ha0jEbF59OTvdoYmcv5rGF0y19oUm9m82apvUDA6dAtuct'
        'I/1UxkxP8kRlZJy8WEBc3dqZz4jktOiZQliL6NBdg8oyKZFdGJuKu9qwRix43/rEGbNwWvce+TaSZFuhe/Cu3RvdtT1w7p6IHS27kPTdGG+x06'
        'uhQ9jgTexQ9snZvv2QraWv9lDjIIWZsbtfcWZQH6RAO298MQU6hL08fr4iC+i1Mgi4uc8NIM3tFizUjuZjuXvaYRW1OmtD3dis9W1Ytup1d2c7'
        'pdr6N41EglL9TrUu4rYNOajDebcuWBOD+Smnzb5uhucyz4lXFBiLQpU5GYZnJyvS10w2vLNki7RaRuc2+I4uz20Tn+yYs1CY36s5LNdIci2ntj'
        'aUA3szdYvhfrFQXY3x3fKmgy9bY3zP3AXWDrr5Nbi4oZ+aHj/VBk9c5+bmHzqM9wT7Fb9EJ1Dw1PphvUyKQUWTlB1dI13Dd7DMtYf1QM06oWdf'
        '253acBxC7P9TO4kzP//w/uXri1vy8+Td5eT6/IJMric//XJzeRNG++gpT5YuJESYelyhg71F+GtByHl7meJJgE+PRJU/mm27OFmERNzNGBENkb'
        'cQHE+LJDDSsomXZUE3PVjWiWsFrj2YQNk9Xn0KX4hT7Fw7Wg/tnQI8LwIQdkh0Sv/h7hGIYFmET0h3+/UTEjxmsP3h2WJ7tYfkt88g+S2QPF1s'
        'fwyDfeB87jDoNstgMCAX/7k4f397+fMFuXl/dTV59wuBUc0gUBB4F8l0L7uUmd4v6wCyLHe4g3lwGGqXM8iEN9ZPyoww2/SI1+yjWbTF+7ihRU'
        'AcHNtIvCgyJBujZ8NatRyR+uTJ/ATV6Wg2eoGq/yby9d67hRQXSyCiXSFBY88XkiEdKCSD9QtpfnqekCjXNXB1yXqHkc6dDFXVW+CE4aHqusUG'
        'h1zya2Aq8O0VAKQAQn4njvDtnTQdt2sh0EVDLrR0IlYH34WrrZd0bGcFgCnMt576St6q8xytaefiMhl7audMv57Ufh8511ScfHA1ub2AQvGTrB'
        'c3VkLYbb3Wgr3btlVDDTid3vYbPIgPPahfP7mdHmSyk8U2CoPuvTC5pvWLup9pPjuWqieIezyxR+v28IdqL2AoCg/YlTtkKn71GaPeCB0z4f3u'
        '0ZGeEmxUlRG+JJvtpV3/bLEntXSyzRTqOd1XeQdWHAijb0MYceKNl5fq9lTb5luHqTJWPM2iESsIf0CcvLx4O3l3e3VxfdtROI2jJ3YDhKTi9K'
        'kZsvRl7zofbpInSXQ7Ui9aNOOkbbJsdbzHKGlXFdjhgZAhwSFSb1Y8JiwH8u+7857XnuftlTbbmvxgRxrT6eQNU86TQyx5Dhnv9Ruw32474gqB'
        'm3EuzhD+sBVbkh1GnD/TiPP9pdyjbLP3/7UIyQviLina65/wffhbmRXsJlcdiRckywRGrGvusJq5gmECgQZ2XAGOWuGwlz14RbB95TOcVPdrjM'
        'm37EtPi17+GCIri/HnvBHg80XarMMkhaIiplMThfz1C761CNUK8IHmq3H4NgHyTalekvAJ79T1e4FyyDztkyptlvlDmYEY42mI60Dc1sYnJKH2'
        'FkHcnh8LAIu/N+sGH8uIp1o9+VwJgaNnsWa809LmwT35MX8N5fBkPojgHPlfBXjeF4zI6cnnsgidwYEsGs8x9nHpf7gw4m86FK/sH+AQLzUJnt'
        'k/yHXdbqWA66vswJymhDjrIchQORwYvAojdpndfeYB5NEbhiAZ5CyuI/qJPZl6BbjXZfMK9xEvqqrUFrkrcP4GUhwfZpDk6Mmad3vETlcWiD8E'
        't8Oxcb2ph3WT0qrSHjXAGP2UNb1TY37GFwbFSzovU8rmQiloJx+XBSxMs5RHEiQHD0tQM+j2UGYCTUv+Z2z4se9cKAT65vORSL54Qo14n5hEtl'
        'TmppKQ8Lps84K6kS40zFaB7NFaArMUA7pcgeOZyTk80pY34F5VsvE8bKtIwZ6wifv8NglL2KNhaG6AWarte1Z6jpLbZ0mgaP9Lrp7xrKrjGdWY'
        'mbtj09fo+W1IueEr+Gn30sbqwZSxnyvAcK8FCYnciKdZLLfatmSunK6Xq7onKPfBP1NIPuMz4RvmpSWOJufW9wcFgQirY4av0LDGxzGbPI6xVs'
        'axYIAXzuB/wvimgw=='),
    'dcf_valuation.py': (
        'f2617ea1becb439a454001d9ff261f4d995e98c3fb96006ef54ccb1f3d618c81',
        'eNrNHGtz28bxO3/FFWlGgE1Skh0nDSf0jCJTtVJLViXFmYzCwUDkQYJNAiwASmY0+u/dvQfuCZJy2kz0wRKA3b29fd3u3p2/+tvusip3r7N8l+'
        'Z3ZLGqb4v8ZScIgs6bwyPyIZktkzorcnJSTOms03mTVZNimdd0Sg6T6pYczYp7QuG5XJRZRUmSTwn9zzKrV+Suwb3P6lvyy8HhIZkks8lyxt52'
        'O4A0z/JkxiApoVWdzfknRqa+L3r3yYpUNK+yOrtDmgmAr6qs6nc6P1e0IlUNkEk5JbPsukzKFSny2YqEQOa2ix/rDIhOqoj0yOl7ki/ni9XuAl'
        'Gq3WqSLVaMTnJDBx0CP3z2ZDpJ44b5/kKbSTxN6qT/sSryp8KTXi8tSuCLfCH2oiw+0gm+7q1oUlbkO6akTjZfFGVNkvJmAW+pfGajiL9RGvLv'
        'alV10rKYa8IhEowmOf9WrxZZfiPfH+SrLnmTTeoueQcYXfJ+gWwksy65XC5mtNPpTGlKqiSl8RTUNKUhCJqWSV2UA5LOigRwpjQvUNnmuzRZzm'
        'rxTIZkr78HmnrNn7lKYI4XQBiUykmjVaAer2lZdUlJ62WZI6+CFslSfSiSVeR3WhZ9FBWSsz4PYUwCvy2U0yIXFoE/fBA5Qkd71UyT7OokhEBK'
        'WhWzOxpn+WJZxxVXXsjwUbEDJtOrqi67KOIx2CsHiT/R1YCw9ym4Cj5WAy5qDt3v98cdJiiTQiMx9vtgMqGLmlwX4HvVcoGqBKdlzJDqNlnQis'
        'Pv98GJQdykvgUf/LwAJgAOBwWnugOPrtmXuliQGb2jM1Kk7MVPF+9PSZrNaJ+RedEnp+DBdMoJ4QwZfkWW+ZSWJCELWvbqopjJeeIY4Olgf7mU'
        'dVJVtAbXTOYw2TgFceaTLJlpjhDe32aTW3INRGe04tOpCLgWSWYzSSYtliVpsHs8aMCsJ2W2qBEJwgRlvEd9Q2ZgHkm+CoExBGJzQNLiudFG5B'
        'oHgLJ3cm5D9qp/Q+tQU2skR8mqLMfYNaHyM7gDKNOlLD537ME6nckMxEUgSrPQ3CjfG6FVLJ4jMPMHbolgqDGYaFbHMbAyS5ldmQ4AwMcAAKLM'
        'fqdMu7g0KEISDtH7txAiijKDQG8bOMjk4dEEhglASEa+qi2g75PJxAgW5mcRIek0LsFO8yUdsHh1xRCQ3tW4DSGdpFsCoyJZ/B2ARSAbr0wwua'
        'axkE5jsPkFKA2WrjWMWzj0MyhjDqEmAydYg6ZW3acM5mBtPRxb1Z80lI6x7TAN/RiCVLnlSDbSmsEaq4dIEytjVcGmYm7QJe2G7HeRC1prOCr8'
        '8ECwxk+AMfVg8qf5h+Bqjce0s6VsV8d3edI+AlPa03pXMGFZzAtsmKBLXkVqcjIPpDE6tQo82sov+D+UkOQXmt3cYlg7uINV94aSwwKCOqxGh8'
        'kiqzGNzBJyeHB2YkwM6cdimRg60+TMajDA58OjYJSF3Kz6FKclpXGJPAx1ehzZhAB8sLJvooaAcAIGtSjpPFvOfVQ8YJzUt4rUNYX1yIOL7wF4'
        'H7KnBnYCsomLNJ7S69qHo3/nA71SyHXyuXW68htDeqEhIaX4nunIh6d9Zqgv9xwZtSMbAAz9uz1NSV8xtQ8agxjxAmRIzkGcvSPQDTnH6TwnP6'
        'IIn0kA/EzOuLQdyVFJxDKB51wPz3ya1Vli9c6QhKPdDwB8TiPADN/whyn8E+5DUXIZKSkkKUTmGOVrKc94FIhSDZG7ROKgpkSfWZNirDSItvKe'
        'tXDSIOjuIZMUMbbycBEA4gnkIDG49X2lvJznstp629UX37Hh/2ecDhFrOqsMURkECWO8uCcFxAOWlmhxDtaCrJgakeA6gTVPkhnaUVg4M/8MJn'
        'Y1VqKFhC0vaoPAwBBfmWDti8UyHZVlUYbBWxXe5ZAsnYTqokQllHQaaHKEVK7WeNNHuurtj3WBs5fxTVnc17fMBNrjmg/YmhpkPvEciscsbyej'
        'wQhszcyPU8LJE84LCgr0gLXaVOblhC0BXbLEBoEI3qzqUhWVMBt8Fuy2siPBzNk5QUyCKe43UlSgjNq+HmP8KeamrNL8PlmWJeRfGrKudzUWig'
        '1FhkVHmeQ3NPSuu5FphI3YTNdus5orpDF2QMHW2dA/QLWXhz7EyMGhM1CsqT0DxsQwFOLyqlnbVixq8Bs4U5AWd8ajqyT7DQvBz4W8nbl5EbSh'
        'DXi/VfWTxYLm09CiE61DhREkGvzZEqKdkboeMr4szSxR7Egu+jk8fLdkb1azb1lh14Y1J1SGL02YNREhhScyhTfiuIjGnhJuQ0w+WVZNLqyWjw'
        'rWc3A4m0M9Ojez5+p1R2Yx2oHeEMcsOC191NMqo5RppcWg6F1Mr7N6mjTwmBW+6Jup0pkj7jmtb4vpgFx+APpHUNqjgT+/icguCVkW0yM3xmKo'
        'Uo3X9mwHro22lsRe9zdkLTzNGsP0A8am4qjXDo3B4In8NRUjl91IN0pTbpfSekY/Hl++OcAkE4FPBLBrHVYm4rimYVNSr+vXsYa2Ac4zdS3dts'
        'CAnMPUM3PE7fsVOjFB/plpw/7I1KqE7uYxfQHLbnN8ScjStjV40LrGLjTvrmH0alSGTlPxPQsjhvx/w1aalVUdGL4te38Waw3E4k6EML2DgtlG'
        '1mVLF9gWFU1tM+fgnFoJh5RFnCYT1k3n3tr4YkSegQNn8GrfdFnBxvMhG3TXJuSdkSnZyjVmScTPhjeB6uiCqe9M198QG3bdkS1qbAUbbuEyPl'
        'Jbt/pgBClOZxZP6fy5dPCz31nXsNPdZiyvw2rNwi9yVrXpSAnbxbLd1/DGnNayvPYWgvI7Bk+txsbuYhUXy5ptPGIQaMF3IXEttuuJlp6qszBu'
        'NIJeM6GOm3RvaMZuOZqJ4x1w204uCk3bLfQM7pdL16OAtvmubQk/jQEDdQMPfn9pnc76sfRmcLMHHss98NCYcNfseLKycdBs1erNFtzdwDaxwm'
        'gS0C1xWvce9b00/Llcs4U/4B2yu0qFdq2R0FeSPGeShPWV1Mk16K5IHdeuRD2Rsx1IMgPGKxLmBd/xF5t8NnOwICtRudu+TctI9NRUj0uH0ChA'
        'qe8W3hDMp6Ei02PpfZd8E3W3g93fCnY7gs+3J8hhPYxqragsNQxnjQT/J4WQbaib5C0G3VKKOvTeqy3Bt6X6/ElUW/WktwExARyy/oeyQL37P5'
        'OfdZGZjTu1pau7J/expDJ8SdUhkBkwABD+FXA5Zr3lGd+Bj1W/CvmLxua6GYPDTuiT8J9WgTelqdmCYz2gvY6d7zK5QfQwk15NmqYhI9bHrrRA'
        'B88Q88DXsmrG+2GoUXFBdTFfZeOrjxh7WRQOgyxPg8iL4Uh4e9RJgeWM3n9URnJOmwyNnH3A0GsVPexoVw3ZD4vmDgVvwaGL9NOXFB5tdUTIEn'
        '8paF5+fGLlR+Sb3KXZklJT0dYhtz9xh/mSr0uhlBqxnkSj8J7+ySciRhP+8c7A3/p150PvnBS+s9GuePChd13ywkPyy5JkM1l+aoLssCy34WB+'
        'nqRzs/3zKfqdRssB+Tgyu4tAIA6Km909GDCB1BskJMFASw3MMB4oa+CAeuywQJ0snM0NcKQmLXhHDADqvFM4jyrDLJd5nC5nM3UWUVVha1K982'
        'XOtt4mBR7ZqvnRIHWc0TliYG38R969E33TMGrDt1rSrXBOJ6gdUi9BdSi1Ogpj9qbjW5kH6kMmkpbunA6ghHW79m2I4PsuEry0EEzRAcaDY+uB'
        'KlPkBttgU6fOJWJUMy0EzOrKoPG4wRueyPm6tsWWvK+vijdwr5nXUzlvKSC35bq9ml3LsVVDP5Hp9vp/W77X1vDrWfd5KCPbvPZGQX5GG2LL51'
        'ocuILFAAb0H7aCJyMYHvET3uqwpUDGdPp2OU/yXkmTKct/cQQjOs4ySLjFIUSgax1BZF/l/l4wDCDn+E5bcs3P7OD+wbufDy6P35+Sg9ODd79e'
        'HF8E0SZq+tY5SecgaijnViFmqTyLdCctclvMcoZmqjnwbEKzoBic7h6IfaUmE44Cm2JyXYUsA3o9JPv0+1ZqafD3Bxx9l0F1+y/Sxx83EPt2K2'
        'LfcmInG4i93IrYSyC2nz7+yyRmAvLxgo5fS2nwW97r9XjPBP5o02YakI0H5cCNhWFe7eA6tINV2P7e3gAZ+No4luJj4Xz0YXT684icnb//aXSI'
        'NnZhcSQqLFitzMRejupZ6saY/JmydOb1K276P2SPwL+yTiAQPW7k+eh8NCKHBxdvydG7979sZt2pSTys42L7xWxjUbOZ7cvR+ckx+C9z59E6vZ'
        'u1KoyqbfP+k5czJ2K7MrBgDWEKszDX6J3x1Y4T5nfGMAFP93U9W8amaMMSi59fxJaxJNgsrRfu6BTEe3Z+fDH608VrpxF/GQH7GPsjIv73z8eX'
        'v/754tXynb+OaC2m/oBYuTzPRufk4u3BuS3ZuwUW3U3AspO4cfvC0S51WKEWlVeQYtlasxy1i01QtSTRUNSalRd2h9KozvTpehO/8Xp5XoxOL4'
        '4vjz+grcp0iYQjtcnAtuOjjeuu2M9o+kpCiHj2uDX70ud5C9khxX10IPYweL2/Vz0GfZ6ShgGj/ttv5MZarW5wocJZX1mNhbG5Lgni2CxD8jdi'
        'zX/9D8xMvg787HGkNt7B8MlzEvQC1gLbw07bHvyJbWcvQ5Heh5NtWLv3h3h6I2Vsra9Akog53Ms5fG/NoWnYqo7yGqbcFI7ls0KoLS2YMW8w+T'
        'q9W2XDcipSHzuQFu+ANqrHwHuKcTMFI2OPPKQM5QFmW5gBr2B6dcoMmcHD9/7HIstDhhaJ+47zBN5Yl1CgwjlJmILrckUWgKOqHnZfFa1d3l3t'
        'H5Q3YAd5fca+hFo9wq/uQUk1DDzXkgmsNOuvIPMRI23cfjKdxokYUA0V8NuaeDcw6GqOOVsMg7MEG8SFuvnIW8aq3MMT3gJrm6HklWBtoMltkU'
        '1oNbwKsEAMuiTAW4+QZtrHmocCwGLx/bLG+53iqnHY3LBF4OhJrNn3jbWh6tWCDkGTLlPmtjJn6ZRd1tW2DlBS/N5QiCf3y2wqL3LyK5kNm+wX'
        'MIfxXbDLfiHDTbsN7Eq5BtNHAUYcIkhf6RIEWQYR1uHWcSt2KH/Irkv3wV8hkHPx0M/s9uwR4J4W9RH2kNlxLIUNxgYiSwP+mkGSnQdr3Mcddu'
        'grRfw+qBPfDatV1a9qiKtaYMV3uA6G+8b4jC+0tzd0ApbOxsJZ0FY+jnOwx2zKjRQ8z8MSFCL0cVtmOpqU/Dea8SPI17jHDtTDQLX80ZC1bd8g'
        'ai7C6kBMVOLerT0/s7sj5npaWM4nBA0ph7jGvKPI77DAYEbEYEfjasdz1bmU26D8EvOOMcmdfmB2nSyBdn1nU2zRsmu0IFt5j1c0nvnt2vY7is'
        '3tYlPKD49yiTXv8ilwXQ38rpvsa6CZOFf7Mn6jw9zY12hcuTf9xjyku8SsiemXG7W/fX4t+2hDge7ZrDDcRh2fXO8sT/UDKSYRX2GR5/F5oKWq'
        'bxO8mg52nMqzKZiJMHeECMZ23JPmRndzvifB3fjfaVhcfxxgg5Gto/DbabVpN8cBtisbc2jb+P889PF7ip/aO3CozE1krcvo9sbGp4Fi+S6SO7'
        'ms3QPo/aymc4jQj5tGwcMF7aNc2UNI+mNfGw3edyw9s+g5BcOqwoaUMKWoC7SmsOgNX4hgZCZZnAC3Nr0pLNEx6cnw6nyezGkcM1OIY0yB4liY'
        'A8+HOv8Fcu/2GA=='),
    'forecast_builder.py': (
        '5ea5b660747ad11ea7354fd6625e95c745cee0ef21497999e7079e816c1656d9',
        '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'),
    'ratio_calculator.py': (
        '64f8a8074ad235da54b13c73027661d2f58c8c7a1a3b5815e57f0ceecf45d82e',
        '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'
        '8FEltqxhKNgLQ+xRwlCxKBuWwf8AKTCCJA=='),
}
# VENDOR-END


# ---- small general parts ------------------------------------------------------------------------------------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _is_num(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def money(value: float, signed: bool = False) -> str:
    """Whole dollars, half up: $1,480,000 / -$28,000; with `signed` a gain shows its plus."""
    whole = int(Decimal(repr(float(value))).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    sign = '-' if whole < 0 else ('+' if signed and whole > 0 else '')
    return '%s$%s' % (sign, format(abs(whole), ','))


def dec(value: float, places: int = 2, signed: bool = False) -> str:
    quant = Decimal(1).scaleb(-places)
    rounded = Decimal(repr(float(value))).quantize(quant, rounding=ROUND_HALF_UP)
    if rounded == 0:
        rounded = abs(rounded)
    return ('+' if signed and rounded > 0 else '') + format(rounded, 'f')


def pct(fraction: float, signed: bool = False) -> str:
    """A fraction as a percentage with two decimals: 0.0866 -> 8.66%."""
    return dec(float(fraction) * 100, 2, signed) + '%'


def pct_points(value: float, signed: bool = False) -> str:
    """A number that already is a percentage: 8.33 -> 8.33%."""
    return dec(value, 2, signed) + '%'


def _close(mine: object, theirs: object, tolerance: float = 1e-9) -> bool:
    if mine is None or theirs is None:
        return mine is None and theirs is None
    if not _is_num(mine) or not _is_num(theirs):
        return False
    return abs(mine - theirs) <= tolerance * max(1.0, abs(mine), abs(theirs))


def _near(mine: object, theirs: object, places: int) -> bool:
    """Theirs was rounded to `places`; mine was not."""
    if mine is None or theirs is None:
        return mine is None and theirs is None
    return _is_num(mine) and _is_num(theirs) and abs(mine - theirs) <= 0.5 * 10 ** -places + 1e-7 * max(1.0, abs(mine))


def _div(top: object, bottom: object) -> float | None:
    if not _is_num(top) or not _is_num(bottom) or bottom == 0:
        return None
    return top / bottom


def labelled(prefix: str, texts: list) -> str:
    """One labelled line each: R01: text. A text is one line; inner line breaks become spaces."""
    lines = ['%s%02d: %s' % (prefix, n, ' '.join(str(text).split())) for n, text in enumerate(texts, 1)]
    return '\n'.join(lines) + '\n' if lines else ''


def read_labelled(text: str) -> list:
    """[(label, text)] of every labelled line, in order."""
    return re.findall(r'(?m)^([A-Z]{1,4}\d{1,4}): (.*)$', text)


def make_store(source: bytes, pieces: list, what: str) -> str:
    """The store file the lock json_pieces_match_store reads. Every piece must be in the source byte for byte."""
    if not pieces:
        raise ValueError('there is nothing to store')
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('a label is used twice')
    rows = []
    for label, text in pieces:
        if not text or text.encode('utf-8') not in source:
            raise ValueError(f'{label} is not in {what} byte for byte; it cannot be quoted')
        rows.append('  ' + json.dumps({'id': label, 'text': text, 'sha256': _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(source).hexdigest(), ',\n'.join(rows))


def store_pieces(store: object) -> dict:
    """{id: text} of a store, in order."""
    pieces = store.get('pieces') if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError('the store was not read')
    return {piece['id']: piece['text'] for piece in pieces if isinstance(piece, dict)}


def quoted(texts: list, store: object) -> list:
    """Each text as read from a file, with the id of the stored piece that has exactly that text. A text that is
    no stored piece gets an id that is in no store, so the lock refuses it: this room reports, the lock judges."""
    known: dict = {}
    for label, text in store_pieces(store).items():
        known.setdefault(text, label)
    picks, seen, unknown = [], set(), 0
    for text in texts:
        if text in seen:
            continue
        seen.add(text)
        label = known.get(text)
        if label is None:
            unknown += 1
            label = f'NOT-IN-STORE-{unknown}'
        picks.append({'id': label, 'text': text})
    return picks


def after(marker: str, text: str) -> list:
    """What stands after `marker` on each line that starts with it, exactly as written."""
    return [line[len(marker):] for line in text.split('\n') if line.startswith(marker)]


def pick_ids(value: object) -> list:
    """Ids of [{"id": "T3"}], or of one {"id": ..}; anything else gives none."""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item['id'] for item in value if isinstance(item, dict) and isinstance(item.get('id'), str)]


# ---- the starter file ------------------------------------------------------------------------------------------

def load_bundle(raw: bytes) -> tuple:
    """(data, error). The level takes the bundled shape only: one object with a key per tool."""
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as error:
        return None, 'the starter file is not JSON: %s' % str(error)[:120]
    if not isinstance(data, dict):
        return None, 'the starter file is not one JSON object'
    return data, ''


FLAT_KEYS = ('income_statement', 'balance_sheet', 'cash_flow', 'market_data', 'historical', 'assumptions', 'line_items',
             'historical_periods', 'drivers', 'cash_flow_inputs')


def check_input(raw: bytes) -> dict:
    """Is each section there and usable, and which fields are missing, not numbers or at odds with each other.
    A problem is recorded, not fixed: the third-party scripts read a missing figure as 0 without saying so."""
    data, error = load_bundle(raw)
    problems: list = []
    sections = {name: 'missing' for name in SECTIONS}

    def problem(section: str, field: str, kind: str, detail: str) -> None:
        problems.append({'section': section, 'field': field, 'kind': kind, 'detail': detail})

    if data is None:
        problem('file', '', 'unreadable', error)
        return {'readable': False, 'sections': sections, 'problems': problems, 'problem_count': len(problems), 'notes': 0}
    flat = [key for key in FLAT_KEYS if key in data]
    if flat:
        problem('file', ', '.join(flat), 'flat-shape',
                'the file has tool keys at the top level; the scripts would then read the whole file as every '
                "tool's input (\"assumptions\" is shared by the valuation and the forecast). This level takes the bundled "
                'shape only, so the sections are read from their own keys')

    def numbers(section: str, where: str, holder: object, fields: tuple, optional: tuple = ()) -> dict:
        found = {}
        if not isinstance(holder, dict):
            problem(section, where, 'missing', 'the block is missing; the script reads every figure in it as 0')
            return found
        for field in fields + optional:
            if field not in holder:
                if field in fields:
                    problem(section, f'{where}.{field}', 'missing', 'missing; the script reads it as 0')
                continue
            if not _is_num(holder[field]):
                problem(section, f'{where}.{field}', 'not-a-number', 'is %s, not a number' % json.dumps(holder[field])[:40])
                continue
            found[field] = holder[field]
        return found

    # ratios
    part = data.get('ratio_analysis')
    if isinstance(part, dict):
        sections['ratio_analysis'] = 'ok'
        inc = numbers('ratio_analysis', 'income_statement', part.get('income_statement'),
                      ('revenue', 'cost_of_goods_sold', 'operating_income', 'net_income', 'interest_expense', 'ebitda'))
        bal = numbers('ratio_analysis', 'balance_sheet', part.get('balance_sheet'),
                      ('total_assets', 'current_assets', 'cash_and_equivalents', 'accounts_receivable', 'inventory',
                       'total_equity', 'total_debt', 'current_liabilities'))
        numbers('ratio_analysis', 'cash_flow', part.get('cash_flow'), ('operating_cash_flow',), ('total_debt_service',))
        mkt = numbers('ratio_analysis', 'market_data', part.get('market_data'), ('share_price', 'shares_outstanding'),
                      ('market_cap', 'earnings_growth_rate'))
        if not any(isinstance(part.get(key), dict) for key in ('income_statement', 'balance_sheet', 'cash_flow', 'market_data')):
            sections['ratio_analysis'] = 'unusable'
        if inc.get('revenue', 1) <= 0:
            problem('ratio_analysis', 'income_statement.revenue', 'implausible', 'revenue is zero or negative')
        if 'current_assets' in bal and 'total_assets' in bal and bal['current_assets'] > bal['total_assets']:
            problem('ratio_analysis', 'balance_sheet.current_assets', 'inconsistent', 'current assets are larger than total assets')
        parts = [bal.get(key) for key in ('cash_and_equivalents', 'accounts_receivable', 'inventory')]
        if all(_is_num(value) for value in parts) and 'current_assets' in bal and sum(parts) > bal['current_assets']:
            problem('ratio_analysis', 'balance_sheet.current_assets', 'inconsistent',
                    'cash, receivables and inventory add up to more than current assets')
        if all(key in mkt for key in ('market_cap', 'share_price', 'shares_outstanding')) and mkt['market_cap']:
            implied = mkt['share_price'] * mkt['shares_outstanding']
            if abs(implied - mkt['market_cap']) > 0.01 * abs(mkt['market_cap']):
                problem('ratio_analysis', 'market_data.market_cap', 'inconsistent',
                        'market cap given is %s; share price times shares is %s' % (money(mkt['market_cap']), money(implied)))

    # valuation
    part = data.get('dcf_valuation')
    if isinstance(part, dict):
        sections['dcf_valuation'] = 'ok'
        hist, assume = part.get('historical'), part.get('assumptions')
        revenue = hist.get('revenue') if isinstance(hist, dict) else None
        if not isinstance(hist, dict):
            sections['dcf_valuation'] = 'unusable'
            problem('dcf_valuation', 'historical', 'missing', 'the block is missing; the script stops')
        elif not isinstance(revenue, list) or not revenue or not all(_is_num(value) for value in revenue):
            sections['dcf_valuation'] = 'unusable'
            problem('dcf_valuation', 'historical.revenue', 'missing', 'past revenue must be a list of numbers; the script stops without it')
        else:
            numbers('dcf_valuation', 'historical', hist, ('net_debt', 'shares_outstanding'))
        if not isinstance(assume, dict):
            problem('dcf_valuation', 'assumptions', 'missing', 'the block is missing; the script uses its own defaults for everything')
        else:
            years = assume.get('projection_years', 5)
            if not isinstance(years, int) or isinstance(years, bool) or not 1 <= years <= 30:
                sections['dcf_valuation'] = 'unusable'
                problem('dcf_valuation', 'assumptions.projection_years', 'implausible', 'must be a whole number from 1 to 30')
                years = 0
            for field in ('revenue_growth_rates', 'fcf_margins'):
                values = assume.get(field)
                if not isinstance(values, list) or not all(_is_num(value) for value in values):
                    if field in assume:
                        sections['dcf_valuation'] = 'unusable'
                    problem('dcf_valuation', f'assumptions.{field}', 'missing', 'not a list of numbers; the script uses its default for every year')
                elif years and len(values) < years:
                    problem('dcf_valuation', f'assumptions.{field}', 'short',
                            'has %d values for %d years; the script fills the rest with its default' % (len(values), years))
            numbers('dcf_valuation', 'assumptions', assume, ('terminal_growth_rate', 'terminal_ebitda_margin', 'exit_ev_ebitda_multiple'),
                    ('default_revenue_growth', 'default_fcf_margin'))
            numbers('dcf_valuation', 'assumptions.wacc_inputs', assume.get('wacc_inputs'),
                    ('risk_free_rate', 'equity_risk_premium', 'beta', 'cost_of_debt', 'tax_rate', 'debt_weight', 'equity_weight'))

    # budget variance
    part = data.get('budget_variance')
    if isinstance(part, dict):
        items = part.get('line_items')
        if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
            sections['budget_variance'] = 'unusable'
            problem('budget_variance', 'line_items', 'missing', 'there are no line items; the script stops')
        else:
            sections['budget_variance'] = 'ok'
            names: dict = {}
            for number, item in enumerate(items, 1):
                where = 'line_items[%d]' % number
                name = item.get('name')
                if not isinstance(name, str) or not name.strip():
                    problem('budget_variance', where + '.name', 'missing', 'the line has no name; the script calls it Unknown')
                else:
                    names[name] = names.get(name, 0) + 1
                for field in ('actual', 'budget'):
                    if field not in item:
                        problem('budget_variance', f'{where}.{field}', 'missing', 'missing; the script reads it as 0')
                    elif not _is_num(item[field]):
                        sections['budget_variance'] = 'unusable'
                        problem('budget_variance', f'{where}.{field}', 'not-a-number', 'is not a number; the script would stop or go wrong')
                if item.get('prior_year') is not None and not _is_num(item.get('prior_year')):
                    sections['budget_variance'] = 'unusable'
                    problem('budget_variance', where + '.prior_year', 'not-a-number', 'is not a number')
                if not isinstance(item.get('type', 'expense'), str):
                    sections['budget_variance'] = 'unusable'
                    problem('budget_variance', where + '.type', 'not-text', 'the type is not text; the script would stop')
                for field in ('department', 'category'):
                    if field in item and not isinstance(item[field], str):
                        sections['budget_variance'] = 'unusable'
                        problem('budget_variance', f'{where}.{field}', 'not-text', 'is not text')
            for name, count in names.items():
                if count > 1:
                    problem('budget_variance', 'line_items', 'duplicate', 'the name %s is used by %d lines' % (json.dumps(name), count))
        level = part.get('materiality')
        if level is not None and not (isinstance(level, dict) and all(_is_num(level.get(key)) and level[key] >= 0 for key in ('pct', 'amount'))):
            problem('budget_variance', 'materiality', 'implausible', 'must be {"pct": number, "amount": number}; the defaults 10 and 50000 are used')

    # forecast
    part = data.get('forecast')
    if isinstance(part, dict):
        sections['forecast'] = 'ok'
        history = part.get('historical_periods')
        if not isinstance(history, list) or not all(isinstance(period, dict) and _is_num(period.get('revenue')) for period in history):
            if history is not None:
                sections['forecast'] = 'unusable'
            problem('forecast', 'historical_periods', 'missing', 'not a list of periods each with a revenue figure')
        elif len(history) < 2:
            problem('forecast', 'historical_periods', 'short', 'fewer than two past periods; no trend can be drawn')
        periods = part.get('forecast_periods', 12)
        if not isinstance(periods, int) or isinstance(periods, bool) or not 1 <= periods <= 60:
            sections['forecast'] = 'unusable'
            problem('forecast', 'forecast_periods', 'implausible', 'must be a whole number from 1 to 60')
        assume = part.get('assumptions')
        if isinstance(assume, dict) and 'forecast_periods' in assume and assume['forecast_periods'] != periods:
            problem('forecast', 'assumptions.forecast_periods', 'ignored',
                    'says %s but the script reads forecast_periods beside it (%s)' % (json.dumps(assume['forecast_periods']), json.dumps(periods)))
        numbers('forecast', 'assumptions', assume, ('revenue_growth_rate', 'gross_margin', 'opex_pct_revenue'))
        scenarios = part.get('scenarios')
        for name in ('base', 'bull', 'bear'):
            entry = scenarios.get(name) if isinstance(scenarios, dict) else None
            if not isinstance(entry, dict):
                problem('forecast', f'scenarios.{name}', 'missing', 'not defined; the script then gives it the base figures under this name')
            elif not all(_is_num(entry.get(key, 0)) for key in ('growth_adjustment', 'margin_adjustment')):
                sections['forecast'] = 'unusable'
                problem('forecast', f'scenarios.{name}', 'not-a-number', 'an adjustment is not a number')
        for name in ('units', 'pricing'):
            block = (part.get('drivers') or {}).get(name) if isinstance(part.get('drivers'), dict) else None
            if block is not None and not (isinstance(block, dict) and all(_is_num(value) for value in block.values())):
                sections['forecast'] = 'unusable'
                problem('forecast', f'drivers.{name}', 'not-a-number', 'a driver is not a number')
        cash = part.get('cash_flow_inputs')
        found = numbers('forecast', 'cash_flow_inputs', cash, ('opening_cash_balance', 'weekly_revenue', 'collection_rate', 'collection_lag_weeks',
                                                              'weekly_payroll', 'weekly_rent', 'weekly_operating', 'weekly_other'))
        if isinstance(cash, dict):
            lag = cash.get('collection_lag_weeks', 2)
            if not isinstance(lag, int) or isinstance(lag, bool) or not 0 <= lag <= 13:
                sections['forecast'] = 'unusable'
                problem('forecast', 'cash_flow_inputs.collection_lag_weeks', 'implausible', 'must be a whole number of weeks from 0 to 13')
            if any(key in cash and not _is_num(cash[key]) for key in ('opening_cash_balance', 'weekly_revenue', 'collection_rate', 'weekly_payroll',
                                                                         'weekly_rent', 'weekly_operating', 'weekly_other')):
                sections['forecast'] = 'unusable'
            if 'collection_rate' in found and not 0 < found['collection_rate'] <= 1:
                problem('forecast', 'cash_flow_inputs.collection_rate', 'implausible', 'the share collected should be above 0 and at most 1')
            extra = cash.get('one_time_items', [])
            if not isinstance(extra, list) or not all(isinstance(item, dict) and _is_num(item.get('amount', 0)) for item in extra):
                sections['forecast'] = 'unusable'
                problem('forecast', 'cash_flow_inputs.one_time_items', 'not-a-number', 'not a list of items each with an amount')
            else:
                for number, item in enumerate(extra, 1):
                    week = item.get('week')
                    if not isinstance(week, int) or isinstance(week, bool) or not 1 <= week <= 13:
                        problem('forecast', 'cash_flow_inputs.one_time_items[%d].week' % number, 'ignored',
                                'week %s is outside weeks 1 to 13; the script leaves the item out without saying so' % json.dumps(week))
    for name in SECTIONS:
        if sections[name] == 'missing':
            problem(name, '', 'section-missing', 'the starter file has no %s section; that analysis is not run' % name)
    notes = data.get('notes')
    count = len(notes) if isinstance(notes, list) else 0
    if notes is not None and not (isinstance(notes, list) and all(isinstance(note, str) and note.strip() for note in notes)):
        problem('file', 'notes', 'not-text', 'notes must be a list of sentences; they are not used')
        count = 0
    return {'readable': True, 'sections': sections, 'problems': problems, 'problem_count': len(problems), 'notes': count}


# ---- run one embedded third-party script, unmodified ---------------------------------------------------------

def vendor_source(name: str) -> bytes:
    digest, packed = VENDOR[name]
    source = zlib.decompress(base64.b64decode(packed))
    if hashlib.sha256(source).hexdigest() != digest:
        raise ValueError('the embedded copy of %s is not the file it claims to be' % name)
    return source


def run_vendor(name: str, arguments: list, files: dict) -> tuple:
    """(exit code, stdout, stderr) of the script's own main() with these command-line arguments. The script's
    open() is replaced by one that only hands out the texts in `files`: it can read nothing else and write nothing."""
    def only_these(path, mode='r', *_rest, **_more):
        if str(path) not in files or mode not in ('r', 'rt'):
            raise FileNotFoundError(str(path))
        return io.StringIO(files[str(path)])
    module = {'__name__': 'vendor_' + name[:-3], '__file__': name}
    exec(compile(vendor_source(name), name, 'exec'), module)   # the vendor file as shipped; defines, does not run
    module['open'] = only_these
    out, err, code, kept = io.StringIO(), io.StringIO(), 0, sys.argv
    sys.argv = [name] + list(arguments)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                module['main']()
            except SystemExit as stop:
                code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 1)
            except Exception as error:   # the script failed on this input: a known failure, not a crash of the level
                code = 70
                err.write('%s: %s' % (type(error).__name__, str(error)[:300]))
    finally:
        sys.argv = kept
    return code, out.getvalue(), err.getvalue()


def materiality(data: object) -> tuple:
    """(pct, amount, 'given' | 'default'). The script's own defaults are 10 percent or 50,000."""
    level = ((data or {}).get('budget_variance') or {}).get('materiality') if isinstance(data, dict) else None
    if isinstance(level, dict) and all(_is_num(level.get(key)) and level[key] >= 0 for key in ('pct', 'amount')):
        return float(level['pct']), float(level['amount']), 'given'
    return 10.0, 50000.0, 'default'


def run_tool(tool: str, raw: bytes, input_check: object) -> dict:
    """Run one tool on its own section of the starter file. The script is handed that section alone (flat shape),
    so a tool can never read another tool's keys."""
    name, section = TOOLS[tool]
    record = {'tool': tool, 'vendor_script': name, 'vendor_sha256': VENDOR[name][0], 'ran': 'no', 'why': '', 'arguments': [], 'result': {}}
    state = ((input_check or {}).get('sections') or {}).get(section) if isinstance(input_check, dict) else None
    data, error = load_bundle(raw)
    if data is None:
        record['why'] = error
        return record
    if state != 'ok':
        record['why'] = 'the %s section is %s' % (section, state or 'not checked')
        return record
    file = tool + '-input.json'
    arguments = ['--format', 'json']
    if tool == 'variance':
        level_pct, level_amount, _ = materiality(data)
        arguments += ['--threshold-pct', repr(level_pct), '--threshold-amt', repr(level_amount)]
    record['arguments'] = arguments
    code, out, err = run_vendor(name, [file] + arguments, {file: json.dumps(data[section])})
    if code != 0:
        record['why'] = 'the script stopped (exit %d): %s' % (code, ' '.join(err.split())[:300])
        return record
    try:
        record['result'] = json.loads(out)
    except ValueError:
        record['why'] = 'the script did not print JSON'
        return record
    record['ran'] = 'yes'
    record['stdout_sha256'] = _sha(out)
    return record


# ---- tie-outs: recompute independently; say what is doubtful ----------------------------------------------------

def _tie(tool: str, wrapper: object) -> dict:
    ran = isinstance(wrapper, dict) and wrapper.get('ran') == 'yes'
    return {'tool': tool, 'ran': 'yes' if ran else 'no', 'ok': True, 'checked': 0, 'mismatches': [], 'doubts': [], 'method_notes': [],
            'derived': {}, 'why_not_run': '' if ran else str((wrapper or {}).get('why') if isinstance(wrapper, dict) else 'no result')}


def _compare(tie: dict, name: str, mine: object, theirs: object, places: int | None = None) -> None:
    tie['checked'] += 1
    same = _near(mine, theirs, places) if places is not None else _close(mine, theirs)
    if not same:
        tie['mismatches'].append({'figure': name, 'recomputed': mine, 'script': theirs})
        tie['ok'] = False


RATIO_NAMES = {'roe': 'Return on Equity', 'roa': 'Return on Assets', 'gross_margin': 'Gross Margin', 'operating_margin': 'Operating Margin',
               'net_margin': 'Net Margin', 'current_ratio': 'Current Ratio', 'quick_ratio': 'Quick Ratio', 'cash_ratio': 'Cash Ratio',
               'debt_to_equity': 'Debt-to-Equity Ratio', 'interest_coverage': 'Interest Coverage Ratio', 'dscr': 'Debt Service Coverage Ratio',
               'asset_turnover': 'Asset Turnover', 'inventory_turnover': 'Inventory Turnover', 'receivables_turnover': 'Receivables Turnover',
               'dso': 'Days Sales Outstanding', 'pe_ratio': 'Price-to-Earnings Ratio', 'pb_ratio': 'Price-to-Book Ratio',
               'ps_ratio': 'Price-to-Sales Ratio', 'ev_ebitda': 'EV/EBITDA', 'peg_ratio': 'PEG Ratio'}
PERCENT_RATIOS = ('roe', 'roa', 'gross_margin', 'operating_margin', 'net_margin')


def recompute_ratios(section: dict) -> dict:
    """{key: value or None}. None = cannot be calculated (a denominator is zero or missing)."""
    def block(name: str) -> dict:
        return section.get(name) if isinstance(section.get(name), dict) else {}
    inc, bal, cash, mkt = block('income_statement'), block('balance_sheet'), block('cash_flow'), block('market_data')

    def get(holder: dict, key: str) -> float:
        return holder.get(key, 0)
    revenue, cogs, op, net = get(inc, 'revenue'), get(inc, 'cost_of_goods_sold'), get(inc, 'operating_income'), get(inc, 'net_income')
    interest, ebitda = get(inc, 'interest_expense'), get(inc, 'ebitda')
    assets, current, cash_held = get(bal, 'total_assets'), get(bal, 'current_assets'), get(bal, 'cash_and_equivalents')
    receivable, inventory, equity = get(bal, 'accounts_receivable'), get(bal, 'inventory'), get(bal, 'total_equity')
    debt, payable = get(bal, 'total_debt'), get(bal, 'current_liabilities')
    price, shares, growth = get(mkt, 'share_price'), get(mkt, 'shares_outstanding'), get(mkt, 'earnings_growth_rate')
    cap = get(mkt, 'market_cap')
    if cap == 0 and price > 0 and shares > 0:
        cap = price * shares
    service = cash.get('total_debt_service', interest)
    turnover = _div(revenue, receivable)
    eps, book = _div(net, shares), _div(equity, shares)
    pe = _div(price, eps) if eps is not None else None
    return {
        'roe': _div(net, equity), 'roa': _div(net, assets), 'gross_margin': _div(revenue - cogs, revenue),
        'operating_margin': _div(op, revenue), 'net_margin': _div(net, revenue),
        'current_ratio': _div(current, payable), 'quick_ratio': _div(current - inventory, payable), 'cash_ratio': _div(cash_held, payable),
        'debt_to_equity': _div(debt, equity), 'interest_coverage': _div(op, interest), 'dscr': _div(get(cash, 'operating_cash_flow'), service),
        'asset_turnover': _div(revenue, assets), 'inventory_turnover': _div(cogs, inventory), 'receivables_turnover': turnover,
        'dso': _div(365 * receivable, revenue) if turnover is not None and turnover > 0 else None,
        'pe_ratio': pe, 'pb_ratio': _div(price, book) if book is not None else None, 'ps_ratio': _div(cap, revenue),
        'ev_ebitda': _div(cap + debt - cash_held, ebitda),
        'peg_ratio': _div(pe, growth * 100) if pe is not None and growth > 0 else None,
    }


def tie_ratios(data: object, wrapper: object) -> dict:
    tie = _tie('ratios', wrapper)
    if tie['ran'] != 'yes':
        return tie
    section = data['ratio_analysis']
    mine = recompute_ratios(section)
    theirs = {key: entry.get('value') for group in wrapper['result'].get('categories', {}).values() for key, entry in group.items()}
    not_computable, true_zero, negative = [], [], []
    for key, value in mine.items():
        if key not in theirs:
            tie['mismatches'].append({'figure': key, 'recomputed': value, 'script': 'absent'})
            tie['ok'] = False
            continue
        _compare(tie, key, 0.0 if value is None else value, theirs[key])
        if value is None:
            not_computable.append(key)
        elif value == 0:
            true_zero.append(key)
        elif value < 0:
            negative.append(key)
    if set(theirs) - set(mine):
        tie['mismatches'].append({'figure': ', '.join(sorted(set(theirs) - set(mine))), 'recomputed': 'absent', 'script': 'present'})
        tie['ok'] = False
    tie['derived'] = {'not_computable': not_computable, 'true_zero': true_zero, 'negative': negative}
    for key in not_computable:
        tie['doubts'].append({'code': 'not-computable', 'figure': key,
                              'text': '%s cannot be calculated from this file (a figure it divides by is zero or missing, or growth is not '
                                      'positive); the script shows 0 and the words "Insufficient data to calculate".' % RATIO_NAMES[key]})
    for key in true_zero:
        tie['doubts'].append({'code': 'true-zero', 'figure': key,
                              'text': '%s really is zero here, but the script labels any zero "Insufficient data to calculate".' % RATIO_NAMES[key]})
    for key in negative:
        tie['doubts'].append({'code': 'negative', 'figure': key,
                              'text': '%s is negative. The script grades a negative figure with the same words as a low positive one '
                                      '(for debt-to-equity it even reads as conservative), so its reading of this ratio should not be relied on.'
                                      % RATIO_NAMES[key]})
    cash = section.get('cash_flow') if isinstance(section.get('cash_flow'), dict) else {}
    if 'total_debt_service' not in cash:
        tie['doubts'].append({'code': 'dscr-default', 'figure': 'dscr',
                              'text': 'Total debt service was not given, so the script divided operating cash flow by interest expense '
                                      'alone; the coverage ratio is overstated if any loan principal is repaid.'})
    tie['method_notes'] = [
        'The script grades every ratio against one fixed set of ranges that it calls industry benchmarks; they are not ranges for this '
        'kind of business.',
        'Return on equity, return on assets and the turnover ratios use the balances at the end of the period, not averages over it.',
    ]
    return tie


def recompute_dcf(section: dict) -> dict:
    hist = section.get('historical') or {}
    assume = section.get('assumptions') or {}
    inputs = assume.get('wacc_inputs') or {}
    years = assume.get('projection_years', 5)
    defaults = {'risk_free_rate': 0.04, 'equity_risk_premium': 0.06, 'beta': 1.0, 'cost_of_debt': 0.05, 'tax_rate': 0.25,
                'debt_weight': 0.30, 'equity_weight': 0.70}
    w = {key: inputs.get(key, default) for key, default in defaults.items()}
    cost_of_equity = w['risk_free_rate'] + w['beta'] * w['equity_risk_premium']
    wacc = w['equity_weight'] * cost_of_equity + w['debt_weight'] * w['cost_of_debt'] * (1 - w['tax_rate'])
    growth_rates, margins = assume.get('revenue_growth_rates') or [], assume.get('fcf_margins') or []
    revenue, revenues, flows = hist['revenue'][-1], [], []
    for year in range(years):
        growth = growth_rates[year] if year < len(growth_rates) else assume.get('default_revenue_growth', 0.05)
        margin = margins[year] if year < len(margins) else assume.get('default_fcf_margin', 0.10)
        revenue = revenue * (1 + growth)
        revenues.append(revenue)
        flows.append(revenue * margin)
    g = assume.get('terminal_growth_rate', 0.025)
    multiple = assume.get('exit_ev_ebitda_multiple', 12.0)
    terminal_ebitda = revenues[-1] * assume.get('terminal_ebitda_margin', 0.20)

    def value(rate: float, growth: float) -> float | None:
        if rate <= growth:
            return None
        present = math.fsum(flow / (1 + rate) ** (number + 1) for number, flow in enumerate(flows))
        return present + flows[-1] * (1 + growth) / (rate - growth) / (1 + rate) ** years

    present = math.fsum(flow / (1 + wacc) ** (number + 1) for number, flow in enumerate(flows))
    tv_perp = flows[-1] * (1 + g) / (wacc - g) if wacc > g else None
    tv_exit = terminal_ebitda * multiple
    discount = (1 + wacc) ** years
    ev_perp = present + (tv_perp or 0.0) / discount
    ev_exit = present + tv_exit / discount
    net_debt, shares = hist.get('net_debt', 0), hist.get('shares_outstanding', 1)
    rates = [round(wacc + step, 4) for step in (-0.02, -0.01, 0, 0.01, 0.02)]
    growths = [round(g + step, 4) for step in (-0.01, -0.005, 0, 0.005, 0.01)]
    return {'cost_of_equity': cost_of_equity, 'wacc': wacc, 'revenues': revenues, 'flows': flows, 'present_flows': present,
            'tv_perp': tv_perp, 'tv_exit': tv_exit, 'ev_perp': ev_perp, 'ev_exit': ev_exit,
            'equity_perp': ev_perp - net_debt, 'equity_exit': ev_exit - net_debt,
            'share_perp': _div(ev_perp - net_debt, shares) or 0.0, 'share_exit': _div(ev_exit - net_debt, shares) or 0.0,
            'rates': rates, 'growths': growths, 'grid': [[value(rate, growth) for growth in growths] for rate in rates],
            'terminal_ebitda': terminal_ebitda, 'multiple': multiple, 'g': g, 'years': years, 'net_debt': net_debt, 'shares': shares,
            'weights': w['debt_weight'] + w['equity_weight'], 'missing_wacc_inputs': [key for key in defaults if key not in inputs]}


def tie_dcf(data: object, wrapper: object) -> dict:
    tie = _tie('dcf', wrapper)
    if tie['ran'] != 'yes':
        return tie
    section, result = data['dcf_valuation'], wrapper['result']
    mine = recompute_dcf(section)
    _compare(tie, 'wacc', mine['wacc'], result.get('wacc'))
    for name, own, key in (('projected revenue', mine['revenues'], 'projected_revenue'), ('projected free cash flow', mine['flows'], 'projected_fcf')):
        theirs = result.get(key) or []
        if len(theirs) != len(own):
            tie['mismatches'].append({'figure': name, 'recomputed': len(own), 'script': len(theirs)})
            tie['ok'] = False
        for number, (a, b) in enumerate(zip(own, theirs), 1):
            _compare(tie, '%s year %d' % (name, number), a, b)
    for name, own, group, key in (('terminal value, perpetuity', mine['tv_perp'] or 0.0, 'terminal_value', 'perpetuity_growth'),
                                  ('terminal value, exit multiple', mine['tv_exit'], 'terminal_value', 'exit_multiple'),
                                  ('enterprise value, perpetuity', mine['ev_perp'], 'enterprise_value', 'perpetuity_growth'),
                                  ('enterprise value, exit multiple', mine['ev_exit'], 'enterprise_value', 'exit_multiple'),
                                  ('equity value, perpetuity', mine['equity_perp'], 'equity_value', 'perpetuity_growth'),
                                  ('equity value, exit multiple', mine['equity_exit'], 'equity_value', 'exit_multiple'),
                                  ('value per share, perpetuity', mine['share_perp'], 'value_per_share', 'perpetuity_growth'),
                                  ('value per share, exit multiple', mine['share_exit'], 'value_per_share', 'exit_multiple')):
        _compare(tie, name, own, (result.get(group) or {}).get(key))
    table = result.get('sensitivity_analysis') or {}
    for name, own, key in (('sensitivity discount rates', mine['rates'], 'wacc_values'), ('sensitivity growth rates', mine['growths'], 'growth_values')):
        if [round(value, 4) for value in table.get(key) or []] != own:
            tie['mismatches'].append({'figure': name, 'recomputed': own, 'script': table.get(key)})
            tie['ok'] = False
    grid = table.get('enterprise_value_table') or []
    shares_grid = table.get('share_price_table') or []
    for i, row in enumerate(mine['grid']):
        for j, cell in enumerate(row):
            theirs = grid[i][j] if i < len(grid) and j < len(grid[i]) else 'absent'
            theirs_share = shares_grid[i][j] if i < len(shares_grid) and j < len(shares_grid[i]) else 'absent'
            if cell is None:
                tie['checked'] += 1
                if theirs is not None or theirs_share is not None:
                    tie['mismatches'].append({'figure': 'sensitivity cell %d,%d' % (i + 1, j + 1), 'recomputed': None, 'script': theirs})
                    tie['ok'] = False
            else:
                _compare(tie, 'sensitivity cell %d,%d' % (i + 1, j + 1), cell, theirs, 2)
                _compare(tie, 'sensitivity share cell %d,%d' % (i + 1, j + 1), (cell - mine['net_debt']) / mine['shares'] if mine['shares'] else 0.0,
                         theirs_share, 2)
    discount = (1 + mine['wacc']) ** mine['years']
    derived = {'cost_of_equity': mine['cost_of_equity'], 'weights_sum': mine['weights'],
               'tv_share_perpetuity': _div((mine['tv_perp'] or 0.0) / discount, mine['ev_perp']),
               'tv_share_exit': _div(mine['tv_exit'] / discount, mine['ev_exit']),
               'implied_multiple_perpetuity': _div(mine['tv_perp'], mine['terminal_ebitda']) if mine['tv_perp'] is not None else None,
               'assumed_exit_multiple': mine['multiple'],
               'method_gap': _div(mine['ev_exit'] - mine['ev_perp'], mine['ev_perp'])}
    tie['derived'] = derived
    hist, assume = section.get('historical') or {}, section.get('assumptions') or {}
    if mine['tv_perp'] is None:
        tie['doubts'].append({'code': 'wacc-not-above-growth', 'figure': 'terminal value, perpetuity',
                              'text': 'The discount rate (%s) is not above the terminal growth rate (%s), so the perpetuity method has no '
                                      'answer. The script sets that terminal value to 0 without saying so, which makes its perpetuity '
                                      'enterprise value, equity value and value per share far too low; do not use them.'
                                      % (pct(mine['wacc']), pct(mine['g']))})
    if abs(mine['weights'] - 1) > 1e-6:
        tie['doubts'].append({'code': 'weights', 'figure': 'wacc',
                              'text': 'The debt and equity weights add up to %s, not 1; the script does not check this, so the discount '
                                      'rate is off.' % dec(mine['weights'], 4)})
    if mine['missing_wacc_inputs']:
        tie['doubts'].append({'code': 'wacc-defaults', 'figure': 'wacc',
                              'text': 'Not given, so the script used its own default: %s.' % ', '.join(mine['missing_wacc_inputs'])})
    for field, label in (('revenue_growth_rates', 'revenue growth'), ('fcf_margins', 'free cash flow margin')):
        given = assume.get(field) or []
        if len(given) < mine['years']:
            tie['doubts'].append({'code': 'year-defaults', 'figure': label,
                                  'text': 'Only %d of %d years have a %s figure; the script filled the rest with its default.'
                                          % (len(given), mine['years'], label)})
    if 'net_debt' not in hist:
        tie['doubts'].append({'code': 'net-debt-default', 'figure': 'equity value', 'text': 'Net debt was not given; the script used 0, so equity value equals enterprise value.'})
    if 'shares_outstanding' not in hist:
        tie['doubts'].append({'code': 'shares-default', 'figure': 'value per share', 'text': 'Shares outstanding was not given; the script used 1, so value per share is the whole equity value.'})
    share = derived['tv_share_perpetuity']
    if share is not None and share > 0.75:
        tie['doubts'].append({'code': 'terminal-heavy', 'figure': 'enterprise value, perpetuity',
                              'text': 'Terminal value is %s of the perpetuity-method enterprise value, so that value rests mostly on the '
                                      'terminal growth and discount rate assumptions.' % pct(share)})
    gap = derived['method_gap']
    if gap is not None and abs(gap) > 0.25:
        tie['doubts'].append({'code': 'methods-apart', 'figure': 'enterprise value',
                              'text': 'The two methods are far apart: the exit-multiple enterprise value is %s against the perpetuity one.'
                                      % pct(gap, signed=True)})
    if mine['equity_perp'] < 0 or mine['equity_exit'] < 0:
        tie['doubts'].append({'code': 'negative-equity', 'figure': 'equity value', 'text': 'An equity value is negative: net debt is larger than the enterprise value.'})
    tie['method_notes'] = [
        'Free cash flow is revenue times an assumed margin; it is not built up from operating profit, tax, capital spending and working capital.',
        'Cash flows are discounted as if each arrived at the end of its year.',
        'The sensitivity table uses the perpetuity method only, and its discount rates are rounded to four decimals, so its middle '
        'cell can differ slightly from the enterprise value above.',
        'The file holds no comparable companies, so the implied multiple could only be set against the assumed exit multiple.',
    ]
    return tie


def recompute_variance(section: dict, level_pct: float, level_amount: float) -> dict:
    lines = []
    for item in section['line_items']:
        actual, budget, prior = item.get('actual', 0), item.get('budget', 0), item.get('prior_year')
        kind = item.get('type', 'expense')
        amount = actual - budget
        share = _div(amount, budget)
        percent = (share or 0.0) * 100
        is_revenue = kind.lower() in REVENUE_TYPES
        good = amount > 0 if is_revenue else amount < 0
        lines.append({'name': item.get('name', 'Unknown'), 'type': kind, 'department': item.get('department', 'General'),
                      'category': item.get('category', 'Other'), 'actual': actual, 'budget': budget, 'prior_year': prior,
                      'amount': amount, 'percent': percent, 'percent_defined': share is not None, 'is_revenue': is_revenue,
                      'favorability': 'Favorable' if good else 'Unfavorable',
                      'material': abs(percent) >= level_pct or abs(amount) >= level_amount,
                      'prior_amount': None if prior is None else actual - prior,
                      'prior_percent': None if prior is None else (_div(actual - prior, prior) or 0.0) * 100})

    def group(key: str) -> dict:
        found: dict = {}
        for line in lines:
            entry = found.setdefault(line[key], {'actual': 0.0, 'budget': 0.0, 'variance': 0.0, 'favorable': 0, 'unfavorable': 0, 'lines': 0,
                                                 'revenue_lines': 0, 'expense_lines': 0})
            entry['actual'] += line['actual']
            entry['budget'] += line['budget']
            entry['variance'] += line['amount']
            entry['lines'] += 1
            entry['favorable' if line['favorability'] == 'Favorable' else 'unfavorable'] += 1
            entry['revenue_lines' if line['is_revenue'] else 'expense_lines'] += 1
        for entry in found.values():
            entry['percent'] = (_div(entry['variance'], entry['budget']) or 0.0) * 100
        return found
    revenue = [line for line in lines if line['is_revenue']]
    expense = [line for line in lines if not line['is_revenue']]
    totals = {'revenue_actual': sum(line['actual'] for line in revenue), 'revenue_budget': sum(line['budget'] for line in revenue),
              'expense_actual': sum(line['actual'] for line in expense), 'expense_budget': sum(line['budget'] for line in expense)}
    totals['revenue_variance'] = totals['revenue_actual'] - totals['revenue_budget']
    totals['expense_variance'] = totals['expense_actual'] - totals['expense_budget']
    totals['net_impact'] = totals['revenue_variance'] - totals['expense_variance']
    return {'lines': lines, 'departments': group('department'), 'categories': group('category'), 'totals': totals}


def tie_variance(data: object, wrapper: object) -> dict:
    tie = _tie('variance', wrapper)
    if tie['ran'] != 'yes':
        return tie
    section, result = data['budget_variance'], wrapper['result']
    level_pct, level_amount, origin = materiality(data)
    mine = recompute_variance(section, level_pct, level_amount)
    theirs = result.get('all_variances') or []
    if len(theirs) != len(mine['lines']):
        tie['mismatches'].append({'figure': 'number of lines', 'recomputed': len(mine['lines']), 'script': len(theirs)})
        tie['ok'] = False
    for number, (own, other) in enumerate(zip(mine['lines'], theirs), 1):
        where = 'line %d (%s)' % (number, own['name'])
        _compare(tie, where + ' variance', own['amount'], other.get('budget_variance_amount'))
        _compare(tie, where + ' percent', own['percent'], other.get('budget_variance_pct'), 2)
        if own['prior_year'] is not None:
            _compare(tie, where + ' change on last year', own['prior_amount'], other.get('prior_year_variance_amount'))
            _compare(tie, where + ' percent on last year', own['prior_percent'], other.get('prior_year_variance_pct'), 2)
        for field, value in (('favorability', own['favorability']), ('is_material', own['material'])):
            tie['checked'] += 1
            if other.get(field) != value:
                tie['mismatches'].append({'figure': where + ' ' + field, 'recomputed': value, 'script': other.get(field)})
                tie['ok'] = False
    material = [line['name'] for line in mine['lines'] if line['material']]
    if [entry.get('name') for entry in result.get('material_variances') or []] != material:
        tie['mismatches'].append({'figure': 'material lines', 'recomputed': material, 'script': 'another list'})
        tie['ok'] = False
    for label, own_groups, key in (('department', mine['departments'], 'department_summary'), ('category', mine['categories'], 'category_summary')):
        other_groups = result.get(key) or {}
        if list(other_groups) != list(own_groups):
            tie['mismatches'].append({'figure': label + ' names', 'recomputed': list(own_groups), 'script': list(other_groups)})
            tie['ok'] = False
            continue
        for name, own in own_groups.items():
            other = other_groups[name]
            _compare(tie, '%s %s actual' % (label, name), own['actual'], other.get('total_actual'))
            _compare(tie, '%s %s budget' % (label, name), own['budget'], other.get('total_budget'))
            _compare(tie, '%s %s variance' % (label, name), own['variance'], other.get('total_variance'))
            _compare(tie, '%s %s percent' % (label, name), own['percent'], other.get('variance_pct'), 2)
            if label == 'department':
                _compare(tie, 'department %s favorable lines' % name, own['favorable'], other.get('favorable_count'))
                _compare(tie, 'department %s unfavorable lines' % name, own['unfavorable'], other.get('unfavorable_count'))
    summary, totals = result.get('executive_summary') or {}, mine['totals']
    for name, own, other in (('revenue actual', totals['revenue_actual'], (summary.get('revenue') or {}).get('actual')),
                             ('revenue budget', totals['revenue_budget'], (summary.get('revenue') or {}).get('budget')),
                             ('revenue variance', totals['revenue_variance'], (summary.get('revenue') or {}).get('variance_amount')),
                             ('expense actual', totals['expense_actual'], (summary.get('expenses') or {}).get('actual')),
                             ('expense budget', totals['expense_budget'], (summary.get('expenses') or {}).get('budget')),
                             ('expense variance', totals['expense_variance'], (summary.get('expenses') or {}).get('variance_amount')),
                             ('net impact', totals['net_impact'], summary.get('net_impact')),
                             ('line count', len(mine['lines']), summary.get('total_line_items')),
                             ('material count', len(material), summary.get('material_variances_count'))):
        _compare(tie, name, own, other)
    _compare(tie, 'revenue percent', (_div(totals['revenue_variance'], totals['revenue_budget']) or 0.0) * 100, (summary.get('revenue') or {}).get('variance_pct'), 2)
    _compare(tie, 'expense percent', (_div(totals['expense_variance'], totals['expense_budget']) or 0.0) * 100, (summary.get('expenses') or {}).get('variance_pct'), 2)
    on_budget = [line['name'] for line in mine['lines'] if line['amount'] == 0]
    zero_budget = [line['name'] for line in mine['lines'] if not line['percent_defined']]
    odd_types = sorted({line['type'] for line in mine['lines'] if line['type'].lower() not in REVENUE_TYPES + ('expense',)})
    mixed_departments = [name for name, entry in mine['departments'].items() if entry['revenue_lines'] and entry['expense_lines']]
    mixed_categories = [name for name, entry in mine['categories'].items() if entry['revenue_lines'] and entry['expense_lines']]
    no_prior = [line['name'] for line in mine['lines'] if line['prior_year'] is None]
    tie['derived'] = {'materiality_pct': level_pct, 'materiality_amount': level_amount, 'materiality_from': origin, 'on_budget': on_budget,
                      'zero_budget': zero_budget, 'mixed_departments': mixed_departments, 'mixed_categories': mixed_categories,
                      'material': material, 'no_prior_year': no_prior}
    if origin == 'default':
        tie['doubts'].append({'code': 'default-materiality', 'figure': 'material',
                              'text': 'The file sets no materiality level, so the script\'s own defaults were used: %s or %s.'
                                      % (pct_points(level_pct), money(level_amount))})
    for name in on_budget:
        tie['doubts'].append({'code': 'on-budget-called-unfavorable', 'figure': name,
                              'text': '%s came in exactly on budget, but the script labels and counts it "Unfavorable" (it has no label for '
                                      'no variance).' % name})
    for name in zero_budget:
        tie['doubts'].append({'code': 'zero-budget', 'figure': name,
                              'text': '%s has a budget of 0, so no percentage exists; the script shows 0%% and can only call the line '
                                      'material by its dollar amount.' % name})
    for kind in odd_types:
        tie['doubts'].append({'code': 'type-treated-as-expense', 'figure': kind,
                              'text': 'The line type "%s" is not one the script knows as revenue (revenue, income, sales), so it treated '
                                      'those lines as expenses: over budget counts as unfavorable.' % kind})
    for label, names in (('department', mixed_departments), ('category', mixed_categories)):
        for name in names:
            tie['doubts'].append({'code': 'mixed-' + label, 'figure': name,
                                  'text': 'The %s %s holds both revenue and expense lines. The script adds them into one actual, one budget '
                                          'and one variance, so those totals and their percentage do not say whether it was over or under '
                                          'budget.' % (label, name)})
    if no_prior:
        tie['doubts'].append({'code': 'no-prior-year', 'figure': 'prior year', 'text': 'No prior-year figure was given for: %s.' % ', '.join(no_prior)})
    tie['method_notes'] = ['Favorable means revenue above budget or an expense below budget. Net impact is the revenue variance less the expense variance.']
    return tie


def _regression(values: list) -> tuple:
    count = len(values)
    if count < 2:
        return 0.0, 0.0, 0.0
    xs = list(range(1, count + 1))
    mean_x, mean_y = math.fsum(xs) / count, math.fsum(values) / count
    sxy = math.fsum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values))
    sxx = math.fsum((x - mean_x) ** 2 for x in xs)
    syy = math.fsum((y - mean_y) ** 2 for y in values)
    slope = sxy / sxx if sxx else 0.0
    return slope, mean_y - slope * mean_x, (sxy ** 2 / (sxx * syy) if sxx * syy else 0.0) if syy > 0 else 0.0


def recompute_forecast(section: dict) -> dict:
    history = section.get('historical_periods') or []
    assume, drivers = section.get('assumptions') or {}, section.get('drivers') or {}
    scenarios, periods = section.get('scenarios') or {}, section.get('forecast_periods', 12)
    revenues = [period.get('revenue', 0) for period in history]
    slope, intercept, fit = _regression([float(value) for value in revenues])
    growths = [(revenues[i] - revenues[i - 1]) / revenues[i - 1] for i in range(1, len(revenues)) if revenues[i - 1] > 0]
    average = math.fsum(revenues) / len(revenues) if revenues else 0.0
    trend = {'slope': slope, 'intercept': intercept, 'fit': fit, 'growths': growths,
             'average_growth': math.fsum(growths) / len(growths) if growths else 0.0,
             'last_four': [value / average for value in revenues[-4:]] if len(revenues) >= 4 and average > 0 else [],
             'direction': 'upward' if slope > 0 else 'downward' if slope < 0 else 'flat'}
    units, pricing = drivers.get('units') or {}, drivers.get('pricing') or {}
    by_driver = bool(units) and bool(pricing)

    def scenario(name: str) -> dict:
        adjust = scenarios.get(name) or {}
        growth = assume.get('revenue_growth_rate', 0.05) + adjust.get('growth_adjustment', 0.0)
        margin = assume.get('gross_margin', 0.40) + adjust.get('margin_adjustment', 0.0)
        opex_share = assume.get('opex_pct_revenue', 0.25)
        months = []
        if by_driver:
            count, price = units.get('base_units', 1000), pricing.get('base_price', 100)
            unit_growth = units.get('growth_rate', 0.03) + adjust.get('growth_adjustment', 0.0)
            for month in range(1, periods + 1):
                count = count * (1 + unit_growth / 12)
                if month % 12 == 0:
                    price = price * (1 + pricing.get('annual_increase', 0.02))
                months.append(count * price)
        else:
            revenue = revenues[-1] if revenues else 0.0
            step = (1 + growth) ** (1 / 12) - 1
            for _month in range(periods):
                revenue = revenue * (1 + step)
                months.append(revenue)
        rows = [{'revenue': value, 'gross_profit': value - value * (1 - margin),
                 'operating_income': (value - value * (1 - margin)) - value * opex_share} for value in months]
        return {'growth': growth, 'margin': margin, 'rows': rows,
                'total_revenue': math.fsum(round(row['revenue'], 2) for row in rows),
                'total_operating_income': math.fsum(round(row['operating_income'], 2) for row in rows)}
    cash = section.get('cash_flow_inputs') or {}
    lag, rate, weekly = cash.get('collection_lag_weeks', 2), cash.get('collection_rate', 0.85), cash.get('weekly_revenue', 0)
    spend = cash.get('weekly_payroll', 0) + cash.get('weekly_rent', 0) + cash.get('weekly_operating', 0) + cash.get('weekly_other', 0)
    balance, weeks = cash.get('opening_cash_balance', 0), []
    for week in range(1, 14):
        collected = weekly * rate if week > lag else 0.0
        extra_in = math.fsum(item.get('amount', 0) for item in cash.get('one_time_items') or [] if item.get('week') == week and item.get('amount', 0) > 0)
        extra_out = math.fsum(-item.get('amount', 0) for item in cash.get('one_time_items') or [] if item.get('week') == week and item.get('amount', 0) <= 0)
        balance += collected + extra_in - spend - extra_out
        weeks.append({'inflows': collected + extra_in, 'outflows': spend + extra_out, 'net': collected + extra_in - spend - extra_out, 'balance': balance})
    lowest = min(week['balance'] for week in weeks)
    return {'trend': trend, 'by_driver': by_driver, 'scenario': scenario, 'weeks': weeks, 'closing': balance, 'lowest': lowest,
            'lowest_week': 1 + [week['balance'] for week in weeks].index(lowest), 'spend': spend, 'lag': lag, 'rate': rate,
            'weekly': weekly, 'opening': cash.get('opening_cash_balance', 0), 'periods': periods, 'revenues': revenues,
            'never_collected': weekly * (1 - rate) * max(0, 13 - lag), 'runway': round(balance / spend) if spend > 0 else None}


def tie_forecast(data: object, wrapper: object) -> dict:
    tie = _tie('forecast', wrapper)
    if tie['ran'] != 'yes':
        return tie
    section, result = data['forecast'], wrapper['result']
    mine = recompute_forecast(section)
    trend = result.get('trend_analysis') or {}
    if 'error' in trend:
        tie['doubts'].append({'code': 'no-history', 'figure': 'trend', 'text': 'No past periods were given; there is no trend, and the forecast starts from 0 unless unit and price drivers are given.'})
    else:
        own, other = mine['trend'], trend.get('trend') or {}
        _compare(tie, 'trend slope', own['slope'], other.get('slope'), 2)
        _compare(tie, 'trend intercept', own['intercept'], other.get('intercept'), 2)
        _compare(tie, 'trend fit', own['fit'], other.get('r_squared'), 4)
        _compare(tie, 'average growth', own['average_growth'], trend.get('average_growth_rate'), 4)
        tie['checked'] += 1
        if other.get('direction') != own['direction']:
            tie['mismatches'].append({'figure': 'trend direction', 'recomputed': own['direction'], 'script': other.get('direction')})
            tie['ok'] = False
        for name, a, b in (('growth rates', own['growths'], trend.get('growth_rates') or []), ('last-four index', own['last_four'], trend.get('seasonality_index') or [])):
            if len(a) != len(b):
                tie['mismatches'].append({'figure': name, 'recomputed': len(a), 'script': len(b)})
                tie['ok'] = False
            for number, (x, y) in enumerate(zip(a, b), 1):
                _compare(tie, '%s %d' % (name, number), x, y, 4)
    compared = (result.get('scenario_comparison') or {}).get('scenarios') or {}
    for name in ('base', 'bull', 'bear'):
        own, other = mine['scenario'](name), compared.get(name) or {}
        _compare(tie, name + ' growth', own['growth'], other.get('growth_rate'), 4)
        _compare(tie, name + ' margin', own['margin'], other.get('gross_margin'), 4)
        rows = other.get('forecast_periods') or []
        if len(rows) != len(own['rows']):
            tie['mismatches'].append({'figure': name + ' months', 'recomputed': len(own['rows']), 'script': len(rows)})
            tie['ok'] = False
        for number, (a, b) in enumerate(zip(own['rows'], rows), 1):
            for field in ('revenue', 'gross_profit', 'operating_income'):
                _compare(tie, '%s month %d %s' % (name, number, field), a[field], b.get(field), 2)
        _compare(tie, name + ' total revenue', own['total_revenue'], other.get('total_revenue'), 2)
        _compare(tie, name + ' total operating income', own['total_operating_income'], other.get('total_operating_income'), 2)
        _compare(tie, name + ' average month', own['total_revenue'] / len(own['rows']) if own['rows'] else 0.0, other.get('average_monthly_revenue'), 2)
    cash = result.get('rolling_cash_flow') or {}
    rows = cash.get('weekly_projections') or []
    if len(rows) != 13:
        tie['mismatches'].append({'figure': 'weeks', 'recomputed': 13, 'script': len(rows)})
        tie['ok'] = False
    for number, (a, b) in enumerate(zip(mine['weeks'], rows), 1):
        _compare(tie, 'week %d inflows' % number, a['inflows'], b.get('total_inflows'), 2)
        _compare(tie, 'week %d outflows' % number, a['outflows'], b.get('total_outflows'), 2)
        _compare(tie, 'week %d net' % number, a['net'], b.get('net_cash_flow'), 2)
        _compare(tie, 'week %d balance' % number, a['balance'], b.get('closing_balance'), 2)
    _compare(tie, 'closing balance', mine['closing'], cash.get('closing_balance'), 2)
    _compare(tie, 'lowest balance', mine['lowest'], cash.get('minimum_balance'), 2)
    _compare(tie, 'lowest balance week', mine['lowest_week'], cash.get('minimum_balance_week'))
    _compare(tie, 'runway', mine['runway'], cash.get('cash_runway_weeks'))
    # the script's own totals are sums of rounded weeks; the roll must still close: opening + in - out = closing
    if _is_num(cash.get('total_inflows')) and _is_num(cash.get('total_outflows')):
        _compare(tie, 'cash roll', mine['opening'] + cash['total_inflows'] - cash['total_outflows'], cash.get('closing_balance'), 1)
    scenarios = section.get('scenarios') or {}
    undefined = [name for name in ('base', 'bull', 'bear') if not isinstance(scenarios.get(name), dict)]
    below_zero = [number for number, week in enumerate(mine['weeks'], 1) if week['balance'] < 0]
    tie['derived'] = {'by_driver': mine['by_driver'], 'never_collected': mine['never_collected'], 'weeks_below_zero': below_zero,
                      'undefined_scenarios': undefined, 'weekly_spend': mine['spend'], 'collection_rate': mine['rate'], 'lag_weeks': mine['lag']}
    for name in undefined:
        if name != 'base':
            tie['doubts'].append({'code': 'scenario-undefined', 'figure': name,
                                  'text': 'The %s scenario is not defined in the file; the figures under that name are the base case again.' % name})
    if mine['by_driver'] and mine['revenues']:
        first = mine['scenario']('base')['rows'][0]['revenue'] if mine['periods'] else 0.0
        tie['doubts'].append({'code': 'history-unused', 'figure': 'forecast',
                              'text': 'Units and price are given, so the script forecasts units times price and does not use past revenue: '
                                      'month 1 is %s against %s in the last past period. Check that both are for the same length of period.'
                                      % (money(first), money(mine['revenues'][-1]))})
    if not mine['by_driver'] and mine['revenues']:
        tie['doubts'].append({'code': 'period-length', 'figure': 'forecast',
                              'text': 'The script starts from the last past period (%s) and grows it as if every period were a month. '
                                      'That is only right when the past periods are months.' % money(mine['revenues'][-1])})
    if mine['weekly'] and mine['rate'] < 1:
        tie['doubts'].append({'code': 'never-collected', 'figure': 'cash',
                              'text': 'The script collects %s of each week\'s revenue and never collects the rest: %s is left out of the '
                                      'cash plan over the weeks shown. If that share is paid late rather than lost, cash is understated.'
                                      % (pct(mine['rate']), money(mine['never_collected']))})
    if mine['weekly'] and mine['lag'] > 0:
        tie['doubts'].append({'code': 'no-opening-receivables', 'figure': 'cash',
                              'text': 'Weeks 1 to %d show no collections at all: money already owed by customers at the start is not in '
                                      'the script\'s plan, so early cash is understated.' % mine['lag']})
    if below_zero:
        tie['doubts'].append({'code': 'cash-below-zero', 'figure': 'cash', 'text': 'Cash goes below zero in week %d of the plan.' % below_zero[0]})
    tie['method_notes'] = [
        'What the script calls a seasonality index is the last four past periods divided by the average of all past periods; with a rising '
        'trend it rises too, so it does not show seasons.',
        'Cash runway is the closing balance divided by weekly spending, rounded; money coming in is ignored.',
        'Operating costs are a fixed share of revenue in every scenario; only growth and gross margin change between scenarios.',
    ]
    if mine['by_driver']:
        tie['method_notes'].append('Unit growth is the yearly rate divided by 12 each month, and the price rises once, in month 12.')
    return tie


# ---- figures: one labelled line each ----------------------------------------------------------------------------

def _not_run(prefix: str, what: str, wrapper: object) -> str:
    why = (wrapper or {}).get('why') if isinstance(wrapper, dict) else ''
    return labelled(prefix, ['%s: not run (%s).' % (what, why or 'no result')])


def fig_ratios(wrapper: object, tie: object) -> str:
    if not isinstance(wrapper, dict) or wrapper.get('ran') != 'yes':
        return _not_run('R', 'Ratios', wrapper)
    unclear = set(((tie or {}).get('derived') or {}).get('not_computable') or [])
    lines = []
    for group in wrapper['result']['categories'].values():
        for key, entry in group.items():
            if key in unclear:
                lines.append('%s: not computable from this file. Formula: %s.' % (entry['name'], entry['formula']))
                continue
            value = pct(entry['value']) if key in PERCENT_RATIOS else dec(entry['value'], 2) + (' days' if key == 'dso' else '')
            lines.append('%s: %s. Formula: %s. The script reads this as: %s.' % (entry['name'], value, entry['formula'], entry['interpretation']))
    return labelled('R', lines)


def fig_dcf(wrapper: object, tie: object) -> str:
    if not isinstance(wrapper, dict) or wrapper.get('ran') != 'yes':
        return _not_run('D', 'Valuation', wrapper)
    result, derived = wrapper['result'], (tie or {}).get('derived') or {}
    lines = ['Discount rate (weighted average cost of capital): %s. Cost of equity: %s.' % (pct(result['wacc']), pct(derived.get('cost_of_equity', 0)))]
    for number, (revenue, flow) in enumerate(zip(result['projected_revenue'], result['projected_fcf']), 1):
        lines.append('Projection year %d: revenue %s, free cash flow %s.' % (number, money(revenue), money(flow)))
    no_perpetuity = derived.get('implied_multiple_perpetuity') is None
    for title, key in (('Terminal value', 'terminal_value'), ('Enterprise value', 'enterprise_value'), ('Equity value', 'equity_value')):
        lines.append('%s: perpetuity growth method %s%s; exit multiple method %s.'
                     % (title, money(result[key]['perpetuity_growth']), ' (not valid, see the doubts)' if no_perpetuity else '',
                        money(result[key]['exit_multiple'])))
    lines.append('Value per share: perpetuity growth method $%s%s; exit multiple method $%s.'
                 % (dec(result['value_per_share']['perpetuity_growth']), ' (not valid, see the doubts)' if no_perpetuity else '',
                    dec(result['value_per_share']['exit_multiple'])))
    table = result['sensitivity_analysis']
    heads = ' / '.join(pct(growth) for growth in table['growth_values'])
    for rate, row in zip(table['wacc_values'], table['enterprise_value_table']):
        lines.append('Enterprise value at a discount rate of %s, for terminal growth of %s: %s.'
                     % (pct(rate), heads, ' / '.join('no answer' if cell is None else money(cell) for cell in row)))
    if derived.get('tv_share_perpetuity') is not None and not no_perpetuity:
        lines.append('Check: terminal value is %s of enterprise value by the perpetuity method and %s by the exit multiple method.'
                     % (pct(derived['tv_share_perpetuity']), pct(derived.get('tv_share_exit') or 0)))
        lines.append('Check: the perpetuity method implies a terminal value of %s times EBITDA; the assumed exit multiple is %s.'
                     % (dec(derived['implied_multiple_perpetuity']), dec(derived['assumed_exit_multiple'])))
    return labelled('D', lines)


def variance_line(entry: dict, on_budget: bool = False, zero_budget: bool = False) -> str:
    """The script's own figures and label. Where its label or percentage is known to mislead (a line exactly on
    budget, a budget of 0) the line says so itself; the figure is not changed."""
    percent = 'no percentage, the budget is 0' if zero_budget else pct_points(entry['budget_variance_pct'], signed=True)
    label = 'on budget (the script labels it unfavorable)' if on_budget else entry['favorability'].lower()
    return ('%s (%s, %s): actual %s, budget %s, variance %s (%s), %s%s.'
            % (entry['name'], entry['department'], entry['category'], money(entry['actual']), money(entry['budget']),
               money(entry['budget_variance_amount'], signed=True), percent, label, ', material' if entry['is_material'] else ''))


def fig_variance(wrapper: object, tie: object) -> str:
    """Four labelled groups in one file: VS summary, VL one per line item (same order as the file), VY prior year,
    VD departments, VC categories."""
    if not isinstance(wrapper, dict) or wrapper.get('ran') != 'yes':
        return _not_run('VS', 'Budget variance', wrapper)
    result, derived = wrapper['result'], (tie or {}).get('derived') or {}
    summary = result['executive_summary']
    head = ['%s, %s.' % (summary['company'], summary['period'])]
    for title, key in (('Revenue', 'revenue'), ('Expenses', 'expenses')):
        part = summary[key]
        head.append('%s in total: actual %s, budget %s, variance %s (%s).'
                    % (title, money(part['actual']), money(part['budget']), money(part['variance_amount'], signed=True),
                       pct_points(part['variance_pct'], signed=True)))
    head.append('Net impact on profit against budget: %s.' % money(summary['net_impact'], signed=True))
    on_budget, zero_budget = derived.get('on_budget') or [], derived.get('zero_budget') or []
    mixed = set(derived.get('mixed_departments') or []), set(derived.get('mixed_categories') or [])
    head.append('Line items: %d. Material: %d. Favorable: %d. Unfavorable: %d%s. A line is material at %s or more, or %s or more.'
                % (summary['total_line_items'], summary['material_variances_count'], summary['favorable_count'], summary['unfavorable_count'],
                   ' (the script counts lines that are exactly on budget as unfavorable; there are %d)' % len(on_budget) if on_budget else '',
                   pct_points(derived.get('materiality_pct', summary['materiality_thresholds']['percentage'])),
                   money(derived.get('materiality_amount', summary['materiality_thresholds']['amount']))))
    prior = ['%s against the same period last year: actual %s, last year %s, change %s (%s).'
             % (entry['name'], money(entry['actual']), money(entry['prior_year']), money(entry['prior_year_variance_amount'], signed=True),
                pct_points(entry['prior_year_variance_pct'], signed=True))
             for entry in result['all_variances'] if entry.get('prior_year') is not None]
    mixes = ' These totals mix revenue and expense lines; see the doubts.'
    departments = ['Department %s: actual %s, budget %s, variance %s (%s); favorable lines %d, unfavorable lines %d.%s'
                   % (name, money(part['total_actual']), money(part['total_budget']), money(part['total_variance'], signed=True),
                      pct_points(part['variance_pct'], signed=True), part['favorable_count'], part['unfavorable_count'],
                      mixes if name in mixed[0] else '')
                   for name, part in result['department_summary'].items()]
    categories = ['Category %s: actual %s, budget %s, variance %s (%s).%s'
                  % (name, money(part['total_actual']), money(part['total_budget']), money(part['total_variance'], signed=True),
                     pct_points(part['variance_pct'], signed=True), mixes if name in mixed[1] else '')
                  for name, part in result['category_summary'].items()]
    lines = [variance_line(entry, entry['name'] in on_budget, entry['name'] in zero_budget) for entry in result['all_variances']]
    return (labelled('VS', head) + labelled('VL', lines) + labelled('VY', prior)
            + labelled('VD', departments) + labelled('VC', categories))


def fig_forecast(wrapper: object, tie: object) -> str:
    """FT trend, FS scenarios, FM base-case months, FC cash summary, FW weeks."""
    if not isinstance(wrapper, dict) or wrapper.get('ran') != 'yes':
        return _not_run('FT', 'Forecast', wrapper)
    result = wrapper['result']
    trend, lines_trend = result['trend_analysis'], []
    if 'error' not in trend:
        lines_trend.append('Revenue over the %d past periods: %s trend, %s per period, fit (R-squared) %s.'
                           % (len(trend['historical_revenues']), trend['trend']['direction'], money(trend['trend']['slope'], signed=True),
                              dec(trend['trend']['r_squared'], 4)))
        lines_trend.append('Average growth from one past period to the next: %s.' % pct(trend['average_growth_rate'], signed=True))
        if trend['seasonality_index']:
            lines_trend.append('Last four past periods against the average of all past periods: %s.'
                               % ' / '.join(dec(value, 2) for value in trend['seasonality_index']))
    else:
        lines_trend.append('No past periods were given, so there is no trend.')
    scenarios = result['scenario_comparison']['scenarios']
    months = len(scenarios['base']['forecast_periods'])
    lines_scenario = ['Scenario %s: growth %s, gross margin %s; over %d months revenue %s, operating income %s, average month %s.'
                      % (name, pct(part['growth_rate']), pct(part['gross_margin']), months, money(part['total_revenue']),
                         money(part['total_operating_income']), money(part['average_monthly_revenue']))
                      for name, part in scenarios.items()]
    lines_month = ['Base case, month %d: revenue %s, gross profit %s, operating income %s.'
                   % (row['period'], money(row['revenue']), money(row['gross_profit']), money(row['operating_income']))
                   for row in scenarios['base']['forecast_periods']]
    cash = result['rolling_cash_flow']
    lines_cash = ['Cash over %d weeks: opening %s, closing %s, net change %s; lowest balance %s, in week %d.'
                  % (cash['weeks'], money(cash['opening_balance']), money(cash['closing_balance']), money(cash['net_change'], signed=True),
                     money(cash['minimum_balance']), cash['minimum_balance_week'])]
    if cash.get('cash_runway_weeks') is not None:
        lines_cash.append('Cash runway by the script\'s measure, in weeks: %d.' % cash['cash_runway_weeks'])
    lines_week = ['Week %d: in %s, out %s, net %s, balance %s%s.'
                  % (week['week'], money(week['total_inflows']), money(week['total_outflows']), money(week['net_cash_flow'], signed=True),
                     money(week['closing_balance']), ' (%s)' % week['notes'] if week['notes'] else '')
                  for week in cash['weekly_projections']]
    return (labelled('FT', lines_trend) + labelled('FS', lines_scenario) + labelled('FM', lines_month) + labelled('FC', lines_cash)
            + labelled('FW', lines_week))


TOOL_TITLES = {'ratios': 'Ratios', 'dcf': 'Valuation', 'variance': 'Budget variance', 'forecast': 'Forecast'}


def fig_known(input_check: object, ties: list) -> str:
    """KP input problems, KD doubts, KM method notes. Every one of them reaches the report."""
    problems = ['Input problem, %s%s: %s.' % (entry['section'], (' ' + entry['field']) if entry.get('field') else '', entry['detail'].rstrip('.'))
                for entry in (input_check or {}).get('problems') or []]
    doubts, notes = [], []
    for tie in ties:
        title = TOOL_TITLES.get((tie or {}).get('tool'), 'Analysis')
        doubts += ['Doubt, %s: %s' % (title.lower(), entry['text']) for entry in (tie or {}).get('doubts') or []]
        notes += ['Method note, %s: %s' % (title.lower(), text) for text in (tie or {}).get('method_notes') or []]
    return labelled('KP', problems) + labelled('KD', doubts) + labelled('KM', notes)


def figures_sheet(parts: list) -> str:
    """The figure files one after the other. This sheet is the source the store is cut from."""
    sheet = ''.join(part if part.endswith('\n') or not part else part + '\n' for part in parts)
    labels = [label for label, _text in read_labelled(sheet)]
    if len(set(labels)) != len(labels):
        raise ValueError('a label is used twice on the figures sheet')
    return sheet


def figures_store(sheet: bytes) -> str:
    return make_store(sheet, read_labelled(sheet.decode('utf-8')), 'out/figures.md')


_NUMBER = re.compile(r'[-+]?\$?\d[\d,]*(?:\.\d+)?%?')
_POSITION = re.compile(r'\A(?:Projection year|Base case, month|Week) \d+:')


def _tokens(text: str) -> list:
    """(value, decimals shown, is a percentage) of every number written in a text."""
    found = []
    for raw in _NUMBER.findall(text):
        percent = raw.endswith('%')
        body = raw.rstrip('%').replace('$', '').replace(',', '')
        if body in ('', '+', '-'):
            continue
        found.append((float(body), len(body.partition('.')[2]), percent))
    return found


def _source_numbers(value: object, into: list) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        if math.isfinite(value):
            into.append(float(value))
    elif isinstance(value, str):
        into.extend(number for number, _places, _percent in _tokens(value))
    elif isinstance(value, dict):
        into.append(float(len(value)))          # how many things there are is a number of the source too
        for key, inner in value.items():
            _source_numbers(key, into)
            _source_numbers(inner, into)
    elif isinstance(value, list):
        into.append(float(len(value)))
        for inner in value:
            _source_numbers(inner, into)


def figures_gate(sheet: str, sources: list, counts: dict) -> dict:
    """No figure without a source: every number written on the sheet is, at the precision it is written, a number of
    the starter file, a script's result or a tie-out (as it stands, or times 100 when written as a percentage).
    And the sheet has one line per thing the results hold. Different code from the code that wrote the sheet: this
    reads numbers back out of the text."""
    numbers: list = []
    for source in sources:
        _source_numbers(source, numbers)
    numbers = sorted(set(numbers))

    def has(value: float, slack: float) -> bool:
        import bisect
        at = bisect.bisect_left(numbers, value - slack)
        return at < len(numbers) and numbers[at] <= value + slack
    unsourced, checked = [], 0
    for label, text in read_labelled(sheet):
        text = _POSITION.sub('', text)          # "Week 3:" names a row; it is not a figure
        for value, places, percent in _tokens(text):
            checked += 1
            slack = 0.5 * 10 ** -places + 1e-6 * max(1.0, abs(value))
            if has(value, slack) or (percent and has(value / 100, slack / 100)):
                continue
            unsourced.append({'line': label, 'number': value})
    labels = [label for label, _text in read_labelled(sheet)]
    have = {prefix: sum(1 for label in labels if re.fullmatch(prefix + r'\d+', label)) for prefix in counts}
    wrong_counts = {prefix: {'expected': counts[prefix], 'on_sheet': have[prefix]} for prefix in counts if counts[prefix] != have[prefix]}
    return {'ok': not unsourced and not wrong_counts, 'numbers_checked': checked, 'unsourced': unsourced, 'wrong_counts': wrong_counts,
            'lines': len(labels)}


def expected_counts(input_check: object, wrappers: dict, ties: dict) -> dict:
    """How many lines of each kind the sheet must hold, counted from the results themselves."""
    def ran(tool: str) -> bool:
        return isinstance(wrappers.get(tool), dict) and wrappers[tool].get('ran') == 'yes'
    counts = {'R': 1, 'D': 1, 'VS': 1, 'VL': 0, 'VY': 0, 'VD': 0, 'VC': 0, 'FT': 1, 'FS': 0, 'FM': 0, 'FC': 0, 'FW': 0}
    if ran('ratios'):
        counts['R'] = sum(len(group) for group in wrappers['ratios']['result']['categories'].values())
    if ran('dcf'):
        result = wrappers['dcf']['result']
        derived = (ties.get('dcf') or {}).get('derived') or {}
        valid = derived.get('implied_multiple_perpetuity') is not None and derived.get('tv_share_perpetuity') is not None
        counts['D'] = 1 + len(result['projected_revenue']) + 4 + len(result['sensitivity_analysis']['wacc_values']) + (2 if valid else 0)
    if ran('variance'):
        result = wrappers['variance']['result']
        counts.update(VS=5, VL=len(result['all_variances']), VY=sum(1 for entry in result['all_variances'] if entry.get('prior_year') is not None),
                      VD=len(result['department_summary']), VC=len(result['category_summary']))
    if ran('forecast'):
        result = wrappers['forecast']['result']
        trend = result['trend_analysis']
        cash = result['rolling_cash_flow']
        counts.update(FT=1 if 'error' in trend else 2 + (1 if trend['seasonality_index'] else 0),
                      FS=len(result['scenario_comparison']['scenarios']),
                      FM=len(result['scenario_comparison']['scenarios']['base']['forecast_periods']),
                      FC=1 + (1 if cash.get('cash_runway_weeks') is not None else 0), FW=len(cash['weekly_projections']))
    counts['KP'] = len((input_check or {}).get('problems') or [])
    counts['KD'] = sum(len((tie or {}).get('doubts') or []) for tie in ties.values())
    counts['KM'] = sum(len((tie or {}).get('method_notes') or []) for tie in ties.values())
    return counts


# ---- the bookkeeper's notes -----------------------------------------------------------------------------------

NO_NOTES = 'T0: (no notes were given)\n'


def number_notes(raw: bytes) -> str:
    data, _error = load_bundle(raw)
    notes = (data or {}).get('notes')
    if not isinstance(notes, list) or not notes or not all(isinstance(note, str) and note.strip() for note in notes):
        return NO_NOTES
    return ''.join('T%d: %s\n' % (number, ' '.join(note.split())) for number, note in enumerate(notes, 1))


def notes_store(notes: bytes) -> str:
    return make_store(notes, read_labelled(notes.decode('utf-8')), 'out/notes.md')


def notes_gate(raw: bytes, notes: str) -> dict:
    """The labelled lines are the notes of the starter file: the same sentences, the same order, none lost or added."""
    data, _error = load_bundle(raw)
    given = (data or {}).get('notes')
    usable = isinstance(given, list) and bool(given) and all(isinstance(note, str) and note.strip() for note in given)
    expected = [' '.join(note.split()) for note in given] if usable else []
    lines = read_labelled(notes)
    if not usable:
        return {'ok': notes == NO_NOTES, 'notes': 0, 'wrong': [] if notes == NO_NOTES else ['there are no notes but the file is not the no-notes line']}
    wrong = []
    if [label for label, _text in lines] != ['T%d' % number for number in range(1, len(expected) + 1)]:
        wrong.append('labels do not run T1, T2, ...')
    if [text for _label, text in lines] != expected:
        wrong.append('a labelled line is not the note of the starter file')
    return {'ok': not wrong, 'notes': len(expected), 'wrong': wrong}


def have_notes(notes_store_data: object) -> bool:
    return any(label != 'T0' for label in store_pieces(notes_store_data))


# ---- explain the material variances: two pickers, one blind check, a script decides ------------------------------
#
# Round 3 (2026-11-29, after reading runs 1 to 8; see PLAYTEST.md). One room per line that picked a note and one room
# that said yes to it was a rubber stamp, and with a stricter page the right note was simply not found. Now:
#   line room   one material line (with its figures) and the notes: which note gives a reason?        -> a candidate
#   note room   one note and the names of all budget lines (no figures): which line is it about?      -> a candidate
#   blind room  one candidate: what the line is (name; income or cost) and the note, nothing else:
#               would the note push the line higher or lower, or is it unrelated?
#   script      a candidate is a reason only when the blind answer agrees with how the line really came in.
# A line with no agreeing candidate is "doubted" (candidates shown) or "unexplained"; a note in no pair is "unused".

NO_NAMES = 'LN01: No budget lines were analysed.\n'
NO_NOTE = '{"about": "no-such-note"}'


def line_names(wrapper: object) -> str:
    """One plain sentence per budget line, no figures and not how it came out: its name, and income or a cost.
    LN01 is the first line item of the file, as VL01 is on the figures sheet."""
    if not isinstance(wrapper, dict) or wrapper.get('ran') != 'yes':
        return NO_NAMES
    what = []
    for entry in wrapper['result']['all_variances']:
        income = str(entry.get('type', 'expense')).lower() in REVENUE_TYPES
        what.append('%s is a line of %s.' % (entry['name'], 'income' if income else 'cost'))
    return labelled('LN', what)


def names_store(names: bytes) -> str:
    return make_store(names, read_labelled(names.decode('utf-8')), 'out/line-names.md')


def var_list(wrapper: object, store: object) -> dict:
    """Which lines need a reason: the material ones, by the label of their line on the sheet (VL01 is the first line
    item of the file), and how each came in."""
    if not isinstance(wrapper, dict) or wrapper.get('ran') != 'yes':
        return {'asked': [], 'not_asked': [], 'material': 0, 'lines': 0, 'ran': 'no', 'direction': {}}
    pieces = store_pieces(store)
    material = ['VL%02d' % number for number, entry in enumerate(wrapper['result']['all_variances'], 1) if entry.get('is_material')]
    missing = [label for label in material if label not in pieces]
    if missing:
        raise ValueError('a material line is not on the figures sheet: ' + ', '.join(missing))
    direction = {}
    for number, entry in enumerate(wrapper['result']['all_variances'], 1):
        amount = entry.get('budget_variance_amount', 0)
        direction['VL%02d' % number] = 'above' if amount > 0 else 'below' if amount < 0 else 'on'
    return {'asked': material[:VAR_SLOTS], 'not_asked': material[VAR_SLOTS:], 'material': len(material),
            'lines': len(wrapper['result']['all_variances']), 'ran': 'yes', 'direction': {label: direction[label] for label in material}}


def var_slot(number: int, listing: object, store: object, notes: object, names: object) -> str:
    """For a line room: the line as the sheet has it, then in plain words what it is. Both pasted by id."""
    asked = (listing or {}).get('asked') or []
    if number > len(asked):
        return EMPTY_SLOT + '\n' + NO_LINE + '\n'
    if not have_notes(notes):
        return EMPTY_SLOT + '\n{"explained": "none"}\n'
    label = asked[number - 1]
    return 'Line: %s\nWhat it is: %s\n' % (store_pieces(store)[label], store_pieces(names)['LN' + label[2:]])


def slots_quoted(slots: list, store: object, names: object) -> dict:
    picks = quoted([text for slot in slots for text in after('Line: ', slot)], store)
    plain = quoted([text for slot in slots for text in after('What it is: ', slot)], names)
    return {'picks': picks, 'names': plain, 'quotes': len(picks) + len(plain),
            'empty_slots': sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))}


def note_slot(number: int, notes: object, listing: object) -> str:
    """For a note room: one note, pasted by id. No such note, or no budget lines: EMPTY-SLOT and the answer."""
    labels = [label for label in store_pieces(notes) if label != 'T0']
    if number > len(labels) or number > NOTE_SLOTS:
        return EMPTY_SLOT + '\n' + NO_NOTE + '\n'
    if not (listing or {}).get('lines'):
        return EMPTY_SLOT + '\n{"about": "none"}\n'
    return 'Note: ' + store_pieces(notes)[labels[number - 1]] + '\n'


def note_slots_quoted(slots: list, notes: object) -> dict:
    picks = quoted([text for slot in slots for text in after('Note: ', slot)], notes)
    return {'picks': picks, 'quotes': len(picks), 'empty_slots': sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))}


def collect_explained(listing: object, notes: object, answers: list) -> dict:
    """What each line room said, by the label of its line."""
    asked, known = (listing or {}).get('asked') or [], store_pieces(notes)
    rows = []
    for number, label in enumerate(asked, 1):
        answer = answers[number - 1] if number <= len(answers) else None
        said = answer.get('explained') if isinstance(answer, dict) else None
        ids = [note for note in pick_ids(answer.get('note') if isinstance(answer, dict) else None) if note in known and note != 'T0']
        rows.append({'line': label, 'slot': number, 'said': said if said in ('yes', 'none') else 'no-answer',
                     'notes': ids[:2] if said == 'yes' else [], 'more': ids[2:] if said == 'yes' else []})
    return {'rows': rows, 'asked': len(asked), 'not_asked': (listing or {}).get('not_asked') or []}


def collect_about(notes: object, names: object, answers: list) -> dict:
    """What each note room said, by the label of its note. A note room points at LN labels; LN07 is line VL07."""
    labels = [label for label in store_pieces(notes) if label != 'T0']
    known = store_pieces(names)
    rows = []
    for number, label in enumerate(labels[:NOTE_SLOTS], 1):
        answer = answers[number - 1] if number <= len(answers) else None
        said = answer.get('about') if isinstance(answer, dict) else None
        ids = [line for line in pick_ids(answer.get('line') if isinstance(answer, dict) else None) if line in known]
        rows.append({'note': label, 'slot': number, 'said': said if said in ('yes', 'none') else 'no-answer',
                     'lines': ['VL' + line[2:] for line in ids[:2]] if said == 'yes' else [],
                     'more': ['VL' + line[2:] for line in ids[2:]] if said == 'yes' else []})
    return {'rows': rows, 'asked': len(rows), 'notes_not_asked': labels[NOTE_SLOTS:]}


def candidates(listing: object, explained: object, about: object) -> dict:
    """Every (line, note) pair either kind of room pointed at, for the lines that need a reason: first the pairs of
    the line rooms in the order of the lines, then the pairs only a note room found. Pairs past the last slot are
    named, not dropped. A note that a note room placed on a line that is not material is named too."""
    asked = (listing or {}).get('asked') or []
    pairs: list = []

    def add(line: str, note: str, origin: str) -> None:
        for pair in pairs:
            if pair['line'] == line and pair['note'] == note:
                if origin not in pair['from']:
                    pair['from'] = 'both'
                return
        pairs.append({'line': line, 'note': note, 'from': origin})
    for row in (explained or {}).get('rows') or []:
        for note in row['notes']:
            add(row['line'], note, 'line-room')
    elsewhere = []
    for row in (about or {}).get('rows') or []:
        for line in row['lines']:
            if line in asked:
                add(line, row['note'], 'note-room')
            else:
                elsewhere.append({'note': row['note'], 'line': line})
    for number, pair in enumerate(pairs, 1):
        pair['slot'] = number
    return {'pairs': pairs[:PAIR_SLOTS], 'not_checked': pairs[PAIR_SLOTS:], 'on_other_lines': elsewhere, 'count': len(pairs[:PAIR_SLOTS])}


def pair_slot(number: int, cands: object, names: object, notes: object) -> str:
    """For the blind room: what the line is (its name; income or a cost) and the note. No figures, and not how the
    line came out. No such pair: EMPTY-SLOT and the answer."""
    pairs = (cands or {}).get('pairs') or []
    if number > len(pairs):
        return EMPTY_SLOT + '\n' + NOT_ASKED + '\n'
    pair = pairs[number - 1]
    return 'Budget line: %s\nNote: %s\n' % (store_pieces(names)['LN' + pair['line'][2:]], store_pieces(notes)[pair['note']])


def pairs_quoted(pairs: list, names: object, notes: object) -> dict:
    lines = quoted([text for pair in pairs for text in after('Budget line: ', pair)], names)
    said = quoted([text for pair in pairs for text in after('Note: ', pair)], notes)
    return {'lines': lines, 'notes': said, 'quotes': len(lines) + len(said)}


def collect_effects(first: int, cands: object, answers: list) -> dict:
    """What a dozen blind rooms said, by slot."""
    pairs = (cands or {}).get('pairs') or []
    said = {}
    for offset, answer in enumerate(answers):
        slot = first + offset
        if slot <= len(pairs):
            word = answer.get('effect') if isinstance(answer, dict) else None
            said[str(slot)] = word if word in ('higher', 'lower', 'unrelated', 'unknown', 'unsure') else 'no-answer'
    return {'first_slot': first, 'slots': len(answers), 'said': said}


AGREES = {('higher', 'above'), ('lower', 'below')}


def decide(listing: object, cands: object, *parts: object) -> dict:
    """One outcome per line that needs a reason. A candidate note is a reason only when the blind room, which saw
    neither the figures nor how the line came in, said the note would push the line the way it really went.
    explained: at least one such note.  doubted: candidates, none agreed.  unexplained: no candidate."""
    asked, direction = (listing or {}).get('asked') or [], (listing or {}).get('direction') or {}
    said: dict = {}
    for part in parts:
        said.update((part or {}).get('said') or {})
    rows = []
    for line in asked:
        agreed, other = [], []
        for pair in (cands or {}).get('pairs') or []:
            if pair['line'] != line:
                continue
            effect = said.get(str(pair['slot']), 'no-answer')
            entry = {'note': pair['note'], 'from': pair['from'], 'blind_room_said': effect}
            (agreed if (effect, direction.get(line)) in AGREES else other).append(entry)
        outcome = 'explained' if agreed else 'doubted' if other else 'unexplained'
        rows.append({'line': line, 'came_in': direction.get(line, 'unknown'), 'outcome': outcome,
                     'notes': [entry['note'] for entry in agreed], 'not_agreed': [entry['note'] for entry in other],
                     'detail': agreed + other})
    counts = {name: sum(1 for row in rows if row['outcome'] == name) for name in ('explained', 'doubted', 'unexplained')}
    return {'rows': rows, 'counts': counts, 'not_asked': (listing or {}).get('not_asked') or [],
            'pairs_not_checked': (cands or {}).get('not_checked') or [], 'on_other_lines': (cands or {}).get('on_other_lines') or []}


def shown_notes(row: dict) -> list:
    """The notes a line's block of the report shows: its reasons, or the candidates nobody agreed on."""
    return row['notes'] if row['outcome'] == 'explained' else row['not_agreed'] if row['outcome'] == 'doubted' else []


def explain_gate(listing: object, notes: object, explanations: object, about: object) -> dict:
    asked, known = (listing or {}).get('asked') or [], store_pieces(notes)
    rows = (explanations or {}).get('rows') or []
    wrong = []
    if [row.get('line') for row in rows] != asked:
        wrong.append('the outcomes are not one per line that needs a reason, in order')
    for row in rows:
        if row.get('outcome') not in ('explained', 'doubted', 'unexplained'):
            wrong.append('%s has no outcome' % row.get('line'))
            continue
        if any(note not in known for note in row.get('notes', []) + row.get('not_agreed', [])):
            wrong.append('%s points at a note that is not in the store' % row.get('line'))
        if (row['outcome'] == 'explained') != bool(row.get('notes')) or (row['outcome'] == 'unexplained' and row.get('not_agreed')):
            wrong.append('%s: the outcome does not match its notes' % row.get('line'))
        for entry in row.get('detail') or []:
            agrees = (entry.get('blind_room_said'), row.get('came_in')) in AGREES
            if agrees != (entry.get('note') in row.get('notes', [])):
                wrong.append('%s: a note is a reason without the blind room agreeing, or the other way round' % row.get('line'))
    counts = (explanations or {}).get('counts') or {}
    if sum(counts.get(name, 0) for name in ('explained', 'doubted', 'unexplained')) != len(asked):
        wrong.append('the counts do not add up to the lines that need a reason')
    shown = {note for row in rows if row.get('outcome') in ('explained', 'doubted') for note in shown_notes(row)}
    unused = [label for label in known if label not in shown and label != 'T0']
    return {'ok': not wrong, 'wrong': wrong, 'asked': len(asked), 'explained': counts.get('explained', 0), 'doubted': counts.get('doubted', 0),
            'unexplained': counts.get('unexplained', 0), 'not_asked': (listing or {}).get('not_asked') or [],
            'notes_shown': sorted(shown, key=lambda label: int(label[1:])), 'notes_unused': unused,
            'notes_not_asked': (about or {}).get('notes_not_asked') or [], 'pairs_not_checked': len((explanations or {}).get('pairs_not_checked') or [])}


# ---- the report: pieces pasted by id --------------------------------------------------------------------------

def _take(store: object, *prefixes: str) -> list:
    return [text for label, text in store_pieces(store).items() if re.fullmatch('(?:%s)\\d+' % '|'.join(prefixes), label)]


def _bullets(texts: list) -> str:
    return ''.join('- %s\n' % text for text in texts)


def report_ratios(store: object) -> str:
    return '## Ratios\n\n' + _bullets(_take(store, 'R'))


def report_dcf(store: object) -> str:
    return '## Valuation by discounted cash flow\n\n' + _bullets(_take(store, 'D'))


REASON_FOUND = '  Reason, from the notes:\n'
REASON_DOUBTED = ('  A note was pointed at as a reason, but a room that saw only what the line is and the note did not read it as moving '
                  'the line this way:\n')
REASON_NONE = '  Reason: none found in the notes.\n'
REASON_NOT_ASKED = '  Reason: not looked for (more material lines than this level asks about).\n'
REASON_MARKERS = {'explained': REASON_FOUND, 'doubted': REASON_DOUBTED, 'unexplained': REASON_NONE}


def reason_block(row: object, said: dict) -> str:
    """The lines under a material line: what was found, then each note it rests on, pasted whole."""
    if row is None:
        return REASON_NOT_ASKED
    return REASON_MARKERS[row['outcome']] + ''.join('  > %s\n' % said[note] for note in shown_notes(row))


def report_variance(store: object, notes: object, explanations: object, listing: object) -> str:
    pieces, said = store_pieces(store), store_pieces(notes)
    outcome = {row['line']: row for row in (explanations or {}).get('rows') or []}
    not_asked = set((listing or {}).get('not_asked') or [])
    text = '## Budget variance\n\n' + _bullets(_take(store, 'VS'))
    material = [label for label in pieces if label in outcome or label in not_asked]
    if material:
        text += '\n### Material lines and their reasons\n\n'
    for label in material:
        text += '- %s\n' % pieces[label] + reason_block(outcome.get(label), said)
    rest = [pieces[label] for label in pieces if re.fullmatch(r'VL\d+', label) and label not in material]
    if rest:
        text += '\n### Other lines\n\n' + _bullets(rest)
    for title, prefix in (('Against last year', 'VY'), ('By department', 'VD'), ('By category', 'VC')):
        if _take(store, prefix):
            text += '\n### %s\n\n' % title + _bullets(_take(store, prefix))
    return text


def report_forecast(store: object) -> str:
    text = '## Forecast and cash\n\n' + _bullets(_take(store, 'FT'))
    for title, prefix in (('Scenarios', 'FS'), ('Base case by month', 'FM'), ('Cash plan', 'FC'), ('Cash by week', 'FW')):
        if _take(store, prefix):
            text += '\n### %s\n\n' % title + _bullets(_take(store, prefix))
    return text


def report_known(store: object, notes: object, explanations: object, check: object) -> str:
    """Everything that is wrong, doubtful, missing or unexplained, in one place at the end."""
    pieces, said = store_pieces(store), store_pieces(notes)
    text = '## Known failures and doubts\n\n'
    groups = (('Problems in the starter file', _take(store, 'KP')), ('Doubts about the figures', _take(store, 'KD')),
              ('How the scripts work', _take(store, 'KM')))
    for title, lines in groups:
        text += '### %s\n\n%s\n' % (title, _bullets(lines) if lines else 'None.\n')
    rows = (explanations or {}).get('rows') or []
    for title, name in (('Material lines with no reason in the notes', 'unexplained'),
                        ('Material lines whose reason was pointed at but not agreed', 'doubted')):
        lines = [pieces[row['line']] for row in rows if row['outcome'] == name]
        text += '### %s\n\n%s\n' % (title, _bullets(lines) if lines else 'None.\n')
    not_asked = [pieces[label] for label in (check or {}).get('not_asked') or []]
    text += '### Material lines no reason was looked for\n\n%s\n' % (_bullets(not_asked) if not_asked else 'None.\n')
    unchecked = (explanations or {}).get('pairs_not_checked') or []
    text += '### Possible reasons that were pointed at but not checked\n\n%s\n' % (
        ''.join('- %s\n  > %s\n' % (pieces[pair['line']], said[pair['note']]) for pair in unchecked) if unchecked else 'None.\n')
    for title, key in (('Notes that were not used as a reason', 'notes_unused'), ('Notes no room was asked about', 'notes_not_asked')):
        lines = [said[label] for label in (check or {}).get(key) or []]
        text += '### %s\n\n%s\n' % (title, ''.join('  > %s\n' % note for note in lines) if lines else 'None.\n')
    return text


LOW_GRADES = ('Below average', 'Concern', 'High leverage', 'Elevated leverage')


def report_summary(store: object) -> str:
    """The lines a reader needs first, chosen by rule: who and when, the ratios graded low or not computable, value per
    share and its check, the variance totals and every material unfavorable line, the base scenario, the cash low point."""
    pieces = store_pieces(store)

    def first(prefix: str, starts: str = '') -> list:
        return [text for label, text in pieces.items() if re.fullmatch(prefix + r'\d+', label) and text.startswith(starts)]
    lines = first('VS')[:1]
    low = [text for text in first('R') if any('reads this as: ' + grade in text for grade in LOW_GRADES) or 'not computable' in text]
    lines += low
    lines += first('D', 'Value per share') + first('D', 'Check: terminal value')
    lines += first('VS')[1:4]
    lines += [text for text in first('VL') if text.endswith(', unfavorable, material.') or text.endswith('labels it unfavorable), material.')]
    lines += first('FS', 'Scenario base') + first('FC')[:1]
    for prefix in ('R', 'D', 'VS', 'FT'):
        lines += [text for text in first(prefix) if ': not run (' in text]
    text = '## Summary\n\n' + _bullets(lines)
    if not low and first('R') and ': not run (' not in first('R')[0]:
        text += '\nNo ratio was graded below its range by the script.\n'
    return text + '\nDoubts, problems and unexplained lines are listed at the end.\n'


FOCUS = {'ratios': 'ratios', 'valuation': 'dcf', 'variance': 'variance', 'forecast': 'forecast'}
ORDER = ('variance', 'ratios', 'forecast', 'dcf')


def report_join(summary: str, sections: dict, known: str, focus: object) -> str:
    """Summary, the four sections (the one the request asks about first), the known failures."""
    lead = FOCUS.get((focus or {}).get('focus') if isinstance(focus, dict) else None)
    order = ([lead] if lead else []) + [name for name in ORDER if name != lead]
    parts = ['# Financial analysis\n\nEvery line that starts with "- " is a figure line of the figures sheet, pasted whole. '
             'Every line that starts with ">" is a note from the starter file, pasted whole.\n', summary]
    parts += [sections[name] for name in order] + [known]
    return '\n'.join(part.rstrip('\n') + '\n' for part in parts)


def report_quoted(report: str, figures: object, notes: object) -> dict:
    lines = quoted(after('- ', report), figures)
    said = quoted(after('  > ', report), notes)
    return {'figures': lines, 'notes': said, 'has_notes': 'yes' if said else 'no', 'quotes': len(lines) + len(said)}


def report_gate(report: str, figures: object, notes: object, explanations: object, check: object) -> dict:
    """The report is the sheet and nothing else: no digit stands outside a pasted line; every line of the sheet is in
    it; every line that needs a reason carries the outcome the rooms and the script gave, with exactly those notes;
    every doubt, unexplained line and unused note is shown."""
    pieces, said = store_pieces(figures), store_pieces(notes)
    wrong = []
    pasted = after('- ', report)
    pasted_notes = after('  > ', report)
    outside = [line for line in report.split('\n') if not line.startswith('- ') and not line.startswith('  > ')]
    with_digit = [line for line in outside if re.search(r'\d', line)]
    if with_digit:
        wrong.append('a figure stands outside a pasted line: ' + with_digit[0][:80])
    texts = set(pieces.values())
    if [line for line in pasted if line not in texts]:
        wrong.append('a line marked as pasted is not a line of the figures sheet')
    left_out = [label for label, text in pieces.items() if text not in pasted]
    if left_out:
        wrong.append('lines of the figures sheet are not in the report: ' + ', '.join(left_out[:12]))
    if [note for note in pasted_notes if note not in set(said.values())]:
        wrong.append('a line marked as a note is not a note of the starter file')
    start = report.find('### Material lines and their reasons')
    section = report[start:].split('\n### ')[0].split('\n') if start >= 0 else []
    blocks: dict = {}
    for at, line in enumerate(section):
        if line.startswith('- '):
            block = []
            for following in section[at + 1:]:
                if following.startswith('- ') or not following.strip():
                    break
                block.append(following)
            blocks[line[2:]] = block
    for row in (explanations or {}).get('rows') or []:
        block = blocks.get(pieces.get(row['line'], ''))
        if block is None:
            wrong.append('%s is not under the material lines' % row['line'])
        elif '\n'.join(block) + '\n' != reason_block(row, said):
            wrong.append('%s does not carry the outcome and the notes its rooms gave' % row['line'])
    for key in ('notes_unused', 'notes_not_asked'):
        for label in (check or {}).get(key) or []:
            if said.get(label) not in pasted_notes:
                wrong.append('the note %s (%s) is not shown' % (label, key))
    known_at = report.find('## Known failures and doubts')
    tail = report[known_at:] if known_at >= 0 else ''
    for label, text in pieces.items():
        if label.startswith('K') and '- ' + text + '\n' not in tail:
            wrong.append('%s is not under the known failures' % label)
    for row in (explanations or {}).get('rows') or []:
        if row['outcome'] != 'explained' and '- ' + pieces.get(row['line'], '\x00') + '\n' not in tail:
            wrong.append('%s (%s) is not listed under the known failures' % (row['line'], row['outcome']))
    for label in (check or {}).get('not_asked') or []:
        if '- ' + pieces.get(label, '\x00') + '\n' not in tail:
            wrong.append('%s (no reason looked for) is not listed under the known failures' % label)
    return {'ok': not wrong, 'wrong': wrong, 'figure_lines_pasted': len(pasted), 'note_lines_pasted': len(pasted_notes),
            'sheet_lines': len(pieces), 'lines_outside': len([line for line in outside if line.strip()]), 'report_lines': report.count('\n')}


def quotes_gate(files: dict) -> dict:
    """Counts the quotes the read-back rooms wrote (their locks held each to its store) and names any that is in no store."""
    total, wrong = 0, []
    for name, data in files.items():
        if not isinstance(data, dict):
            wrong.append(name + ' was not read')
            continue
        for key in ('picks', 'lines', 'notes', 'figures', 'names'):
            for pick in data.get(key) or []:
                total += 1
                if not isinstance(pick, dict) or str(pick.get('id', '')).startswith('NOT-IN-STORE'):
                    wrong.append('%s holds a quote that is in no store' % name)
    return {'ok': not wrong, 'wrong': wrong, 'quotes': total, 'files': len(files)}


def receipt(report: str, input_check: object, ties: dict, figures_check: object, notes_check: object, explain_check: object,
            report_check: object, quotes_check: object) -> dict:
    """`ready` is computed from the gates, never declared: the scripts' figures were recomputed and agree, the sheet has
    no unsourced number, the report is the sheet, every quote was held to its store. Known failures do not stop the
    level; they are counted here and listed in the report."""
    def ok(value: object) -> bool:
        return isinstance(value, dict) and value.get('ok') is True
    gates = {'ratios_tie': ok(ties.get('ratios')), 'dcf_tie': ok(ties.get('dcf')), 'variance_tie': ok(ties.get('variance')),
             'forecast_tie': ok(ties.get('forecast')), 'figures': ok(figures_check), 'notes': ok(notes_check), 'explain': ok(explain_check),
             'report': ok(report_check), 'quotes': ok(quotes_check)}
    not_run = [tool for tool in ('ratios', 'dcf', 'variance', 'forecast') if (ties.get(tool) or {}).get('ran') != 'yes']
    doubts = sum(len((tie or {}).get('doubts') or []) for tie in ties.values())
    check = explain_check if isinstance(explain_check, dict) else {}
    known = {'input_problems': (input_check or {}).get('problem_count', 0) if isinstance(input_check, dict) else 0, 'doubts': doubts,
             'analyses_not_run': len(not_run), 'material_lines_unexplained': check.get('unexplained', 0),
             'material_lines_reason_doubted': check.get('doubted', 0), 'material_lines_not_asked': len(check.get('not_asked') or []),
             'notes_unused': len(check.get('notes_unused') or []), 'notes_not_asked': len(check.get('notes_not_asked') or []),
             'possible_reasons_not_checked': check.get('pairs_not_checked', 0)}
    return {'ready': all(gates.values()), 'auto_publish': False, 'gates': gates, 'analyses_not_run': not_run,
            'figures_recomputed': sum((tie or {}).get('checked', 0) for tie in ties.values()),
            'numbers_on_sheet_checked': (figures_check or {}).get('numbers_checked', 0) if isinstance(figures_check, dict) else 0,
            'quotes_held_to_a_store': (quotes_check or {}).get('quotes', 0) if isinstance(quotes_check, dict) else 0,
            'known_failures': known, 'known_failure_count': sum(known.values()),
            'material_lines_explained': check.get('explained', 0), 'word_count': len(report.split()),
            'summary': 'Financial analysis report; %d known failures or doubts are listed at its end.' % sum(known.values())}


# ---- dispatch ------------------------------------------------------------------------------------------------

STARTER = 'in/financial-data.json'
RESULT_FILES = {'ratios': 'out/ratios.json', 'dcf': 'out/dcf.json', 'variance': 'out/variance.json', 'forecast': 'out/forecast.json'}
TIE_FILES = {tool: 'out/%s-tie.json' % tool for tool in RESULT_FILES}
FIG_FILES = ['out/fig-ratios.md', 'out/fig-dcf.md', 'out/fig-variance.md', 'out/fig-forecast.md', 'out/fig-known.md']
TIES = {'ratios': tie_ratios, 'dcf': tie_dcf, 'variance': tie_variance, 'forecast': tie_forecast}
FIGS = {'ratios': fig_ratios, 'dcf': fig_dcf, 'variance': fig_variance, 'forecast': fig_forecast}


def run(station: str, root) -> str:
    """What the room with this station id writes, read from the files under `root` (in/..., out/...)."""
    root = Path(root)
    station = station or ''

    def text(path: str) -> str:
        return (root / path).read_text(encoding='utf-8')

    def raw(path: str) -> bytes:
        return (root / path).read_bytes()

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None

    def dump(value: dict) -> str:
        return json.dumps(value, indent=1, ensure_ascii=False) + '\n'

    def slots(pattern: str) -> list:
        return [pattern % number for number in range(1, VAR_SLOTS + 1)]

    if station == 'fin-check-input':
        return dump(check_input(raw(STARTER)))
    if station.startswith('fin-run-') and station[8:] in TOOLS:
        return dump(run_tool(station[8:], raw(STARTER), data('out/input-check.json')))
    if station.startswith('fin-tie-') and station[8:] in TIES:
        tool = station[8:]
        bundle, _error = load_bundle(raw(STARTER))
        return dump(TIES[tool](bundle, data(RESULT_FILES[tool])))
    if station.startswith('fin-fig-') and station[8:] in FIGS:
        tool = station[8:]
        return FIGS[tool](data(RESULT_FILES[tool]), data(TIE_FILES[tool]))
    if station == 'fin-fig-known':
        return fig_known(data('out/input-check.json'), [data(TIE_FILES[tool]) for tool in RESULT_FILES]) or 'KM01: Nothing to report.\n'
    if station == 'fin-figures-sheet':
        return figures_sheet([text(path) for path in FIG_FILES])
    if station == 'fin-figures-store':
        return figures_store(raw('out/figures.md'))
    if station == 'fin-figures-quoted':
        picks = [{'id': label, 'text': line} for label, line in read_labelled(text('out/figures.md'))]
        return dump({'picks': picks, 'quotes': len(picks)})
    if station == 'fin-figures-gate':
        wrappers = {tool: data(path) for tool, path in RESULT_FILES.items()}
        ties = {tool: data(path) for tool, path in TIE_FILES.items()}
        check = data('out/input-check.json')
        bundle, _error = load_bundle(raw(STARTER))
        counts = expected_counts(check, wrappers, ties)
        if not any(counts[key] for key in ('KP', 'KD', 'KM')):
            counts['KM'] = 1
        return dump(figures_gate(text('out/figures.md'), [bundle, check] + list(wrappers.values()) + list(ties.values()), counts))
    if station == 'fin-number-notes':
        return number_notes(raw(STARTER))
    if station == 'fin-notes-store':
        return notes_store(raw('out/notes.md'))
    if station == 'fin-notes-gate':
        return dump(notes_gate(raw(STARTER), text('out/notes.md')))
    if station == 'fin-line-names':
        return line_names(data('out/variance.json'))
    if station == 'fin-names-store':
        return names_store(raw('out/line-names.md'))
    if station == 'fin-var-list':
        return dump(var_list(data('out/variance.json'), data('out/figures-store.json')))
    def numbered(pattern: str, first: int, count: int) -> list:
        return [pattern % number for number in range(first, first + count)]

    if re.fullmatch(r'fin-var-slot-\d\d', station):
        return var_slot(int(station[-2:]), data('out/var-list.json'), data('out/figures-store.json'), data('out/notes-store.json'),
                        data('out/line-names-store.json'))
    if station == 'fin-var-slots-quoted':
        return dump(slots_quoted([text(path) for path in numbered('out/var-slot-%02d.md', 1, VAR_SLOTS)], data('out/figures-store.json'),
                                 data('out/line-names-store.json')))
    if re.fullmatch(r'fin-note-slot-\d\d', station):
        return note_slot(int(station[-2:]), data('out/notes-store.json'), data('out/var-list.json'))
    if station == 'fin-note-slots-quoted':
        return dump(note_slots_quoted([text(path) for path in numbered('out/note-slot-%02d.md', 1, NOTE_SLOTS)], data('out/notes-store.json')))
    if station == 'fin-collect-explained':
        return dump(collect_explained(data('out/var-list.json'), data('out/notes-store.json'),
                                      [data(path) for path in numbered('out/explain-%02d.json', 1, VAR_SLOTS)]))
    if station == 'fin-collect-about':
        return dump(collect_about(data('out/notes-store.json'), data('out/line-names-store.json'),
                                  [data(path) for path in numbered('out/about-%02d.json', 1, NOTE_SLOTS)]))
    if station == 'fin-candidates':
        return dump(candidates(data('out/var-list.json'), data('out/explained.json'), data('out/about.json')))
    if re.fullmatch(r'fin-pair-slot-\d\d', station):
        return pair_slot(int(station[-2:]), data('out/candidates.json'), data('out/line-names-store.json'), data('out/notes-store.json'))
    if station in ('fin-pairs-quoted-a', 'fin-pairs-quoted-b'):
        first = 1 if station.endswith('-a') else PAIR_SLOTS // 2 + 1
        return dump(pairs_quoted([text(path) for path in numbered('out/pair-%02d.md', first, PAIR_SLOTS // 2)],
                                 data('out/line-names-store.json'), data('out/notes-store.json')))
    if station in ('fin-collect-effects-a', 'fin-collect-effects-b'):
        first = 1 if station.endswith('-a') else PAIR_SLOTS // 2 + 1
        return dump(collect_effects(first, data('out/candidates.json'), [data(path) for path in numbered('out/effect-%02d.json', first, PAIR_SLOTS // 2)]))
    if station == 'fin-decide':
        return dump(decide(data('out/var-list.json'), data('out/candidates.json'), data('out/effects-a.json'), data('out/effects-b.json')))
    if station == 'fin-explain-gate':
        return dump(explain_gate(data('out/var-list.json'), data('out/notes-store.json'), data('out/explanations.json'), data('out/about.json')))
    if station == 'fin-report-ratios':
        return report_ratios(data('out/figures-store.json'))
    if station == 'fin-report-dcf':
        return report_dcf(data('out/figures-store.json'))
    if station == 'fin-report-variance':
        return report_variance(data('out/figures-store.json'), data('out/notes-store.json'), data('out/explanations.json'), data('out/var-list.json'))
    if station == 'fin-report-forecast':
        return report_forecast(data('out/figures-store.json'))
    if station == 'fin-report-known':
        return report_known(data('out/figures-store.json'), data('out/notes-store.json'), data('out/explanations.json'), data('out/explain-check.json'))
    if station == 'fin-report-summary':
        return report_summary(data('out/figures-store.json'))
    if station == 'fin-report-join':
        sections = {'ratios': text('out/report-ratios.md'), 'dcf': text('out/report-dcf.md'), 'variance': text('out/report-variance.md'),
                    'forecast': text('out/report-forecast.md')}
        return report_join(text('out/report-summary.md'), sections, text('out/report-known.md'), data('out/focus.json'))
    if station == 'fin-report-quoted':
        return dump(report_quoted(text('out/report.md'), data('out/figures-store.json'), data('out/notes-store.json')))
    if station == 'fin-report-gate':
        return dump(report_gate(text('out/report.md'), data('out/figures-store.json'), data('out/notes-store.json'), data('out/explanations.json'),
                                data('out/explain-check.json')))
    if station == 'fin-quotes-gate':
        return dump(quotes_gate({name: data('out/%s.json' % name) for name in
                                 ('figures-quoted', 'var-slots-quoted', 'note-slots-quoted', 'pairs-quoted-a', 'pairs-quoted-b', 'report-quoted')}))
    if station == 'fin-receipt':
        return dump(receipt(text('out/report.md'), data('out/input-check.json'), {tool: data(path) for tool, path in TIE_FILES.items()},
                            data('out/figures-check.json'), data('out/notes-check.json'), data('out/explain-check.json'),
                            data('out/report-check.json'), data('out/quotes-check.json')))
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
