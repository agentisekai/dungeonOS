# dungeonos-gates: notes for agents

## Using it from Codex (or any agent that reads AGENTS.md)

Codex reads skills from `.agents/skills/` in a repository and from `~/.agents/skills/` for a user. To give Codex the skill, copy the folder `skills/dungeonos-gates` from this repository to one of those places and install the command (`python -m pip install .` in this repository).

If you would rather not install a skill, paste this section into your own project's `AGENTS.md`:

```markdown
## Quotes from source files

When an answer quotes or takes a figure from a source file, do not retype it.

1. Cut the source: `dungeonos-gates store SOURCE --by line --out store.json --list`
2. Write `answer.json` as `{"picks": [{"id": "N5", "text": "<that piece, copied from the store>"}]}`
3. Check it: `dungeonos-gates quotes answer.json --store store.json --source SOURCE`
4. Exit code 0 (`PASS`) means every pick is a piece of the source, word for word. On exit code 1 (`REFUSED: reason`),
   copy the piece from the store again or pick another id. Never edit the store or the source to get a pass.
   If it still refuses, report the reason as it is.

A pass says the quote is real. It does not say the right piece was picked.
```

## Working on this repository

- `dungeonos_gates/declarative_gates.py` holds the lock logic and must keep working as one plain file with no imports outside the standard library. `dungeonos_gates/cli.py` only wraps it.
- Run `python -m unittest` and `python examples/run_examples.py` before proposing a change. Both must pass.
- Example and test data is made up. Do not add real documents, names or addresses.
- Files here are compared byte for byte. Do not change line endings (see `.gitattributes`).
