# AstroCut — Feature Matrix

Mốc: commit `641ce3e`, working tree sạch (18/12/2026). Status theo ký hiệu của [product-workflow-map.md](product-workflow-map.md). Prompt tương ứng ở [prompt-backlog.md](prompt-backlog.md) (mã `P-xx`).

Cập nhật sau kiểm kê: P-01 (B1) ✅ — hover sạch, xác nhận stopwatch, menu Temporal Interpolation (test `t2`). P-02 (B2) ✅ — Velocity Graph chỉnh trực tiếp + Keyframe Velocity (test `t2`). P-03 (B3) ✅ — Spatial Interpolation Linear/Bezier cho Position + motion path trong Program Monitor (test `t2`).

| Module | Feature | Existing Status | Priority | Dependencies | Suggested Prompt |
|---|---|---|---|---|---|
| H | Hover không hiện ô trong Effect Controls | 🟡 (viền `#Value:hover` toàn cục) | P1 | — | P-01 (B1) |
| H | Xác nhận khi tắt stopwatch có key | ❌ (xóa key không hỏi) | P0 | — | P-01 (B1) |
| H | Temporal Interpolation 7 mode, hiển thị rõ | ✅ | P1 | — | P-01 (B1) |
| H | Velocity Graph chỉnh trực tiếp | ✅ | P1 | B1 | P-02 (B2) |
| H | Spatial Interpolation Position + đường đi | ✅ | P1 | B2 | P-03 (B3) |
| H | Copy/Paste keyframe | ✅ | P2 | B1 | P-04 |
| I | Registry effect thống nhất (id, category, params, version) | 🟡 | P1 | — | P-05 (C) |
| I | Favorites / Recently Used / tìm theo tag | ⬜ | P2 | P-05 | P-06 (C) |
| I | Preset effect lưu theo project + import/export | 🟡 (QSettings) | P2 | P-05 | P-07 (C) |
| I | Effect video mới: Flip, Corner Pin, Directional/Radial Blur, Unsharp, Levels, Color/Luma Key | ⬜ | P2 | P-05 | P-08 (D) |
| L | Audio effect mới: Delay, Distortion, Chorus, Stereo Width, Gate, EQ băng | ⬜ | P2 | P-05 | P-09 (D) |
| J | Audio crossfade Constant Power / Gain / Exponential thật | 🎭 | P0 | — | P-10 (E) |
| J | Mô hình transition adapter (id, align, params, version) | ⬜ | P1 | P-10 | P-11 (E) |
| J | Tham số transition (direction, border, softness, color) | 🟡 | P2 | P-11 | P-12 (F) |
| J | Transition video mới (Iris, Slide, Split, Band Wipe…) | ⬜ | P2 | P-11 | P-13 (F) |
| J | Test pixel riêng dip/push/wipe/zoom | 🟢 | P1 | — | P-14 (G) |
| C | Tab bin, Find, Search Bin, Label, Copy/Paste, Automate, Remove Unused | ✅ | P1 | ui5 | P-26 |
| F | Video preview, thanh render, Render In to Out | ✅ | P1 | P-24 | P-25 |
| E | Sequence Settings, Start Time, timecode DF/NDF và media | ✅ | P1 | t4 | P-24 |
| F | Dynamic Trim, Slip/Slide bốn hình | ✅ | P1 | P-23A | P-23B |
| F | Trim Mode hai khung, Rolling và Ripple | ✅ | P1 | P-15 | P-23A |
| F | Test ngữ nghĩa Ripple/Rolling/Slip/Slide | ✅ | P1 | — | P-15 (G) |
| F | Replace Edit, Match Frame | ✅ | P2 | — | P-16 |
| E | Duplicate Sequence | ✅ | P2 | — | P-17 |
| N | Export audio-only / video-only, hủy job có test | ✅ | P1 | — | P-18 (G) |
| N | QC sau export (thời lượng, stream, loudness) | ✅ | P3 | P-18 | P-19 |
| A | Project packaging (Collect Files, Consolidate and Transcode) | ✅ | P3 | — | P-20, P-32 |
| M | SRT round-trip test | ❓ | P2 | — | P-21 (G) |
| G | Hiệu năng EC rebuild / History với dự án lớn | ❓ | P2 | — | P-22 (G) |

**P-27 Clip Marker và Synchronize** (p27_test). M, Scene Edit Detection, Synchronize, Merge Clips, Modify và Make Offline. Waveform so 180 giây đầu trên UI thread. Merge là sequence, kênh tối đa stereo. Field dùng nội suy một trường. Chưa kiểm thử footage interlaced thật.

**P-28 Nest và Audio Clip Mixer** (p28_test). Nest mới có audio liên kết, waveform, Mix con. Crossfade có Alignment. Clip Mixer có FX, preset, một send sau fader và một return stereo. Nest cũ dùng đường trộn cũ. Chưa hỗ trợ nhiều bus hay FX trên bus.

**P-29 Program và Effects** (p29_test). Crop, Corner Pin, Levels RGB, tâm Zoom, Dip to Color, Clock và Radial Wipe, Pen mask, thư mục preset và làm mờ hiệu ứng. Tracking xoay và scale áp cho mask clip có đủ chi tiết, có thể trượt khi bị che.

**P-30 Workspace và Graphics** (p30_test). Workspace đặt tên, phím theo focus, graphic nhiều lớp, nhóm, đoạn văn và Pen. Chưa kiểm tra nhiều màn hình thật. Nhóm phẳng, chưa có keyframe riêng từng lớp.

**P-31 Multi-Camera** (p31_test). MC có góc độc lập theo đoạn và một nguồn audio master. Hình xem các góc thu nhỏ cập nhật bất đồng bộ. Chưa có audio follows video hay kiểm tra nhiều camera 4K thật.

**P-32 Bàn giao dự án** (p32_test). Batch, Retry, proxy, preview, cảnh báo font, QC, Project Manager. Scan tối đa 320 px, âm thanh đo trước mã hóa. ProRes 422 giữ một khoảng liên tục mỗi video phù hợp. Chưa có quản lý màu hay trộn đa kênh.
