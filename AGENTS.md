# AstroCut

Read CLAUDE.md and HANDOFF.md first. Follow the project workflow in .claude/skills/astrocut-workflow/SKILL.md.
Use [RTK](.claude/skills/rtk/SKILL.md) for shell work throughout each session.
Use the actual tool identity for commit attribution.

## Project owner rules until the user changes them

Before proposing changes, read [HANDOFF.md](HANDOFF.md) for status, [docs/feature-matrix.md](docs/feature-matrix.md) for the inventory, and [CLAUDE.md](CLAUDE.md). HANDOFF and the matrix, together with this file, supersede PROJECT_STATUS and FEATURE_MATRIX. Do not maintain parallel trackers. Keep the repository private. Use English for the UI, README, GitHub release notes, and all repository documentation. Report to the user in Vietnamese. Preserve valid technical instructions. New instructions take precedence over older plans.

- Use **Premiere Pro 2021 (15.4)** as the fixed reference. Prioritize correctness, stability, daily usability, performance, existing feature completeness, 15.4 interaction fidelity, then new features, in that order. Pause catalog expansion, including AI and ecosystem integrations. Do not switch reference versions.
- Phase 1 covers inspection, safe tests, and reporting only. Stop for owner approval of the Stabilization scope. A finding does not authorize a fix. Treat old roadmaps, lists, and reminders as history. Earlier autonomy requests do not authorize further work.
- Class A covers crashes, data loss or corruption, projects that fail to open, major export errors, and unusable core functions. Class B covers incorrect behavior, significant latency, preview/export differences, and essential omissions in existing workflows. Propose at most ten evidenced A/B issues. Mention minor C and optional D items briefly when necessary. Do not turn suspicions or UNVERIFIED entries into tasks.
- **IF IT WORKS, PRESERVE IT.** Check the operation, registry, code, and tests first. Identify existing support. Reopen work only for a reproduced defect, regression, measured bottleneck, required dependency, or user request. Prefer local fixes. For a rewrite, document the problem, evidence, why a smaller fix falls short, benefits, risks, costs, and scope. Wait for approval before major changes.
- Define the user goal, limits, tests, before/after measures, and stopping point first. Measure the failing case before optimizing. Locate the bottleneck and separate component from end-to-end timing. Compare identical inputs and conditions, keep poor runs, and check quality and regressions. Stop when the goal is met. Never rerun just to improve the numbers.
- **Definition of Done** applies to the agreed scope. The intended path must perform real processing, produce correct core behavior, meet agreed performance goals, and have no known serious in-scope defects. Check integration, save/reopen, undo/redo, and preview/export where relevant. Require acceptance evidence and no regressions in tested areas. Close completed work. Revisit criteria mid-task only if a real problem invalidates the result.
- Do not invent milestone sequences, fragment work, or fill number ranges. Avoid milestones solely for measurement, renaming, documentation, or packaging unless separately requested for delivery. Preserve history. Work autonomously within approved items, briefly record other findings, explain any minimal required dependencies, and stop when finished.
- Update only changed areas or those with new evidence using the matrix methodology. Do not rescore everything, downgrade without evidence, estimate percentages, or predict results from milestone counts.
