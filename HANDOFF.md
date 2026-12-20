# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (20/12/2026)

**P-142** — Phát 1× bám mốc khung hình. Thử CPU 1080p60 có tiếng, nguồn và proxy có mã riêng, đầu và sau tua. Giữ kiểm tra riêng trên thiết bị thật.

**P-138–140** — Bốn cặp AB/BA từ 98151a5 đến 8e5af08, mỗi bên đúng 1.920 đích. p95 nguội master giảm 27,10% Full và 22,37% 1/2. Tua lặp master chậm thêm 0,72–1,10 ms. Playback 30 fps ở B thiếu một mã trong 7.200, không vẽ sai.

**P-121–137** — Tua H.264 bằng PyAV cho nguồn AVC phù hợp. Khi lỗi quay lại OpenCV. Cờ ASTROCUT_AVC_SEEK=0 có hiệu lực khi mở reader mới. Program có thể nhận reader đã dừng ở đích từ worker khi bấm Play. Phát hiện ảnh đen sau tua xa do đợi FFmpeg quá 500 ms, đã sửa đường chuyển và kiểm mã hình. Qua 6 bài nhanh, 22 bài chọn lọc, 6 bài dự phòng và 172/172 hồi quy, REG_SAME, FAILED SCRIPTS bằng 0.

**P-101–120** — Mốc đối chứng 98151a5. Project dùng lại nhãn thời gian. Monitor dùng lại ảnh dừng đơn, giới hạn reader, không nộp job khi đóng. Trước P-121, master Full nguội chưa đạt giảm 20%.

**P-96–99** — Monitor hẹp, chỉ mục Timeline, lọc Project, Effect Controls và Export vừa màn hình thấp.

**P-95** — Kéo vạch ngang thu Project và Timeline còn dải tab 32 px logic, kéo lên phục hồi cả hai. Đã kiểm Graphics và Editing, lưu, mở lại và reset. 159/159, REG_SAME.

**P-90–94** Tách chẩn đoán ba backend, dự phòng decode CPU. Auto xuất lại từ đầu nếu tương thích. Adaptive Playback tắt mặc định. Đã kiểm CPU, lỗi giả, chưa thử GPU thật.

**P-85–89** — Đo mã hình, LRU 256 MiB, preroll, đồng bộ PCM. Giữ ASTROCUT_CUT_SCHEDULER=0 để đối chứng. Luôn dùng run_all.sh.

**Đến P-84** Đã chốt roadmap phần mềm cũ. Đối chiếu bằng chứng trong gói AstroCut-Transfer-P84-P100 và mục tương ứng trong TECHNICAL_MAP.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** Project panel chưa khóa bin. P-51 chỉ xử lý SDR trong phạm vi đã thử.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Sửa zoom, marquee, tab, chia đôi Timeline, chuyển clip giữa hai sequence theo ảnh người dùng.

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 173 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
