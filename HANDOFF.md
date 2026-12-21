# AstroCut — Handoff

Đây là trạng thái chính thức thay cho PROJECT_STATUS. Đọc [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) và [ma trận hiện hành](docs/feature-matrix.md) trước khi đề xuất. Kiểm Git trước khi tin tài liệu. Mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) theo module và [TEST_GUIDE.md](TEST_GUIDE.md) khi test. Theo skill astrocut-workflow và RTK, giữ log và mã thoát. Một phần hoàn tất → commit đúng tác giả → push → báo cáo.

## Trạng thái Stabilization ngày 21/12/2026

**Giai đoạn 2.** Chủ dự án đã duyệt đúng B1, B5, B2, B3, B4. Không mở rộng phạm vi. Đóng băng P-181–200 và đề xuất cũ. Tham chiếu Premiere Pro 2021 (15.4), phương pháp 15.4-v1. Chỉ cập nhật thay đổi. Không có phần trăm tổng.

Đối chứng P-180 `29768a6a2819fbbfc9b88ee9e96643cc48bdaffa`, main riêng tư muathu-tokyo-dev/AstroCut. Python 3.14, PyQt6, OpenCV, numpy, FFmpeg 9.1 (winget, ffmpeg_utils._find). UI tiếng Anh, tên panel tránh thương hiệu, báo cáo tiếng Việt. Lịch sử đầy đủ xem HANDOFF.md tại SHA trên. Hồ sơ cũ trong `unz/outputs/AstroCut-Review-15.4`, đợt này trong `unz/outputs/AstroCut-Stabilization-15.4`.

Bản tích hợp qua 181/181 bài chuẩn, REG_SAME, giải mã 90 khung H.264 và AAC 3 giây. Phép dựng 7 clip đã kiểm lại. Gốc đánh giá trước sửa là d9102fb. Trạng thái mới thuộc commit Stabilization, xem lịch sử Git của file này.

**Giữ** dựng cơ bản, track liên kết, Keyframes, Nest, đồ họa, phụ đề, âm thanh PCM, lưu/phục hồi, H.264 và QC trong phạm vi đã thử. P-141/143 đã sửa thanh zoom, viền chọn, chia hai Timeline bằng kéo tab, sao chép nhóm A/V (Ctrl chèn), đổi tên ở Project hoặc Sequence. Hàng dưới co còn 32 px. Chia khung chỉ trong phiên. Chặn chuyển nhóm dùng Track Matte Key hoặc thiếu track.

**Kết quả Giai đoạn 2** trên CPU Qt offscreen và PCM giả. B1, B5, B2, B4 đã đóng trong phạm vi thử. B3 còn thiếu đích thời gian. Không tự thêm giai đoạn.

- B1. 6/6 ca đồng nhất thời lượng giữa hai ô và trình sửa, đổi loại giữ căn và Reverse. Dùng khung nguyên tối thiểu 1. Một frame có thể không có hình pha. Giữ đích thả liên kết P-161 và 35 loại. Hai nửa liên tục có thể giống hình.
- B5. HD 1280×720 → 640×360 khớp trước nén 13/13 khung kết hợp và 3/3 clip đơn. Cùng cỡ khớp 13/13. Không ngoại suy 4K.
- B2. 41 hiệu ứng hình. Exposure → Gaussian Blur → Gamma từ thiếu 162–198/240 đến 0/240 cả hai lượt. 6 cửa sổ ngắn và 5 dài đạt ngưỡng. Dài đúng 2.399/2.400, hụt 1 proxy. Chưa đo thiết bị thật.
- B3. Tua trực tiếp lớp AVC đơn qua bộ hẹn giờ không giải mã nguội trên UI trong các phép đo. Tất cả mẫu đúng nguồn và raster. Đổi đích, Undo, đổi sequence đều loại ảnh cũ. 4 cặp trước khi giới hạn kích hoạt thấy p95 nguội **tăng** 13,98% Full, 5,31% ở 1/2 so với A. Tua lặp ấm giảm. Không coi đã đạt giảm 10%, không đổi ngưỡng, không tự chạy thêm vòng. Giữ lịch sử số đo P-180 tại d9102fb.
- B4. Sequence khóa ba tùy chọn chưa hỗ trợ và giữ giá trị cũ. Bộ dựng 8 bit/kênh.

## Quyết định giữ

Dùng chung render.py cho hai đường hình, so cùng kích thước trước encode. Việc dùng chung không đảm bảo trùng ảnh nếu lấy mẫu khác nhau. Giữ lịch sử JSON toàn project và Session.restoring, stem pre-fader, loại fader/pan/automation/mute/solo/Mix khỏi livemix.keys. Giữ reader qua cut liên tục, cache raster LRU, Adaptive Playback, AVC có OpenCV dự phòng (`ASTROCUT_AVC_SEEK=0` cho reader mới). Chỉ cân nhắc GPU khi đo thấy cần, đối chứng ≥4 cặp xen kẽ, laptop dao động. P-180 đã giảm dựng lại Effect Controls và Info. Không suy từ chi phí Python cũ cho chuỗi FX mới.

P-93 từng lệch gói dù YUV trùng. P-179 dùng một luồng x264 đến 76.800 pixel. Chưa biết nguyên nhân trong encoder. Driver Intel từng lỗi scale_d3d11, vpp_qsv. Tránh -ss cho input lavfi và apad sau amix.

Chưa xác minh màn hình, loa, chuột kéo bin/motion path, nhiều màn hình, thiết bị GPU, voice-over thật. Không mở mic khi chưa hỏi. Giới hạn cũ gồm SDR trong mẫu P-51, bin chưa khóa, Source shuttle nhanh/ngược tắt tiếng, Timecode FX và sóng Bars and Tone. Các ghi chú này không phải danh sách triển khai.
