# AstroCut — Handoff

Đây là trạng thái chính thức thay cho PROJECT_STATUS. Đọc [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) và [ma trận hiện hành](docs/feature-matrix.md) trước khi đề xuất. Kiểm Git trước khi tin tài liệu. Mở [TECHNICAL_MAP.md](TECHNICAL_MAP.md) theo module và [TEST_GUIDE.md](TEST_GUIDE.md) khi test. Theo skill astrocut-workflow và RTK, giữ log và mã thoát. Một phần hoàn tất → commit đúng tác giả → push → báo cáo.

## R6 · Source Monitor

Nếu MP4 không có tag timecode, Source có thể dùng XMP startTimecode hợp lệ khi import. Không tự quét lại project cũ. Link Media cập nhật tag khi đổi giữa nguồn XMP và nguồn có tag. FX-001 hiện 16:20:22:08, bước 5 tới 16:20:22:13 và lùi lại, cùng raster và Program vẫn từ 0. p24 kiểm giới hạn đọc, DF/NDF, tag ưu tiên và relink. Hồi quy R5–R6 đạt 181/181.

## R5 · Effect Controls

Khi có đồ thị mở, trang cuộn giữ đủ chiều cao cho phần điều khiển, kể cả khi có audio liên kết. K5 đạt 54 bố cục, 162 cặp kéo và nhập số ở 100/125/150%. WF-05 khớp 53 khung trước nén khi so hai bản AstroCut cùng font. Qt offscreen tự chọn Arial Bold cho tên Arial Black, đã đối chiếu riêng với style Black trong bộ thử.

## R4 · Program

Chuyển L từ 1× lên 2× tận dụng hàng đợi đủ nhịp khi nguồn và sequence cùng tốc độ 50–60 fps. Tránh công bố hình đến muộn khi tua tiến. Bốn cặp LLKJJK offscreen, master 1080p60 ở +2× từ 7/258 hình sai xuống 0/340. p142 dài đạt 2400/2400. Một số lượt tua ngược chậm hơn, đỉnh bộ nhớ cả phiên đo tăng từ 682 lên 758 MiB khi chuyển sang J. Không suy ra độ trễ màn hình hay loa thật. R5–R6 chưa triển khai.

## R3 · Export Settings

Match hiển thị kích thước hiệu lực sau crop và tốc độ sequence. Khi mở khóa, giữ thông số vừa hiện hoặc phục hồi giá trị tùy chỉnh riêng từng ô. K3 kiểm 60 và 59,94 fps, hai thứ tự bỏ chọn, preset mở lại và 12 file xuất. Hồi quy p33.

## R2 · Export

MP4 H.264 có mix hữu hạn giữ đủ hình trong [In, Out) khi AAC kết thúc giữa frame. G2 kiểm lại bằng decode. CPU và QSV đều đủ 1017 hình ở 16,944783 s và 177 hình ở 1080p60 trong 2,944783 s. Giữ cách dừng cũ cho Optical Flow đổi tốc độ khung hình và codec khác.

## R1 · Timeline · nền 97e0889

Razor và Add Edit tôn trọng khóa từng track sau khi mở rộng liên kết. Chỉ chọn clip khóa thì không tạo Undo. 64 ca tại 60 và 24000/1001, gồm lưu và mở lại, từ 16 lỗi xuống 0. Hồi quy trong o3.

## Effect Controls · nền 38edb4f

Vector Motion đứng đầu, thước tự giãn nhãn, Velocity mặc định hiện độ lớn. Menu chuột phải có Signed Velocity. CPU offscreen 180/181, t7_test trượt tua proxy rồi đạt 3/3 lần chạy riêng. Xem unz/work/ecmotion.

## Phản hồi sau G7 · nền b050115

Đã sửa luồng VO, chỉ báo Recording, nút khóa, tab theo project, nhập bằng nhấp đúp, Timeline gọn, CC, hai thanh dọc và neo zoom. Chữ mới chọn track trống phía trên, tạo Graphic dùng lại trong Project và sửa ở Effect Controls. 181/181 CPU offscreen, giải mã e2e. Xem unz/work/uiVO. VO đã thử nguồn giả, chưa xác nhận trên mic thật. Không mở mic nếu chưa được phép.

## Giai đoạn 7 · nền 2436aef

Voice-over mới ghi WAV từ mẫu Qt gửi, bỏ highpass ngầm. J/L giữ bước qua cut, nạp trước khi lùi và hỗ trợ nghe Mix 5.1. Nest 1:1 dùng lịch đọc clip con. Zoom dùng chung giới hạn. Đã thu hẹp vùng tách tab, thêm gợi ý thả, đổi nút đóng, khối chuyển cảnh và sóng âm.

