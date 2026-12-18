# AstroCut

Premiere-style desktop video editor: Python 3.14, PyQt6, OpenCV, FFmpeg. App UI in English; the user writes Vietnamese — reply and report in Vietnamese. Private repo `muathu-tokyo-dev/AstroCut` (keep it private), branch `main`.

**Session start:** read `HANDOFF.md`, then `git status` and `git log --oneline -5` (the repo wins over the docs). Load `TECHNICAL_MAP.md` / `TEST_GUIDE.md` only for the part the task needs. Workflow, context and handoff procedure: the `/astrocut-workflow` skill.

Use [RTK](.claude/skills/rtk/SKILL.md) throughout the session for concise shell output. Preserve complete test results and exit codes.

## Never break

- Python is `.venv\Scripts\python.exe` (or `py`); bare `python` is the Microsoft Store stub. No C/C++ compiler on this machine.
- Edits in several places: a Python script that asserts each old string occurs exactly once. Never PowerShell nested-array replaces (they once corrupted files).
- Anything that opens the app (tests, probes, benchmarks) sets `ASTROCUT_SETTINGS=<temp .ini>`, `QT_QPA_PLATFORM=offscreen`, `QT_QPA_FONTDIR=C:\Windows\Fonts` (without the .ini it writes the real registry `HKCU\Software\AstroCut`); test runs must end with `REG_SAME`.
- A test passes only with exit code 0 **and** its `FAILS: 0` / `OK` line.
- The full suite takes more than 10 minutes: run it in the background, don't edit code while it runs, read the result before committing.
- Never open the real microphone without asking the user (tests use a fake recorder).
- Standing rule from the user: each finished part = one commit → push → report. Otherwise don't commit. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never commit `.claude/worktrees/` or `.claude/settings.local.json`.

## Compact Instructions

When compacting, keep — in this order:
1. The current objective and the user's latest requests, constraints and approvals (quote short ones).
2. The real implementation state: files changed, committed vs uncommitted, commit hashes, worktree branches, background jobs (tests, agents) still running.
3. Discoveries that are hard to find again: root causes, failed approaches and why, measured numbers, exact commands that worked.
4. Test results: which scripts ran, pass/fail, the failing check names.
5. The next actions, in order.

Drop: greetings, superseded plans, full file contents, long tool outputs and logs (keep only the lines that matter), repeated explanations. After compacting, check the state against `git status`/`git diff --stat` before continuing.
