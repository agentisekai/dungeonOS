# Credits

<!-- DRAFT for the owner to check. Versions are left out where they were not recorded. -->

dungeonOS was built by one person working with AI coding agents, and tested on open-weight models that run locally.

- **Agents that wrote and reviewed code:** Antigravity (Google), Codex (OpenAI), Claude Code (Anthropic).
- **The model the published results were measured with:** gpt-oss:20b, served locally with Ollama.
- **Other local models used during development and testing:** Qwen 3.5 4B and Ornith 9B as small workers and
  reviewers, Gemma 4 as a second judge, and inkling2-mini served with Colibri as a larger fallback.
- **Privacy filter:** Microsoft Presidio with spaCy.

## Open-source work this builds on

- The finance modules wrap scripts from [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills) (MIT)
  and use [openaccountant/skills](https://github.com/openaccountant/skills) (MIT) as checklists.
