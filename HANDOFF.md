# AstroCut — Handoff

Đây là trạng thái chính thức thay cho PROJECT_STATUS. Đọc [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) và [ma trận hiện hành](docs/feature-matrix.md) trước khi đề xuất. Kiểm Git trước khi tin tài liệu. Mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) theo module và [TEST_GUIDE.md](TEST_GUIDE.md) khi test. Theo skill astrocut-workflow và RTK, giữ log và mã thoát. Một phần hoàn tất → commit đúng tác giả → push → báo cáo.

## Giai đoạn 5 · nền 7afa802 · main riêng tư

Đã duyệt 01, 02, 03, 05, 04, 06, 07, 08 theo thứ tự này. Chốt từng vấn đề. Premiere Pro 2021 (15.4), UI tiếng Anh, báo cáo tiếng Việt. Dữ liệu trong unz/work/stage5.

- G5-01 đạt bốn cặp startCheck. 270 clip 1080p60, CPU offscreen, PCM giả. Chuẩn bị stem ngắn trong lúc mở. Play khi đã chờ preview 263 → 11 ms trung vị. Play ngay sau mở 139–163 ms trong 8 ca, chưa tính 325–416 ms mở và bố trí UI. Cache ấm một lớp 16,8 ms, nhiều lớp 28,95 ms. 0 hụt 30 khung đầu, 181/181, REG_SAME, e2e 90 + AAC.
- G5-02 đạt bốn cặp priorityP so với f2c152d. Tách các dải vẽ Timeline khỏi lúc trình bày Program, ưu tiên luồng gọi trong một nhịp trên Windows. Đủ 8.400 khung, p95 cao nhất 19,49 ms, đỉnh 28,13 ms, lệch PCM giả p95 tối đa 6,02 ms. 181/181 và e2e.
- G5-03 D3D11VA dùng hai luồng lọc. Tắt GPU trả AVC về đường CPU khởi phát nhanh. gpuAB trên Iris Xe, 4.320 khung trùng CPU. 181/181.
- G5-05 9 tổ hợp, 18 đoạn, 4.320/4.320 khung. P95 tối đa 19,81 ms, lệch PCM giả p95 ≤10,67 ms. 181/181.
- G5-04 đạt. So 39d9fdf, nhảy thẳng nguội AVC 1080p30 GOP 240 giảm p95 21,80% Full và 20,62% ở 1/2. Kéo–thả giữ kết quả. Đúng 4.800/4.800, 181/181. RAM đỉnh tăng ~77 MiB. Xem unz/outputs/AstroCut-G5-04-native.md.
- G5-06 41 hiệu ứng, 123 cặp ảnh trùng. Dán giữ khóa track và bỏ phân tích chống rung khác nguồn hoặc khoảng cắt. 181/181.
- G5-07 Một khung dùng tiến trình 50%. 105/105 ca, 630 ảnh khi phát khớp Export. 181/181.
- G5-08 opt9 đạt ổn định với vòng lặp Qt. 90 phút 47 giây, 552 clip, 83 lượt dài từ 57,03 fps. QTest.qWait vẫn chậm. Còn khựng ngắn ở 4K. Xuất trùng SHA-256, full9 181/181. Xem unz/work/stage5-fix.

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
