# dungeonos-gates

`dungeonos-gates` checks that a quote an AI agent gives you is a real piece of the source, word for word. A script cuts the source into pieces, each with an id and a fingerprint (sha256); the agent answers by pointing at pieces; the check refuses any pick that is not a stored piece, any pasted text that differs from the stored piece by a single character, and any store that was not made from that source. It is one Python file with no dependencies, plus a small command line and a skill for Claude Code and Codex.

It works with any agent, because it only reads files: the source, the store, and the agent's answer.

## Quick start (about a minute)

You need Python 3.10 or newer. Nothing else is installed.

```
git clone https://github.com/agentisekai/dungeonos-gates
cd dungeonos-gates
python -m pip install .
```

Cut the example source into pieces. `--list` prints them:

```
dungeonos-gates store examples/in/pilot-notes.md --out notes.store.json --list
```

Check a right answer, then one where a single figure was changed:

```
dungeonos-gates quotes examples/out/answer.json --store notes.store.json --source examples/in/pilot-notes.md
dungeonos-gates quotes examples/wrong/figure-changed.json --store notes.store.json --source examples/in/pilot-notes.md
```

The first prints `PASS` and exits with code 0. The second prints `REFUSED` with the reason and exits with code 1:

```
PASS: 3 pick(s), each a stored piece of the source, word for word
REFUSED: Pasted text is not the stored piece, byte for byte: "N5"
```

No install: every command also runs as `python dungeonos_gates ...` from the repository folder (for example `python dungeonos_gates kinds`). On some systems the command is `python3` or `py -3`.

## How you use it with an agent

1. Cut the source: `dungeonos-gates store SOURCE --by line` (or `--by sentence`). This writes the store: every piece with an id (`N1`, `N2`, ...) and the sha256 of its text, plus the sha256 of the whole source file.
2. Give the agent the pieces and ask it to answer by id. The answer is a JSON file:
   ```json
   {"picks": [{"id": "N5", "text": "The twelve barrels and fittings cost $4,200 in total."}]}
   ```
   `text` is the piece pasted from the store. With `--ids-only` the agent gives ids and no text.
3. Check the answer: `dungeonos-gates quotes ANSWER.json --store STORE.json --source SOURCE`. Use the quotes only if it passes.

The skill in `skills/dungeonos-gates/SKILL.md` tells an agent these steps and what to do when the check refuses.

### As a Claude Code plugin

Once this repository is public:

```
claude plugin marketplace add agentisekai/dungeonos-gates
claude plugin install dungeonos-gates@dungeonos-gates
```

The plugin holds one skill, `dungeonos-gates`. It runs the command line from the plugin's own folder, so `pip install` is not needed for it.

### With Codex

Copy the folder `skills/dungeonos-gates` into `~/.agents/skills/` (or into `.agents/skills/` of a project) and run `python -m pip install .` in this repository so the `dungeonos-gates` command exists. `AGENTS.md` also has a short section you can paste into a project's own `AGENTS.md` instead.

## The proof

`examples/` holds a small made-up source (notes about a rain barrel pilot), the store cut from it, a right answer, and wrong ones. This is the output of `python examples/run_examples.py`, pasted from a real run:

```
The store in examples/in/store.json is what the cutter makes from the source: yes

--- quotes: is every pick a stored piece of the source, word for word?
1. the right answer, nothing changed
   PASS: 3 pick(s), each a stored piece of the source, word for word
2. one character changed in a pasted quote ("ran for" -> "run for")
   REFUSED: Pasted text is not the stored piece, byte for byte: "N3"
3. a figure changed in a pasted quote ($4,200 -> $4,300)
   REFUSED: Pasted text is not the stored piece, byte for byte: "N5"
4. a pick whose id is not in the store (N99)
   REFUSED: Pick id is not in the store: "N99"
5. the store altered: text of N5 changed, fingerprint left as it was
   REFUSED: Piece store fingerprint does not match its own text: "N5"
6. the store altered and given a new fingerprint to match
   REFUSED: Piece text does not occur in the source: "N5"
7. the source altered after the store was cut (9 weeks -> 8 weeks)
   REFUSED: Piece store was not made from this source: source_sha256 differs

--- check: every lock in examples/spec.json
8. spec.json on the right files (quote lock + a total that must add up)
   PASS: 2 lock(s) opened
9. spec.json when the total does not add up (4,200 -> 4,300)
   REFUSED: Acceptance check rejected: out/summary.json
10. spec.json when a figure in a quote is changed
   REFUSED: Pasted text is not the stored piece, byte for byte: "N5"

10 cases: 2 passed, 8 refused; all as expected
```

