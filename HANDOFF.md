# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

**P-37 Timeline từng frame** (`p37_test`). Paste xuống track target thấp nhất, không lên track khóa; Paste Insert (Ctrl+Shift+V) đẩy track target và track sync lock. Extract/Lift/Add Edit/Ripple Delete/Insert/Overwrite đã đúng sẵn, test khóa lại ở 29.97 DF và 25 fps. Bổ sung: Alt+kéo nhân bản, trim/Extract clip Reverse giữ đúng frame nguồn, key biên khi trim, Extract bỏ transition ở cạnh bị cắt. **Còn mở (P-38):** razor/trim làm đổi đường cong key bezier.

**P-36 Monitor khi phát** (`p36_test`). Playback và Paused Resolution riêng, chỉ báo dropped frames, rulers và guides. Đo 60 s 1080p (offscreen, máy đang bận): rớt 2/1791 frame, seek p95 ≈ 323 ms; lệch A/V chưa đo được offscreen (cần máy thật có loa). Chưa có tiếng khi shuttle nhanh/ngược.

**P-35 Phím theo panel** (`p35_test`). Copy/Paste theo focus, J/K/L kiểu Premiere (K giữ: bước frame / phát chậm, dừng khi mất focus), Reassign phím trùng. Chưa có bảng phím riêng từng panel trong Keyboard Shortcuts.

**P-34 Bố cục Editing và nhiều màn hình** (`p34_test`). Nhóm tab chật có », tooltip, Reset to Saved Layout (Alt+Shift+0), mở lại giữ cửa sổ, nhóm và tỷ lệ (đến khi reset), panel nổi tự về màn hình còn lại. Đổi workspace trong phiên vẫn dựng từ layout đã lưu (giữ hàng dưới, t1); bố cục lúc thoát chỉ khôi phục khi mở app. Chưa thử màn hình thật khác DPI.

**P-33 Export Settings kiểu Premiere 2021, xuất an toàn, phụ đề theo In/Out** (`p33_test`). Hộp thoại Source/Output, Source Scaling, crop, ruler, preset, bitrate CBR/VBR 1-2 pass, Effects (LUT, overlay, Limiter, Loudness), Captions sidecar/burn-in, Queue/Export. Ghi qua file tạm, hỏi khi trùng tên, không ghi đè media nguồn. Chưa có SDR Conform, Time Tuner, Publish.

**P-32 Bàn giao dự án** (`p32_test`). Chưa có quản lý màu hay trộn đa kênh.

**P-31 Multi-Camera** (`p31_test`). Chưa có audio follows video, chưa thử nhiều camera 4K thật.

**P-30 Workspace và Graphics** (`p30_test`). Nhóm graphic phẳng, chưa có keyframe riêng từng lớp.

**P-27–P-29:** tracking mask có thể trượt khi bị che; nest cũ dùng đường trộn cũ, chưa có nhiều bus/FX trên bus; Synchronize so waveform 180 s đầu trên UI thread; chưa thử footage interlaced thật.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** New Sequence: PAR, fields, color space… chỉ lưu và hiện lại; Project panel chưa khóa bin.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi `docs/implementation-roadmap.md` (đợt B–G) đã xong. Đã triển khai P-28 đến P-37. Tiếp theo theo roadmap P33–P52 (`C:\Users\imhyu\Documents\Codex\2026-12-18\c-d-n-c-code-base\outputs\AstroCut-Roadmap-P33-P52.md`): P-38 (theo roadmap). Ưu tiên thử dock nhiều màn hình, multicam và kiểm tra gói với footage thật. Mỗi phần: test riêng + bộ đầy đủ + commit/push.

**Còn mở của đợt C:** schema tham số đầy đủ (nhóm, điều kiện hiển thị, control chuyên biệt EQ/curve/LUT).

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), Offline File (New Item), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 100 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
