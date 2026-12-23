# AstroCut — Handoff

Đây là trạng thái chính thức thay cho PROJECT_STATUS. Đọc [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) và [ma trận hiện hành](docs/feature-matrix.md) trước khi đề xuất. Kiểm Git trước khi tin tài liệu. Mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) theo module và [TEST_GUIDE.md](TEST_GUIDE.md) khi test. Theo skill astrocut-workflow và RTK, giữ log và mã thoát. Một phần hoàn tất → commit đúng tác giả → push → báo cáo.

## Giai đoạn 6 · lõi C++20 · nền 4e608a8

Đã dọn thanh Workspace theo yêu cầu. Home, tab, menu và Export còn nguyên. Tên dự án ở tiêu đề cửa sổ và Project. Tên sequence ở Program và Timeline.

Đợt phát tiến từ c696d02. C++ chọn clip, lấy khung từ hàng đợi, raster mask và ghép matte chuyển cảnh. Windows giữ hạn vẽ từ lúc chờ, chuẩn bị hình trước đồng hồ. Đủ 8.400/8.400 mã sau paint ở 1080p60, đỉnh 25,394 ms, hồi quy 181/181. Đo CPU offscreen với PCM giả. PiP 4K còn ngắt tới 75,69 ms. Xem unz/outputs/AstroCut-Stage6-Forward.md và unz/work/stage6-forward/idle*.

Đã chuyển từng phần phát ngược AVC, trộn âm, Track Matte, mask, Film Dissolve và Adjustment Layer. UI vẫn Python. 3.072 khung lùi khớp, 2.100/2.100 playback, 181/181, e2e. GPU Track Matte tùy chọn vì đọc về chậm. Tắt lõi mới bằng `ASTROCUT_CORE=0`. Xem unz/outputs/AstroCut-Stage6-Report.md và unz/work/stage6. Không mặc định đạt 60 fps cho mọi cảnh.

## Giai đoạn 5 · nền 7afa802 · main riêng tư

Đã duyệt 01, 02, 03, 05, 04, 06, 07, 08 theo thứ tự này. Chốt từng vấn đề. Premiere Pro 2021 (15.4), UI tiếng Anh, báo cáo tiếng Việt. Dữ liệu trong unz/work/stage5.

Đạt tám hạng mục trong phạm vi đã thử. G5-01 Play đã chờ preview 263 → 11 ms. G5-02 đủ 8.400 khung. G5-03 Iris Xe trùng CPU. G5-05 đạt 4.320 khung. G5-04 so 39d9fdf, nhảy thẳng nguội AVC 1080p30 GOP 240 giảm p95 21,80% Full và 20,62% ở 1/2. Đỉnh RAM tăng ~77 MiB. Xem unz/outputs/AstroCut-G5-04-native.md. G5-06 kiểm 41 effect, G5-07 kiểm 105 ca chuyển cảnh. G5-08 opt9, 90 phút 47 giây, 83 lượt dài từ 57,03 fps. QTest.qWait vẫn chậm. Còn khựng ngắn ở 4K. Xem unz/work/stage5-fix.

### Giai đoạn 4

Xem unz/outputs/AstroCut-Stage4-Final-15.4. 60 phút Qt offscreen, 54.000 khung + AAC. G5 thay số liệu hiệu năng.

### Giai đoạn 3 và sau R6

Xem unz/outputs/AstroCut-Stage3-15.4 và AstroCut-Stage4-15.4. Clip Mixer qua cut, Q/W, Slip/Slide, Paste Attributes, giới hạn reader xuất. J/L, zoom neo 1/3, giữ hình chờ decoder, Draw Mask và Track Object theo vùng tự khoanh. Hai Timeline theo phiên. Không tách nền tự động.

**Kết quả Giai đoạn 2** trên CPU Qt offscreen và PCM giả. Đã đóng B1–B5. Xem `unz/outputs/AstroCut-Stabilization-15.4` và `unz/outputs/AstroCut-B3-15.4`.

- B1. Giữ chuẩn khung nguyên và liên kết cho 35 chuyển cảnh.
- B5. So preview và export trước nén trong mẫu HD, chưa ngoại suy 4K.
- B2. 41 hiệu ứng. Đạt 11 cửa sổ, lượt dài 2.399/2.400, hụt 1 proxy.
- B3. So với 6d67591, trung vị bốn tỷ lệ p95 nguội đến hết paint giảm 17,10% Full và 11,75% ở 1/2. 1080p30 GOP 240, CPU, Qt offscreen, cache reader nguội. Tua lặp proxy tăng 2,35% và 4,22%. 3.840/3.840 ảnh khớp mã, nguồn và SHA-256. Đọc nguội trên worker, đổi đích, Undo và đổi sequence loại ảnh cũ. Chưa ngoại suy thiết bị thật.
- B4. Sequence khóa ba tùy chọn chưa hỗ trợ và giữ giá trị cũ. Bộ dựng 8 bit/kênh.

## Quyết định giữ

Dùng chung render.py cho hai đường hình, so cùng kích thước trước encode. Việc dùng chung không đảm bảo trùng ảnh nếu lấy mẫu khác nhau. Giữ lịch sử JSON toàn project và Session.restoring, stem pre-fader, loại fader/pan/automation/mute/solo/Mix khỏi livemix.keys. Giữ reader qua cut liên tục, cache raster LRU, Adaptive Playback, AVC có OpenCV dự phòng (`ASTROCUT_AVC_SEEK=0` cho reader mới). Chỉ cân nhắc GPU khi đo thấy cần, đối chứng ≥4 cặp xen kẽ, laptop dao động.

P-93 từng lệch gói dù YUV trùng. P-179 dùng một luồng x264 đến 76.800 pixel. Chưa biết nguyên nhân trong encoder. Driver Intel từng lỗi scale_d3d11, vpp_qsv. Tránh -ss cho input lavfi và apad sau amix.

Chưa xác minh màn hình, loa, chuột kéo bin/motion path, nhiều màn hình, trình chiếu Qt với GPU, voice-over thật. Không mở mic khi chưa hỏi. Giới hạn cũ gồm SDR trong mẫu P-51, bin chưa khóa, Timecode FX và sóng Bars and Tone. Các ghi chú này không phải danh sách triển khai.
