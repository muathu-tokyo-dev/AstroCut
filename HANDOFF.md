# AstroCut — Handoff

**Đọc file này trước.** Chỉ mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) / [TEST_GUIDE.md](TEST_GUIDE.md) khi việc cần.

## 1. Dự án

Trình dựng video kiểu Premiere Pro cho người dùng cá nhân: Python 3.14, PyQt6, OpenCV, FFmpeg, numpy. Giao diện **tiếng Anh**, giống Premiere nhưng tên panel tránh thương hiệu Adobe ("Color", "Sound"…). Người dùng viết tiếng Việt; báo cáo bằng tiếng Việt. Repo GitHub **private** `muathu-tokyo-dev/AstroCut` (giữ private), nhánh `main`. Mỗi phần việc: một commit → push → báo cáo.

## 2. Quy tắc bắt buộc

Nằm trong [CLAUDE.md](CLAUDE.md) (mục *Never break*, Claude Code tự nạp mỗi phiên) — đọc ở đó, không chép lại đây. Quy trình phiên/compact/bàn giao: skill `/astrocut-workflow`. FFmpeg 9.1 (winget), `ffmpeg_utils._find` tự tìm.

## 3. Trạng thái (18/12/2026)

Mỗi phần dưới đây đã xong, có test và đã commit; chi tiết ở commit / README / TECHNICAL_MAP. Sau phần mới nhất, bộ 73 script đạt (FAILED SCRIPTS: 0, REG_SAME).

**Đợt D1 — 9 hiệu ứng video mới** (test `d1`): Horizontal/Vertical Flip, Corner Pin (góc theo % layer), Directional Blur, Radial Blur (Spin/Zoom; Low + Amount ≥ 15 chạy ở nửa độ phân giải), Unsharp Mask, Levels (thư mục mới Adjust; một đường cong cho cả RGB), Color Key, Luma Key (Threshold + Cutoff = dải mềm, Key Out tối/sáng). Tất cả trong `effects.PROCESS` (preview = export), keyframe được mọi tham số số; layer đục hoàn toàn đi đường 8 bit nhanh (1080p: Levels 122→17 ms, Color Key 166→34, Luma 121→33, Unsharp 123→28; khớp đường float ±1). Giới hạn: Corner Pin chưa có tay nắm trên Program; Levels chưa tách kênh R/G/B; Radial Blur High ở 1080p ~0.4 s/khung.

**Đợt C — registry + Effects Browser + preset** (test `c1`, k2 cập nhật): `editor/fx_registry.py` mô tả mọi mục của Effects panel (id = khóa cũ `vfx:`/`trans:`/`afade`/`audio:`/`lumetri:`/`preset:` nên dự án không đổi; loại, thư mục, mô tả, từ khóa, version, `accepts`); `effects.EFFECT_ALIASES` + `migrate` (đổi tên type khi mở dự án/preset cũ; type lạ được giữ, không vẽ). Panel: Favorites, Recently Used (10 mục, settings `fx_favorites`/`fx_recent`), tìm theo tên/từ khóa/thư mục/loại, tooltip loại + mô tả, giữ thư mục mở/đóng qua rebuild và tìm kiếm. Áp lên nhiều clip = 1 undo, báo số clip bỏ qua. Preset: version, Save trùng tên hỏi rồi cập nhật tại chỗ, đổi tên, xóa (hỏi), export/import `.acpreset` (trùng tên → " (2)", file sai bị từ chối), effect lạ bỏ qua khi áp + báo, key quá cuối clip gộp thành một key ở cuối.

**Đợt A–B3** (`c285b58`…`36d1b1a`, test `t2`): 7 tài liệu kiểm kê trong `docs/`; EC không hiện khung khi rê, xác nhận khi tắt stopwatch, Temporal Interpolation; Velocity Graph kéo trực tiếp; Spatial Interpolation cho Position (`Clip.spatial`, rỗng = như cũ). Giới hạn B3: Velocity Graph của Position vẫn theo trục X/Y; chưa có Auto Bezier/Continuous riêng cho spatial; thao tác chuột mới thử bằng Qt offscreen.

