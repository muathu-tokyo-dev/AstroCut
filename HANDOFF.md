# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

- Python: `.venv\Scripts\python.exe` (hoặc `py`); `python` trần là stub Microsoft Store. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm. Máy không có trình biên dịch C/C++.
- Sửa nhiều chỗ: script Python `assert` mỗi chuỗi cũ xuất hiện đúng 1 lần. Không thay chuỗi bằng mảng lồng PowerShell (từng hỏng file).
- Mọi test/script mở app phải đặt `ASTROCUT_SETTINGS=<.ini tạm>` (nếu không ghi registry thật `HKCU\Software\AstroCut`) và kiểm tra `REG_SAME`.
- Test đạt = mã thoát 0 **và** dòng `FAILS: 0`/`OK`. Cả bộ > 10 phút: chạy nền, không sửa code khi đang chạy, đọc kết quả trước khi commit.
- **Không bật micro thật** khi chưa hỏi người dùng (test dùng bộ ghi giả).
- Commit kết thúc bằng `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Không commit `.claude/`.

## 3. Trạng thái (17/12/2026)

**Xong và có test:** toàn bộ bảng gap của đặc tả PDF "Giao diện Premiere Pro…"; các đợt góp ý của người dùng: cột Tools, Effects tree, phím tắt, markers, Full Screen, Trim to Playhead, Media Offline + Link Media, New Item synthetic, trim/menu/Properties clip; Color Matte theo Motion, undo nhẹ, video chồng nhanh, kéo clip đè = ghi đè, Linked Selection, giao diện kiểu Premiere; hàng Mix (master) + nút S đồng hồ âm thanh; **phát video bằng GPU** (`editor/playback.py`: FFmpeg `-hwaccel d3d11va` chạy nền, preroll ở điểm cắt, công tắc "Hardware Decoding (GPU)" trong menu cờ lê; 1080p 28,6 → ~7 ms/khung, 4K phát được, điểm cắt 457 → 35 ms) — test `o5`. Cả bộ 54 test đạt (commit chứa dòng này).

**Nhánh worktree của agent (chưa merge, xem `git worktree list`):** Replace Footage, keyframe âm lượng trên hàng Mix, tab Timeline mang tên sequence, bù trễ take voice-over — test `q1…q4`. Agent đó có thể sửa HANDOFF theo bố cục cũ: khi merge, chuyển nội dung vào đúng file mới.

**Báo cáo agent kiểm tra (17/12, đã kiểm chứng bằng đo, chưa sửa):** (1) trộn tiếng toàn bộ chậm O(n²) vì `adelay` mỗi clip trong một `amix` (600 clip: 117 s); (2) >~330 file thì dòng lệnh FFmpeg vượt 32 767 ký tự → `_start_mix`/luồng stem không bắt lỗi, `_mixing` kẹt True, không phát được nữa; (3) không xóa thư mục tạm (`MainWindow.tmp`, `Assets.tmp`, `astrocut_export_*`); (4) nhập nhiều file chặn UI (ffprobe trên luồng UI + dựng lại Project panel mỗi file); (5) undo 600 clip ~600 ms (3 lần dựng lại panel, `_pack_active` lặp); (6) mỗi bước History ~1 MB; (7) timeline vẽ lại toàn bộ mỗi lần playhead đi; (8) kéo clip deepcopy mọi clip mỗi lần di chuột; (9) `neighbors` O(n²) trong `transition_mods`; (10) Effect Controls dựng lại khi chọn clip. Không mục nào cần C/C++.

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo (theo thứ tự)

1. Review rồi merge nhánh worktree; chạy cả bộ; cập nhật 3 tài liệu.
2. Sửa các mục báo cáo kiểm tra ở §3, ưu tiên (2) kẹt `_mixing` và (3) thư mục tạm, rồi (1), (4), (5), (7)–(9); mỗi mục kèm test/đo trước–sau.
3. Cân nhắc: xuất video giải mã bằng GPU (`PipeReader` + `playback.hw_args()`), ghép layer trên GPU (OpenGL) nếu đo thấy cần.

**Tùy chọn (chưa ai yêu cầu):** Offline File (New Item), Pixel Aspect Ratio khác vuông, hiệu ứng Timecode, dạng sóng thật cho Bars and Tone trong Project, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale, hai hàng nút transport, Button Editor "+" trên monitor. Giới hạn đã biết: TECHNICAL_MAP §10.

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 54 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
