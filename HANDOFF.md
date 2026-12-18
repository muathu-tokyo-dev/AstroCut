# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

**Kiểm kê sản phẩm + Effects (đợt A, `c285b58`)** — 7 tài liệu trong `docs/` (workflow map, system/effects audit, architecture, feature matrix, roadmap, prompt backlog); hàng đợi B2 → B3 → C–G ở `docs/implementation-roadmap.md`.

**B1 — Effect Controls UX + bảo vệ keyframe** (test `t2`): rê ô giá trị không hiện khung (chỉ con trỏ kéo), tắt stopwatch có key hỏi xác nhận (tên thuộc tính + số key, Cancel mặc định, 1 undo), menu Temporal Interpolation hiện mode hiện tại. Bộ 71 script đạt (REG_SAME).

**B2 — Velocity Graph chỉnh trực tiếp** (test `t2`): vận tốc = đạo hàm thật của nội suy (`keys_velocity`), marker key chọn chung với đồ thị giá trị, thang có đơn vị + mốc 0 + giá trị âm + vạch giây, kéo tay nắm (dọc = tốc độ hai phía, ngang = influence, Ctrl tách, Ctrl+click nối, Esc hủy, thả = 1 undo), Keyframe Velocity… (nhập số). Không đổi định dạng dự án (dùng `so`/`si`/`s` sẵn có).

**B3 — Spatial Interpolation cho Position** (test `t2`): menu Spatial Interpolation (Linear/Bezier) trên key Position, motion path + tay nắm kéo được trong Program Monitor (Ctrl một phía, Esc, 1 undo), key X/Y lệch thời điểm, trường mới `Clip.spatial` (rỗng = đường thẳng cũ, dự án cũ y nguyên), preview = export. Giới hạn: Velocity Graph của Position vẫn theo từng trục X/Y; chưa có Auto Bezier/Continuous riêng cho spatial (Bezier không kéo = tay nắm tự động); thao tác chuột mới thử bằng Qt offscreen. Sau B1, B2, B3 mỗi lần bộ 71 script đạt (FAILED SCRIPTS: 0, REG_SAME).

**Redesign giai đoạn 5** — Project panel kiểu Premiere Pro 2021: bin lồng nhau (lưu dạng đường dẫn trong `Project.bins`, định dạng dự án không đổi, dự án cũ mở được), mở bin tại chỗ + đường dẫn + Navigate Up, New Bin (Ctrl+/) và đổi tên tại chỗ ở mọi view, kéo item/bin vào bin (List/Icon/Freeform/nút New Bin; mỗi lần một bước undo), Explorer → bin, Clear Bin không xóa file, thẻ Icon mới (thời lượng, badge góc dưới trái), lọc loại, Sort Icons, phím panel thắng phím Timeline, kéo item sang Source Monitor, giữ lựa chọn/cuộn khi rebuild. Test `ui5` (t3 dò badge bên trái). Bộ 71 script đạt (FAILED SCRIPTS: 0, REG_SAME); ảnh offscreen 1366×768, 1600×900, 1920×1080.

**Redesign giai đoạn 4** — Source và Program Monitor. Xem README, TECHNICAL_MAP và `ui2_test`. Kiểm tra Qt offscreen ở 1366×768 và 1600×930, gồm nhập timecode, đổi focus, zoom, undo sau khi kéo In/Out và menu khi thu hẹp panel. Bộ 70 script đạt (FAILED SCRIPTS: 0, REG_SAME). Chưa đánh giá độ trễ phát và đồng bộ âm thanh trên thiết bị thật.

**Redesign giai đoạn 3** — Timeline, track, clip và transition. Xem README, TECHNICAL_MAP §6, test t1. Bộ 70 script đạt (FAILED SCRIPTS: 0, REG_SAME). Đã so màu giữa khung hình của preview và 4 bản H.264 cho Cross Dissolve tại 0%, 50%, 100%, 25% trước điểm cắt. Fade âm thanh vẫn độc lập theo đầu clip.

