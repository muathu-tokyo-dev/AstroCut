# AstroCut — Prompt Backlog

Mốc: commit `641ce3e` (18/12/2026). Mỗi prompt độc lập, một việc, theo thứ tự phụ thuộc. Mỗi prompt ngầm gồm: đọc HANDOFF/CLAUDE.md, giữ quy tắc test (`.venv`, `ASTROCUT_SETTINGS` tạm, offscreen, REG_SAME), commit → push → báo cáo tiếng Việt, UI tiếng Anh.

**P-01 (B1) Effect Controls UX + bảo vệ keyframe.** Trong Effect Controls: rê chuột lên ô giá trị chỉ đổi con trỏ, không viền/nền (giới hạn style trong EC); tắt stopwatch khi có key → hộp thoại tiếng Anh nêu thuộc tính + số key, Cancel mặc định; OK giữ giá trị tại playhead, một undo phục hồi; không hỏi khi bật/nút hình thoi/rebuild; thử linked audio và tham số fx. Đổi menu thành "Temporal Interpolation", hiện mode của key. Test trong `t2_test.py`.

**P-02 (B2) Velocity Graph chỉnh trực tiếp.** Dùng `Clip.set_handle`, `key_tangent`, `keys_value`. Marker key đồng bộ với value graph, tay nắm In/Out, thang có đơn vị, mốc 0. Kéo dọc = vận tốc, ngang = influence, Ctrl tách, Ctrl+click nối; ô nhập số; Esc hủy; thả = 1 undo. Vận tốc khớp đạo hàm số. Test Position X/Y, Scale, Rotation, Opacity, fx, ≥ 3 key.

**P-03 (B3) Spatial Interpolation cho Position.** Đường đi Linear/Bezier với tay nắm trong Program Monitor; X/Y key lệch thời điểm; dự án cũ không đổi khi chưa bật; preview = export; lưu/mở, undo.

**P-04 Copy/Paste keyframe** (đã xong, `p04_test`) trong EC (Ctrl+C/V tại playhead, nhiều thuộc tính, cùng loại).

**P-05 (C) Registry effect.** Một registry (id ổn định, category, params, version, preview/export cùng hàm); migration id cũ; test mở project cũ.

**P-06 (C) Effects Browser** Favorites, Recently Used, tìm theo tên/tag; lưu QSettings với `ASTROCUT_SETTINGS`.

**P-07 (C) Preset** lưu nhiều effect + keyframe, import/export file, áp lên nhiều clip; test `k2_test`.

**P-08 (D) Effect video mới** (Flip, Corner Pin, Directional/Radial Blur, Unsharp Mask, Levels, Color Key, Luma Key) — mỗi cái xử lý thật trong `effects.PROCESS`, test pixel + keyframe.

**P-09 (D) Audio effect mới** (Delay/Echo, Distortion, Chorus, Stereo Width, Noise Gate, Parametric EQ) qua FFmpeg filter trong `build_audio_mix_command`; test số đo.

**P-10 (E) Audio crossfade thật.** Constant Power / Constant Gain / Exponential Fade tại điểm cắt hai clip (cả hai phía), giữ `audio_fade_in/out` cũ; đo gain bằng sine (0.707 ở giữa cho Constant Power). Test `t1_test`/r2.

**P-11 (E) Mô hình transition adapter** (id, left/right, track, align, params, version) ghi ngược vào `trans_in`/`trans_out`; dự án cũ không đổi.

**P-12 (F) Tham số transition** (direction, border width/color, softness, reverse) trong transition_editor + render.

**P-13 (F) Transition video mới** (Iris Round/Box, Slide, Split, Band Wipe, Film Dissolve) — test pixel 0/50/100 %.

**P-14 (G) Test pixel riêng** cho dip_black/white, push, wipe, zoom.

**P-15 (G) Test ngữ nghĩa** Ripple/Rolling/Slip/Slide (vị trí, in_point, độ dài, clip lân cận).

**P-16 Replace Edit + Match Frame.** Đã xong, `p16_test`.

**P-17 Duplicate Sequence** (đã xong, `p17_test`).

**P-18 (G) Export** audio-only/video-only và hủy job có test.

**P-19 QC sau export** (đã xong, `p19_test`, ffprobe + EBU R128).

**P-20 Project packaging** (đã xong, `p20_test`, Collect Files + relink).

**P-21 (G) SRT round-trip test.**

**P-22 (G) Đo hiệu năng** EC rebuild và History với dự án lớn; tối ưu nếu vượt ngưỡng.

**P-23A Trim Mode** đã xong (`p23a_test`). Hai hình, Ripple, Rolling, trim thường, Shift+T.

**P-32 Bàn giao dự án** (`p32_test`). Batch, Retry, proxy, preview, cảnh báo font, QC, Project Manager. Scan tối đa 320 px, âm thanh đo trước mã hóa. ProRes 422 giữ một khoảng liên tục mỗi video phù hợp. Chưa có quản lý màu hay trộn đa kênh.

**P-31 Multi-Camera** (`p31_test`). MC có góc độc lập theo đoạn và một nguồn audio master. Hình xem các góc thu nhỏ cập nhật bất đồng bộ. Chưa có audio follows video hay kiểm tra nhiều camera 4K thật.

**P-30 Workspace và Graphics** (`p30_test`). Workspace đặt tên, phím theo focus, graphic nhiều lớp, nhóm, đoạn văn và Pen. Chưa kiểm tra nhiều màn hình thật. Nhóm phẳng, chưa có keyframe riêng từng lớp.

**P-29 Program và Effects** (`p29_test`). Crop, Corner Pin, Levels RGB, tâm Zoom, Dip to Color, Clock và Radial Wipe, Pen mask, thư mục preset và làm mờ hiệu ứng. Tracking xoay và scale áp cho mask clip có đủ chi tiết, có thể trượt khi bị che.

**P-28 Nest và Audio Clip Mixer** (`p28_test`). Nest mới có audio liên kết, waveform, Mix con. Crossfade có Alignment. Clip Mixer có FX, preset, một send sau fader và một return stereo. Nest cũ dùng đường trộn cũ. Chưa hỗ trợ nhiều bus hay FX trên bus.

**P-27 Clip Marker và Synchronize** (`p27_test`). M, Scene Edit Detection, Synchronize, Merge Clips, Modify và Make Offline. Waveform so 180 giây đầu trên UI thread. Merge là sequence, kênh tối đa stereo. Field dùng nội suy một trường. Chưa kiểm thử footage interlaced thật.

**P-26 Project Panel** đã xong (`p26_test`). Find, Search Bin, tab bin độc lập, Label, clipboard, Automate To Sequence, Remove Unused.

**P-25 Render Preview** đã xong (`p25_test`). Cache phát video, thanh màu, Enter, In/Out, vùng chọn, tiến độ, hủy và xóa.

**P-24 Sequence Settings và Timecode** đã xong (`p24_test`). Start Time, DF/NDF, Timeline và Program đồng bộ, timecode nguồn và xuất cùng rate.

**P-23B Dynamic Trimming** đã xong (`p23b_test`). Xem lặp quanh cut, J/K/L và Slip/Slide bốn hình.
