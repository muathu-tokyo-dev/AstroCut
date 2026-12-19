# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (19/12/2026)

**P-60** (`p60_test`). Keyboard Shortcuts theo panel, ưu tiên focus. 124/124, REG_SAME.

**P-59** (`p59_test`). Render and Replace ghi Color vào ProRes HQ. Restore Unrendered giữ trim, motion và audio.

**P-58** (`p58_test`). Render Export Previews lưu raster xuất. Use Previews mặc định tắt, chỉ nhận frame tương thích.

**P-57** (`p57_test`). 1080p30 GOP 240, 2/1799 rớt, 0 seek sai. Full lạnh p95 332,8 ms, proxy 28,8 ms. Chưa tối ưu.

**P-53–P-56** Refresh Media cho LUT, Locate Folder duyệt cặp, Auto Save 3 phút/20 bản, Verify Package v2. Gói v1 chưa xác định trạng thái project.

**P-52** (`p52_test`). Sequence > 5.1 Routing, xuất WAV và QC từng kênh. Nghe thử stereo, chưa đo loa thật.

**P-51** (`p51_test`). Sequence Settings bật xử lý SDR Rec.709, PAR và field. Nguồn giả lập đạt, chưa xác minh màn hình thật.

**P-49** (`p49_test`). Export EDL một track hình, báo tương thích trước. Đã đọc lại CMX giả lập, chưa nhập vào NLE thật.

**P-50** (`p50_test`). Ba dự án tổng hợp đạt QC trước và sau chuyển thư mục cùng máy. 19 frame khớp. Benchmark 1080p 60 s rớt 0/1785, p95 Full 343,5 ms, không đo được A/V.

**P-47–P-48** EQ, RGB Curves & LUT, tracking trước reverse hoặc remap. Project Manager tách đoạn ProRes an toàn, Verify Package thử cùng máy.

**P-41–P-46** Mixer, Touch/Latch, submix stereo, Audio Follows Video tốc độ thường, nhóm Graphics, Caption Style, curve và scope SDR, Offline File và ghép proxy. Link Media bỏ qua tên trùng.

**P-38–P-40** Razor/trim giữ key ngoài clip. Synchronize nền tối đa 180 s mỗi đoạn. Edit Cameras theo ID. Chưa đo trên Premiere 15.x hoặc bốn luồng 4K thật.

**P-27–P-37** Chưa có SDR Conform, Time Tuner, Publish và tiếng shuttle. Nest cũ dùng đường trộn cũ.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** Project panel chưa khóa bin. P-51 chỉ xử lý SDR trong phạm vi đã thử.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi đã hoàn tất đến P-60 trong phạm vi thử nghiệm. Tiếp P-61 xem Scene Edit Detection trong session.py. P-49/51/52 dùng dữ liệu giả lập, nghiệm thu thiết bị và ứng dụng đích sau. Roadmap C:/Users/imhyu/Documents/Codex/2026-12-19/c-file-c-users-imhyu-documents/outputs/AstroCut-Roadmap-P53-P68.md.

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 124 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
