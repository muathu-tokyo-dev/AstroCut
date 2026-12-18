# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

Mỗi phần dưới đây đã xong, có test và đã commit; chi tiết ở commit / README / TECHNICAL_MAP. Sau phần mới nhất, bộ 76 script đạt (FAILED SCRIPTS: 0, REG_SAME).

**Đợt F — transition video mới + tham số** (test `f1`): Film Dissolve (trộn trong ánh sáng tuyến tính, gamma 2.2), Iris Round, Iris Box, Slide, Split (hai nửa trượt ra), Band Wipe; tham số trong `trans_in/out["params"]` (Direction, Edge Softness, Border Width/Color, Center, Reverse, Bands, Orientation; thiếu = mặc định = hình cũ), chỉnh trong EC khi chọn transition (đổi loại, mỗi thay đổi 1 undo). Layer có mặt nạ/Film Dissolve được vẽ riêng rồi ghép bằng numpy (`render.composite_offscreen`): 1080p ~0.2 s/khung trong vùng transition. Giới hạn: Zoom chưa có tâm; chưa có Basic Blur, Clock/Radial Wipe, Dip to Color.

**Đợt E — audio transition thật + mô hình transition** (test `e1`): Constant Power (0.383/0.707/0.924), Constant Gain, Exponential Fade (tuyến tính theo dB). Trường `audio_fade_in_type/out_type` (`""` = fade cũ: dự án cũ y nguyên); fade có kiểu hai phía điểm cắt = crossfade giữa điểm cắt dùng media thừa (`audio_fade_plan`); adapter `editor/transitions.py`. Giới hạn: timeline vẫn vẽ fade trong clip; crossfade audio chỉ căn giữa.

**Đợt C–D** (`61e1313`, `32a4c18`, `d732068`; test `c1`, `d1`, `d2`): `fx_registry.py`, Favorites/Recently Used, preset đổi tên/import-export `.acpreset`; 9 hiệu ứng video mới (Flip, Corner Pin, Directional/Radial Blur, Unsharp Mask, Levels, Color/Luma Key); 6 hiệu ứng audio track (Parametric EQ, Noise Gate, Delay, Chorus, Distortion, Stereo Width; tham số phụ `effect["x"]`). Giới hạn: Corner Pin chưa có tay nắm trên Program; Levels chưa tách kênh; hiệu ứng audio mới chỉ cấp track; Noise Gate không automation (`agate` FFmpeg 9.1 bỏ qua lệnh).

**Đợt A–B3** (`c285b58`…`36d1b1a`, test `t2`): tài liệu kiểm kê `docs/`; EC (hover, xác nhận stopwatch, Temporal Interpolation), Velocity Graph kéo trực tiếp, Spatial Interpolation Position (`Clip.spatial`). Giới hạn: Velocity Graph Position theo trục X/Y; chưa có Auto Bezier spatial.

**Redesign giai đoạn 1–5** (test `ui2`–`ui5`, `t1`): theme/tab/workspace, Timeline/track/transition, Source/Program Monitor, Project panel bin lồng nhau (`Project.bins`). **Góp ý 18/12 phần 1–6** (test `t1`–`t7`): Timeline, Effect Controls, Project panel, New Sequence, menu Clip, Export (encoder phần cứng thật — máy này QSV), proxy tua `seekproxy.py`, giải mã GPU chỉ cho HEVC/AV1/VP9. **Báo cáo 17/12** (test `r1`–`r5`) và mọi góp ý trước đó: xong.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** New Sequence: PAR, fields, color space… chỉ lưu và hiện lại; menu Clip thiếu Synchronize, Merge Clips, Audio Channels, Field Options, Make Offline; Project panel: bin chưa mở thành panel riêng, chưa có Search Bin, Find, Automate to Sequence, khóa bin, nhãn màu từng item, Copy/Paste item; sequence/New Item tạo khi đang mở bin vẫn vào root.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi theo `docs/implementation-roadmap.md` / `docs/prompt-backlog.md`: **G** test tích hợp/hiệu năng (P-14…P-22). Mỗi đợt: test riêng + bộ đầy đủ + commit/push.

**Còn mở của đợt C:** Copy/Paste keyframe trong EC (P-04); preset audio; báo không tương thích bằng cách làm mờ mục trong panel (hiện báo ở thanh trạng thái); preset chưa có thư mục con; schema tham số đầy đủ (nhóm, điều kiện hiển thị, control chuyên biệt EQ/curve/LUT).

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), Offline File (New Item), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 76 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
