# AstroCut — Implementation roadmap

Historical plan at `641ce3e`, clean checkout, 18 December 2026. Each phase consisted of one or more commits with focused tests and a full `run_all.sh` pass (exit 0, FAILS: 0 or OK, and REG_SAME).

| Phase | Objective | Risk | Requires | Acceptance | Tests |
|---|---|---|---|---|---|
| A | Inventory and seven documents in `docs/` | Documentation drift | — | Assign each requirement in all three specifications to a phase | — |
| B1 | Effect Controls hover, stopwatch confirmation, Temporal Interpolation | Accidental prompts during rebuild or enable, styles leaking into Lumetri | A | Cancel/Esc preserves data and history. OK keeps playhead value, removes the correct keys, and supports one-step undo. Include linked audio and effects. | Extend `t2_test`, ui4, k2, m4 |
| B2 | Editable Velocity Graph | Derivative mismatch or division by zero | B1 | Vertical, horizontal, and Ctrl drags. Esc cancels. Release creates one undo. Velocity approximates the numerical derivative of `keys_value`. | `t2_test` and numerical comparison |
| B3 | Spatial Position interpolation | Changes to old project output | B2 | Preserve existing renders, Linear/Bezier paths, Program handles, matching preview and export | `t2_test`, t6 frame comparison |
| C | Registry, Favorites, Recently Used, presets | ID changes break old projects | A | Load old effects and round-trip presets | `k2_test` |
| D | Implement new effects | Slow rendering or preview/export mismatch | C | Pixel and parameter keyframe tests per effect | `k2_test` and new tests |
| E | Audio transitions and data model | Sample offset or changed legacy mix | A | Constant Power midpoint gain 0.707, linear Constant Gain, unchanged old projects | `t1_test`, r2, FFmpeg probe |
| F | Video transitions and parameters | Slow rendering or cut misalignment | E | Pixel checks at 0%, 50%, and 100% | `t1_test` |
| G | Integration and performance | Excessive suite time | B–F | Trim semantics, audio-only export, cancellation, SRT round-trip, EC rebuild and History timings | New tests and benchmarks |

## Shared constraints

- Preserve the technology stack. Changes to `.hcproj` require migration and old-project tests.
- Route pictures through `Renderer` and audio through `build_audio_mix_command` for preview and export.
- Use one `commit()` per action. Call `live()` while dragging, commit on release, and restore the snapshot on Esc.
- Keep completed work closed. Run relevant checks each session and the full suite before committing.
