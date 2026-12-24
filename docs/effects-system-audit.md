# AstroCut — Effects System Audit

Inventory by effect, transition, and preset ID at `641ce3e` after stage 5, clean checkout on 18 December 2026. Historical specifications in `Desktop\New folder` were `redesign-effect-system.txt`, `mini-task.txt`, and `master-prompt.txt`.

✅ verified by test or probe · 🟢 implemented without a dedicated test · 🟡 partial · 🎭 UI only or mislabeled · ❌ broken · ⬜ missing · ❓ unknown

All 71 scripts in `run_all.sh` passed at `641ce3e` in stage 5 (FAILED SCRIPTS: 0, REG_SAME). The plan called for a rerun after B1. The audit also measured the `afade` curve (E-1 below).

## 1. Architecture traced in code

| Area | Implementation | Notes |
|---|---|---|
| Video registry | `editor/effects.py` `EFFECT_DEFS` (id → name, cat, params), `EFFECT_CATEGORIES`, `PROCESS`, `TIME_AWARE` | Types include animatable `num`, `bool`, `choice`, and `color`. Metadata includes label, lo/hi, step, dec, and suffix for units. Missing descriptions, keywords, media compatibility, groups, visibility conditions, validation, and explicit animation flags. |
| Instance | `Clip.effects = [{"id","type","on","params"(,"mask","analysis")}]` | Storage order determines processing order in `apply_stack`. Keys live in `Clip.keyframes["fx:<id>:<param>"]`. |
| Processing | `effects.apply_stack` on premultiplied BGRA before mask and Motion (`render._draw_clip`) | Preview and export share `render.py`. |
| Fixed effects | Motion (pos/scale/rotation/anchor), Opacity (+ Blend, mask), Time Remapping, Volume/Pan (audio), Lumetri (`Clip.lumetri`, `color.py`) | Fixed `Clip` properties outside the reorderable stack. |
| Clip audio | Essential Sound fields of `Clip` (`denoise`, `enhance`, `dehum`, `rumble`, `dereverb`, `dyn_gate`, `dyn_comp`, `deess`, `reverb`, `reverb_type`, `eq`, `role`, `duck`) → `sound.clip_filters` → FFmpeg | No stack. Animation limited to Volume/Pan, with clip pan unverified below. |
| Track audio | `Track.effects` (≤ 5), `sound.TRACK_FX` → `track_filters`, automation via `asendcmd` (`FX_COMMANDS`) | Bus in `build_audio_mix_command`, live mix through stems. |
| Browser | `panels/color_fx.py` `EFFECT_TREE`, `_EffectTree` (drag `EFFECT_MIME`), name search | Presets, Color Presets, Audio Effects, Audio Transitions, Video Effects by `cat`, Video Transitions. No favorites, recent items, or descriptions. |
| Application | `MainWindow.apply_effect_to(c, key)` with `vfx:`, `trans:`, `afade`, `audio:`, `lumetri:`, `preset:`. Multi-selection via `apply_effect` | Incompatible media triggers a status message. |
| Effect Controls | `panels/effect_controls.py` `EffectControls` (`_row` with stopwatch, `_plain`, `KeyLanes`, `rows`, `target`) | Bypass `fx_enable`, `fx_move` (reorder), `fx_remove`, `fx_reset`, Copy/Paste (`copy_effect`/`paste_effect`), Save Preset. |
| Presets | `editor/fx_presets.py` (`load/save/get/remove/apply`), QSettings `fx_presets` | Multiple effects with keyframes can transfer to another clip. No updates, renaming, or folders. |
| Keyframe | `model.py` `INTERPOLATIONS` (7 modes), `keys_value`, `curve_value`, `key_tangent`, `Clip.set_handle`, `set_interp`, `toggle_animation` | Velocity Graph displays samples only (B2). Spatial Interpolation missing (B3). |
| Video transitions | `Clip.trans_in/trans_out = {"type","dur"(,"before")}`, `render.transition_mods`, `transition_editor.TransitionEditor` | Select, drag edges or body, and enter frames (t1). Only type/dur/before. |
| Audio transitions | `Clip.audio_fade_in/out` in seconds → `afade` | One-sided clip fades only (E-1). |

