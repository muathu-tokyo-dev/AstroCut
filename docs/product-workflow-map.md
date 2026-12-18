# AstroCut — Product Workflow Map

Mốc kiểm kê: commit `641ce3e`, working tree sạch (18/12/2026). Trạng thái: ✅ đã xác minh bằng test · 🟢 có mã, chưa có test riêng · 🟡 một phần · 🎭 chỉ có UI/nhãn · ❌ hỏng · ⬜ thiếu · ❓ chưa rõ. Chi tiết bằng chứng: [system-audit.md](system-audit.md).

Luồng chính của người dùng (Premiere-style), từ đầu đến cuối:

| Bước | Module | Người dùng làm | Trạng thái | Ghi chú |
|---|---|---|---|---|
| 1 | A. Home / Project | New/Open/Recent, autosave, Save As | ✅ | Autosave + khôi phục; Project Manager đóng gói, relink (p20), trim và ProRes (p32). |
| 2 | B. Import / Media | Import file/thư mục, kéo thả, proxy, relink offline | ✅ | Metadata/label ✅; Replace Footage 🟢. |
| 3 | C. Project Panel | Bin lồng nhau, List/Icon, sort/filter, rename, kéo vào bin | ✅ | Giai đoạn 5 (ui5). Tab bin, Find, Search Bin động, Label, Copy/Paste, Automate và dọn media (p26). |
| 4 | D. Source Monitor | Mở clip, In/Out, Insert/Overwrite, subclip | ✅ | Match Frame ✅ (F). |
| 5 | E. Sequence | New/Nest/settings, nhiều sequence | ✅ | Duplicate Sequence ✅ (Ctrl+Shift+/). Start Time, DF/NDF, Frames, Feet + Frames (p24). Render Effects In to Out, Render In to Out, Render Selection và xóa preview (p25). |
| 6 | F. Timeline edit | Selection/Razor/Ripple/Rolling/Slip/Slide, snap, link, track target | 🟡 | Ripple/Rolling/Slip/Slide (g1), Replace Edit (p16), Trim Mode hai khung (p23a). Dynamic Trimming và Slip/Slide bốn hình (p23b). |
| 7 | G. Program Monitor | Phát, J/K/L, In/Out sequence, safe margins, chỉnh Motion trên màn hình | ✅ | Đường đi Position ✅ (B3). |
| 8 | H. Effect Controls | Motion/Opacity/Time Remap/Volume/effect, keyframe, đồ thị | ✅ | Stopwatch có xác nhận, chỉnh Value / Velocity, Spatial Position (t2, graph, keynav). |
| 9 | I. Effects / presets | Duyệt cây, tìm, kéo lên clip, preset | 🟡 | Không Favorites/Recently Used (C); 17 effect video (D thiếu một số). |
| 10 | J. Transitions | Cross/Dip/Push/Wipe/Zoom, sửa tại cắt | 🟡 | Ít tham số (F); audio "Constant Power" là fade tuyến tính một phía 🎭 (E). |
| 11 | K. Color (Lumetri) | Basic/Creative/Curves/Wheels/HSL/Vignette, LUT, scopes | 🟡 | Scopes ❓. |
| 12 | L. Audio | Clip gain/volume, Essential Sound, Track FX, Mixer, automation, ghi âm | ✅ | Clip Mixer ⬜; audio effect còn ít (D). |
| 13 | M. Captions / Graphics | Text, caption track, SRT in/out | 🟡 | SRT round-trip ❓. |
| 14 | N. Export | Preset, In/Out range, queue, loudnorm | ✅ | Audio-only/video-only, hủy job (g2), QC sau export (p19). |
| 15 | O. Workspace / settings | Workspace layout, keyboard, preferences | ✅ | — |

## Điểm gãy ưu tiên trên luồng

1. **H (keyframe)** — mất dữ liệu khi tắt stopwatch (P0) → B1.
2. **J (audio)** — nhãn Constant Power sai (P0) → E.
3. **H (đồ thị)** — ✅ Velocity Graph và đường đi Position (B2, B3).
4. **F** — test ngữ nghĩa các công cụ trim; Replace Edit, Match Frame → `p16_test` ✅.

**P-27 Clip Marker và Synchronize** (p27_test). M, Scene Edit Detection, Synchronize, Merge Clips, Modify và Make Offline. Waveform so 180 giây đầu trên UI thread. Merge là sequence, kênh tối đa stereo. Field dùng nội suy một trường. Chưa kiểm thử footage interlaced thật.

**P-28 Nest và Audio Clip Mixer** (p28_test). Nest mới có audio liên kết, waveform, Mix con. Crossfade có Alignment. Clip Mixer có FX, preset, một send sau fader và một return stereo. Nest cũ dùng đường trộn cũ. Chưa hỗ trợ nhiều bus hay FX trên bus.

**P-29 Program và Effects** (p29_test). Crop, Corner Pin, Levels RGB, tâm Zoom, Dip to Color, Clock và Radial Wipe, Pen mask, thư mục preset và làm mờ hiệu ứng. Tracking xoay và scale áp cho mask clip có đủ chi tiết, có thể trượt khi bị che.

**P-30 Workspace và Graphics** (p30_test). Workspace đặt tên, phím theo focus, graphic nhiều lớp, nhóm, đoạn văn và Pen. Chưa kiểm tra nhiều màn hình thật. Nhóm phẳng, chưa có keyframe riêng từng lớp.

**P-31 Multi-Camera** (p31_test). MC có góc độc lập theo đoạn và một nguồn audio master. Hình xem các góc thu nhỏ cập nhật bất đồng bộ. Chưa có audio follows video hay kiểm tra nhiều camera 4K thật.

**P-32 Bàn giao dự án** (p32_test). Batch, Retry, proxy, preview, cảnh báo font, QC, Project Manager. Scan tối đa 320 px, âm thanh đo trước mã hóa. ProRes 422 giữ một khoảng liên tục mỗi video phù hợp. Chưa có quản lý màu hay trộn đa kênh.
