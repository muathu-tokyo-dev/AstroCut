# AstroCut — Historical task backlog

Snapshot at `641ce3e`, 18 December 2026. These were independent tasks in dependency order. Each assumed reading HANDOFF and CLAUDE.md, testing in `.venv` with temporary `ASTROCUT_SETTINGS`, offscreen Qt and REG_SAME, then committing, pushing, and reporting in Vietnamese. The UI uses English.

## Controls and effects

- **P-01 (B1)** Limit hover styling to the Effect Controls cursor. When disabling a stopwatch with keys, show an English dialog naming the property and key count. Default to Cancel. OK keeps the playhead value and one Undo restores the keys. No prompt on enable, diamond, or rebuild. Test linked audio and FX parameters. Rename the menu “Temporal Interpolation” and show the key mode. Cover in `t2_test.py`.
- **P-02 (B2)** Edit Velocity Graph via `Clip.set_handle`, `key_tangent`, and `keys_value`. Match Value Graph markers, show In/Out handles, units, and zero. Drag vertically for velocity and horizontally for influence. Ctrl separates handles, Ctrl+click joins. Support numeric input, Esc cancellation, and one undo on release. Compare against numerical derivatives for Position X/Y, Scale, Rotation, Opacity, and FX with at least three keys.
- **P-03 (B3)** Spatial Position with Linear/Bezier paths and Program handles, asynchronous X/Y keys, unchanged legacy output until enabled, preview/export agreement, persistence, and undo.
- **P-04** Completed multi-property keyframe copy/paste at the playhead between compatible types in EC via Ctrl+C/V (`p04_test`).
- **P-05 (C)** Central registry with stable ID, category, parameters, version, common processing for preview/export, migration, and old-project tests.
- **P-06 (C)** Effects Browser favorites, recent items, and name/tag search. Persist via QSettings with `ASTROCUT_SETTINGS`.
- **P-07 (C)** Multi-effect presets with keyframes, file exchange, and application across clips (`k2_test`).
- **P-08 (D)** Implement Flip, Corner Pin, Directional/Radial Blur, Unsharp Mask, Levels, Color Key, and Luma Key in `effects.PROCESS` with pixel and keyframe tests.
- **P-09 (D)** Implement Delay/Echo, Distortion, Chorus, Stereo Width, Noise Gate, and Parametric EQ via FFmpeg filters in `build_audio_mix_command`. Measure results.

## Transitions and integration

- **P-10 (E)** Two-sided Constant Power, Constant Gain, and Exponential Fade. Preserve `audio_fade_in/out`. Measure sine gain (0.707 at the Constant Power midpoint) with `t1_test`/r2.
- **P-11 (E)** Transition adapter with ID, left/right, track, alignment, parameters, and version. Write back to `trans_in`/`trans_out` without changing old projects.
- **P-12 (F)** Direction, border width/color, softness, and reverse in transition_editor and render.
- **P-13 (F)** Iris Round/Box, Slide, Split, Band Wipe, and Film Dissolve pixel checks at 0/50/100%.
- **P-14 (G)** Dedicated pixel checks for dip_black/white, push, wipe, and zoom.
- **P-15 (G)** Verify Ripple, Rolling, Slip, and Slide positions, in_point, length, and neighbors.
- **P-16** Replace Edit and Match Frame completed (`p16_test`).
- **P-17** Duplicate Sequence completed (`p17_test`).
- **P-18 (G)** Audio-only and video-only exports and job cancellation tests.
- **P-19** Post-export QC completed (`p19_test`, ffprobe and EBU R128).
- **P-20** Project packaging completed (`p20_test`, Collect Files and relink).
- **P-21 (G)** SRT round-trip test.
- **P-22 (G)** Measure EC rebuild and History on large projects. Optimize if over threshold.

## Completed editing workflows

- **P-23A** Two-up Trim Mode, Ripple, Rolling, regular trim, Shift+T (`p23a_test`).
- **P-23B** Loop around cuts, J/K/L, four-up Slip/Slide (`p23b_test`).
- **P-24** Sequence Settings, Start Time, DF/NDF, Timeline and Program sync, source timecode and matching-rate export (`p24_test`).
- **P-25** Playback cache, color bar, Enter, In/Out, selection, progress, cancel, and delete previews (`p25_test`).
- **P-26** Find, Search Bin, independent bin tabs, Label, clipboard, Automate To Sequence, and Remove Unused (`p26_test`).

**P-27 · Clip Marker and Synchronize** (`p27_test`). M, Scene Edit Detection, Synchronize, Merge Clips, Modify, and Make Offline. Waveform matching compares the first 180 seconds on the UI thread. Merge creates a sequence with at most stereo audio. Field processing interpolates one field. Real interlaced footage was untested.

**P-28 · Nest and Audio Clip Mixer** (`p28_test`). New nests link audio and show waveforms with a child Mix. Crossfades support Alignment. Clip Mixer includes FX, presets, one post-fader send, and a stereo return. Legacy nests retain their original mix path. Multiple buses and bus FX were unsupported.

**P-29 · Program and Effects** (`p29_test`). Crop, Corner Pin, RGB Levels, Zoom center, Dip to Color, Clock and Radial Wipe, Pen masks, preset folders, and effect fading. Rotation and scale tracking require detailed clip masks and can drift under occlusion.

**P-30 · Workspace and Graphics** (`p30_test`). Named workspaces, focus-sensitive shortcuts, layered graphics, groups, paragraphs, and Pen. Physical multiple displays were untested. Groups were flat and individual layers lacked independent keyframes.

**P-31 · Multi-Camera** (`p31_test`). Each segment has its own angle with one master audio source. Angle thumbnails update asynchronously. Audio did not follow video. Multiple real 4K cameras were untested.

**P-32 · Project delivery** (`p32_test`). Batch, Retry, proxies, previews, font warnings, QC, and Project Manager. Scans were limited to 320 px. Audio was measured before encoding. ProRes 422 kept one continuous range per eligible video. Color management and multichannel mixing were unavailable.
