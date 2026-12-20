# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (20/12/2026)

**P-94** — Program > cờ lê > Adaptive Playback, tắt mặc định. Giữ Paused Resolution và zoom. 158/158, REG_SAME.

**P-93** — Auto thử lại một lần bằng CPU ở tệp tạm mới khi encoder tương thích gặp lỗi. Queue giữ lịch sử. 157/157, REG_SAME.

**P-92** — Giữ CPU sau thử nghiệm resize SDR, không bật OpenCL. 156/156, REG_SAME.

**P-91** — FFmpeg stream lỗi thử CPU một lần tại đích hiện tại, phân biệt EOF và báo lỗi theo nguồn. 155/155, REG_SAME.

**P-90** — Program > cờ lê > Playback Diagnostics. Dò build theo yêu cầu, tách tên, thử và sử dụng. 154/154, REG_SAME.

**P-89** — Đồng bộ PCM theo clock phát đơn điệu. Bù có giới hạn, xóa mẫu cũ khi stop. 153/153, REG_SAME.

**P-88** — Preroll theo tải, chung hạn chờ và lấy khung chứa thời điểm phát. ASTROCUT_CUT_SCHEDULER=0 khôi phục lịch cũ. 152/152, REG_SAME.

**P-87** — Cache CvReader dùng chung hạn mức 256 MiB. Khung còn tham chiếu giữ nguyên. 151/151, REG_SAME.

**P-86** — Kéo playhead với worker riêng cho Source và Program. Thả tại cut chốt theo Paused Resolution. 150/150, REG_SAME.

**P-85–89** Đo hình, worker kéo, LRU 256 MiB, preroll và đồng bộ PCM. P-85 gốc p95 Full 344,7 ms, proxy 27,0 ms. P-88 ba camera nhỏ mở chậm hơn. Giữ ASTROCUT_CUT_SCHEDULER=0 để đối chứng. Luôn chạy qua run_all.sh cho Qt giả và CPU.

**Đến P-84** Đã chốt roadmap phần mềm cũ. Đối chiếu bằng chứng trong gói AstroCut-Transfer-P84-P100 và mục tương ứng trong TECHNICAL_MAP.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** Project panel chưa khóa bin. P-51 chỉ xử lý SDR trong phạm vi đã thử.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

P-95 theo AstroCut-Roadmap-P85-P100.md. Chỉnh bố cục Editing và kiểm vạch ngang.

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

P-95 theo yêu cầu người dùng ngày 20/12, cho kéo vạch ngang sát mép dưới để thu gọn cả Project và Timeline trong Graphics và Editing. Kiểm kéo ngược và lưu/mở lại. Ảnh Screenshot 2026-12-20 142235.png.

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 158 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
