# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

Mỗi phần dưới đây đã xong, có test và đã commit; chi tiết ở commit / README / TECHNICAL_MAP. Sau phần mới nhất, bộ 78 script đạt (FAILED SCRIPTS: 0, REG_SAME).

**Đợt G — test tích hợp / hiệu năng** (test `g1`, `g2`): pixel Dip to Black/White, Push, Wipe, Zoom ở 0/25/50/75/100 %; Ripple/Rolling/Slip/Slide kéo thật trên timeline (giới hạn media, 1 undo); SRT round-trip; xuất video-only (Export Audio tắt: `settings["audio"]`, `encode_command(wav="")` → `-an`), audio-only, hủy. Sửa: Dip to Black/White không tác dụng trên Color Matte (`render._dipped`); SRT `,5`/`.25` là phần thập phân, dạng `mm:ss,mmm`, dòng trống trong caption không còn tách cue, UTF-16 chỉ khi có BOM (`model.decode_srt`); Slip/Slide làm tròn theo khung; hủy export đóng stdin encoder. Số đo (1500 clip, JSON 2.7 MB): commit ~100 ms, undo+redo ~420 ms, EC rebuild 10 hiệu ứng ~90 ms — dưới ngưỡng, chưa tối ưu.

**Đợt C–F** (`61e1313`, `32a4c18`, `d732068`, `ecebac6`, `52e9d63`; test `c1`, `d1`, `d2`, `e1`, `f1`): `fx_registry.py`, Favorites/Recently Used, preset `.acpreset`; 9 hiệu ứng video + 6 hiệu ứng audio track; audio transition thật (Constant Power/Gain, Exponential; `audio_fade_plan`, adapter `transitions.py`); 6 transition video mới + tham số (`composite_offscreen`, 1080p ~0.2 s/khung trong vùng transition). Giới hạn: Corner Pin chưa có tay nắm trên Program; Levels chưa tách kênh; hiệu ứng audio mới chỉ cấp track; Noise Gate không automation (`agate` FFmpeg 9.1 bỏ qua lệnh); timeline vẫn vẽ fade audio trong clip, crossfade audio chỉ căn giữa; Zoom chưa có tâm; chưa có Basic Blur, Clock/Radial Wipe, Dip to Color.

**Redesign giai đoạn 1–5** (test `ui2`–`ui5`, `t1`): theme/tab/workspace, Timeline/track/transition, Source/Program Monitor, Project panel bin lồng nhau (`Project.bins`). **Góp ý 18/12 phần 1–6** (test `t1`–`t7`): Timeline, Effect Controls, Project panel, New Sequence, menu Clip, Export (encoder phần cứng thật — máy này QSV), proxy tua `seekproxy.py`, giải mã GPU chỉ cho HEVC/AV1/VP9. **Báo cáo 17/12** (test `r1`–`r5`) và mọi góp ý trước đó: xong.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** New Sequence: PAR, fields, color space… chỉ lưu và hiện lại; menu Clip thiếu Synchronize, Merge Clips, Audio Channels, Field Options, Make Offline; Project panel: bin chưa mở thành panel riêng, chưa có Search Bin, Find, Automate to Sequence, khóa bin, nhãn màu từng item, Copy/Paste item; sequence/New Item tạo khi đang mở bin vẫn vào root.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi `docs/implementation-roadmap.md` (đợt B–G) đã xong. Việc kế tiếp chờ người dùng chọn: các mục backlog chưa làm (P-04 Copy/Paste keyframe, P-16, P-17, P-19, P-20 trong `docs/prompt-backlog.md`) hoặc các mục "còn mở" dưới đây. Mỗi phần: test riêng + bộ đầy đủ + commit/push.

**Còn mở của đợt C:** Copy/Paste keyframe trong EC (P-04); preset audio; báo không tương thích bằng cách làm mờ mục trong panel (hiện báo ở thanh trạng thái); preset chưa có thư mục con; schema tham số đầy đủ (nhóm, điều kiện hiển thị, control chuyên biệt EQ/curve/LUT).

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), Offline File (New Item), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 78 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
