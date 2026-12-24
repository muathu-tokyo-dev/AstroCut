# AstroCut — System Audit

Audit at `641ce3e` on 18 December 2026, clean main matching origin/main. The review traced code by file and symbol, checked the 71 scripts that passed in stage 5 against TEST_GUIDE.md, and ran focused probes. A visible button alone did not establish behavior. Later updates below may supersede the original rows.

✅ verified by test or probe · 🟢 implemented without a dedicated test · 🟡 partial · 🎭 UI only or mislabeled · ❌ broken · ⬜ missing · ❓ unknown

See the [effects audit](effects-system-audit.md) and [architecture map](architecture-map.md).

## A. Project management

| Feature | Status | Evidence (file, symbol, test) | Gaps |
|---|---|---|---|
| Startup and Home | ✅ | `app.py` `AppController`, `home.py`; home_test | — |
| New / Open / Recent | ✅ | `MainWindow.new_project` (Ctrl+Alt+N), `open_project`, `recent.py`; home_test | — |
| Project templates | ⬜ | — | No project templates |
| Name and location | ✅ | `save_project` asks for a missing path and uses `.hcproj` | Location requested on first save rather than at creation |
| Project settings | 🟡 | Sequence Settings (t4). No separate Project Settings for scratch disks or renderer | — |
| Save / Save As | ✅ | `save_project`, `Project.save`, round-trips in ui5, q1, o1 | — |
| Auto Save + recovery | ✅ | `MainWindow._autosave`, `recent.autosave_path`; home_test | — |
| Migration v1/v2 → v3 | ✅ | `Project.from_dict`, `_migrate_v1`, `_migrate_nests`, `normalize_bins`, ui5 (legacy bins) | No per-effect or transition `version` |
| External media dependencies | 🟡 | Media Offline + Link Media (o1) | Missing font, LUT, and IR inventory |
| Close and reopen | ✅ | `_confirm_discard`, `back_to_start` | — |

## B. Workspace & panels

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Dock, resize, close, reopen, maximize | ✅ | `mainwindow._dock`, `panel_chrome.py`, `toggle_maximize`; n5, u1 | Physical multiple monitors untested |
| Workspace presets, save, restore, reset | ✅ | `set_workspace`, `save_layout`; n5, t1 | Custom names ✅ p30 |
| Panel menu and tab overflow | ✅ | `fill_panel_menu`, n5 | — |
| Panel search | 🟡 | Project search and filter, Effects name search | Available in Effect Controls and Shortcuts, absent in History |
| Editable shortcuts | ✅ | `shortcuts.py` `Registry`; n6 | — |
| Properties | 🟡 | `PropertiesDialog` (t3) | Dialog only |
| Audio Controls / Color / Graphics / History / Export | ✅ | AudioMixer (l4), Lumetri (p4), Graphics (m5), History (l1), Export Queue (t6) | — |

## C. Media import & asset management

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Import files, folders, Explorer drops | ✅ | Parallel `Session.import_files`, `dropped_files`, ui2, r3, ui5 | — |
| Video, audio, images | ✅ | `media_kind_from_ext`, `fu.probe` | Animated images as clips, PSD/AI, and other projects ⬜ |
| Metadata columns and Properties | ✅ | `COLUMNS`, `META_COLS`, t3, l5 | — |
| Thumbnail, hover scrub, poster | ✅ | `Assets`, `_scrub`, k4, l5, ui5 | — |
| Waveform | ✅ | `fu.waveform`; ui3, r5 | — |
| Interpret Footage (fps/alpha) | ⬜ | — | — |
| Relink / offline | ✅ | `relink`, `LinkMediaDialog`; o1 | — |
| Duplicate detection | 🟡 | `import_files` skips existing paths via `canon` | Identical content at different paths goes undetected |
| Item names and label colors | 🟡 | Rename ✅ ui5. Fixed colors by type | Custom item labels ⬜ |
| Nested bins, List/Icon/Freeform, search and filters | ✅ | ui5, l5, k13 | Bin tabs, Find, Search Bin, Label, Automate and Remove Unused ✅ p26 |
| Dedicated Metadata View | 🟡 | List View includes metadata columns | — |
| Proxy | 🟡 | `Assets.make_proxy`, `MediaInfo.proxy`, automatic seek proxy t7 | Export proxy/full switch ❓, proxy management ✅ p32 |
| Media cache | 🟡 | Thumbnail, IR and seek caches (`tempfiles`, `seekproxy.prune`) | Clear sequence previews via Media Cache and Proxies (p32) |
| Remove unused | ⬜ | Clear protects media in use | Remove Unused command ⬜ |
| Collect / consolidate | ✅ | p20, p32 | See module O |

