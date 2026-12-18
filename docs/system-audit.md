# AstroCut — System Audit

Mốc kiểm kê: commit `641ce3e` (main = origin/main), working tree sạch, 18/12/2026. Phương pháp: đọc mã (đường dẫn + symbol), đối chiếu danh mục test `TEST_GUIDE.md` (71 script, đạt ở `641ce3e` trong phiên giai đoạn 5), probe riêng khi cần. Không coi nút/menu là bằng chứng chức năng.

**Ký hiệu** — ✅ đã xác minh (test/probe) · 🟢 có mã, đọc được đường xử lý, chưa có test riêng · 🟡 một phần · 🎭 chỉ có UI / tên sai · ❌ hỏng · ⬜ thiếu · ❓ chưa rõ.

Chi tiết hiệu ứng/transition/preset: [effects-system-audit.md](effects-system-audit.md). Kiến trúc: [architecture-map.md](architecture-map.md).

## A. Project management

| Tính năng | TT | Bằng chứng (file / symbol / test) | Vấn đề / thiếu |
|---|---|---|---|
| Khởi động, Home | ✅ | `app.py` `AppController`, `home.py`; home_test | — |
| New / Open / Recent | ✅ | `MainWindow.new_project` (Ctrl+Alt+N), `open_project`, `recent.py`; home_test | — |
| Project templates | ⬜ | — | Không có mẫu dự án |
| Tên + nơi lưu | ✅ | `save_project` (hỏi khi chưa có path, đuôi `.hcproj`) | Không hỏi nơi lưu khi tạo mới (Premiere hỏi ngay) |
| Project settings | 🟡 | Sequence Settings (t4); không có Project Settings riêng (scratch disk, renderer) | — |
| Save / Save As | ✅ | `save_project`, `Project.save`; nhiều test lưu/mở (ui5, q1, o1…) | — |
| Auto Save + recovery | ✅ | `MainWindow._autosave`, `recent.autosave_path`; home_test | — |
| Migration v1/v2 → v3 | ✅ | `Project.from_dict`, `_migrate_v1`, `_migrate_nests`, `normalize_bins`; ui5 (bin cũ) | Không có trường `version` cho từng đối tượng (effect/transition) |
| Dependencies (media ngoài) | 🟡 | Media Offline + Link Media (o1) | Không liệt kê font/LUT/IR phụ thuộc |
| Đóng / mở lại | ✅ | `_confirm_discard`, `back_to_start` | — |

## B. Workspace & panels

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Dock, resize, đóng/mở, phóng to | ✅ | `mainwindow._dock`, `panel_chrome.py`, `toggle_maximize`; n5, u1 | Chưa thử nhiều màn hình thật |
| Workspace preset, lưu/khôi phục, reset | ✅ | `set_workspace`, `save_layout`; n5, t1 | Workspace đặt tên riêng ✅ p30 |
| Panel menu, tab tràn | ✅ | `fill_panel_menu`, n5 | — |
| Tìm trong panel | 🟡 | Project (ô tìm + lọc), Effects (tìm tên) | Effect Controls / Shortcuts có; History không |
| Phím tắt sửa được | ✅ | `shortcuts.py` `Registry`; n6 | — |
| Properties | 🟡 | `PropertiesDialog` (hộp thoại, t3) | Không phải panel |
| Audio Controls / Color / Graphics / History / Export | ✅ | AudioMixer (l4), Lumetri (p4), Graphics (m5), History (l1), Export Queue (t6) | — |

