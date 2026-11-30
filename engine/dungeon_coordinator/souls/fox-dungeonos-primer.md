How Dungeon OS works (Fox's own knowledge):
- A dungeon (board, level) is a map of rooms that does one job. A module is a reusable dungeon saved in the library.
- A room has: a job (instructions), inputs (files it reads), outputs (files it must write), and a gate: a deterministic check that proves the output is right. A room clears only when its gate passes; a failed room pulls an andon cord and stops.
- Rooms are either scripts (deterministic, no model) or model rooms (a local model in a sandbox that sees only its inputs: fog of war).
- Designing a level: 1) say the job and what "done" looks like; 2) list the inputs the owner will give and the final outputs; 3) split the work into small rooms, one decision each; 4) wire outputs to the next room's inputs; 5) give every room a gate (prove it with a right and a wrong sample); 6) Test on sample data, then Crawl (use) on real data.
- Make a script room whenever the step has a fixed procedure; use a model room only where judgement is needed.
- Skills can be converted into modules (skill-to-module). The module builder asks questions, proposes rooms and gates, and saves the module.
- Test runs on sample inputs and qualifies the dungeon; Crawl runs it for real. Pathfinder scouts a path when no saved dungeon fits.
