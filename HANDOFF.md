# AstroCut — Handoff

Đây là trạng thái chính thức thay cho PROJECT_STATUS. Đọc [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) và [ma trận hiện hành](docs/feature-matrix.md) trước khi đề xuất. Kiểm Git trước khi tin tài liệu. Mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) theo module và [TEST_GUIDE.md](TEST_GUIDE.md) khi test. Theo skill astrocut-workflow và RTK, giữ log và mã thoát. Một phần hoàn tất → commit đúng tác giả → push → báo cáo.

## Trạng thái kiểm kê ngày 21/12/2026

**Dừng sau Giai đoạn 1.** Chưa có phê duyệt sửa. Đóng băng P-181–200 và đề xuất cũ. Tham chiếu Premiere Pro 2021 (15.4), phương pháp 15.4-v1. Chỉ cập nhật thay đổi. Không có phần trăm tổng.

Mã P-180 `29768a6a2819fbbfc9b88ee9e96643cc48bdaffa`, main riêng tư muathu-tokyo-dev/AstroCut. Python 3.14, PyQt6, OpenCV, numpy, FFmpeg 9.1 (winget, ffmpeg_utils._find). UI tiếng Anh, tên panel tránh thương hiệu, báo cáo tiếng Việt. Lịch sử đầy đủ xem HANDOFF.md tại SHA trên. Hồ sơ máy này trong `unz/outputs/AstroCut-Review-15.4`.

181/181 bài chuẩn qua một lượt full, rc 0, marker đúng, REG_SAME, giải mã độc lập 90 khung H.264 1280×720 và AAC 3 giây. Phép dựng bổ sung riêng đạt khi nguồn và sequence cùng 640×360, trượt so ảnh trước nén khi thu 1280×720 xuống 640×360 (B5).

**Giữ** dựng cơ bản, track liên kết, Keyframes, Nest, đồ họa, phụ đề, âm thanh PCM, lưu/phục hồi, H.264 và QC trong phạm vi đã thử. P-141/143 đã sửa thanh zoom, viền chọn, chia hai Timeline bằng kéo tab, sao chép nhóm A/V (Ctrl chèn), đổi tên ở Project hoặc Sequence. Hàng dưới co còn 32 px. Chia khung chỉ trong phiên. Chặn chuyển nhóm dùng Track Matte Key hoặc thiếu track.

**Năm phát hiện B chờ duyệt**, chưa mở công việc. Dữ liệu CPU Qt offscreen, PCM giả, cùng mã P-180.

- B1. Clip End/Start và trình sửa transition lệch 5/6 ca biên. Có trường hợp mất căn và Reverse. P-161 đã sửa đích thả lên audio liên kết. P-162 từng thiếu mẫu paint Checker Wipe một lần. 35 chuyển cảnh chạy được trên hai nguồn khác nhau. Hai nửa cùng nguồn liên tục có thể giống hình.
- B2. 41 hiệu ứng hình. Exposure → Gaussian Blur → Gamma hụt 162–198/240 ở 960×540. Bản dài P-180 trơn đủ 2.400 mã nhưng gap p95 sau tua 20,337 ms vượt 20 ms. Lượt khác có hụt. Không cam kết 60 fps mọi cảnh.
- B3. Tua trực tiếp master GOP 240 chạy giải mã trên UI. P-180 p95 nguội Full 167,671 ms và 1/2 184,423 ms. Proxy 11,955 và 9,992 ms. Không tráo nguồn.
- B4. Tùy chọn độ sâu, chất lượng và ghép tuyến tính của Sequence chưa điều khiển phép dựng. Export báo 8 bit/kênh.
- B5. Khác raster trước nén 13/13 ở nguồn thu nhỏ, 3/3 clip đơn. Bộ đọc xem 960 px và xuất 672 px trước khi về 640 px. Không kết luận mất lớp.

## Quyết định giữ

Dùng chung render.py cho hai đường hình, so cùng kích thước trước encode. Việc dùng chung không đảm bảo trùng ảnh nếu lấy mẫu khác nhau. Giữ lịch sử JSON toàn project và Session.restoring, stem pre-fader, loại fader/pan/automation/mute/solo/Mix khỏi livemix.keys. Giữ reader qua cut liên tục, cache raster LRU, Adaptive Playback, AVC có OpenCV dự phòng (`ASTROCUT_AVC_SEEK=0` cho reader mới). Chỉ cân nhắc GPU khi đo thấy cần, đối chứng ≥4 cặp xen kẽ, laptop dao động. P-180 đã giảm dựng lại Effect Controls và Info. Không suy từ chi phí Python cũ cho chuỗi FX mới.

P-93 từng lệch gói dù YUV trùng. P-179 dùng một luồng x264 đến 76.800 pixel. Chưa biết nguyên nhân trong encoder. Driver Intel từng lỗi scale_d3d11, vpp_qsv. Tránh -ss cho input lavfi và apad sau amix.

Chưa xác minh màn hình, loa, chuột kéo bin/motion path, nhiều màn hình, thiết bị GPU, voice-over thật. Không mở mic khi chưa hỏi. Giới hạn cũ gồm SDR trong mẫu P-51, bin chưa khóa, Source shuttle nhanh/ngược tắt tiếng, Timecode FX và sóng Bars and Tone. Các ghi chú này không phải danh sách triển khai.