**Redesign giai đoạn 1–5** (test `ui2`–`ui5`, `t1`): theme/tab/workspace, Timeline/track/transition, Source/Program Monitor, Project panel bin lồng nhau (`Project.bins`). **Góp ý 18/12 phần 1–6** (test `t1`–`t7`): Timeline, Effect Controls, Project panel, New Sequence, menu Clip, Export (encoder phần cứng thật — máy này QSV), proxy tua `seekproxy.py`, giải mã GPU chỉ cho HEVC/AV1/VP9. **Báo cáo 17/12** (test `r1`–`r5`) và mọi góp ý trước đó: xong.

**Chưa làm từ các đợt trên (nêu khi báo cáo):** New Sequence: PAR, fields, color space… chỉ lưu và hiện lại; menu Clip thiếu Synchronize, Merge Clips, Audio Channels, Field Options, Make Offline; Project panel: bin chưa mở thành panel riêng, chưa có Search Bin, Find, Automate to Sequence, khóa bin, nhãn màu từng item, Copy/Paste item; sequence/New Item tạo khi đang mở bin vẫn vào root.

**Chưa thử với thiết bị thật:** kéo dock trên nhiều màn hình, chuột thật cho kéo thả bin/motion path, độ trễ phát và đồng bộ âm thanh, lần thu voice-over đầu bằng micro thật (hỏi người dùng trước; bù trễ mới chạy với bộ ghi giả).

## 4. Quyết định không được đảo ngược

- `render.py` dùng chung cho xem trước và xuất (giống nhau từng pixel). Hiệu năng: đo trước; phần Python thuần < 1 ms/khung, thời gian nằm trong FFmpeg/OpenCV → tối ưu bằng GPU/luồng nền, không viết lại bằng C.
- History lưu cả dự án (JSON); `Session.restoring` giữ undo nhẹ.
- Live mix: stem pre-fader, fader/pan/automation/mute/solo/Mix áp trực tiếp; `livemix.keys` không chứa chúng.
- Đã thử và hỏng: GPU scale trong FFmpeg (`scale_d3d11`, `vpp_qsv`) trên driver Intel của máy; `-ss` cho input lavfi; `apad` sau `amix`.

## 5. Việc tiếp theo

Hàng đợi theo `docs/implementation-roadmap.md` / `docs/prompt-backlog.md`: **D2** hiệu ứng audio mới (P-09: Delay/Echo, Distortion, Chorus, Stereo Width, Noise Gate, Parametric EQ qua FFmpeg trong `build_audio_mix_command` + live mix, test số đo) → **E** audio transition thật — ưu tiên P0: "Constant Power" hiện là `afade` tuyến tính một phía (đo 0.25/0.5/0.75; đúng phải 0.383/0.707/0.924) + mô hình transition (P-10, P-11) → **F** transition video mới + tham số (P-12, P-13) → **G** test tích hợp/hiệu năng (P-14…P-22). Mỗi đợt: test riêng + bộ đầy đủ + commit/push.

**Còn mở của đợt C:** Copy/Paste keyframe trong EC (P-04); preset audio; báo không tương thích bằng cách làm mờ mục trong panel (hiện báo ở thanh trạng thái); preset chưa có thư mục con; schema tham số đầy đủ (nhóm, điều kiện hiển thị, control chuyên biệt EQ/curve/LUT).

**Tùy chọn cũ chưa được yêu cầu:** shuttle nhanh/ngược ở Source (hiện tắt tiếng), Offline File (New Item), hiệu ứng Timecode, dạng sóng thật cho Bars and Tone, tiếng nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale — xem TECHNICAL_MAP §10. Tối ưu ghép layer trên GPU chỉ khi số đo cho thấy cần (A/B xen kẽ ≥ 4 vòng, laptop dao động ±10%).

## 6. Tài liệu

- [TECHNICAL_MAP.md](TECHNICAL_MAP.md) — kiến trúc, module, ký hiệu quan trọng, bẫy Qt/Windows/FFmpeg. Đọc khi sửa code ở module tương ứng.
- [TEST_GUIDE.md](TEST_GUIDE.md) — chạy test, viết test mới, danh mục 73 test theo chức năng. Đọc khi test/gỡ lỗi.
- `README.md` — hướng dẫn người dùng (cài đặt, chạy).

## 7. Khi bắt đầu phiên mới

Đọc file này → `git status` + `git log --oneline -5` (tin repo, không tin tài liệu nếu lệch) → mở mã nguồn liên quan trước khi sửa → chỉ đọc phần cần của TECHNICAL_MAP/TEST_GUIDE → chạy test liên quan rồi cả bộ → cập nhật tài liệu khi trạng thái đổi.
