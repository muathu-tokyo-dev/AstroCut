# Session lifecycle — procedures

## Before `/compact` (state B)

Write a short status message in the conversation (it survives compaction better than scattered facts):

```
STATE: <objective in one line>
DONE: <what works now; commit hashes>
UNCOMMITTED: <files> — <why not committed yet>
RUNNING: <background suite / agent ids / worktree branches, or none>
FOUND: <root causes, failed approaches + why, key numbers>
TESTS: <scripts run → result; failing check names>
NEXT: 1. … 2. …
CONSTRAINTS: <user decisions / approvals still in force>
```

After compaction: `git status --short`, `git diff --stat`, `git log --oneline -3`; compare with STATE before acting. If they disagree, trust the repo and say so.

## Before a fresh session (state C)

1. `python .claude/skills/astrocut-workflow/scripts/handoff_check.py` — fix what it reports (or note why not).
2. Make sure no background job is running (suite, agents). Finished work: committed and pushed under the user's rule. Unfinished work: either committed on a branch, or listed in HANDOFF as uncommitted with its file list and what is missing.
3. Record the last test result (script names, FAILED SCRIPTS line, REG line) in HANDOFF §3 if it changed.
4. Update `HANDOFF.md` §3 (state) and §5 (next actions, in order, each with "inspect first" hints); update TECHNICAL_MAP / TEST_GUIDE only if they became wrong.
5. Tell the user, in Vietnamese: what was finished, what is open, and the first actions for the next session, e.g.
   "Phiên mới: đọc HANDOFF.md → `git status` → chạy `o5_test` → tiếp việc 1 ở §5."
6. Recommend `/clear`; never run it or assume it.

## Scenarios (how the rules apply)

- **Continuing a feature** — stay in A. Re-use what is already known; read only the next functions to change.
- **Long implementation, context crowded** — finish the current edit and its targeted test, write the STATE block, recommend B.
- **Moving to an independent feature** — commit/document the finished one (handoff check), then recommend C; the new feature starts from HANDOFF + its TECHNICAL_MAP section.
- **Complex regression** — stay in A while the investigation is live (the findings are the value). Bisect with targeted tests (`run_all.sh <SCR> x_test`), use `run_summary.py`, `git diff`/`git log -p -- <file>` rather than rereading modules. Write the root cause into the STATE block as soon as it is known.
- **Long test suite** — start it in the background with output to a file; don't edit code meanwhile; use the wait for read-only work (review, docs); then `run_summary.py`.
- **Parallel agents** — give each its own scratch dir and (if it edits) its own worktree; merge after the suite passes on the branch; port its doc edits into the current doc layout.
