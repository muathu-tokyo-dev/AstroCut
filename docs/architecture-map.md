# AstroCut — Architecture Map

Mốc: commit `641ce3e`, working tree sạch (18/12/2026). Bổ sung cho [TECHNICAL_MAP.md](../TECHNICAL_MAP.md) (chi tiết symbol); tài liệu này nói về quyền sở hữu dữ liệu, thời gian, trạng thái và luồng.

## 1. Tầng và công nghệ

Python 3.14, PyQt6 (UI, QPainter), OpenCV + numpy (giải mã xem trước, xử lý hiệu ứng), FFmpeg (probe, trộn tiếng, giải mã khi xuất, encode). Không có backend/web.

```
main.py → app.AppController ─┬─ home.HomeScreen
                             └─ mainwindow.MainWindow
                                   ├─ session.Session (thao tác + History + signal)
                                   │     └─ model.Project / Clip / Track / MediaInfo (dữ liệu thuần, JSON)
                                   ├─ timeline.TimelinePanel/TimelineCanvas, transition_editor
                                   ├─ panels/* (Project, Source/Program, Effect Controls, Effects, Lumetri, Mixer…)
                                   ├─ render.Renderer (khung hình: preview = export)
                                   ├─ livemix.LiveMix (tiếng khi phát) ← ffmpeg_utils.build_audio_mix_command
                                   └─ panels/export (ExportQueue → ffmpeg_utils.encode_command + Renderer)
```

## 2. Quyền sở hữu dữ liệu (một nguồn sự thật)

| Đối tượng | Chủ sở hữu | Lưu | Ghi chú |
|---|---|---|---|
| Project | `model.Project` | `.hcproj` v3 JSON (`to_dict`/`from_dict`) | Sequence đang mở được "unpack" vào trường của Project; sequence khác ở `packed[id]`; `seqs` = metadata (id, name, bin). |
| Media asset | `Project.media[path] → MediaInfo` | có | Khóa = đường dẫn chuẩn hóa (`Session.canon`). Proxy/poster/label/metadata trong MediaInfo. |
| Bin | `Project.bins` (đường dẫn `A/B`) + trường `bin` của item | có | Giai đoạn 5. |
| Subclip / synthetic | `Project.subclips`, `Project.synthetics` | có | Khóa `sub:<id>`, `syn:<id>`. |
| Sequence settings | trường Project (width, height, fps, `settings`) | có | `rate` chính xác ở `settings["rate"]`. |
| Track | `Track` (+ `effects`, `automation`) | có | — |
| Clip instance | `Clip` | có | Mọi thuộc tính (Motion, Lumetri, audio, effect stack, keyframe, transition) nằm trên clip. |
| Effect | `Clip.effects[i]` dict | có | Định nghĩa ở `effects.EFFECT_DEFS` (không lưu trong project — chỉ `type`). |
| Keyframe | `Clip.keyframes[attr] = [[t, v, interp, infl]]` | có | `t` theo giây **tính từ đầu clip** (thời gian sequence tương đối, không phải thời gian nguồn). |
| Transition | `trans_in/trans_out` của clip (hình), `audio_fade_in/out` (tiếng) | có | Không có đối tượng/ID riêng (xem §6). |
| Marker | `Project.markers` (sequence) | có | — |
| Caption | track caption + clip `kind="caption"` | có | SRT import/export. |
| Audio routing | Track volume/pan/mute/solo/automation, `master_volume`, `mix_keys` | có | Không send/submix. |
| Export job | `ExportQueue` (bộ nhớ) | không | Mất khi đóng app. |
| Workspace layout | QSettings `layouts/<ws>` | QSettings | Không nằm trong project. |
| Presets | QSettings `fx_presets`; Lumetri `PRESETS` (mã) | QSettings | Không đi theo project. |

Trạng thái UI phụ (selection `Session.selected`, playhead, `cur_bin`, `_expanded`, mức zoom) **không** vào History.

## 3. Thời gian

- **Đơn vị: `float` giây** cho mọi thời gian trong model (clip.start, duration, in_point, keyframe t, transition dur). Không có biểu diễn frame nguyên. Snap/khung: `round(t * fps) / fps` tại chỗ (timeline, transition_editor), `round(…, 4)` khi lưu keyframe.
- **Source vs sequence:** `Clip.start` (sequence), `Clip.duration` (sequence), `Clip.in_point` (nguồn), `speed`, `reverse`, `hold`, `remap`. **`Clip.src_time(t)` là nơi duy nhất** đổi thời gian sequence → nguồn; render, stabilizer, nest dùng chung.
- **fps:** sequence dùng `fps` nguyên; `rate` thực (29.97) chỉ cho export. Drop-frame chưa có.
- **Âm thanh:** sample rate cố định `fu.SR`; `build_audio_mix_command` cắt/đệm đúng số mẫu (`_lanes`, test r2) — chính xác mẫu ở tầng trộn dù model lưu giây.
- **Rủi ro:** tích lũy làm tròn float khi trim/kéo nhiều lần. Đề xuất (không đổi định dạng): hàm tiện ích `frames(t)`/`at_frame(n)` dùng thống nhất khi ghi giá trị mới; test thuộc tính "mọi mép clip nằm trên lưới khung" (đợt G).

