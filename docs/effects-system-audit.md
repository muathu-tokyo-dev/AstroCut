# AstroCut — Effects System Audit

Kiểm kê theo từng ID hiệu ứng / transition / preset. Mốc: commit `641ce3e` (sau redesign giai đoạn 5), working tree sạch lúc kiểm kê (18/12/2026). Đặc tả: `redesign-effect-system.txt`, `mini-task.txt`, `master-prompt.txt` (thư mục `Desktop\New folder`).

**Ký hiệu trạng thái** — ✅ đã xác minh (test trong bộ `run_all.sh` hoặc probe ghi bên dưới) · 🟢 có mã, đường xử lý đọc được nhưng chưa có test riêng · 🟡 một phần · 🎭 chỉ có UI / tên sai · ❌ hỏng · ⬜ thiếu · ❓ chưa rõ.

**Bằng chứng chung:** bộ đầy đủ 71 script đạt ở `641ce3e` (FAILED SCRIPTS: 0, REG_SAME) — chạy trong phiên giai đoạn 5; phiên này chạy lại sau B1. Probe phiên này: đo đường cong `afade` (xem E-1).

## 1. Kiến trúc chung (xác minh từ mã)

| Mảng | Nơi | Ghi chú |
|---|---|---|
| Registry video | `editor/effects.py` `EFFECT_DEFS` (id → name, cat, params), `EFFECT_CATEGORIES`, `PROCESS`, `TIME_AWARE` | Tham số kiểu `num` (keyframe được), `bool`, `choice`, `color`. Metadata có: label, lo/hi, step, dec, suffix (đơn vị). **Thiếu**: mô tả, từ khóa, media tương thích, nhóm tham số, điều kiện hiển thị, validate, cờ keyframable riêng. |
| Instance | `Clip.effects = [{"id","type","on","params"(,"mask","analysis")}]` | Thứ tự = thứ tự xử lý (`apply_stack`). Keyframe ở `Clip.keyframes["fx:<id>:<param>"]`. |
| Xử lý | `effects.apply_stack` trên BGRA premultiplied, trước mask → Motion (`render._draw_clip`) | Một đường cho preview và export (`render.py` dùng chung). |
| Fixed effects | Motion (pos/scale/rotation/anchor), Opacity (+ Blend, mask), Time Remapping, Volume/Pan (audio), Lumetri (`Clip.lumetri`, `color.py`) | Thuộc tính trực tiếp của `Clip`, không nằm trong stack; không reorder được (đúng tinh thần Premiere). |
| Audio cấp clip | Trường của `Clip` (Essential Sound: `denoise`, `enhance`, `dehum`, `rumble`, `dereverb`, `dyn_gate`, `dyn_comp`, `deess`, `reverb`, `reverb_type`, `eq`, `role`, `duck`) → `sound.clip_filters` → FFmpeg | Không phải stack; không keyframe (trừ Volume/Pan). |
| Audio cấp track | `Track.effects` (≤ 5) `sound.TRACK_FX` → `track_filters`; automation qua `asendcmd` (`FX_COMMANDS`) | Bus thật trong `build_audio_mix_command`; live mix trong stem. |
| Browser | `panels/color_fx.py` `EFFECT_TREE`, `_EffectTree` (drag `EFFECT_MIME`), tìm theo tên | Nhóm: Presets, Color Presets, Audio Effects, Audio Transitions, Video Effects (theo `cat`), Video Transitions. Không Favorites / Recently Used / mô tả. |
| Áp dụng | `MainWindow.apply_effect_to(c, key)` (khóa `vfx:`, `trans:`, `afade`, `audio:`, `lumetri:`, `preset:`), `apply_effect` (nhiều clip được chọn) | Báo lỗi khi media không hợp (thông báo thanh trạng thái). |
| Effect Controls | `panels/effect_controls.py` `EffectControls` (`_row` = dòng có stopwatch, `_plain`, `KeyLanes`, `rows`, `target`) | Bypass `fx_enable`, `fx_move` (reorder), `fx_remove`, `fx_reset`, Copy/Paste (`copy_effect`/`paste_effect`), Save Preset. |
| Presets | `editor/fx_presets.py` (`load/save/get/remove/apply`), QSettings `fx_presets` | Lưu nhiều effect kèm keyframe; áp lên clip khác. Không có cập nhật/đổi tên/thư mục preset. |
| Keyframe | `model.py` `INTERPOLATIONS` (7 mode), `keys_value`, `curve_value`, `key_tangent`, `Clip.set_handle`, `set_interp`, `toggle_animation` | Velocity Graph hiện chỉ vẽ (lấy mẫu), chưa kéo trực tiếp (xem B2). Không có Spatial Interpolation (B3). |
| Transition hình | `Clip.trans_in/trans_out = {"type","dur"(,"before")}`, `render.transition_mods`, `transition_editor.TransitionEditor` | Đối tượng timeline thật (chọn/kéo mép/kéo thân/nhập frame, test t1). Không có tham số riêng ngoài type/dur/before. |
| Transition tiếng | `Clip.audio_fade_in/out` (giây) → `afade` | Chỉ fade một phía mỗi clip — xem E-1. |