## D. Sequence management

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Multiple sequences, switching, tabs, open and close | ✅ | `Project.seqs/packed`, `switch_sequence`; s1, s2 | — |
| New Sequence + presets, Sequence Settings | ✅ | `new_sequence.py`; t4 | PAR, fields, color space, and sample rate stored only |
| Rename / Delete / From Clip / Nest | ✅ | n4, t3, l2, s2 | — |
| Duplicate Sequence | ✅ | Session.duplicate_sequences, p17_test | P1 |
| Start timecode | ✅ | Start Time in Timeline and Sequence Settings (p24) | Source timecode read at import |
| Fractional frame rates | ✅ | `FrameClock` 23.976, 29.97/59.94 DF and NDF (p24) | MP4/MOV tags at matching rates |
| Sample rate / channel layout | 🟡 | Fixed `fu.SR` stereo mix | — |

## E. Source Monitor

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Load, play, step, shuttle, timecode | ✅ | `SourceMonitor`, `monitor_controls.py`; ui2, ui4 (phase 4) | Reverse and fast playback muted |
| In/Out, Clear, range duration | ✅ | ui4 | — |
| Insert, Overwrite, drag to Timeline | ✅ | `insertRequested`, `_source_insert`, drag `MEDIA_MIME` | — |
| Subclip | ✅ | `make_subclip` (Ctrl+U); l2 | — |
| Zoom/Fit, Safe Margins | ✅ | ui4 | — |
| Drop from Project | ✅ | `SourceMonitor.openRequested`; ui5 | — |

## F. Program Monitor

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Render preview video | ✅ | `preview.py`, `render_preview.py`, p25 | PNG up to 960 px on the long edge. Independent export. No separate Render Audio |
| Shared preview and export renderer | ✅ | `render.py` `Renderer.render`, e2e, t6 (fast path matches QPainter) | — |
| Playback, stepping, timecode, playback resolution | ✅ | ui2, ui4, o5 | Physical latency and sync unmeasured |
| Zoom/Fit, Safe Margins | ✅ | ui2, ui4 | Rulers/Guides ⬜ |
| Full screen, Export Frame | ✅ | n5; `export_frame` | — |
| Comparison (before/after) | ✅ | h1 | — |
| Motion handles for position, scale, rotation | ✅ | `ProgramView`; h1 | Crop handles ⬜, spatial Position path ⬜ → B3 |
| Draw and edit masks | ✅ | k1, k7, k11 | No mask path rotation (§10) |

## G. Timeline

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Video/audio tracks, names, height, visibility, locks, mute/solo, targeting, sync lock | ✅ | p2, ui3, t1 | — |
| Playhead, ruler, zoom, scroll, snapping | ✅ | m2, t1 | — |
| Marker (sequence/clip) | 🟡 | Sequence markers ✅ n4, clip markers ✅ p27 | — |
| Sequence In/Out | ✅ | p2, ui4 | Work Area ⬜ |
| Select, move, copy, paste, delete, razor, trim | ✅ | interact, t1, n7 | Duplicate via Alt+drag ❓ |
| Link/unlink, group, enable/disable | ✅ | o3, l2, t5 | — |
| Speed/Duration, reverse, freeze frame | ✅ | t5 | — |
| Nest | ✅ | l2, s2 | New nests include an audio track (p28) |
| Insert/Overwrite/Lift/Extract/Ripple Delete/gap | ✅ | p2, t1 | Append ❓, Replace Edit ✅, Match Frame ✅ (`p16_test`) |
| Selection, Track Select, Ripple, Rolling, Rate Stretch, Razor, Slip, Slide, Pen, Hand, Zoom, Type | 🟢/✅ | `timeline.TOOLS`; m3 (Track Select, Zoom, Pen), t1 | Ripple/Rolling/Slip/Slide (g1), two-up Trim Mode (p23a), loop, J/K/L, four-up Slip/Slide (p23b) |

