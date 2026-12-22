# AstroCut — Handoff

Đây là trạng thái chính thức thay cho PROJECT_STATUS. Đọc [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) và [ma trận hiện hành](docs/feature-matrix.md) trước khi đề xuất. Kiểm Git trước khi tin tài liệu. Mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) theo module và [TEST_GUIDE.md](TEST_GUIDE.md) khi test. Theo skill astrocut-workflow và RTK, giữ log và mã thoát. Một phần hoàn tất → commit đúng tác giả → push → báo cáo.

## Giai đoạn 5 · nền 7afa802 · main riêng tư

Đã duyệt 01, 02, 03, 05, 04, 06, 07, 08 theo thứ tự này. Chốt từng vấn đề. Premiere Pro 2021 (15.4), UI tiếng Anh, báo cáo tiếng Việt. Dữ liệu trong unz/work/stage5.

- G5-01 đạt bốn cặp startCheck. 270 clip 1080p60, CPU offscreen, PCM giả. Chuẩn bị stem ngắn trong lúc mở. Play khi đã chờ preview 263 → 11 ms trung vị. Play ngay sau mở 139–163 ms trong 8 ca, chưa tính 325–416 ms mở và bố trí UI. Cache ấm một lớp 16,8 ms, nhiều lớp 28,95 ms. 0 hụt 30 khung đầu, 181/181, REG_SAME, e2e 90 + AAC.
- G5-02 đạt bốn cặp priorityP so với f2c152d. Tách các dải vẽ Timeline khỏi lúc trình bày Program, ưu tiên luồng gọi trong một nhịp trên Windows. Đủ 8.400 khung, p95 cao nhất 19,49 ms, đỉnh 28,13 ms, lệch PCM giả p95 tối đa 6,02 ms. 181/181 và e2e. Tiếp G5-03.

### Giai đoạn 4

Xem unz/outputs/AstroCut-Stage4-Final-15.4. H.264 ưu tiên CPU, có Prefer GPU for H.264 Playback. Iris Xe D3D11VA nhanh hơn với HEVC 4K và chậm hơn với AVC. 41 FX và 35 chuyển cảnh qua ca thử. 6 tổ hợp FX hụt 1/2.880, mask động lệch PCM p95 18,27 ms. Phiên hơn 60 phút sau lượt ngắt bởi Modern Standby, giải mã 54.000 khung + AAC.

### Sau R6 · năm phản ánh

J/L 1–2–3–4–8×, stereo và giữ pitch mặc định. Zoom ± neo 1/3 vùng clip. Giữ hình chờ decoder, vẫn hiện khoảng trống. Draw Mask và Track Object theo vùng tự khoanh trên Opacity hoặc effect. Không tách nền tự động. Trước G4, p95 lùi 1×/2× từ 180/248 xuống 28/29 ms. Đầu lùi 1× từ 226 lên 476 ms. 4× vẫn có nhịp 97 ms. Xem unz/outputs/AstroCut-Stage4-15.4.

### Giai đoạn 3 · R1–R6

Xem `unz/outputs/AstroCut-Stage3-15.4`. Giữ Clip Mixer qua cut, Q/W có liên kết và khóa, Slip/Slide qua LatestSeek, Paste Attributes phân loại A/V. Phiên 45 phút, từng quá hạn Play một lần chưa rõ nguyên nhân. Sau sửa xuất giới hạn reader, quan sát tối đa 3 tiến trình FFmpeg con thay vì 65. Kiểm Full 100% HD, 21 ảnh trước nén khớp, 4 cấu hình PCM. Giữ giới hạn FX, expander, SDR 8 bit.

P-141/143 giữ thanh zoom, viền chọn, chia hai Timeline theo phiên, sao chép nhóm A/V, đổi tên ở Project hoặc Sequence. Hàng đáy co còn 32 px.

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