## C. Media import & asset management

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Import file / thư mục / kéo thả Explorer | ✅ | `Session.import_files` (song song), `dropped_files`; ui2, r3, ui5 | — |
| Video / audio / ảnh | ✅ | `media_kind_from_ext`, `fu.probe` | Ảnh động (GIF làm clip), PSD/AI, project file khác ⬜ |
| Metadata (cột, Properties) | ✅ | `COLUMNS`, `META_COLS`, t3, l5 | — |
| Thumbnail, hover scrub, poster | ✅ | `Assets`, `_scrub`, k4, l5, ui5 | — |
| Waveform | ✅ | `fu.waveform`; ui3, r5 | — |
| Interpret Footage (fps/alpha) | ⬜ | — | — |
| Relink / offline | ✅ | `relink`, `LinkMediaDialog`; o1 | — |
| Trùng file | 🟡 | `import_files` bỏ qua đường dẫn đã có (`canon`) | Không phát hiện trùng nội dung khác đường dẫn |
| Đổi tên, nhãn màu item | 🟡 | Đổi tên ✅ ui5; nhãn = màu theo loại cố định | Label tùy chọn cho item ⬜ |
| Bins lồng nhau, List/Icon/Freeform, tìm/lọc | ✅ | ui5, l5, k13 | Tab bin, Find, Search Bin, Label, Automate và Remove Unused ✅ (p26) |
| Metadata View riêng | 🟡 | List View có cột metadata | — |
| Proxy | 🟡 | `Assets.make_proxy`, `MediaInfo.proxy`; seek proxy tự động t7 | Toggle proxy/full khi xuất ❓, quản lý proxy ✅ p32 |
| Media cache | 🟡 | thumbnail/IR/seek cache (`tempfiles`, `seekproxy.prune`) | Dọn preview sequence qua Media Cache and Proxies (p32) |
| Remove unused | ⬜ | (Clear chặn media đang dùng) | Lệnh Remove Unused ⬜ |
| Collect / consolidate | ✅ | p20, p32 | → module O |

## D. Sequence management

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Nhiều sequence, chuyển, tab, đóng/mở | ✅ | `Project.seqs/packed`, `switch_sequence`; s1, s2 | — |
| New Sequence + presets, Sequence Settings | ✅ | `new_sequence.py`; t4 | PAR, fields, color space, sample rate chỉ lưu, không tác dụng |
| Rename / Delete / From Clip / Nest | ✅ | n4, t3, l2, s2 | — |
| Duplicate Sequence | ✅ | Session.duplicate_sequences, p17_test | P1 |
| Start timecode | ✅ | Start Time trong Timeline và Sequence Settings (p24) | Timecode nguồn đọc khi nhập |
| fps lẻ | ✅ | `FrameClock` 23.976, 29.97/59.94 DF và NDF (p24) | Tag xuất MP4/MOV cùng tốc độ |
| Sample rate / channel layout | 🟡 | mix cố định `fu.SR` stereo | — |

## E. Source Monitor

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Nạp clip, phát, bước, tua, timecode | ✅ | `SourceMonitor`, `monitor_controls.py`; ui2, ui4 (phase 4) | Phát ngược/nhanh tắt tiếng |
| In/Out, Clear, độ dài khoảng | ✅ | ui4 | — |
| Insert / Overwrite / kéo sang Timeline | ✅ | `insertRequested`, `_source_insert`, drag `MEDIA_MIME` | — |
| Subclip | ✅ | `make_subclip` (Ctrl+U); l2 | — |
| Zoom/Fit, Safe Margins | ✅ | ui4 | — |
| Thả item từ Project | ✅ | `SourceMonitor.openRequested`; ui5 | — |

## F. Program Monitor

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Render preview video | ✅ | `preview.py`, `render_preview.py`, p25 | PNG tối đa 960 px cạnh dài, export độc lập, chưa có Render Audio riêng |
| Preview thật (render chung với export) | ✅ | `render.py` `Renderer.render`; e2e, t6 (khung đường nhanh = QPainter) | — |
| Phát, bước, timecode, độ phân giải phát | ✅ | ui2, ui4, o5 | Độ trễ/đồng bộ trên máy thật chưa đánh giá |
| Zoom/Fit, Safe Margins | ✅ | ui2, ui4 | Rulers/Guides ⬜ |
| Full screen, Export Frame | ✅ | n5; `export_frame` | — |
| Comparison (before/after) | ✅ | h1 | — |
| Tay nắm Motion (vị trí/scale/xoay) | ✅ | `ProgramView`; h1 | Tay nắm Crop ⬜; đường Position (spatial) ⬜ → B3 |
| Mask vẽ/sửa | ✅ | k1, k7, k11 | Mask path không xoay (§10) |

## G. Timeline

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Track V/A, tên, cao, ẩn, khóa, mute/solo, target, sync lock | ✅ | p2, ui3, t1 | — |
| Playhead, thước, zoom, cuộn, snap | ✅ | m2, t1 | — |
| Marker (sequence/clip) | 🟡 | Marker sequence ✅ n4; clip marker ✅ p27 | — |
| In/Out sequence | ✅ | p2, ui4 | Work Area ⬜ |
| Chọn/move/copy/paste/delete/razor/trim | ✅ | interact, t1, n7 | Duplicate (Alt+kéo) ❓ |
| Link/unlink, group, enable/disable | ✅ | o3, l2, t5 | — |
| Speed/Duration, reverse, freeze frame | ✅ | t5 | — |
| Nest | ✅ | l2, s2 | Nest mới có track audio (p28) |
| Insert/Overwrite/Lift/Extract/Ripple Delete/gap | ✅ | p2, t1 | Append ❓, Replace Edit ✅, Match Frame ✅ (`p16_test`) |
| Công cụ: Selection, Track Select, Ripple, Rolling, Rate Stretch, Razor, Slip, Slide, Pen, Hand, Zoom, Type | 🟢/✅ | `timeline.TOOLS`; m3 (Track Select, Zoom, Pen), t1 | Ripple/Rolling/Slip/Slide (g1), Trim Mode hai khung (p23a). Loop, J/K/L, Slip/Slide bốn hình (p23b) |