## H. Motion, compositing, keyframes

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Position/Scale/Rotation/Anchor/Opacity | ✅ | EC `_row`; p3, t2 | Nonnegative scale. No flip via scale |
| Crop, Transform, Blend modes, Mask | ✅ | m4, k8, p3, k1 | — |
| PIP, Adjustment Layer, Nest | ✅ | o3, t1, s2 | — |
| Toggle keyframing | 🟡 | `Clip.toggle_animation` disabled without confirmation | B1 |
| Add, delete, previous, next, drag, multi-select | ✅ | t2, ui4 | — |
| Copy/Paste keyframe | ✅ | `KeyLanes` | P-04, `p04_test` |
| Seven temporal interpolation modes | ✅ | `INTERPOLATIONS`, `curve_value`; t2 | Context menu only → B1 |
| Spatial interpolation | ✅ | Position, t2 | B3 |
| Value Graph and handles | ✅ | `KeyLanes._hit_handle`, `Clip.set_handle`; t2 | — |
| Direct Velocity Graph editing | ✅ | KeyLanes, GraphScale, graph_test, t2 | B2 |

## I. Effects & transitions

See the [effects audit](effects-system-audit.md). The original review found 17 working video effects, clip Essential Sound with volume/pan, seven track audio effects, and six video transitions. Only Cross Dissolve had a dedicated pixel comparison. Constant Power gained a crossfade in e1/p28. Presets could be saved and applied but lacked management.

## J. Audio post

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Waveform, clip volume/gain/pan, volume keyframes | ✅ | n1, t5, q2 | Clip pan keyframes ❓ |
| Fade in/out | ✅ | Linear `afade`, fade handle t1 | Other curves ⬜ |
| Two-source crossfade | ⬜ | — | → E |
| EQ / Comp / Limiter / Noise reduction / Reverb | 🟡 | ES + track FX (l3, k9, k12, l4) | Reduced parameters, Delay ⬜ |
| Meter, Track Mixer, Master, automation | ✅ | o4, l4, k5, k15 | Audio Clip Mixer ✅ p28 |
| Live playback mix | ✅ | `livemix.py`; k9 | Cross-track ducking uses a premixed WAV |
| Multichannel | 🟡 | Stream selection (k9) | 5.1 export ⬜ |

## K. Graphics, titles, captions

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Text (point), shape (rect/ellipse), layers | ✅ | `graphics.py`, `text_panels.py`; m5 | Paragraph, Pen, multiple layers ✅ p30. Separate Line ⬜ |
| Font, size, alignment, fill, stroke, shadow, background | 🟢 | `text_panels.py` | Letter/line spacing ⬜ ❓ |
| Caption tracks, editing, SRT import/export | ✅ | `make_srt`/`parse_srt`, `import_srt`/`export_srt`, dedicated test ❓ | — |
| Text-based editing | ✅ | m6 | — |

## L. Color

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Basic (WB, exposure, contrast, highlights…), saturation, vibrance | ✅ | `color.py`, `LumetriPanel`; p4 | — |
| Curves RGB, Color Wheels, HSL Secondary, LUT, Vignette | ✅ | p4, h2 | Hue vs Hue/Sat ⬜ |
| Scopes | ✅ | `ScopesPanel` | Dedicated test ❓ |
| Color Match | 🟡 | h2 (mean and contrast) | — |
| Color management | ⬜ | Color space stored only | P3 |