## 2. Video effects (`EFFECT_DEFS`)

The review covered definitions, Effect Controls, parameters, processing, numeric animation, stack order, bypass, preview/export parity, persistence, undo, and evidence.

| ID | Name | Parameters | Processing (`effects.py`) | Test | Status | Gap or phase |
|---|---|---|---|---|---|---|
| `gaussian_blur` | Gaussian Blur | Blurriness, Blur Dimensions, Repeat Edge Pixels | `gaussian_blur` (downscale at large radii) | m4, k2 | ✅ | — |
| `sharpen` | Sharpen | Sharpen Amount | Simple unsharp filter with fixed 1 px sigma | m4/k2 (one of eight k2 effects) | ✅ | Unsharp Mask with radius and threshold is separate → D |
| `crop` | Crop | Left/Top/Right/Bottom %, Edge Feather | `crop` | m4 | ✅ | Scale to fill and Program crop handles missing → C/H |
| `mirror` | Mirror | Reflection Center X/Y, Angle | `mirror` | k2 | ✅ | No separate flips. Motion scale is nonnegative → D |
| `lens_distortion` | Lens Distortion | Curvature, V/H Decentering | `lens_distortion` | k2 | ✅ | Missing fill color and alpha |
| `black_white` | Black & White | — | `black_white` | m4 | ✅ | — |
| `tint` | Tint | Map Black/White To (color), Amount | `tint` | k2 | ✅ | — |
| `transform` | Transform | Anchor, Position, Uniform, Scale H/W, Skew, Skew Axis, Rotation, Opacity | `transform` (`transform_matrix`) | k8 | ✅ | No shutter angle or motion blur. Program handles only for Motion |
| `warp_stabilizer` | Warp Stabilizer | Smoothness, Framing | `warp_stabilize` + `stabilize.py`, background Analyze | k10 | ✅ | No rolling shutter (TECHNICAL_MAP §10) |
| `ultra_key` | Ultra Key | Output, Key Color, Tolerance, Softness, Pedestal, Choke, Soften, Spill | `ultra_key` | k2 | ✅ | Matte Generation, Cleanup, Spill, Color Correction need UI groups → C |
| `brightness_contrast` | Brightness & Contrast | Brightness, Contrast | | k2 | ✅ | — |
| `invert` | Invert | Blend With Original | | k2 | ✅ | Missing channel selection |
| `mosaic` | Mosaic | H/V Blocks, Sharp Colors | | k2 | ✅ | Corresponds to Pixelate |
| `posterize` | Posterize | Level | | k2 | ✅ | — |
| `find_edges` | Find Edges | Invert, Blend | | k2 | ✅ | — |
| `noise` | Noise | Amount, Color Noise | time-aware (`TIME_AWARE`) | k2 | ✅ | Missing grain size |
| `drop_shadow` | Drop Shadow | Color, Opacity, Direction, Distance, Softness, Shadow Only | `drop_shadow` with `blur_pad` for text and shapes | k2 | ✅ | — |

Common checks passed for bypass (`on`), reorder (`fx_move`, `_FxHeaderDrag`, k2), reset/remove and copy/paste (t2), per-effect ellipse/rectangle masks (k11), numeric keys (m4/t2), Clip JSON round-trip, and undo via commit. Combined effects, Lumetri, and Motion shared rendering (m4/k2). Parameter-by-parameter output changes still needed phase G coverage.

### Video specification crosswalk

| Specification | Equivalent | Status | Phase |
|---|---|---|---|
| Crop / Transform / Mirror / Opacity / Basic Motion | crop, transform, mirror, fixed Opacity and Motion | ✅ | — |
| Horizontal Flip / Vertical Flip | None. Motion scale is nonnegative | ⬜ | D |
| Corner Pin | None | ⬜ | D |
| Gaussian Blur / Sharpen / Mosaic | Available | ✅ | — |
| Directional Blur / Radial Blur / Unsharp Mask | None | ⬜ | D |
| Brightness & Contrast / Black & White / Tint | Available | ✅ | — |
| Exposure / Temperature & Tint / Vibrance / Saturation / Vignette / RGB Curves / Color Wheels / LUT | Lumetri (`color.py`, panel Color: `LumetriPanel`) — fixed effect | ✅ p4/h2 | Reuse existing controls |
| Levels / Hue & Saturation / Color Balance | None. Lumetri includes Saturation and HSL Secondary but lacks Levels | ⬜ | D |
| Hue vs Hue / Hue vs Sat curves | None | ⬜ | D (Lumetri) |
| Chroma Key | Ultra Key | ✅ | — |
| Color Key / Luma Key | None | ⬜ | D |
| Blend Modes / Masking | Opacity `blend`, Pen, ellipse and rectangle masks | ✅ p3/k1/k7 | — |
| Lens Distortion, Drop Shadow, Noise, Posterize, Find Edges, Invert, Warp Stabilizer | Available beyond the specification | ✅ | — |