CPU Qt offscreen, PCM giả, 1080p60. Đúng 1.008 khung tua tiến và 1.264 khung lùi, Nest gốc 360/360, proxy 240/240, phát thường 2.100/2.100. Hồi quy 181/181 và giải mã e2e. Chưa xác minh mic, loa, màn hình thực hoặc khử nhiễu của driver. Xem unz/outputs/AstroCut-Stage7.md và unz/work/stage7. Dừng trong phạm vi đã duyệt.

## Giai đoạn 6 · lõi C++20 · nền 4e608a8

Đã dọn thanh Workspace theo yêu cầu. Home, tab, menu và Export còn nguyên. Tên dự án ở tiêu đề cửa sổ và Project. Tên sequence ở Program và Timeline.

Đợt phát tiến từ c696d02. C++ chọn clip, lấy khung từ hàng đợi, raster mask và ghép matte chuyển cảnh. Windows giữ hạn vẽ từ lúc chờ, chuẩn bị hình trước đồng hồ. Đủ 8.400/8.400 mã sau paint ở 1080p60, đỉnh 25,394 ms, hồi quy 181/181. Đo CPU offscreen với PCM giả. PiP 4K còn ngắt tới 75,69 ms. Xem unz/outputs/AstroCut-Stage6-Forward.md và unz/work/stage6-forward/idle*.

Đã chuyển từng phần phát ngược AVC, trộn âm, Track Matte, mask, Film Dissolve và Adjustment Layer. UI vẫn Python. 3.072 khung lùi khớp, 2.100/2.100 playback, 181/181, e2e. GPU Track Matte tùy chọn vì đọc về chậm. Tắt lõi mới bằng `ASTROCUT_CORE=0`. Xem unz/outputs/AstroCut-Stage6-Report.md và unz/work/stage6. Không mặc định đạt 60 fps cho mọi cảnh.

## Giai đoạn 5 · nền 7afa802 · main riêng tư

Đã duyệt 01, 02, 03, 05, 04, 06, 07, 08 theo thứ tự này. Chốt từng vấn đề. Premiere Pro 2021 (15.4), UI tiếng Anh, báo cáo tiếng Việt. Dữ liệu trong unz/work/stage5.

Đạt tám hạng mục trong phạm vi đã thử. G5-01 Play đã chờ preview 263 → 11 ms. G5-02 đủ 8.400 khung. G5-03 Iris Xe trùng CPU. G5-05 đạt 4.320 khung. G5-04 so 39d9fdf, nhảy thẳng nguội AVC 1080p30 GOP 240 giảm p95 21,80% Full và 20,62% ở 1/2. Đỉnh RAM tăng ~77 MiB. Xem unz/outputs/AstroCut-G5-04-native.md. G5-06 kiểm 41 effect, G5-07 kiểm 105 ca chuyển cảnh. G5-08 opt9, 90 phút 47 giây, 83 lượt dài từ 57,03 fps. QTest.qWait vẫn chậm. Còn khựng ngắn ở 4K. Xem unz/work/stage5-fix.

### Giai đoạn 2–4

Xem unz/outputs/AstroCut-Stabilization-15.4, AstroCut-B3-15.4, AstroCut-Stage3-15.4 và AstroCut-Stage4-Final-15.4. Đã kiểm B1–B5, R1–R6, J/L, Draw Mask và Track Object theo vùng tự khoanh. Hai Timeline theo phiên. Bộ dựng 8 bit/kênh. Không tách nền tự động.

## Quyết định giữ

Dùng chung render.py cho hai đường hình, so cùng kích thước trước encode. Việc dùng chung không đảm bảo trùng ảnh nếu lấy mẫu khác nhau. Giữ lịch sử JSON toàn project và Session.restoring, stem pre-fader, loại fader/pan/automation/mute/solo/Mix khỏi livemix.keys. Giữ reader qua cut liên tục, cache raster LRU, Adaptive Playback, AVC có OpenCV dự phòng (`ASTROCUT_AVC_SEEK=0` cho reader mới). Chỉ cân nhắc GPU khi đo thấy cần, đối chứng ≥4 cặp xen kẽ, laptop dao động.

P-93 từng lệch gói dù YUV trùng. P-179 dùng một luồng x264 đến 76.800 pixel. Chưa biết nguyên nhân trong encoder. Driver Intel từng lỗi scale_d3d11, vpp_qsv. Tránh -ss cho input lavfi và apad sau amix.

Chưa xác minh màn hình, loa, chuột kéo bin/motion path, nhiều màn hình, trình chiếu Qt với GPU, voice-over thật. Không mở mic khi chưa hỏi. Giới hạn cũ gồm SDR trong mẫu P-51, bin chưa khóa, Timecode FX và sóng Bars and Tone. Các ghi chú này không phải danh sách triển khai.