Run it yourself, and the tests:

```
python examples/run_examples.py
python -m unittest
```

## What it does NOT prove

- **Not that the right piece was picked.** A pass means each pick is a real piece of this source, word for word. Whether that piece answers the question, or supports the conclusion drawn from it, is not checked.
- **Not that the source is true or complete.** The check compares against the file you gave it.
- **Not where in the source a piece is.** With `--source`, each stored piece must occur somewhere in the source file.
- **Nothing about text outside the picks.** If an agent writes a summary around its quotes, only the picks are checked.
- The quote lock is the strict one. Most other locks listed below check the form of an answer or whether it agrees with itself, and say so in their one-line description. A made-up answer in the right form can pass those.

## Checking other things: `check`

`dungeonos-gates check SPEC.json --root FOLDER` runs a list of locks. `SPEC.json` is a JSON list; each entry names one output file, one lock kind and that lock's settings:

```json
[
 {"path": "out/answer.json", "kind": "json_pieces_match_store",
  "expected": {"store": "in/store.json", "source": "in/pilot-notes.md", "key": "picks", "min": 1, "max": 8}},
 {"path": "out/summary.json", "kind": "json_recompute_check",
  "expected": {"op": "sum_field", "array_key": "items", "field_key": "cost", "result_key": "total"}}
]
```

Rules that come from the library:

- Checked files are under `FOLDER/out/`. Files a lock compares against are under `FOLDER/in/` (or `out/`). Path names use letters, digits, `.`, `_`, `-` and `/`.
- One lock per output file in a spec. More locks on the same file go in a second file beside the spec, `SPEC.constraints.json`, as `{"constraints": [{"id": ..., "check": {...}, "when": {...}}], "outputs": [...], "inputs": [...]}`. A `when` makes a lock apply only for one answer, for example only when `"answer"` is `"yes"`.
- A file may be at most 1 MiB. A lock's settings may be at most 4096 bytes (65536 for `json_equals`).
- JSON is read strictly: two equal keys, `NaN`, `Infinity` or nesting deeper than 64 levels are refused. For the `json_` locks other than the quote lock, a byte-order mark or one code fence around the whole file is read past. The quote lock reads the answer exactly as written.
- Most locks answer only `Acceptance check rejected: <file>`. The quote lock says which pick and why.
- Exit code 0 is a pass, 1 is a refusal (any error counts as a refusal), 2 means the command itself was wrong.

`examples/spec.json` is a working spec.

## Lock kinds

`dungeonos-gates kinds` prints this list. 32 kinds are in this release.

Compared with a source or input file:

| Kind | Opens when |
|---|---|
| `json_pieces_match_store` | The quote lock. Every pick is a piece of the store (known id, no id twice, count within `min`..`max`), pasted text has the stored piece's sha256, each piece's sha256 is that of its own text, and with `source` the store's `source_sha256` is that of the source file and every piece occurs in it. |
| `json_values_in_input` | Every listed string occurs word for word somewhere in the input text. |
| `json_line_ids_in_input` | Every picked label (such as `C3`) starts a line of the input; no label twice. |
| `text_has_lines_of_input` | Every non-empty line of the input (1 to 20 lines) appears in the output; letter case is ignored. |
| `csv_cells_in_input` | Every cell after the first column is `unknown` or occurs in the input; case and spacing are ignored. |
| `bytes_equal_input` | The output is the same as the input file, byte for byte. |
| `json_counted_array_matches_input` | A list in the output equals the same list in the input, and the stated count is its length. |
| `json_reconcile_records` | The records in the output have the same ids and the same amounts (and currency, if named) as the input. |
| `json_custody_reconcile` | Every item id of the input is accounted for in the output: `present`, or an allowed status with a reason; optionally in the same order. |

Arithmetic and the form of an answer:

