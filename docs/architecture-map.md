# AstroCut — Architecture map

Historical snapshot at `641ce3e`, clean checkout, 18 December 2026. This map covers data ownership, time, state, and control flow. See the [technical map](../TECHNICAL_MAP.md) for individual symbols and the [handoff](../HANDOFF.md) for subsequent changes.

## 1. Layers and technology

Python 3.14, PyQt6 for the UI and QPainter, OpenCV and NumPy for preview decoding and effects, and FFmpeg for probing, mixing, export decoding, and encoding. The app runs locally without a web backend.

```
main.py → app.AppController ─┬─ home.HomeScreen
                             └─ mainwindow.MainWindow
                                   ├─ session.Session (operations, History, signals)
                                   │     └─ model.Project / Clip / Track / MediaInfo (plain data, JSON)
                                   ├─ timeline.TimelinePanel/TimelineCanvas, transition_editor
                                   ├─ panels/* (Project, Source/Program, Effect Controls, Effects, Lumetri, Mixer…)
                                   ├─ render.Renderer (preview and export frames)
                                   ├─ livemix.LiveMix (playback audio) ← ffmpeg_utils.build_audio_mix_command
                                   └─ panels/export (ExportQueue → ffmpeg_utils.encode_command + Renderer)
```

## 2. Data ownership

The project file is v3 JSON, serialized by `model.Project.to_dict` and `from_dict`.

| Project data | Owner | Representation |
|---|---|---|
| Sequences | `model.Project` | Active fields are unpacked. Other sequences live in `packed[id]`. `seqs` holds ID, name, and bin. |
| Media | `Project.media[path] → MediaInfo` | `Session.canon` normalizes the key. MediaInfo stores proxy, poster, label, and metadata. |
| Bins | `Project.bins` | Paths such as `A/B` and each item's `bin` field (stage 5) |
| Subclips and synthetic items | `Project.subclips`, `Project.synthetics` | `sub:<id>`, `syn:<id>` |
| Sequence settings | Project width, height, fps, `settings` | Exact rate in `settings["rate"]` |
| Tracks | `Track` | Includes `effects` and `automation` |
| Clips | `Clip` | Motion, Lumetri, audio, effects, keyframes, and transitions |
| Effects | `Clip.effects[i]` dictionary | Stores the type reference. Definitions live in `effects.EFFECT_DEFS`. |
| Keyframes | `Clip.keyframes[attr] = [[t, v, interp, infl]]` | Seconds from clip start in sequence time |
| Transitions | Clip `trans_in/trans_out`, `audio_fade_in/out` | No separate object or ID at this checkpoint |
| Markers | `Project.markers` | Sequence markers |
| Captions | Caption track and `kind="caption"` clips | SRT import/export |
| Audio routing | Track volume, pan, mute, solo, automation, `master_volume`, `mix_keys` | No sends or submixes at this checkpoint |

At this revision, `ExportQueue` held jobs in memory until exit. QSettings stored workspace layouts in `layouts/<ws>` and presets in `fx_presets`. Lumetri `PRESETS` lived in code. History excludes `Session.selected`, playhead, `cur_bin`, `_expanded`, and zoom.

## 3. Time

- The model stores floating-point seconds for clip start, duration, source In, keyframes, and transitions. Timeline and transition_editor snapped locally with `round(t * fps) / fps`. Keyframes used `round(…, 4)`.
- `Clip.start` and `Clip.duration` use sequence time. `Clip.in_point` uses source time. Rendering, stabilization, and nests share `Clip.src_time(t)` for speed, reverse, hold, and remap.
- The original sequence used integer `fps` with fractional `rate` such as 29.97 for export only. Drop-frame was pending.
- Audio uses fixed `fu.SR`. `build_audio_mix_command` trims and pads exact sample counts in `_lanes` (r2).
- Repeated trims and drags can accumulate rounding errors. Phase G proposed shared `frames(t)` and `at_frame(n)` helpers for new values and a property test for frame-aligned edges without changing the file format.