## M. Review & QC

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Offline media warning at export | ✅ | o1 | — |
| Missing transition handles | ✅ | `transition_short`, t2 | — |
| Black frames, gaps, overlaps, disabled clips, clipping, silence, export settings | 🟡 | p32 | Preflight and reduced-resolution scan before export |

## N. Export

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Sequence and In/Out export | ✅ | `ExportPanel.range`; t6, e2e | — |
| Codec H.264/HEVC/ProRes/GIF, GPU encoder | ✅ | `available_encoders`, `encode_command`; t6 | — |
| Resolution, frame rate, bitrate, audio settings, estimated size | ✅ | t6 | — |
| Queue, progress, cancellation | ✅ | `ExportQueue`, `cancel_all`; t6, g2, p19 | Retry ⬜, error log ✅ `encoder_log.txt` |
| Audio only / video only | ✅ | g2, p19 | — |
| Post-export QC | ✅ | p19, ffprobe, EBU R128 | No frame-by-frame picture analysis |
| Individual clips and sequence batches | 🟡 | p32 | Sequence batches only |
| Loudness normalize | ✅ | Optional `loudnorm` | — |
| Output color space | ⬜ | — | P3 |

## O. Packaging & archiving

| Feature | Status | Notes |
|---|---|---|
| Collect / package / restore | ✅ | Project Manager (p20), package relinking, trim and ProRes (p32) |

## Priority findings and follow-ups

1. ✅ Constant Power crossfades both sides (e1) and supports Alignment (p28).
2. ✅ Disabling the stopwatch prompts before deleting keys (t2).
3. ❌ Effect Controls numeric fields showed a hover border (`theme.py` `#Value:hover`, P1, B1).
4. ✅ Velocity Graph and Spatial Interpolation (t2, graph_test).
5. ✅ Per-transition parameters and image tests (f1, p29).
6. ✅ Preflight QC and ProRes packaging (p32).
7. 🟡 Floating-point seconds can accumulate rounding errors. Existing mitigations include `round(…, 4)` and frame snapping. Monitor without changing the file format (see architecture map).

## Open questions at the checkpoint

Clip pan keyframes, Append edit, dedicated Ripple/Rolling/Slip/Slide semantics and SRT round-trip tests, and scopes.

**P-27 · Clip Marker and Synchronize** (`p27_test`). M, Scene Edit Detection, Synchronize, Merge Clips, Modify, and Make Offline. Waveform matching compares the first 180 seconds on the UI thread. Merge creates a sequence with at most stereo audio. Field processing interpolates one field. Real interlaced footage was untested.

**P-28 · Nest and Audio Clip Mixer** (`p28_test`). New nests link audio and show waveforms with a child Mix. Crossfades support Alignment. Clip Mixer includes FX, presets, one post-fader send, and a stereo return. Legacy nests retain their original mix path. Multiple buses and bus FX were unsupported.

**P-29 · Program and Effects** (`p29_test`). Crop, Corner Pin, RGB Levels, Zoom center, Dip to Color, Clock and Radial Wipe, Pen masks, preset folders, and effect fading. Rotation and scale tracking require detailed clip masks and can drift under occlusion.

**P-30 · Workspace and Graphics** (`p30_test`). Named workspaces, focus-sensitive shortcuts, layered graphics, groups, paragraphs, and Pen. Physical multiple displays were untested. Groups were flat and individual layers lacked independent keyframes.

**P-31 · Multi-Camera** (`p31_test`). Each segment has its own angle with one master audio source. Angle thumbnails update asynchronously. Audio did not follow video. Multiple real 4K cameras were untested.

**P-32 · Project delivery** (`p32_test`). Batch, Retry, proxies, previews, font warnings, QC, and Project Manager. Scans were limited to 320 px. Audio was measured before encoding. ProRes 422 kept one continuous range per eligible video. Color management and multichannel mixing were unavailable.