## H. Motion, compositing, keyframes

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Position/Scale/Rotation/Anchor/Opacity | ✅ | EC `_row`; p3, t2 | Scale không âm (không Flip) |
| Crop, Transform, Blend modes, Mask | ✅ | m4, k8, p3, k1 | — |
| PIP, Adjustment Layer, Nest | ✅ | o3, t1, s2 | — |
| Bật/tắt keyframe | 🟡 | `Clip.toggle_animation`; tắt **không hỏi** | → B1 |
| Thêm/xóa, prev/next, kéo, chọn nhiều | ✅ | t2, ui4 | — |
| Copy/Paste keyframe | ✅ | `KeyLanes` | P-04, `p04_test` |
| 7 mode nội suy thời gian | ✅ | `INTERPOLATIONS`, `curve_value`; t2 | Chỉ ở menu chuột phải → B1 |
| Spatial interpolation | ✅ | Position, t2 | B3 |
| Value Graph + tay cầm | ✅ | `KeyLanes._hit_handle`, `Clip.set_handle`; t2 | — |
| Velocity Graph chỉnh trực tiếp | ✅ | KeyLanes, GraphScale, graph_test, t2 | B2 |

## I. Effects & transitions

Xem [effects-system-audit.md](effects-system-audit.md). Tóm tắt: 17 effect video có xử lý thật ✅; effect audio cấp clip là Essential Sound + Volume/Pan, cấp track 7 loại; 6 transition hình (Cross Dissolve xác minh pixel, 5 loại còn lại chưa so pixel riêng); Constant Power đã có crossfade (e1, p28); preset lưu/áp được nhưng chưa quản lý.

## J. Audio post

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Waveform, volume/gain/pan clip, keyframe volume | ✅ | n1, t5, q2 | Pan keyframe cấp clip ❓ |
| Fade in/out | ✅ | `afade` (tuyến tính), fade handle t1 | Đường cong khác ⬜ |
| Crossfade thực | ⬜ | — | → E |
| EQ / Comp / Limiter / Noise reduction / Reverb | 🟡 | ES + track FX (l3, k9, k12, l4) | Tham số rút gọn; Delay ⬜ |
| Meter, Track Mixer, Master, automation | ✅ | o4, l4, k5, k15 | Audio Clip Mixer ✅ p28 |
| Live mix khi phát | ✅ | `livemix.py`; k9 | Ducking khác track → WAV trộn sẵn |
| Đa kênh | 🟡 | chọn stream (k9) | Layout 5.1 xuất ⬜ |

## K. Graphics, titles, captions

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Text (point), shape (rect/ellipse), layers | ✅ | `graphics.py`, `text_panels.py`; m5 | Paragraph, Pen, nhiều layer ✅ p30. Line riêng ⬜ |
| Font, cỡ, căn, fill, stroke, shadow, nền | 🟢 | `text_panels.py` | Letter/line spacing ⬜ ❓ |
| Caption track, sửa, SRT import/export | ✅ | `make_srt`/`parse_srt`, `import_srt`/`export_srt`; ❓ test riêng | — |
| Text-based editing | ✅ | m6 | — |

## L. Color

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Basic (WB, exposure, contrast, highlights…), saturation, vibrance | ✅ | `color.py`, `LumetriPanel`; p4 | — |
| Curves RGB, Color Wheels, HSL Secondary, LUT, Vignette | ✅ | p4, h2 | Hue vs Hue/Sat ⬜ |
| Scopes | ✅ | `ScopesPanel` | ❓ test riêng |
| Color Match | 🟡 | h2 (trung bình/tương phản) | — |
| Color management | ⬜ | (color space chỉ lưu) | P3 |