## 4. State, signals, and history

`Session` owns project, selection, playhead, and tool. It emits `changed`, `structureChanged`, `selectionChanged`, `playheadChanged`, `projectReset`, `itemsChanged`, `sequencesChanged`, `mediaAdded`, `offlineChanged`, and `batchDone`.

Each `commit()` saves the whole project as zlib-compressed JSON in `model.History` with a `describe_change` label. `live()` coalesces changes for 500 ms. `undo()` commits pending edits first. `restore()` and `restoring` lighten undo. `batch()` defers rebuilds.

This avoids per-operation commands. Memory scales with project size, about 0.15 MB per step for 600 clips. Use one commit per action, live updates during drag, commit on release, and snapshot restore on Esc for Timeline and transitions. B2 proposed the same for graphs.

## 5. Preview and export

- **Video** uses `Renderer.render(project, t, w, h)` (t6). Decode via CvReader, PipeReader, StreamReader, or ReverseReader, then apply Lumetri, `effects.apply_stack`, mask, Motion/Opacity/Blend, and `render.transition_mods`. Both paths evaluate `Clip.value` through `keys_value`.
- **Audio** uses `ffmpeg_utils.build_audio_mix_command`. Clips run Essential Sound filters, volume and keys, pan, then `afade`. Track buses apply rack, fader, pan, and automation. Master applies Mix and `mix_keys`. Playback uses `livemix` pre-fader stems and applies live controls. Export optionally adds `loudnorm`.
- Route new effects and transitions through these shared processors. Keep processing out of UI code.

## 6. Transition design at this checkpoint

The incoming clip owns `trans_in` with `{type, dur, before}`. The fraction before the cut is 0 for Start, 0.5 for Center, and 1 for End. `trans_out` handles one-sided end fades. See `transition_lead` and `visible_span`. Audio originally used per-clip `audio_fade_in/out` in seconds with linear `afade` and no two-source crossfade.

Phase E proposed a `Transition` adapter keyed by `track:cut-time` or incoming clip ID, with type, left_id, right_id, track_id, start/end frame, duration, alignment, params, enabled, and version. Write back to the original fields. Store `audio_trans` on the incoming clip with constant_gain, constant_power, or exponential plus dur and before. Use `acrossfade` or paired `afade` curves. Preserve one-sided legacy fades.

## 7. Migration

`Project.from_dict` upgrades v1/v2 to v3 using `_migrate_nests`, `normalize_bins`, and defaults. `build(MediaInfo, …)` ignores unknown keys. Missing interpolation keeps the old flat Bezier via `seg_ease`. Default new fields to legacy behavior, change `version` only for structural changes, and test old renders.

## 8. Performance

- Decode up to four layers concurrently, skip occluded layers with `_covers`, blit full coverage with OpenCV, use seek proxies and the CvReader reverse cache.
- Timeline repaints narrow playhead and selection regions. `render_segments` costs O(n log n). Drags use a `clone` snapshot.
- Effect Controls uses one page. `rebuild` moves widgets and `refresh()` updates values on playhead changes.
- Phase G measurement targets included whole-project serialization in `History.push` and repeated Effect Controls rebuilds on large stacks.

## 9. Module dependencies

| Module | Dependencies | Consumers |
|---|---|---|
| `model.py` | No NumPy or Qt | All layers |
| `session.py` | model, ffmpeg_utils, sound | UI |
| `render.py` | model, effects, color, graphics, playback, stabilize | MainWindow (preview), export |
| `effects.py` | cv2, numpy | render, effect_controls, color_fx, fx_presets |
| `ffmpeg_utils.py` | sound, model | session, livemix, export |
| `effect_controls.py` | model, effects, widgets, theme, transition_editor | MainWindow |
| `transition_editor.py` | model | timeline, effect_controls |
