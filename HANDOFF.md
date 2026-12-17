# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

**Xong và có test:** bảng gap của đặc tả PDF "Giao diện Premiere Pro…" và mọi đợt góp ý trước 18/12 (Tools, Effects, phím tắt, markers, Media Offline, New Item, Linked Selection, hàng Mix, phát video bằng GPU `playback.py` — test `o5`, Replace Footage, keyframe Mix, bù trễ voice-over — `q1…q4`). Cả bộ 64 test đạt (commit chứa dòng này).

**Chưa thử với thiết bị thật:** bù trễ voice-over chỉ chạy với bộ ghi giả — lần đầu thu bằng micro thật (hỏi người dùng trước) cần kiểm tra take có khớp hình không.

**Báo cáo hiệu năng/lỗi 17/12:** đã sửa hết (test `r1`–`r5`, số đo trong commit `f18de3b`…`c62849f`).

**Đợt góp ý 18/12 (file Note-AstroCut.md + 5 ảnh Premiere), làm theo phần, mỗi phần một commit:**
- ✅ Phần 1 — Timeline (test `t1`): track mặc định V1 V2 / A1 A2; kéo/thả quá track cuối hiện V3/A3 (chỉ tạo khi thả); thanh chia panel kéo tới tận cùng; giữ vị trí cuộn khi đổi workspace; click khoảng trống + Del đóng khoảng trống; playhead chỉ trên thước, vùng trống = chọn hình chữ nhật; phím + / -; kéo mép Tools thu Project panel; fade handle hai đầu clip; nhãn fx bên phải; nút dưới timecode; Adjustment Layer không còn đổi màu (lệnh tạo nhanh từng gán saturation 110 / contrast +10).
- ⏳ Phần 2 — Effect Controls: zoom thước keyframe; chọn clip khi thả hiệu ứng (để thấy nó trong EC); menu chuột phải từng hiệu ứng (Clear cho hiệu ứng thêm vào); nút reset từng thông số (cột phải, sau ◀◆▶); mục Audio dưới Video với clip có tiếng; bố cục như ảnh Premiere; đồ thị nội suy kiểu Premiere (tay cầm bezier 2 chiều: tốc độ + ảnh hưởng, đồ thị vận tốc). Transition lag + "lặp lại" — cần tìm hiểu.
- ⏳ Phần 3 — Project panel: thứ tự cột Name, Frame Rate ("30 fps"), Media Start, Media End…; Icon view: biểu tượng loại ở góc thumbnail + tooltip nhiều dòng (tên; loại, độ phân giải; thời lượng, fps; Hz – Stereo/Mono); Properties nền trắng chữ đen (dạng "Khóa: giá trị"); xóa được sequence cuối (hộp xác nhận, undo được, Shift+Del không undo; Timeline hiện "(no sequences)").
- ⏳ Phần 4 — New Sequence: hộp lớn kiểu Premiere (Sequence Presets / Settings / … như ghi chú); Clip Mismatch Warning (Always ask, Change sequence settings / Keep existing settings).
- ⏳ Phần 5 — Clip: menu chuột phải đầy đủ như ảnh; Speed/Duration thêm Reverse Speed, Maintain Audio Pitch, Ripple Edit, Time Interpolation (Frame Sampling / Frame Blending / Optical Flow); Audio Gain (4 lựa chọn + Peak Amplitude).
- ⏳ Phần 6 — Export: fps đầu ra, Estimated File Size…; tối ưu render/xuất cho mượt.

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo (theo thứ tự)

1. Làm tiếp các phần ⏳ của đợt góp ý 18/12 (mục 3), theo thứ tự.
2. Cân nhắc: xuất video giải mã bằng GPU (`PipeReader` + `playback.hw_args()`), ghép layer trên GPU (OpenGL) nếu đo thấy cần.

**Tùy chọn (chưa ai yêu cầu):** Offline File (New Item), Pixel Aspect Ratio khác vuông, hiệu ứng Timecode, dạng sóng thật cho Bars and Tone trong Project, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale, hai hàng nút transport, Button Editor "+" trên monitor. Giới hạn đã biết: TECHNICAL_MAP §10.

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 64 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