**Redesign UI giai đoạn 1–2** — Theme và tab (1629ab1), bố cục Editing, viền focus, menu tab, Shift+1…7, phóng to theo chuột, lưu/khôi phục bố cục từng workspace. Xem README và TECHNICAL_MAP. Đã chạy 70 script, FAILED SCRIPTS: 0, REG_SAME. Kiểm tra Qt offscreen ở 1366×768 và 1920×1080, chưa thử kéo panel trên nhiều màn hình thật.

**Xong và có test:** bảng gap của đặc tả PDF "Giao diện Premiere Pro…" và mọi đợt góp ý trước 18/12 (Tools, Effects, phím tắt, markers, Media Offline, New Item, Linked Selection, hàng Mix, phát video bằng GPU `playback.py` — test `o5`, Replace Footage, keyframe Mix, bù trễ voice-over — `q1…q4`). Cả bộ 70 test đạt (commit chứa dòng này).

**Chưa thử với thiết bị thật:** bù trễ voice-over chỉ chạy với bộ ghi giả — lần đầu thu bằng micro thật (hỏi người dùng trước) cần kiểm tra take có khớp hình không.

**Báo cáo hiệu năng/lỗi 17/12:** đã sửa hết (test `r1`–`r5`, số đo trong commit `f18de3b`…`c62849f`).