## 2. Video effects (`EFFECT_DEFS`)

Cột: Định nghĩa · UI (Effect Controls) · Tham số · Xử lý · Anim (keyframe số) · Stack/Bypass · Preview=Export · Lưu/Undo · Test · Kết luận / thiếu.

| ID | Tên | Tham số hiện có | Xử lý (`effects.py`) | Test | Kết luận | Thiếu / ghi chú → đợt |
|---|---|---|---|---|---|---|
| `gaussian_blur` | Gaussian Blur | Blurriness, Blur Dimensions, Repeat Edge Pixels | `gaussian_blur` (downscale khi blur lớn) | m4, k2 | ✅ | — |
| `sharpen` | Sharpen | Sharpen Amount | unsharp đơn giản (σ cố định 1 px) | m4/k2 (có trong 8 hiệu ứng k2) | ✅ | Unsharp Mask (radius, threshold) là hiệu ứng khác → D |
| `crop` | Crop | Left/Top/Right/Bottom %, Edge Feather | `crop` | m4 | ✅ | Zoom (scale to fill) chưa có; tay nắm crop trên Program chưa có → C/H |
| `mirror` | Mirror | Reflection Center X/Y, Angle | `mirror` | k2 | ✅ | Horizontal/Vertical Flip riêng chưa có (Mirror + Transform Scale −100 không có: scale ≥ 0) → D |
| `lens_distortion` | Lens Distortion | Curvature, V/H Decentering | `lens_distortion` | k2 | ✅ | Fill color/alpha chưa có |
| `black_white` | Black & White | — | `black_white` | m4 | ✅ | — |
| `tint` | Tint | Map Black/White To (color), Amount | `tint` | k2 | ✅ | — |
| `transform` | Transform | Anchor, Position, Uniform, Scale H/W, Skew, Skew Axis, Rotation, Opacity | `transform` (`transform_matrix`) | k8 | ✅ | Shutter angle/motion blur chưa có; không có tay nắm trên Program cho effect Transform (chỉ Motion) |
| `warp_stabilizer` | Warp Stabilizer | Smoothness, Framing | `warp_stabilize` + `stabilize.py`, Analyze nền | k10 | ✅ | Không rolling shutter (TECHNICAL_MAP §10) |
| `ultra_key` | Ultra Key | Output, Key Color, Tolerance, Softness, Pedestal, Choke, Soften, Spill | `ultra_key` | k2 | ✅ | Nhóm Matte Generation/Cleanup/Spill/Color Correction chưa thành nhóm UI → C |
| `brightness_contrast` | Brightness & Contrast | Brightness, Contrast | | k2 | ✅ | — |
| `invert` | Invert | Blend With Original | | k2 | ✅ | Channel chọn kênh chưa có |
| `mosaic` | Mosaic | H/V Blocks, Sharp Colors | | k2 | ✅ | (= Pixelate của đặc tả) |
| `posterize` | Posterize | Level | | k2 | ✅ | — |
| `find_edges` | Find Edges | Invert, Blend | | k2 | ✅ | — |
| `noise` | Noise | Amount, Color Noise | time-aware (`TIME_AWARE`) | k2 | ✅ | Grain size chưa có |
| `drop_shadow` | Drop Shadow | Color, Opacity, Direction, Distance, Softness, Shadow Only | `drop_shadow` (+ `blur_pad` cho text/shape) | k2 | ✅ | — |