## 4. State, signal, history

- `Session` giữ `project`, `selected`, `playhead`, `tool`…; phát `changed`, `structureChanged`, `selectionChanged`, `playheadChanged`, `projectReset`, `itemsChanged`, `sequencesChanged`, `mediaAdded`, `offlineChanged`, `batchDone`.
- **History** (`model.History`): mỗi `commit()` lưu **toàn bộ project** JSON nén zlib; nhãn từ `describe_change`. `live()` gom thay đổi liên tục rồi commit sau 500 ms; `undo()` commit phần đang chờ trước. `restore()` + `restoring` cho undo nhẹ; `batch()` hoãn rebuild.
- Hệ quả: mọi thao tác nhất quán (không cần command riêng), chi phí bộ nhớ tỉ lệ cỡ dự án (~0,15 MB/bước với 600 clip). Quy ước: **một thao tác người dùng = một `commit()`**; kéo = `live()` trong lúc kéo + `commit()` khi thả; Esc = khôi phục snapshot (timeline, transition) — cần làm tương tự cho đồ thị (B2).

## 5. Preview / export

- **Hình:** `Renderer.render(project, t, w, h)` dựng cả preview và export (t6 so khung). Chuỗi mỗi clip: giải mã (`CvReader`/`PipeReader`/`StreamReader`/`ReverseReader`) → Lumetri → effect stack (`effects.apply_stack`) → mask → Motion/Opacity/Blend → transition mods (`render.transition_mods`). Keyframe đánh giá bằng `Clip.value` → `keys_value` (cùng hàm cho preview và export).
- **Tiếng:** `ffmpeg_utils.build_audio_mix_command` (clip: ES filters → volume/keyframe → pan → `afade`; track bus: rack → fader → pan → automation; master: Mix + `mix_keys`). Phát: `livemix` dựng stem pre-fader từ cùng lệnh, áp fader/pan/automation trực tiếp. Xuất: cùng lệnh + `loudnorm` tùy chọn.
- Nguyên tắc giữ: **mọi effect/transition mới phải đi qua đúng hai điểm này** (Renderer cho hình, `build_audio_mix_command` cho tiếng) — không xử lý riêng ở UI.

## 6. Transition (hiện trạng → hướng)

- Hình: `trans_in` của clip **sau** điểm cắt `{type, dur, before}` (`before` = tỉ lệ nằm trước cắt: 0 Start, 0.5 Center, 1 End). `trans_out` dùng cho fade một phía ở cuối. `transition_lead`, `visible_span`.
- Tiếng: `audio_fade_in/out` (giây) từng clip, `afade` tuyến tính. Không có crossfade hai nguồn.
- Hướng (đợt E): lớp adapter `Transition` suy ra từ dữ liệu trên (id = `track:cut-time` hoặc id clip sau), có `type, left_id, right_id, track_id, start/end frame, duration, alignment, params, enabled, version`; ghi ngược vào trường cũ. Tiếng: thêm `audio_trans` trên clip sau tại điểm cắt `{type: constant_gain|constant_power|exponential, dur, before}` và render bằng `acrossfade` hoặc hai `afade` đối xứng với `curve` tương ứng; giữ `audio_fade_in/out` cho fade một phía (dự án cũ render như cũ).

## 7. Migration

- `Project.from_dict`: v1/v2 → v3, `_migrate_nests`, `normalize_bins`, giá trị mặc định cho trường mới (`build(MediaInfo, …)` bỏ qua khóa lạ). Key không có interp = bezier phẳng cũ (`seg_ease`).
- Quy ước cho trường mới: **mặc định = hành vi cũ**, không đổi số `version` trừ khi cấu trúc đổi; thêm test "dự án cũ cho kết quả render như cũ".

## 8. Hiệu năng (đã đo, xem HANDOFF/commit)

- Render: song song giải mã layer (≤ 4), bỏ layer bị che (`_covers`), blit OpenCV cho layer phủ kín; seek proxy; `CvReader` cache lùi khung.
- Timeline: vẽ lại vùng hẹp (playhead, selection), `render_segments` O(n log n), snapshot `clone` khi kéo.
- Effect Controls: một trang, `rebuild` dời widget; `refresh()` chỉ cập nhật giá trị khi playhead đổi.
- Điểm cần theo dõi: `History.push` serialize cả project mỗi commit (lớn khi dự án lớn); Effect Controls `rebuild` sau mỗi commit có thể nặng với nhiều effect (đo ở đợt G).

## 9. Quan hệ module (ai gọi ai)

| Module | Phụ thuộc | Được dùng bởi |
|---|---|---|
| `model.py` | numpy-free, không Qt | mọi nơi |
| `session.py` | model, ffmpeg_utils, sound | UI |
| `render.py` | model, effects, color, graphics, playback, stabilize | MainWindow (preview), export |
| `effects.py` | cv2, numpy | render, effect_controls, color_fx, fx_presets |
| `ffmpeg_utils.py` | sound, model | session, livemix, export |
| `effect_controls.py` | model, effects, widgets, theme, transition_editor | MainWindow |
| `transition_editor.py` | model | timeline, effect_controls |
