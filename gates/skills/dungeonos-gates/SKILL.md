---
name: dungeonos-gates
description: Check that every quote or figure you take from a source file is a real piece of that source, word for word, before you hand it over. Use when an answer must quote, cite or extract from a document (notes, a report, a contract, a transcript, a log) and one wrong character or number would matter, or when asked to run a lock spec on output files.
---

# Quote from a source by id, then check

Rule: do not retype a quote or a figure from memory. Point at a stored piece by its id, and let the check decide.

## The command

Use `dungeonos-gates` if it is installed. If it is not, run the package folder with Python, with the same arguments:

```
python "${CLAUDE_PLUGIN_ROOT}/dungeonos_gates" kinds
```

If that line still shows `${CLAUDE_PLUGIN_ROOT}` unfilled, you are not inside a Claude Code plugin: use the `dungeonos_gates` folder of the repository this skill came from, or `python -m dungeonos_gates` after `pip install`. Python 3.10 or newer; on some systems the command is `python3` or `py -3`.

## Steps

1. **Cut the source.** One piece per line, or `--by sentence` for prose in long paragraphs.
   ```
   dungeonos-gates store SOURCE --by line --out store.json --list
   ```
   `--list` prints every piece as `N3: text`. Read the pieces from there. Never edit the store.
2. **Answer by ids.** Write `answer.json` (UTF-8, no byte-order mark). Each pick names a piece by `id`; `text` is that piece copied from the store exactly.
   ```json
   {"picks": [{"id": "N5", "text": "The twelve barrels and fittings cost $4,200 in total."}]}
   ```
   Other fields beside `id` and `text` are allowed (for example `"why"`). If you only need to point, leave `text` out and add `--ids-only` in step 3.
3. **Run the check.**
   ```
   dungeonos-gates quotes answer.json --store store.json --source SOURCE
   ```
   Exit code 0 and `PASS` means every pick is a stored piece of the source, word for word. Exit code 1 and `REFUSED: reason` means it is not.
4. **Use only what passed.** In what you hand over, take each quote from the checked `answer.json`, with its id. Say that the quotes were checked only if the last run printed `PASS`.

## When the check refuses

- `Pasted text is not the stored piece, byte for byte: "N5"`: your text for N5 differs from the store. Copy the store's text for that id again, whole. Do not adjust it by hand until it passes.
- `Pick id is not in the store: ...`: that id does not exist. Pick only ids the store has. If no piece says what you wanted to quote, the source does not say it: report that instead of quoting.
- `Pick id is used twice`, `Pick count ... is outside ...`: fix the list of picks (`--min`, `--max` set the allowed count).
- `Piece store fingerprint does not match its own text`, `Piece text does not occur in the source`, `Piece store was not made from this source`: the store or the source changed after the cut. Run step 1 again on the current source, pick again, and tell the user the source changed.
- Never edit the store, the source or a spec to get a pass. If you cannot get `PASS`, give the user the refusal message as it is.

## What a pass does not mean

It does not mean you picked the right piece or drew the right conclusion. It means each quote is a real piece of this source, unchanged. Check relevance yourself.

## Other locks

`dungeonos-gates check SPEC.json --root FOLDER` runs a list of locks (`{"path": "out/...", "kind": ..., "expected": ...}`) on files under `FOLDER/out`, with inputs under `FOLDER/in`. `dungeonos-gates kinds` lists the kinds; the README of the repository describes each in one line.
