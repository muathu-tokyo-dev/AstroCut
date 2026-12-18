---
name: rtk
description: Use RTK for concise shell output when inspecting, editing or testing AstroCut with Claude Code or Codex.
---

# RTK for AstroCut

Use the official [RTK CLI](https://github.com/rtk-ai/rtk). This project guide is local to AstroCut.
Check `rtk --version`. On a new Windows machine use `winget install -e --id rtk-ai.rtk --source winget --scope user` and reopen the terminal.
No global hook required. Avoid double wrapping if the agent already rewrites commands.

- Start with `rtk git status`, `rtk git log --oneline -5` and `rtk git diff --stat`.
- Use `rtk read HANDOFF.md`, `rtk grep "symbol" editor` for discovery. For exact context use `rtk proxy rg -n "symbol" editor`.
- Keep raw exit codes and unfiltered logs for tests, registry checks and git verification. Use `rtk proxy bash tests/manual/run_all.sh <scratch> [names]` with Git Bash and all CLAUDE.md environment safeguards. Retain the project venv for Python.
- If a command is unsupported, RTK is absent or output is truncated, use the original command directly. Never infer a passing test from summarized output alone.