| Kind | Opens when |
|---|---|
| `json_recompute_check` | A stated total is the sum of a field over a list, or a stated percent change follows from the old and new value (tolerance 0.01 unless set). |
| `text_equals` | The output is exactly the expected text (line endings are normalised). |
| `numeric_equals` | The output is one number equal to the expected one (`1` and `1.0` are equal). |
| `json_equals` | The output is the expected JSON; key order and spacing do not matter. |
| `json_subset` | The listed keys hold exactly the expected values; other keys are free. |
| `json_one_of` | One named field holds one of a few allowed answers; surrounding spaces and letter case are ignored when that points at exactly one answer. |
| `json_required_keys` | The object has every listed key. |
| `json_forbidden_keys` | The object has none of the listed keys. |
| `json_type_map` | The listed keys exist and have the stated JSON type. |
| `json_array_item_keys` | Every item of a named list has the required keys and none of the forbidden ones. |
| `contains_all` | Every listed string occurs in the output. |
| `not_contains` | None of the listed strings occurs, and the output is not blank. |
| `regex_match` | The pattern is found somewhere in the output. |
| `non_empty` | The output has at least N bytes of text. |
| `csv_table` | The output is a CSV table: a header of two or more columns, at least N rows, every row the same width; optionally no empty cell. |

Whether an answer agrees with itself (these do not look at a source):

| Kind | Opens when |
|---|---|
| `json_ref_integrity` | Items have unique ids, every reference points at an existing id, and (unless switched off) there is no cycle. |
| `json_distinct_origins` | The listed items name at least N different origins. |
| `json_scope_parity` | Each listed qualifier (a word such as `only` or `draft`) that occurs in the answer's source-text field also occurs in its summary field. |
| `json_effective_date_check` | Every rule marked as applying took effect on or before the event date (unless marked retroactive) and was not superseded on or before it. |
| `json_authority_weight` | Every authority has a forum, a weight from a fixed list and later treatment marked as checked; `binding` only for the target or a controlling forum, and not when limited, overruled or superseded. |
| `json_approval_binding` | Preparer and approver are different names, and the digest is the sha256 of the payload. |
| `json_version_lineage` | Version rows have unique ids and unique work/revision/copy; a version that supersedes another is not dated before it. |
| `json_certainty_and_access` | No claim is labelled more certain than its source, and no restricted id appears in a route that is not authorised. |

Left out of this release: a lock for a diagram renderer (`archify_html_matches_spec`). It needs files that ship only with the engine, so a spec that names it is refused as an unknown kind.

## Using the files without the package

- `dungeonos_gates/declarative_gates.py` is the whole lock library in one file. Copy it anywhere and run `python declarative_gates.py SPEC.json` from the folder that holds `in/` and `out/`. It prints `PASS independent declarative checks`, or stops with an error that names the reason.
- `dungeonos_gates/make_piece_store.py` is the cutter: `python make_piece_store.py SOURCE STORE [lines|sentences]`.
- From Python: `from dungeonos_gates import make_store, run_quotes, run_check, check_files`.

## Limits worth knowing

- The cutter is simple. By line, every non-empty line is a piece. By sentence, a line is split after `.`, `!` or `?` followed by a space, so an abbreviation such as `e.g. this` is split too. If you need other pieces, write your own store in the same shape: `{"source_sha256": ..., "pieces": [{"id", "text", "sha256"}]}`.
- The source is read as UTF-8 text.
- The answer for the quote lock must be UTF-8 without a byte-order mark. Some Windows tools add one when they redirect output to a file; the lock then refuses with `JSON starts with a byte-order mark`.
- A root folder reached through a symbolic link is refused by the locks that read input files.

## Where it comes from

These locks are part of DungeonOS, by agentIsekai. DungeonOS runs work as small steps, and every step's output must pass a gate made of locks before it is used. The full engine is planned as a preview in December 2026. There is no download of the engine yet; this repository holds the lock library only.

## Reporting a problem

Open an issue on this repository's Issues tab. Include the command you ran, the spec or the three files (answer, store, source) if you can share them, and the message you got. Use made-up data in a report; do not post private documents.

The most useful report is a wrong answer that passes. Please include the smallest files that show it.

## Licence

Copyright (c) 2026 agentIsekai.

Licensed under either of

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE))
- MIT license ([LICENSE-MIT](LICENSE-MIT))

at your option.