## 3. Audio effects

| ID or location | UI label | Processing | Animation | Test | Status | Gap or phase |
|---|---|---|---|---|---|---|
| `Clip.volume` (+ keyframe `volume`) | Volume › Level | `volume` expression / `_dense_keys` | ✅ | n1, q2 | ✅ | No Volume bypass |
| `Clip.pan` | Panner › Balance | `pan` | ❓ Clip pan keys unverified | o4 (track), — | 🟢 | → C |
| `Clip.gain` | Audio Gain… (clip menu) | Volume multiplier | — | t5 | ✅ | — |
| Essential Sound: `denoise`, `enhance` | DeNoise, Enhance Speech | `sound.clip_filters` (afftdn …) | ⬜ | l3 | ✅ | No keyframes, as in Essential Sound |
| `dehum`, `deess`, `rumble`, `dereverb` | DeHum / DeEss / Reduce Rumble / Reduce Reverb | `clip_filters` | ⬜ | l3, k3 | ✅ (Reduce Reverb = expander, §10) | — |
| `dyn_gate`, `dyn_comp` | Auto Gate / Compressor | `agate` / `acompressor` | ⬜ | k9 | ✅ | Missing full threshold, ratio, attack, and release controls → D |
| `eq` | EQ preset (`EQ_PRESETS`) | `equalizer` chain | ⬜ | k12 | ✅ | Graphic and Parametric EQ bands and response graphs ⬜ → D |
| `reverb`, `reverb_type` | Reverb (convolution, synthetic IR) | `afir` | ⬜ | l3, k12 | ✅ | — |
| `role`, `duck` | Music – Auto Ducking | sidechain | ⬜ | n2 | ✅ | — |
| Track `lowcut` / `highcut` | Low Cut / High Cut | `highpass` / `lowpass` | automation ✅ | l4, k15 | ✅ | HPF/LPF equivalents |
| Track `bass` / `treble` | Bass / Treble | `bass` / `treble` | ✅ | l4 | ✅ | — |
| Track `compressor` | Compressor (Threshold only) | `acompressor` fixed ratio 4 | ✅ | k15 | 🟡 | Ratio/attack/release/makeup → D |
| Track `limiter` | Hard Limiter | `alimiter` | ✅ | n2 | ✅ | — |
| Track `reverb` | Reverb (Amount) | convolution | ⬜ No `FX_COMMANDS` | l4 | ✅ | — |
| Delay / Echo / Distortion / Chorus / Stereo Width / Noise Gate (track) | — | — | — | — | ⬜ | D |
| Browser "Audio Effects" | Dialogue – denoise & clarity / DeNoise / Music – Auto Ducking | Set ES fields | — | n3 Effects tree | 🟡 Essential Sound presets only | C/D |

## 4. Transitions

