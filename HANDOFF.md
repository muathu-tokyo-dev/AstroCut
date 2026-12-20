# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (20/12/2026)

**P-89** — Đồng bộ PCM theo clock phát đơn điệu. Bù có giới hạn, xóa mẫu cũ khi stop. 153/153, REG_SAME.

**P-88** — Preroll theo tải, chung hạn chờ và lấy khung chứa thời điểm phát. ASTROCUT_CUT_SCHEDULER=0 khôi phục lịch cũ. 152/152, REG_SAME.

**P-87** — Cache CvReader dùng chung hạn mức 256 MiB. Khung còn tham chiếu giữ nguyên. 151/151, REG_SAME.

**P-86** — Kéo playhead với worker riêng cho Source và Program. Thả tại cut chốt theo Paused Resolution. 150/150, REG_SAME.

**P-85** — Đo tới ảnh Program đã vẽ, runner CPU. 149/149, REG_SAME, e2e H.264/AAC 90 khung. Gốc 318654f, 4 lượt × 60 đích, trung vị p95 nguội Full 344,7 ms, proxy 27,0 ms. Không sửa đường phát ở mốc này.

**P-84** (`p84_test`). Nghiệm thu A–D và 4K phần mềm riêng. 148/148, rc=0, REG_SAME, FAILED SCRIPTS: 0. e2e 90 frame H.264/AAC.

**P-76–P-77** Move và Slip Into Sync, Flatten Multi-Camera trên bản sao.

**Từ P-78** Chọn track caption theo ID và xuất nhiều SRT. Check Captions theo track và khoảng xuất. Timecode, tên nguồn và camera trên bản duyệt. Color Match theo vùng SDR. Đo LUFS nền theo In/Out. Verify Full Output và lịch sử QC.

**P-69–P-75** Duplicate giữ matte và transcript, lưu nguyên tử, queue kiểm SHA-256, PTS, CFR, proxy, Join Through Edits.

**P-63–P-68** Matte theo ID, transcript giữ sửa tay, shuttle, Protect, queue khôi phục. QC 8 MP4 cùng máy.

**P-60–P-62** Phím tắt theo panel, Scene Edit Detection chạy nền, nhóm Graphic và Alt chọn con.

**P-57–P-59** 1080p30 GOP240 rớt 2/1799, p95 Full 332,8 ms. Use Previews mặc định tắt. Render and Replace ProRes HQ ghi Color, Restore giữ motion, trim, audio.

**P-53–P-56** Refresh Media cho LUT, Locate Folder duyệt cặp, Auto Save 3 phút/20 bản, Verify Package v2. Gói v1 chưa xác định trạng thái project.

**P-49/51/52** EDL một track, Rec.709 SDR tùy chọn, WAV 5.1 QC từng kênh. Chưa nghiệm thu bên nhận và thiết bị thật.

**P-38–P-50** QC cùng máy, chưa kiểm Premiere 15.x hoặc bốn luồng 4K thật. Chi tiết trong TEST_GUIDE và TECHNICAL_MAP.

**P-27–P-37** Chưa có SDR Conform, Time Tuner, Publish và tiếng shuttle. Nest cũ dùng đường trộn cũ.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** Project panel chưa khóa bin. P-51 chỉ xử lý SDR trong phạm vi đã thử.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

P-90 theo AstroCut-Roadmap-P85-P100.md. Tách chẩn đoán decode, xử lý hình và encode. Tự động chỉ dùng bộ giả và CPU.

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 153 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
