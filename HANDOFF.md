# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (19/12/2026)

**P-39** (`p39_test`). Synchronize, Merge Clips và multicam phân tích audio nền, chọn kênh và đoạn tối đa 180 s, xem trước, xác nhận kết quả mơ hồ và hủy. Chỉ hỗ trợ tốc độ thường.

**P-38 Effect Controls** (`p38_test`). Add Edit và trim giữ đường cong, kể cả key ngoài clip. Pin To Clip ẩn key ngoài In/Out khi chọn và điều hướng. Bỏ ghim cho xem key sau Out. Đã so pixel sau cắt và mở lại, kiểm tra panel 560/820/1150 px offscreen. Chưa đo trực tiếp trên Premiere 15.x.

**P-37 Timeline** (`p37_test`). Paste theo track target, Paste Insert, Alt+kéo nhân bản, trim clip Reverse và xử lý transition khi Extract.

**P-36** Playback/Paused Resolution và dropped frames. Đo offscreen 1080p 60 s khi máy bận rớt 2/1791 frame, seek p95 ≈ 323 ms. Chưa đo lệch A/V hoặc phát tiếng khi shuttle nhanh/ngược.

**P-35** Phím theo focus, J/K/L và Reassign. Chưa có bảng phím riêng từng panel.

**P-34** Reset to Saved Layout (Alt+Shift+0), khôi phục layout khi mở app. Đổi workspace trong phiên vẫn dùng layout đã lưu (t1). Chưa thử màn hình khác DPI.

**P-33** Export Settings, xuất an toàn và caption theo In/Out. Chưa có SDR Conform, Time Tuner, Publish.

**P-30–P-32** Project Manager, multicam và Graphics. Chưa có quản lý màu, trộn đa kênh, audio follows video hoặc keyframe riêng từng lớp. Nhóm graphic còn phẳng.

**P-27–P-29:** tracking mask có thể trượt khi bị che; nest cũ dùng đường trộn cũ, chưa có nhiều bus/FX trên bus; chưa thử footage interlaced thật.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** New Sequence: PAR, fields, color space… chỉ lưu và hiện lại; Project panel chưa khóa bin.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi `docs/implementation-roadmap.md` (đợt B–G) đã xong. Đã triển khai P-28 đến P-39. Tiếp theo theo roadmap P33–P52 (`C:\Users\imhyu\Documents\Codex\2026-12-18\c-d-n-c-code-base\outputs\AstroCut-Roadmap-P33-P52.md`): P-40 Multi-Camera Monitor. Mỗi phần chạy test riêng và cả bộ, cập nhật tài liệu, commit và push.

**Còn mở của đợt C:** schema tham số đầy đủ (nhóm, điều kiện hiển thị, control chuyên biệt EQ/curve/LUT).

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), Offline File (New Item), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 103 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