Chung cho mọi effect video: bypass (`on`) ✅, reorder (`fx_move`, kéo tiêu đề `_FxHeaderDrag`) ✅ k2, reset/remove ✅ t2, copy/paste ✅ t2, mask riêng của effect (elip/chữ nhật) ✅ k11, keyframe tham số `num` ✅ m4/t2, lưu/mở (JSON Clip) ✅, undo (commit) ✅. Tổ hợp nhiều effect + Lumetri + Motion: render chung ✅ m4/k2. **Không** có kiểm thử "đổi từng tham số → đầu ra đổi" cho mọi tham số (đợt G).

### So tên tương đương với danh sách đặc tả (video)

| Đặc tả | Tương đương hiện có | Trạng thái | Đợt |
|---|---|---|---|
| Crop / Transform / Mirror / Opacity / Basic Motion | crop / transform / mirror / Opacity cố định / Motion cố định | ✅ | — |
| Horizontal Flip / Vertical Flip | Không (Motion Scale không âm) | ⬜ | D |
| Corner Pin | Không | ⬜ | D |
| Gaussian Blur / Sharpen / Mosaic | có | ✅ | — |
| Directional Blur / Radial Blur / Unsharp Mask | Không | ⬜ | D |
| Brightness & Contrast / Black & White / Tint | có | ✅ | — |
| Exposure / Temperature & Tint / Vibrance / Saturation / Vignette / RGB Curves / Color Wheels / LUT | Lumetri (`color.py`, panel Color: `LumetriPanel`) — fixed effect | ✅ p4/h2 | — (không nhân bản) |
| Levels / Hue & Saturation / Color Balance | Không (Lumetri có Saturation, HSL Secondary, không có Levels) | ⬜ | D |
| Hue vs Hue / Hue vs Sat curves | Không | ⬜ | D (Lumetri) |
| Chroma Key | Ultra Key | ✅ | — |
| Color Key / Luma Key | Không | ⬜ | D |
| Blend Modes / Masking | Opacity: `blend`, mask Pen/elip/chữ nhật | ✅ p3/k1/k7 | — |
| Lens Distortion, Drop Shadow, Noise, Posterize, Find Edges, Invert, Warp Stabilizer | có (ngoài danh sách đặc tả) | ✅ | — |

## 3. Audio effects

