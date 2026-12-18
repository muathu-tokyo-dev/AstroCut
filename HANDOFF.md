# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Codex và Claude Code dùng [RTK](.claude/skills/rtk/SKILL.md) xuyên suốt. Giữ nguyên log test và mã thoát.

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

**P-27 Clip Marker và Synchronize** (`p27_test`). M, Scene Edit Detection, Synchronize, Merge Clips, Modify và Make Offline. Waveform so 180 giây đầu trên UI thread. Merge là sequence, kênh tối đa stereo. Field dùng nội suy một trường. Chưa kiểm thử footage interlaced thật.

**P-26 Project** (`p26_test`). Bin mở tab, Ctrl mở tại chỗ, Alt mở nổi. Ctrl+F, F3, Search Bin động, Label, tạo và dán vào bin, Automate To Sequence và Remove Unused có xem trước. Bản sao media là subclip chung nguồn. Chưa sao chép cả bin, lưu tab bin qua phiên hoặc tự thêm transition khi Automate.

**P-25 Render Preview** (`p25_test`). Enter render đoạn đỏ. Render In to Out thêm đoạn vàng. Chỉ xanh khi có preview hợp lệ. Program dùng cache lúc phát, export luôn dựng từ nguồn. PNG tối đa 960 px cạnh dài, chưa dùng codec preview tùy chọn, chưa có Render Audio riêng hay hạn mức dung lượng tự dọn. Full 89/89 đạt, REG_SAME.

**P-24 Sequence Settings & Timecode** (`p24_test`). Start Time, DF/NDF và đồng hồ Timeline/Program, Source đọc tag khi import. MP4/MOV ghi timecode khi cùng rate. Chưa chuyển toàn bộ công cụ phụ sang timecode mới, chưa hỗ trợ thước audio sample.

**P-23B Dynamic Trimming** (`p23b_test`) trong Trim Mode. J/L tua hình, K chốt, Esc hủy. Space nghe và xem lặp, nút … chỉnh pre/post-roll. Y/U bốn hình. Chưa hỗ trợ trim cạnh Reverse, Frame Hold, Time Remapping. Chưa đo đồng bộ âm thanh bằng thiết bị thật.

**Đợt C–F** (`61e1313`, `32a4c18`, `d732068`, `ecebac6`, `52e9d63`; test `c1`, `d1`, `d2`, `e1`, `f1`): `fx_registry.py`, Favorites/Recently Used, preset `.acpreset`; 9 hiệu ứng video + 6 hiệu ứng audio track; audio transition thật (Constant Power/Gain, Exponential; `audio_fade_plan`, adapter `transitions.py`); 6 transition video mới + tham số (`composite_offscreen`, 1080p ~0.2 s/khung trong vùng transition). Giới hạn: Corner Pin chưa có tay nắm trên Program; Levels chưa tách kênh; hiệu ứng audio mới chỉ cấp track; Noise Gate không automation (`agate` FFmpeg 9.1 bỏ qua lệnh); timeline vẫn vẽ fade audio trong clip, crossfade audio chỉ căn giữa; Zoom chưa có tâm; chưa có Basic Blur, Clock/Radial Wipe, Dip to Color.

**Redesign giai đoạn 1–5** (test `ui2`–`ui5`, `t1`): theme/tab/workspace, Timeline/track/transition, Source/Program Monitor, Project panel bin lồng nhau (`Project.bins`). **Góp ý 18/12 phần 1–6** (test `t1`–`t7`): Timeline, Effect Controls, Project panel, New Sequence, menu Clip, Export (encoder phần cứng thật — máy này QSV), proxy tua `seekproxy.py`, giải mã GPU chỉ cho HEVC/AV1/VP9. **Báo cáo 17/12** (test `r1`–`r5`) và mọi góp ý trước đó: xong.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** New Sequence: PAR, fields, color space… chỉ lưu và hiện lại; Project panel chưa khóa bin.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi `docs/implementation-roadmap.md` (đợt B–G) đã xong. Người dùng yêu cầu làm tiếp P-28 (nest audio, mixer), P-29 (Program và Effects), P-30 (Workspace và Graphics), P-31 (Multicam), P-32 (bàn giao). Mỗi phần: test riêng + bộ đầy đủ + commit/push.

**Còn mở của đợt C:** Preset audio; báo không tương thích bằng cách làm mờ mục trong panel (hiện báo ở thanh trạng thái); preset chưa có thư mục con; schema tham số đầy đủ (nhóm, điều kiện hiển thị, control chuyên biệt EQ/curve/LUT).

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), Offline File (New Item), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 91 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