**Đợt góp ý 18/12 (file Note-AstroCut.md + 5 ảnh Premiere), làm theo phần, mỗi phần một commit:**
- ✅ Phần 1 — Timeline (test `t1`): track mặc định V1 V2 / A1 A2; kéo/thả quá track cuối hiện V3/A3 (chỉ tạo khi thả); thanh chia panel kéo tới tận cùng; giữ vị trí cuộn khi đổi workspace; click khoảng trống + Del đóng khoảng trống; playhead chỉ trên thước, vùng trống = chọn hình chữ nhật; phím + / -; kéo mép Tools thu Project panel; fade handle hai đầu clip; nhãn fx bên phải; nút dưới timecode; Adjustment Layer không còn đổi màu (lệnh tạo nhanh từng gán saturation 110 / contrast +10).
- ✅ Phần 2 — Effect Controls (test `t2`): zoom vùng keyframe; thả hiệu ứng chọn clip; menu chuột phải từng hiệu ứng (Clear, Reset, Copy/Paste…); nút reset từng thông số; mục Audio của clip liên kết; nội suy kiểu Premiere + đồ thị vận tốc; transition không còn giật lúc bắt đầu (stream khởi động sớm), sọc đỏ khi thiếu media (khung lặp lại).
- ✅ Phần 3 — Project panel (test `t3`): cột Name, Frame Rate ("30 fps"), Media Start, Media End…; Icon view có biểu tượng loại ở góc thumbnail + tooltip nhiều dòng; Properties nền trắng chữ đen kiểu Premiere (Image Size, Source Audio Format, codec…); Delete/Shift+Delete trong Project panel (sequence luôn hỏi; xóa được sequence cuối → "(no sequences)", thả media vào Timeline / New Sequence tạo lại; Undo được trừ Shift+Delete). Project cũ chưa có Hz/kênh/codec (chỉ file nhập mới có).
- ✅ Phần 4 — New Sequence (test `t4`): hộp lớn Sequence Presets / Settings / Tracks + Sequence Name; Sequence Settings = tab Settings; Clip Mismatch Warning khi clip đầu tiên khác kích thước/fps (Always ask tắt → nhớ lựa chọn). Thực sự dùng: tên, kích thước, timebase, số track; fps lẻ (29.97…) timeline làm tròn khung (30), tốc độ chính xác lưu ở `settings["rate"]` — phần 6 dùng cho xuất. Các lựa chọn khác (PAR, fields, color space, sample rate, preview…) chỉ được lưu và hiện lại.
- ✅ Phần 5 — Clip (test `t5`): menu chuột phải theo thứ tự Premiere (Cut, Remove Attributes, Edit Original, Make Subsequence, Label, Scene Edit Detection, Audio Gain, Frame Hold Options / Add / Insert Frame Hold Segment, Time Interpolation, Scale / Set to Frame Size…); Speed/Duration có Reverse Speed, Maintain Audio Pitch, Ripple Edit, Time Interpolation (Frame Blending, Optical Flow bằng OpenCV DIS); Audio Gain 4 chế độ + Peak Amplitude. Chưa làm (không có chức năng thật tương ứng): Synchronize, Merge Clips, Audio Channels, Field Options, Make Offline.
- ✅ Phần 6 — Export (test `t6`): Frame Rate đầu ra, Audio Bitrate, Sample Rate, Summary đủ dòng + Estimated File Size (ước lượng theo bpp); chỉ liệt kê encoder phần cứng chạy được thật (máy này: QSV), mặc định dùng nó, chế độ chất lượng (QSV `global_quality` = CRF+1 ≈ cỡ/SSIM của x264 medium). Tốc độ xuất 10 s 1080p (đo `bench_full`): một clip 47→119 fps (QSV) / 66 (x264), PIP 47→94 / 57; dựng khung 85→228 fps. x264 giờ là giới hạn (CPU 8 nhân bão hòa).
- ✅ Góp ý thêm (test `t1`): Project/Timeline giữ nguyên vị trí và kích thước khi đổi workspace (Reset Workspace trả về mặc định); đầu panel Timeline kiểu Premiere: tab sequence là tiêu đề panel, bỏ thanh Zoom, timecode + nút nằm ở đầu trái dải thước (track thêm ~68 px).
- ✅ Proxy tua tự động (test `t7`, `seekproxy.py`): clip trên timeline (sau 3 s yên) có file GOP dài / > 1080p / HEVC được làm bản 960 px GOP 8 ở nền; kéo playhead (Program và Source monitor) dùng proxy (tua xa 110→10 ms, 4K HEVC 337→17 ms), dừng 200 ms vẽ lại từ gốc; tắt ở menu cờ lê Program.
- ✅ Xuất: nguồn HEVC/AV1/VP9 giải mã bằng GPU (`export_hw`, test `t6`): 4K HEVC +11 % (QSV) / +9 % (x264); H.264 giữ CPU.
- ✅ Tối ưu tua/khung dừng (test `o5`): `hw_capture` chỉ dùng GPU cho HEVC/AV1/VP9 (H.264: khung dừng 11.0→6.4 ms, mở file ~105→7 ms, tua xa tệ nhất 253→167 ms); `CvReader` cache + lùi từng khung (45–60 ms → ~0 ms, cứ 12 khung giải mã một lần).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Đợt A, B1, B2, B3 xong (§3). Hàng đợi tiếp theo theo `docs/implementation-roadmap.md` và prompt `docs/prompt-backlog.md`: **C** registry + Effects Browser (Favorites, Recently Used) + preset (P-05…P-07) → **D** hiệu ứng mới có xử lý thật (P-08, P-09) → **E** audio transition thật — ưu tiên P0: "Constant Power" hiện là `afade` tuyến tính một phía (đo 0.25/0.5/0.75; đúng phải 0.383/0.707/0.924) + mô hình transition (P-10, P-11) → **F** transition video mới + tham số (P-12, P-13) → **G** test tích hợp/hiệu năng (P-14…P-22). Mỗi đợt: test riêng + bộ đầy đủ + commit/push.

**Giới hạn còn lại của Project panel (chưa làm, nêu khi báo cáo):** bin chỉ mở tại chỗ (chưa mở thành panel/tab riêng như mặc định của Premiere); chưa có New Search Bin, hộp Find, Automate to Sequence, khóa bin (read-only), nhãn màu tùy chọn cho từng item, sắp xếp tay trong Icon View, Copy/Paste item; sequence và New Item tạo khi đang mở một bin vẫn vào root (chỉ Import/thả file vào bin đang mở). Kéo thả mới kiểm tra bằng Qt offscreen, chưa thử chuột thật trên Windows.

**Còn từ trước:** kéo dock trên nhiều màn hình thật, độ trễ phát và đồng bộ âm thanh, shuttle nhanh/ngược ở Source (hiện tắt tiếng), lần thu voice-over đầu bằng micro thật (hỏi trước). Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%). Tùy chọn cũ chưa được yêu cầu: Offline File (New Item), PAR khác vuông, hiệu ứng Timecode, dạng sóng thật cho Bars and Tone, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale, hai hàng nút transport — xem TECHNICAL_MAP §10.

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 71 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