## M. Review & QC

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Cảnh báo media offline khi xuất | ✅ | o1 | — |
| Thiếu handles transition | ✅ | `transition_short`, t2 | — |
| Black frames / gap / overlap / clip tắt / clipping / im lặng / cấu hình xuất | 🟡 | p32 | Preflight và quét giảm độ phân giải trước xuất |

## N. Export

| Tính năng | TT | Bằng chứng | Vấn đề / thiếu |
|---|---|---|---|
| Xuất sequence, khoảng In/Out | ✅ | `ExportPanel.range`; t6, e2e | — |
| Codec H.264/HEVC/ProRes/GIF, GPU encoder | ✅ | `available_encoders`, `encode_command`; t6 | — |
| Resolution, fps, bitrate, audio settings, ước lượng cỡ | ✅ | t6 | — |
| Queue, tiến độ, hủy | ✅ | `ExportQueue`, `cancel_all`; t6, g2, p19 | Retry ⬜, log lỗi ✅ `encoder_log.txt` |
| Audio only / video only | ✅ | g2, p19 | — |
| QC sau export | ✅ | p19, ffprobe, EBU R128 | Không phân tích hình từng khung |
| Xuất từng clip, batch nhiều sequence | 🟡 | p32 | Batch theo sequence, chưa xuất từng clip |
| Loudness normalize | ✅ | `loudnorm` tùy chọn | — |
| Color space đầu ra | ⬜ | — | P3 |

## O. Packaging & archiving

| Tính năng | TT | Ghi chú |
|---|---|---|
| Collect / package / restore | ✅ | Project Manager (p20), relink trong gói, trim và ProRes p32. |

## Vấn đề xác nhận (ưu tiên)

1. ✅ Constant Power có crossfade hai phía (e1), chỉnh Alignment (p28).
2. ✅ Tắt stopwatch có xác nhận trước khi xóa keyframe (t2).
3. ❌ **Ô số Effect Controls hiện viền khi rê** (`theme.py` `#Value:hover`). P1, B1.
4. ✅ Velocity Graph và Spatial Interpolation (t2, graph_test).
5. ✅ Transition có tham số riêng và kiểm thử hình ảnh (f1, p29).
6. ✅ QC trước xuất và đóng gói ProRes (p32).
7. 🟡 Thời gian là `float` giây trong model (không phải frame nguyên) — rủi ro tích lũy làm tròn; hiện bù bằng `round(…, 4)` và snap theo khung. Theo dõi, không đổi định dạng (xem architecture-map).

## Chưa rõ (cần probe)

Pan keyframe cấp clip; Append edit; ngữ nghĩa Ripple/Rolling/Slip/Slide có test riêng hay không; SRT round-trip có test riêng; Scopes.

**P-27 Clip Marker và Synchronize** (p27_test). M, Scene Edit Detection, Synchronize, Merge Clips, Modify và Make Offline. Waveform so 180 giây đầu trên UI thread. Merge là sequence, kênh tối đa stereo. Field dùng nội suy một trường. Chưa kiểm thử footage interlaced thật.

**P-28 Nest và Audio Clip Mixer** (p28_test). Nest mới có audio liên kết, waveform, Mix con. Crossfade có Alignment. Clip Mixer có FX, preset, một send sau fader và một return stereo. Nest cũ dùng đường trộn cũ. Chưa hỗ trợ nhiều bus hay FX trên bus.

**P-29 Program và Effects** (p29_test). Crop, Corner Pin, Levels RGB, tâm Zoom, Dip to Color, Clock và Radial Wipe, Pen mask, thư mục preset và làm mờ hiệu ứng. Tracking xoay và scale áp cho mask clip có đủ chi tiết, có thể trượt khi bị che.

**P-30 Workspace và Graphics** (p30_test). Workspace đặt tên, phím theo focus, graphic nhiều lớp, nhóm, đoạn văn và Pen. Chưa kiểm tra nhiều màn hình thật. Nhóm phẳng, chưa có keyframe riêng từng lớp.

**P-31 Multi-Camera** (p31_test). MC có góc độc lập theo đoạn và một nguồn audio master. Hình xem các góc thu nhỏ cập nhật bất đồng bộ. Chưa có audio follows video hay kiểm tra nhiều camera 4K thật.

**P-32 Bàn giao dự án** (p32_test). Batch, Retry, proxy, preview, cảnh báo font, QC, Project Manager. Scan tối đa 320 px, âm thanh đo trước mã hóa. ProRes 422 giữ một khoảng liên tục mỗi video phù hợp. Chưa có quản lý màu hay trộn đa kênh.