| ID / nơi | Tên trong UI | Xử lý | Anim | Test | Kết luận | Thiếu → đợt |
|---|---|---|---|---|---|---|
| `Clip.volume` (+ keyframe `volume`) | Volume › Level | `volume` biểu thức / `_dense_keys` | ✅ | n1, q2 | ✅ | Bypass Volume chưa có |
| `Clip.pan` | Panner › Balance | `pan` | ❓ (keyframe pan cấp clip: chưa xác minh) | o4 (track), — | 🟢 | → C |
| `Clip.gain` | Audio Gain… (menu clip) | nhân vào volume | — | t5 | ✅ | — |
| Essential Sound: `denoise`, `enhance` | DeNoise, Enhance Speech | `sound.clip_filters` (afftdn …) | ⬜ | l3 | ✅ | không keyframe (đúng Premiere ES) |
| `dehum`, `deess`, `rumble`, `dereverb` | DeHum / DeEss / Reduce Rumble / Reduce Reverb | `clip_filters` | ⬜ | l3, k3 | ✅ (Reduce Reverb = expander, §10) | — |
| `dyn_gate`, `dyn_comp` | Auto Gate / Compressor | `agate` / `acompressor` | ⬜ | k9 | ✅ | Noise Gate / Compressor đầy đủ tham số (threshold, ratio, attack, release) chưa có → D |
| `eq` | EQ preset (`EQ_PRESETS`) | `equalizer` chuỗi | ⬜ | k12 | ✅ | Graphic EQ / Parametric EQ có band + đồ thị đáp ứng ⬜ → D |
| `reverb`, `reverb_type` | Reverb (convolution, IR tổng hợp) | `afir` | ⬜ | l3, k12 | ✅ | — |
| `role`, `duck` | Music – Auto Ducking | sidechain | ⬜ | n2 | ✅ | — |
| Track `lowcut` / `highcut` | Low Cut / High Cut | `highpass` / `lowpass` | automation ✅ | l4, k15 | ✅ | (= HPF/LPF của đặc tả) |
| Track `bass` / `treble` | Bass / Treble | `bass` / `treble` | ✅ | l4 | ✅ | — |
| Track `compressor` | Compressor (1 tham số Threshold) | `acompressor` ratio 4 cố định | ✅ | k15 | 🟡 | Ratio/attack/release/makeup → D |
| Track `limiter` | Hard Limiter | `alimiter` | ✅ | n2 | ✅ | — |
| Track `reverb` | Reverb (Amount) | convolution | ⬜ (không có `FX_COMMANDS`) | l4 | ✅ | — |
| Delay / Echo / Distortion / Chorus / Stereo Width / Noise Gate (track) | — | — | — | — | ⬜ | D |
| Browser "Audio Effects" | Dialogue – denoise & clarity / DeNoise / Music – Auto Ducking | đặt trường ES | — | (n3 cây Effects) | 🟡 — chỉ là preset của Essential Sound | C/D |

## 4. Transitions

| ID | Tên | Kiểu | Xử lý | Tham số | Test | Kết luận | Thiếu → đợt |
|---|---|---|---|---|---|---|---|
| `cross` | Cross Dissolve | video | `transition_mods` opacity | dur, `before` (alignment) | t1 (so 4 bản H.264 ở 0/50/100/25 %) | ✅ | — |
| `dip_black` / `dip_white` | Dip to Black / White | video | overlay màu | dur, before | t1/m4 ❓ (chưa thấy so pixel riêng) | 🟢 | Màu tùy chọn (Dip to Color) → F |
| `push` | Push | video | `dx` + `_smooth` | dur, before | ❓ | 🟢 | Direction (chỉ trái→phải), không reverse → F |
| `wipe` | Wipe | video | `wipe` dải ngang | dur, before | ❓ | 🟢 | Angle, softness, border, direction → F |
| `zoom` | Zoom | video | scale + opacity | dur, before | ❓ | 🟢 | Center point → F |
| `afade` | **"Constant Power"** (Browser) | audio | đặt `audio_fade_in/out = 1.0` từng clip → `afade` mặc định | dur (giây) | **probe phiên này** | 🎭 **tên sai**: đo được gain 0.25/0.50/0.75 tại 25/50/75 % = tuyến tính (Constant Gain), không phải constant power (0.383/0.707/0.924). Không phải crossfade hai nguồn: mỗi clip fade độc lập theo đầu clip. | **E (ưu tiên P0)** |
| Film Dissolve, Linear/Radial/Clock/Directional Wipe, Slide, Split, Reveal, Iris Round/Box/Cross, Basic Blur | — | video | — | — | — | ⬜ | F |
| Constant Gain / Exponential Fade / Crossfade thực | — | audio | — | — | — | ⬜ | E |

Tương tác timeline (giai đoạn 3, `transition_editor.py`): chọn, kéo mép trái/phải, kéo thân (đổi `before`), nhập số frame, xóa, undo, lưu/mở ✅ t1; sọc đỏ thiếu handles ✅ t2. Thiếu: hiển thị start/end khi kéo (chỉ một phần), tham số riêng từng loại, transition audio trên timeline như đối tượng (chỉ fade handle) → E/F.

