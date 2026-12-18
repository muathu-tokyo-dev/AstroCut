---
name: astrocut-workflow
description: AstroCut development workflow and context management. Use when starting or resuming AstroCut work, planning or implementing a feature or bug fix, running or debugging the manual test suite, deciding whether to continue, /compact or start a fresh session, preparing a handoff, or updating HANDOFF.md / TECHNICAL_MAP.md / TEST_GUIDE.md. Also when the user says "tiếp tục", "bàn giao", "handoff", "compact", or asks about saving tokens or context.
---

# AstroCut workflow

Use the [project RTK guide](../rtk/SKILL.md) throughout the session, including on Codex and Claude Code.

Rules that must never break are in `CLAUDE.md` (always loaded); this skill adds the procedure. Load more only when needed:

| Need | Read |
|---|---|
| Where the project stands, next actions | `HANDOFF.md` |
| How a module works, symbols, pitfalls | the matching section of `TECHNICAL_MAP.md`, then the source |
| Running / writing tests, which test covers what | `TEST_GUIDE.md` |
| Compacting, fresh session, handoff steps | [references/session-lifecycle.md](references/session-lifecycle.md) |

Helpers (Python via `.venv\Scripts\python.exe`, run from the repo root):
- `scripts/handoff_check.py` — prints only problems: dirty / unpushed work, commits since HANDOFF changed, test count and catalog drift, broken doc links, doc symbols missing from the code.
- `scripts/run_summary.py <run output file>` — for a `run_all.sh` output saved to a file: totals, then only the failing checks and the traceback tail of each failed script.

## Lifecycle of a task

1. Restate the task and its acceptance criteria (what the user will see / what a test will check).
2. Inspect the existing code first: `Grep` exact symbols, read line ranges, not whole files. Reuse what exists (Session ops + `commit()`, `Renderer`, `ffmpeg_utils`, `theme.icon`, dialog hooks for tests).
3. List affected modules and what depends on them (undo/History, live mix stems, render = preview and export, multi-sequence packing, `projectReset` / `restoring`).
4. Plan the smallest safe change. No drive-by refactors.
5. Implement (multi-place edits: assert-once Python script).
6. Run the new or targeted tests (`bash tests/manual/run_all.sh <SCR> name_test …`).
7. Run the full suite in the background when shared code changed (render, session, model, timeline, mainwindow) or before a commit that ends a part. Don't edit code while it runs.
8. Judge by `rc=` + `FAILS: 0`/`OK` + `REG_SAME`; on failure use `run_summary.py`, then read only the failing log's relevant lines.
9. Review `git diff --stat` and the diff of risky files.
10. Update docs per the policy below.
11. Commit / push only under the user's standing rule or an explicit request.

Measure before optimizing (cProfile, `time.perf_counter`); most time sits in FFmpeg/OpenCV/Qt, not in Python.

## Token efficiency

- Don't re-read a file you already have unless it changed; after edits trust the tool result.
- Search before reading; read ranges, not files; one targeted `grep` beats several broad ones.
- Long outputs (test runs, ffmpeg, benchmarks) go to a file; read the summary / `tail` / `grep`.
- Don't re-investigate a bug already explained in HANDOFF/TECHNICAL_MAP or earlier in the session.
- Subagents only for genuinely independent work (e.g. a read-only audit, a feature in a worktree), each with its own scratch dir; never two agents on the same files.
- `/context` shows what fills the window; the user decides about `/compact` and `/clear` — recommend, never assume.

## Session states

- **A — Continue** (default): same feature, same bug, dependent changes, and the current context still holds useful findings.
- **B — Compact** (`/compact`): same task continues but the context is crowded with old tool output or a finished phase. Before it, make sure the CLAUDE.md "Compact Instructions" items are stated in the conversation (state, files, test results, next steps); after it, re-check `git status`.
- **C — Fresh session** (`/clear`): a milestone is finished or the next task is independent, and the old context would mostly be noise. First run the handoff procedure in the reference file. Never recommend C while work is uncommitted and undocumented, or while a background job is running.

There is no fixed token or compaction-count threshold: decide by what the next step needs.

## Documentation policy

- `HANDOFF.md` (≤ ~800 words): state, open problems, next actions. Update at milestones, when the state changes materially, before state C. Remove finished items; don't log history (git has it).
- `TECHNICAL_MAP.md`: update when architecture or a documented symbol changes, or a hard-won pitfall is found. Verify symbols exist (`handoff_check.py`).
- `TEST_GUIDE.md`: update when tests are added/removed or the procedure changes (add the row to the catalog, keep the count right).
- Never summarize code into docs instead of reading it; never drop a pitfall just to shorten a doc.
