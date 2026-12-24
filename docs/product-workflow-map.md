# AstroCut — Product workflow

Snapshot at `641ce3e`, clean checkout, 18 December 2026. See the [system audit](system-audit.md) for evidence. Later milestones appear below the table.

✅ verified by test or probe · 🟢 implemented without a dedicated test · 🟡 partial · 🎭 UI only or mislabeled · ❌ broken · ⬜ missing · ❓ unknown

| Step | Module | User action | Status | Notes at the time |
|---|---|---|---|---|
| 1 | A. Home / Project | New, Open, Recent, autosave, Save As | ✅ | Recovery, Project Manager packaging and relink (p20), trim and ProRes (p32) |
| 2 | B. Import / Media | Import files or folders, drag, proxy, relink | ✅ | Metadata and labels ✅, Replace Footage 🟢 |
| 3 | C. Project | Nest bins, switch List/Icon, sort, filter, rename, drag into bins | ✅ | Stage 5 (ui5). Bin tabs, Find, live Search Bins, labels, copy/paste, Automate, cleanup (p26) |
| 4 | D. Source | Open clips, set In/Out, insert, overwrite, make subclips | ✅ | Match Frame ✅ (F) |
| 5 | E. Sequence | Create, nest, configure, switch sequences | ✅ | Duplicate via Ctrl+Shift+/. Start Time, DF/NDF, Frames, Feet + Frames (p24). Render Effects In to Out, Render In to Out, Render Selection, delete previews (p25) |
| 6 | F. Timeline | Select, Razor, Ripple, Rolling, Slip, Slide, snap, link, target tracks | 🟡 | Trim tools (g1), Replace Edit (p16), two-up Trim Mode (p23a), dynamic trimming and four-up Slip/Slide (p23b) |
| 7 | G. Program | Play, J/K/L, sequence In/Out, safe margins, onscreen Motion | ✅ | Position path ✅ (B3) |
| 8 | H. Effect Controls | Animate Motion, Opacity, Time Remap, Volume, and effects | ✅ | Stopwatch confirmation, Value and Velocity editing, Spatial Position (t2, graph, keynav) |
| 9 | I. Effects | Browse, search, apply, use presets | 🟡 | Favorites and Recently Used missing (C), 17 video effects with D gaps |
| 10 | J. Transitions | Edit Cross, Dip, Push, Wipe, Zoom at cuts | 🟡 | Few parameters (F). Constant Power was a one-sided linear fade 🎭 (E) |
| 11 | K. Lumetri | Basic, Creative, Curves, Wheels, HSL, Vignette, LUT, scopes | 🟡 | Scopes ❓ |
| 12 | L. Audio | Gain, volume, Essential Sound, track FX, Mixer, automation, recording | ✅ | Clip Mixer ⬜, limited audio effects (D) |
| 13 | M. Captions / Graphics | Text, captions, SRT import/export | 🟡 | SRT round-trip ❓ |
| 14 | N. Export | Presets, In/Out, queue, loudnorm | ✅ | Separate audio/video exports, cancellation (g2), output QC (p19) |
| 15 | O. Workspace | Layouts, keyboard, preferences | ✅ | — |

## Original priorities

1. H · Disabling the stopwatch could lose keys (P0, B1).
2. J · Incorrect Constant Power label (P0, E).
3. H · Velocity Graph and Position path verified (B2, B3).
4. F · Check trim semantics, Replace Edit and Match Frame. `p16_test` passed.

## Subsequent workflow checks

**P-27 · Clip Marker and Synchronize** (`p27_test`). M, Scene Edit Detection, Synchronize, Merge Clips, Modify, and Make Offline. Waveform matching compares the first 180 seconds on the UI thread. Merge creates a sequence with at most stereo audio. Field processing interpolates one field. Real interlaced footage was untested.

**P-28 · Nest and Audio Clip Mixer** (`p28_test`). New nests link audio and show waveforms with a child Mix. Crossfades support Alignment. Clip Mixer includes FX, presets, one post-fader send, and a stereo return. Legacy nests retain their original mix path. Multiple buses and bus FX were unsupported.

**P-29 · Program and Effects** (`p29_test`). Crop, Corner Pin, RGB Levels, Zoom center, Dip to Color, Clock and Radial Wipe, Pen masks, preset folders, and effect fading. Rotation and scale tracking require detailed clip masks and can drift under occlusion.

**P-30 · Workspace and Graphics** (`p30_test`). Named workspaces, focus-sensitive shortcuts, layered graphics, groups, paragraphs, and Pen. Physical multiple displays were untested. Groups were flat and individual layers lacked independent keyframes.

**P-31 · Multi-Camera** (`p31_test`). Each segment has its own angle with one master audio source. Angle thumbnails update asynchronously. Audio did not follow video. Multiple real 4K cameras were untested.

**P-32 · Project delivery** (`p32_test`). Batch, Retry, proxies, previews, font warnings, QC, and Project Manager. Scans were limited to 320 px. Audio was measured before encoding. ProRes 422 kept one continuous range per eligible video. Color management and multichannel mixing were unavailable.