**Mô hình dữ liệu:** transition không có ID riêng; nằm trong `trans_in` của clip sau (hình) và giây fade của từng clip (tiếng). Không lưu frame/sample. Đề xuất (E): adapter suy ra đối tượng transition `{id suy ra từ (track, cut), type, left, right, start/end frame, duration, alignment, params, enabled, version}` từ dữ liệu hiện có, chỉ ghi ngược vào `trans_in`/`before`/fade — không lưu hai bộ timing.

## 5. Presets

| Mục | Trạng thái | Bằng chứng | Thiếu → đợt |
|---|---|---|---|
| Save Preset (nhiều effect + keyframe) | ✅ | k2, `fx_presets.save` | — |
| Apply (Browser › Presets, kéo thả) | ✅ | k2 | Preset thiếu effect ID lạ: `apply` bỏ qua ❓ (chưa test); key trùng khi clip ngắn hơn preset ❓ → C |
| Delete | 🟢 `fx_presets.remove` | — | → C |
| Đổi tên / cập nhật / thư mục / import-export file | ⬜ | — | C |
| Color Presets (Lumetri) | ✅ | p4 | — |
| Audio preset | ⬜ (chỉ 3 mục ES trong Browser) | — | C |

## 6. Effect Controls và keyframe (mini-task.txt)

| Yêu cầu | Hiện trạng | Đợt |
|---|---|---|
| Rê chuột vào thông số không hiện ô | ❌ `theme.py` `QDoubleSpinBox#Value:hover { border-color: #3c3c3c }` hiện viền khi rê | **B1** |
| Tắt stopwatch khi có key → hỏi xác nhận | ❌ `on_sw` gọi `toggle_animation` ngay, mất mọi key (undo được) | **B1** |
| Temporal Interpolation | 🟡 7 mode có, nhưng chỉ trong menu chuột phải "Interpolation (n keyframes)" của `KeyLanes`; không gọi là Temporal | **B1** |
| Spatial Interpolation | ⬜ Position X/Y là hai thuộc tính số độc lập; đường đi = tuyến tính theo từng trục | **B3** |
| Fine-tune Velocity Graph | 🟡 Value Graph kéo tay cầm được (`_hit_handle`, `set_handle`); Velocity Graph chỉ vẽ (`velocities` lấy mẫu từ giá trị) | **B2** |
| Copy/Paste keyframe | ✅ `KeyLanes.copy_keys/paste_keys`, `p04_test` | P-04 |

## 7. Gán yêu cầu hai file đặc tả vào đợt

| Nguồn | Yêu cầu | Đợt |
|---|---|---|
| mini-task | Không hiện ô khi rê; xác nhận khi tắt stopwatch; Temporal Interpolation | B1 |
| mini-task | Velocity Graph chỉnh trực tiếp (handles, influence, Ctrl tách/nối, số velocity) | B2 |
| mini-task | Spatial Interpolation | B3 |
| effect-system Phase 2 | Browser: Favorites, Recently Used, mô tả/keyword, phân biệt 4 loại, báo không tương thích, áp hàng loạt | C |
| effect-system Phase 3 | Schema đầy đủ (mô tả, nhóm, điều kiện, validate…), control chuyên biệt (EQ, curve, vector, LUT, mask), Duplicate effect | C |
| effect-system Phase 2 (danh sách) | Effect video/audio mới có xử lý thật | D |
| effect-system Phase 5 + 6 | Audio transitions thật, mô hình transition | E |
| effect-system Phase 4 | Video transitions mới + tham số + live feedback | F |
| effect-system Phase 7 | Preset: đổi tên, cập nhật, tổ chức, xử lý thiếu effect | C |
| effect-system Phase 8–10 | Tích hợp, hiệu năng, kiểm thử đầu ra từng tham số | G |