| ID | Name | Type | Processing | Parameters | Test | Status | Gap or phase |
|---|---|---|---|---|---|---|---|
| `cross` | Cross Dissolve | video | `transition_mods` opacity | dur, `before` (alignment) | t1 (four H.264 encodes at 0/50/100/25%) | ✅ | — |
| `dip_black` / `dip_white` | Dip to Black / White | video | Color overlay | dur, before | t1/m4 ❓ no dedicated pixel comparison found | 🟢 | Custom color (Dip to Color) → F |
| `push` | Push | video | `dx` + `_smooth` | dur, before | ❓ | 🟢 | Left to right only, no reverse → F |
| `wipe` | Wipe | video | `wipe` horizontal band | dur, before | ❓ | 🟢 | Angle, softness, border, direction → F |
| `zoom` | Zoom | video | scale + opacity | dur, before | ❓ | 🟢 | Center point → F |
| `afade` | **"Constant Power"** (Browser) | audio | Each clip sets `audio_fade_in/out = 1.0` with default `afade` | dur (seconds) | E-1 probe | 🎭 Mislabeled. Gains at 25/50/75% were linear (0.25/0.50/0.75). Constant power would give 0.383/0.707/0.924. Clips fade independently at their edges. | **E (P0)** |
| Film Dissolve, Linear/Radial/Clock/Directional Wipe, Slide, Split, Reveal, Iris Round/Box/Cross, Basic Blur | — | video | — | — | — | ⬜ | F |
| Constant Gain / Exponential Fade / two-source crossfade | — | audio | — | — | — | ⬜ | E |

Stage 3 Timeline interactions in `transition_editor.py` passed selection, edge and body drags (alignment via `before`), frame entry, delete, undo, and persistence (t1). Red stripes flag short handles (t2). Start/end feedback was partial. Type-specific parameters and audio transition objects beyond fade handles were pending (E/F).

Transitions lacked independent IDs. Video used the incoming clip's `trans_in`, audio used per-clip fade seconds. No frame or sample counts were stored. Phase E proposed deriving ID from track and cut, plus type, left/right clips, start/end frames, duration, alignment, params, enabled, and version. Write back only to `trans_in`, `before`, and fade fields to avoid duplicate timing data.

## 5. Presets

| Item | Status | Evidence | Gap or phase |
|---|---|---|---|
| Save Preset with multiple effects and keys | ✅ | k2, `fx_presets.save` | — |
| Apply by dragging from Browser › Presets | ✅ | k2 | Unknown IDs skipped by `apply` ❓ and overlapping keys on shorter clips ❓ → C |
| Delete | 🟢 `fx_presets.remove` | — | → C |
| Rename, update, folders, file import/export | ⬜ | — | C |
| Color Presets (Lumetri) | ✅ | p4 | — |
| Audio preset | ⬜ Only three ES browser entries | — | C |

## 6. Effect Controls and keyframes (mini-task.txt)

| Requirement | Original behavior | Phase |
|---|---|---|
| Hover without a box | ❌ `theme.py` draws a border via `QDoubleSpinBox#Value:hover { border-color: #3c3c3c }` | **B1** |
| Confirm before disabling an animated stopwatch | ❌ `on_sw` immediately calls `toggle_animation`, removing all keys with undo available | **B1** |
| Temporal Interpolation | 🟡 Seven modes only in the `KeyLanes` context menu “Interpolation (n keyframes)” | **B1** |
| Spatial Interpolation | ⬜ Independent numeric Position X/Y with linear per-axis movement | **B3** |
| Fine-tune Velocity Graph | 🟡 Value Graph handles support dragging (`_hit_handle`, `set_handle`). Velocity Graph displays `velocities` sampled from values | **B2** |
| Copy/Paste keyframe | ✅ `KeyLanes.copy_keys/paste_keys`, `p04_test` | P-04 |

## 7. Specification coverage

| Source | Requirement | Phase |
|---|---|---|
| mini-task | Clean hover, stopwatch confirmation, Temporal Interpolation | B1 |
| mini-task | Edit Velocity Graph handles, influence, Ctrl split/join, numeric velocity | B2 |
| mini-task | Spatial Interpolation | B3 |
| effect-system Phase 2 | Browser favorites, recent items, descriptions and keywords, four types, compatibility messages, batch application | C |
| effect-system Phase 3 | Schema with descriptions, groups, conditions, validation, dedicated EQ/curve/vector/LUT/mask controls, duplicate effect | C |
| effect-system Phase 2 (list) | New video and audio processing | D |
| effect-system Phase 5 + 6 | Two-source audio transitions and transition model | E |
| effect-system Phase 4 | New video transitions, parameters, live feedback | F |
| effect-system Phase 7 | Rename, update, organize presets and handle missing effects | C |
| effect-system Phase 8–10 | Integration, performance, output tests per parameter | G |
