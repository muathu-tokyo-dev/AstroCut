# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (17/12/2026)

**Xong và có test:** toàn bộ bảng gap của đặc tả PDF "Giao diện Premiere Pro…"; các đợt góp ý của người dùng: cột Tools, Effects tree, phím tắt, markers, Full Screen, Trim to Playhead, Media Offline + Link Media, New Item synthetic, trim/menu/Properties clip; Color Matte theo Motion, undo nhẹ, video chồng nhanh, kéo clip đè = ghi đè, Linked Selection, giao diện kiểu Premiere; hàng Mix (master) + nút S đồng hồ âm thanh; **phát video bằng GPU** (`editor/playback.py`: FFmpeg `-hwaccel d3d11va` chạy nền, preroll ở điểm cắt, công tắc "Hardware Decoding (GPU)" trong menu cờ lê; 1080p 28,6 → ~7 ms/khung, 4K phát được, điểm cắt 457 → 35 ms) — test `o5`; Replace Footage (Ctrl+H), keyframe âm lượng trên hàng Mix, tiêu đề "Timeline: <sequence>", bù trễ take voice-over (Auto/ms) — test `q1…q4`. Cả bộ 63 test đạt (commit chứa dòng này).

**Chưa thử với thiết bị thật:** bù trễ voice-over chỉ chạy với bộ ghi giả — lần đầu thu bằng micro thật (hỏi người dùng trước) cần kiểm tra take có khớp hình không.

**Báo cáo kiểm tra hiệu năng/lỗi (17/12) — đã sửa hết, test `r1`–`r5`:** preview audio không còn kẹt "Preparing" (`fu.run` không ném lỗi); thư mục tạm được dọn (`tempfiles.py`); trộn tiếng theo làn, tuyến tính (600 clip 117 → 23 s), không giới hạn số file (`amovie`); nhập 300 file 54 → 5,5 s; undo 600 clip 319 → 120 ms; History 1 → 0,15 MB/bước; playhead 92 → 6 ms/lần vẽ; kéo clip 25 → 0,5 ms/lần di chuột; chọn clip 197 → ~80 ms; waveform đọc theo khối; stderr encoder ghi ra file; stem chưa xóa được thì xóa sau. Không mục nào cần C/C++.

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo (theo thứ tự)

1. Chờ góp ý của người dùng; đo lại phát video khi máy rảnh (số liệu GPU đo lúc máy đang bận).
2. Cân nhắc: xuất video giải mã bằng GPU (`PipeReader` + `playback.hw_args()`), ghép layer trên GPU (OpenGL) nếu đo thấy cần.

**Tùy chọn (chưa ai yêu cầu):** Offline File (New Item), Pixel Aspect Ratio khác vuông, hiệu ứng Timecode, dạng sóng thật cho Bars and Tone trong Project, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale, hai hàng nút transport, Button Editor "+" trên monitor. Giới hạn đã biết: TECHNICAL_MAP §10.

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 63 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
