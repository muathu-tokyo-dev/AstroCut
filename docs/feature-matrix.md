# Kiểm kê chính thức · Premiere Pro 2021 (15.4) · 15.4-v1

**Đọc cùng [AGENTS.md](../AGENTS.md) và [HANDOFF.md](../HANDOFF.md).** Bản kiểm P-180 `29768a6a2819fbbfc9b88ee9e96643cc48bdaffa`. 28 nhóm cố định theo yêu cầu. Các dòng phụ tách biến thể, giới hạn và phần chưa thử. Không cộng dòng con vào dòng chính. Mỗi trạng thái chỉ áp dụng cho **thao tác và điều kiện nêu trong dòng**. Không xác nhận tương đương nguyên panel hoặc mọi tổ hợp.

## Mốc và phương pháp

Mốc tháng 7 dựa trên [thông báo 15.4](https://community.adobe.com/questions-729/welcome-to-premiere-pro-15-4-1381017) và [Adobe ngày 20/07/2021 về phụ đề](https://blog.adobe.com/en/publish/2021/07/20/speech-to-text-available-now-in-premiere-pro). Dùng [giáo trình Adobe Press bản 2021](https://www.pearson.com/en-us/subject-catalog/p/adobe-premiere-pro-classroom-in-a-book-2021-release/P200000007387) và [mục lục chi tiết](https://www.pearson.de/media/muster/toc/toc_9780137280759.pdf) làm khung hành vi. Chương 1–6, 8 và 17 cho giao diện, media, dựng và quản lý, chương 7 cho chuyển cảnh, 9–15 cho chuyển động, âm, hiệu ứng, màu và chữ, 16 cho xuất. Đối chiếu thêm tài liệu trước mốc về [proxy](https://blog.adobe.com/en/publish/2016/06/24/taking-advantage-of-new-proxy-workflows-in-premiere-pro-cc), [phát H.264 trên Windows](https://blog.adobe.com/en/publish/2020/07/21/july-2020-adobe-video-audio-performance-report) và [Auto Reframe](https://blog.adobe.com/en/publish/2019/11/04/faster-smarter-more-creative). Không chạy Premiere song song. Cột kỳ vọng nêu mục đích thao tác tham chiếu và điều kiện nghiệm thu nội bộ. Không quy các ngưỡng, phím hay bố trí riêng của AstroCut cho Adobe.

| Trục độc lập | Ghi nhận và quy tắc giữ cố định |
|---|---|
| Feature Coverage | Có đường thao tác và xử lý tương ứng nào trong 28 nhóm, thiếu hay chỉ có tên. Ghi cả phần ngoài phạm vi. Có mặt không đồng nghĩa hoàn chỉnh. |
| Functional Completeness | So kết quả với hành vi kỳ vọng của từng dòng, kể cả phối hợp, lưu/mở, undo, xem/xuất nếu liên quan. Đòi bằng chứng thao tác hoặc đầu ra ngoài đăng ký và unit test. |
| Stability & Reliability | Ghi lỗi, mất dữ liệu, sai hình/tiếng, khả năng phục hồi, kết quả hồi quy kèm điều kiện. Đạt một lượt không chứng minh ổn định dài hạn. |
| Real-world Usability | Luồng 19 bước từ tạo dự án đến giải mã. Tách UI, gọi API, quan sát thiết bị thật. Ghi độ trễ và ảnh hưởng thực. Không suy trải nghiệm từ thời gian hàm riêng. |

Không tính điểm tổng, không có mẫu số toàn bộ Premiere hoặc trọng số đã kiểm định. Không gán điểm cho mục chưa thử. Cập nhật theo thay đổi có SHA, phép thử, môi trường và lý do. Giữ kết quả đã nghiệm thu trừ bằng chứng regression hoặc đánh giá trước sai. Nếu đổi phương pháp phải lưu phiên bản, tính lại mốc cũ khi có dữ liệu tương ứng, công khai tiêu chí, mẫu số, trọng số, công thức, điểm phần và xử lý chưa thử trước mọi điểm số.

**VERIFIED** đạt ca ghi rõ. **PARTIAL** có giới hạn quan trọng xác định được. **BROKEN** sai đã tái hiện. **PLACEHOLDER** có điều khiển nhưng chưa có xử lý tương ứng. **UNVERIFIED** thiếu bằng chứng. **MISSING** không tìm thấy hành vi tương ứng mốc 15.4 sau khi kiểm tra. **OUT OF SCOPE** ngoài chuẩn. Không tự mở việc từ nhãn.

## Chứng cứ

Tại d9102fb, 181/181 bài chuẩn qua một lượt full, rc 0, marker đúng, REG_SAME, giải mã độc lập 90 khung H.264 1280×720 và AAC 3 giây. Phép dựng bổ sung riêng đạt khi nguồn và sequence cùng 640×360, trượt so ảnh trước nén khi thu 1280×720 xuống 640×360 (B5).

Mỗi mã test tương ứng `tests/manual/<mã>_test.py`, trừ `interact.py` và `e2e.py`. Xem đầu ra trong `full/out/run_<tên script>.log` trong gói chứng cứ, kèm `full/result.txt`, `audit.txt` và mã thoát. Đường mã dưới đây tính từ `editor/`. Tham chiếu bổ sung trong gói gồm `baseline/metrics.json` với frames, cold, edge, grid, `baseline/compare.json`, `flow/out/observed.json` cho settings, `flow/out/ui.json` cho ui, `candidates.csv` và kiểm mã cho code, `environment.json` cho env. flow là ca nguồn cùng cỡ, prior/flow2 là ca thu nhỏ, control là phép tách clip, scope theo chỉ thị chủ dự án. Đây là mốc trước thay đổi. Kết quả Giai đoạn 2 bên dưới thay thế nhận định cũ ở các dòng có bằng chứng mới. Bảng bảo vệ chính xác những ca đã qua.


### Cập nhật Stabilization sau d9102fb

Phạm vi chủ dự án đã duyệt theo thứ tự B1 → B5 → B2 → B3 → B4. Giữ phương pháp 15.4-v1. Bản tích hợp qua 181/181 bài chuẩn, REG_SAME, giải mã 90 khung H.264 và AAC 3 giây. Xem kết quả mới ở gói AstroCut-Stabilization-15.4, file paired.json, các lượt b1, b5, b2c, cuts, b3first, selected, stale, final85 và full2. Lượt full đầu có hai lỗi đã sửa. Các đường dẫn mã sau cập nhật trỏ tới bản sửa, mã mốc cũ và nhận định trước thay đổi còn nguyên tại d9102fb. Tại 6d67591, B3 còn thiếu tốc độ. Đợt tiếp theo chỉ xử lý B3, hoàn tất trên mẫu quy định. Xem gói AstroCut-B3-15.4, fourth/ratios.json và check.py. Lượt đối chứng mới dùng 6d67591 làm A, không thay số liệu cũ.

### Dựng, hình xem và cache

| Phạm vi | Trạng thái | Thao tác AstroCut | Kỳ vọng | Thực tế | Ảnh hưởng | Mã và bằng chứng |
|---|---|---|---|---|---|---|
| 1. Workspace & UI | **VERIFIED** | Window → Workspace, Editing / Graphics → kéo vạch ngang | Đổi bố cục, co đáy và kéo lên lại | Hai vùng đáy co tới 32 px rồi khôi phục trong Qt. Dock tách màn hình thật chưa thử. | Dành chỗ cho Program mà vẫn lấy lại Timeline. | `mainwindow.py:395 set_workspace`, `panel_chrome.py` · p95 p100 n5 |
| 2. Project Management | **VERIFIED** | File → New Project, Project Manager | Tạo, gom đúng media phụ thuộc, chuyển gói và mở | Gói mẫu có nest, LUT và proxy. Thử trùng tên, thiếu tệp và kiểm lại gói P-84 trên bản sao. | Chuyển dự án mẫu được, không chứng nhận mọi ổ mạng. | `mainwindow.py:1390 new_project`, `packaging.py:310 verify`, `panels/project_manager.py` · p20 p48 p56 p100 |
| 3. Media Import & Organization | **VERIFIED** | File → Import Media, Project → New Bin, Find, Link Media | Nhận file, tìm trong bin, báo offline và nối lại | Đã thử đường dẫn Việt, bin lồng, tìm, trùng tên và thay nguồn. Chưa kiểm mọi codec. | Dùng được với các mẫu MP4, WAV và ảnh đã thử. | `session.py:1109 import_files`, `panels/project_panel.py:847 ProjectPanel`, `session.py:242 relink` · e2e ui5 p26 p46 p98 |
| 4. Source Monitor | **VERIFIED** | Project → mở clip → Source → I/O → Insert, F để Match Frame | Đúng điểm vào/ra, khớp frame nguồn và focus | Đã thử chèn, kéo riêng hình/tiếng, Step và Match Frame kể cả reverse. p65 kiểm PCM stereo 2/3/4× và cao độ bằng FFmpeg, chưa nghe loa thật. | Chọn đoạn thô trước khi đưa xuống Timeline. | `panels/monitors.py:306 SourceMonitor`, `mainwindow.py:1999 _source_insert`, `mainwindow.py:1489 match_frame` · interact m1 p16 p96 p37 |
| 5. Program Monitor · bước hình và hiển thị | **VERIFIED** | Program → Fit, Playback / Paused Resolution, Step | Khung tĩnh đúng vị trí, đổi độ phân giải và bước hình | Bước hình và độ phân giải đúng trên mẫu. 13 hình giữ nguyên khi mở lại. Fit ở Full vẫn có trần cạnh dài 960 khi phát, 1280 khi dừng ở chế độ thường. Xem B5 riêng. Full 100% khớp khung trước nén ở HD, kể cả video lồng H.264 trong mẫu. p130, t6, r46. | Xem bố cục được. Không dùng Fit để kết luận chi tiết từng pixel 4K. | `mainwindow.py:2928 _render_program`, `panels/monitors.py:1604 ProgramMonitor` · p36 p96 p110 p161 @flow |
| 6. Timeline | **VERIFIED** | Timeline → hai tay nắm, kéo thân, quét vùng, kéo tab ra mép | Pan/zoom, chỉ viền xanh, tab di chuyển, chia và chuyển clip A/V | Đã thử timeline 930,4 s, 4 hướng, copy/insert, khóa và undo. m3 và p141 kiểm zoom theo playhead, giữ Fit và kéo vùng. Lưu nội dung, mở lại một nhóm tab theo thiết kế. | Giữ cách dựng hai sequence và thu phóng hiện tại. | `timeline.py:2985 ZoomScrollBar`, `timeline.py:266 TimelineCanvas`, `sequence_panes.py:76 SequencePanes`, `session.py:1622 transfer_clips` · p141 p143 p97 |
| 7. Editing Tools | **VERIFIED** | Timeline → Razor, Q/W, Shift+T, Slip/Slide, Lift/Extract | Cắt ghép, di chuyển và trim chính xác theo frame, tôn trọng liên kết và khóa | Thử trim hai phía, ripple/roll, thao tác con trỏ, J/L và hoàn tác ở tốc độ đã thử. Q/W giữ biên gần nhất qua nhạc nền, một khung và liên kết. Slip p95 259,2 → 23,6 ms trên 270 clip. n7, p23b, pointer. | Giữ chỉnh sửa trực tiếp trên track. | `session.py:1420 razor`, `session.py:1463 ripple_trim`, `timeline.py:2032 _do_move`, `panels/trim_monitor.py` · n7 p23a p23b p37 p76 p97 |
| 8. Sequence & Nesting | **VERIFIED** | File → New → Sequence, Clip → Nest, Duplicate | Tạo, lồng, nhân bản, cập nhật hình và tiếng con | Nest nhiều tầng, sửa nguồn, bản sao và mở lại đã thử. Chuyển nhóm không đủ track hoặc có Track Matte bị chặn có chủ ý. | Dùng lại đoạn dựng, tránh dán thiếu lớp. | `session.py:563 new_sequence`, `session.py:2166 nest_selected`, `model.py:1521 nest_project` · s2 p17 p42 p69 p143 |
| 9. Playback & Scrubbing | **VERIFIED** | Program → Play 1×, đổi playhead trực tiếp khi dừng | Đúng hình, theo nhịp mục tiêu và không chặn thao tác lâu | B2 đạt 11 cửa sổ 60 fps đã thử. p88 và p141 kiểm giữ hình khi chậm khung đầu, khoảng trống thật và đọc lùi. J/L 2/3/4× có PCM stereo trong p65. Chưa bảo đảm nhịp đều ở tốc độ cao. B3 giảm p95 tua nguội master 17,10% Full và 11,75% ở 1/2 so 6d67591 theo trung vị 4 cặp. Đúng mã, nguồn và raster 3.840/3.840. Đổi đích, Undo, đổi sequence loại ảnh cũ. R1 1080p60 qua 10 đoạn. Lượt cuối hụt 3/2.100, lượt tích hợp trước hụt 29. Đều đúng mã hình và nguồn, chưa bảo đảm mọi cửa sổ. play_edit, transport. G4 đối chứng fd010f1, bốn cặp, hụt 138 → 4 trên 8.400 khung, 0 sai mã. Play đầu trung vị 3.325 → 311 ms. P95 chung 19,86 ms nhưng 11/40 đoạn vượt 20 ms. G5-01, startCheck bốn cặp, Play ngay sau mở 139–163 ms. Không hụt 30 khung đầu. Có khoảng 39,6 ms trong khi phát. G5-02 priorityP, 4 cặp với f2c152d. 8.399 → 8.400/8.400, không sai nguồn. Cả 40 cửa sổ đạt p95 ≤20 ms, đỉnh 48,71 → 28,13 ms, lệch PCM giả p95 ≤6,02 ms. G5-08 opt9, alarmAB đủ 8.400 khung. liveFinal trung vị 59,36 fps, thấp nhất 57,03 trên lượt dài. Còn khựng ngắn và sụt ở 4K. longFinal dùng QTest.qWait chỉ 51,04 fps. G5-04 seekP so ceb5cbd. 392 → 0 tác vụ hủy trùng trên 480 lần thả master nguội. P95 từ yêu cầu tới paint giảm 23,00% Full và 28,94% 1/2. Nhảy trực tiếp còn khoảng 200 ms, không đạt mức giảm 20% nếu không kéo. Phát ngược 1× và 2× p95 19,31 và 19,54 ms, 2–4× có PCM, không khung đen trên mẫu. | Đạt với AVC một lớp 1080p30 GOP 240 và Qt offscreen. Tua lặp proxy tăng 2,35% và 4,22%. Không suy rộng ra nhiều lớp hoặc máy khác. | `mainwindow.py _render_program`, `monitor_seek.py LatestSeek`, `avc_seek.py AvcSeek`, `effects.py _tone` · p85 p130 p133 p142 p151 staleF b2c cuts fourth/ratios.json |
| 10. Proxy & Cache | **VERIFIED** | Program → Proxy, Sequence → Render In to Out, File → Media Cache and Proxies | Đổi đúng bản, vô hiệu hóa cache cũ, bảo toàn khi xuất | Bit proxy, LUT đổi, cache hỏng, quay lại và lặp hình đã thử. Tốc độ tua master xét riêng. | Có thể dựng nhẹ và trở lại gốc trong các trường hợp thử. | `seekproxy.py`, `preview.py:200 PreviewCache`, `export_previews.py` · p53 p58 p74 p151 t7 |

### Hiệu ứng và âm thanh

| Phạm vi | Trạng thái | Thao tác AstroCut | Kỳ vọng | Thực tế | Ảnh hưởng | Mã và bằng chứng |
|---|---|---|---|---|---|---|
| 11. Effect Controls | **VERIFIED** | Effects → tìm / kéo → Effect Controls → stopwatch, fx, preset | Áp lên đúng loại, bypass, xác nhận trước khi xóa key, undo | Có test nút, Cancel và giữ giá trị, preset, alias và áp nhiều clip. Căn chuyển cảnh xét riêng. Paste Attributes ghép riêng hình và tiếng, kiểm cả hai cách chọn clip liên kết. k3, r4linked. | Giữ workflow và preset hiện có. | `panels/effect_controls.py:1252 EffectControls`, `mainwindow.py:2468 apply_effect_to`, `fx_registry.py`, `fx_presets.py` · t2 c1 k2 p04 p176 |
| 12. Motion & Transform | **VERIFIED** | Effect Controls → Motion / Opacity, kéo trong Program | Đổi vị trí, tỉ lệ, xoay, neo, trong suốt đúng thời gian | Đã kiểm tay nắm, nội suy và raster trước/sau trim, lưu và undo. | Đặt lớp và tạo chuyển động trên mẫu SDR. | `model.py:629 Clip`, `panels/monitors.py:763 ProgramView`, `effects.py:495 transform` · p3 h1 t2 p38 |
| 13. Keyframes & Animation | **VERIFIED** | Effect Controls → stopwatch → graph → copy/paste | Thêm, sửa, nội suy, giữ tốc độ và vị trí khi trim | Có test Bezier không gian/thời gian, vận tốc, chỉnh graph, copy giữa FX trùng, lưu lại và undo. | Giữ khả năng tạo và tái dùng chuyển động. | `model.py:184 keys_value`, `model.py:1186 set_value`, `panels/effect_controls.py:271 KeyLanes` · t2 graph p04 p38 p99 @flow |
| 14. Video Effects | **PARTIAL** | Effects → Video Effects → clip → fx | Thấy đúng tác động, tắt trả ảnh gốc, kết hợp và xem được | 41 bộ xử lý có kiểm kiểu, alpha hoặc bypass tùy bài. B2 đạt hai cửa sổ ba FX, đúng toàn bộ 65.536 cặp kênh và alpha trong phép thử LUT. Giới hạn của từng bộ lọc ngoài ca này giữ nguyên. R4 kiểm xếp lớp, mask, bypass, keyframe, sao chép và lưu/mở. r46. G4 chạy 6 tổ hợp hai chiều thứ tự, hụt 1/2.880. Mask động còn lệch PCM p95 18,27 ms. p176, effect4. G5-05 so với 226e652. Adjustment Layer 75% hụt 170 → 0/480. Chín tổ hợp combo6 đạt 4.320/4.320, p95 từng đoạn ≤19,81 ms, lệch PCM giả p95 ≤10,67 ms. | G5-06 đạt 123/123 cặp ảnh trên 41 hiệu ứng. Ba loại cố định dùng keyframe mask. Warp Stabilizer cần Analyze lại khi đổi đoạn nguồn. Chưa có cam kết mọi tổ hợp phát thời gian thực. | `effects.py apply_stack`, `render.py _ahead_layer` · p162 p176 b2c |
| 15. Video Transitions | **VERIFIED** | Effects → Video Transitions → cut → Clip End/Start hoặc editor A/B | Giữ cùng thời lượng, căn điểm cắt và tham số tương thích | Ba cách sửa khớp 6/6 ca. Đổi loại giữ căn và Reverse, bảo vệ track khóa, kiểm Undo và mở lại. Giữ giới hạn 1 khung tối thiểu. G4 p161 kiểm 35 loại với clip giải mã, Program chạy theo timer, tạm dừng và xuất. G5-07 trước sửa 33/35 End at Cut một khung giống cắt thẳng. Sau sửa cả 105 cách căn tạo ảnh khác. crossC có 630/630 ảnh lúc chạy khớp Export trước nén. | B1 đạt các ca đã xác định. Chuyển cảnh rất ngắn hoặc cảnh trùng vẫn có thể khó thấy. | `transitions.py bounded_duration`, `transition_editor.py change`, `panels/effect_controls.py` · p161 p176 t1 |
| 16. Audio Effects | **PARTIAL** | Effects → Audio Effects, Sound, Audio Track Mixer → rack | Xử lý clip và track nghe/đo được, phân biệt EQ, nén và khử vang | 3 mục registry clip, rack 13 loại riêng. Có đo phổ/EQ và gate. Reduce Reverb dùng expander, không tách riêng âm vang. | Dùng để chỉnh mức và phổ. Giới hạn khi cứu lời thoại vang. | `sound.py:174 clip_filters`, `sound.py:335 track_filters`, `panels/audio_panels.py:134 EssentialSound` · l3 d2 k3 k12 c1 |
| 17. Audio Transitions | **VERIFIED** | Effects → Audio Transitions, Ctrl+Shift+D | Fade đúng đường cong và khớp cut | Đo tín hiệu DC ở ba điểm trong bản trộn cho Constant Gain, Constant Power và Exponential, kiểm editor và undo. | Nối tiếng được theo ba dạng đã thử. | `ffmpeg_utils.py:346 audio_fade_plan`, `mainwindow.py:2581 set_audio_transition` · e1 t1 |
| 18. Audio Editing & Mixing | **VERIFIED** | Clip → Audio Gain, Audio Track Mixer → fader, Pan, Mute, Solo | Chỉnh mức, automation, tuyến mix và đồng bộ trong PCM | Có đo stem, tín hiệu stereo/5.1, nested và loudness. Sink giả, submix giới hạn một return stereo. Bốn phép so bản trộn với PCM xuất, mỗi phép 960.000 mẫu stereo, sai số đỉnh dưới 0,000018. r5. G4 pcm4 khớp từng mẫu float32 trên ba track thử 900 giây, tính cả phần đuôi im lặng. | Dựng và xuất âm mẫu được. Chưa xác nhận nghe kiểm âm thật. | `session.py:1973 audio_gain`, `livemix.py:145 LiveMix`, `ffmpeg_utils.py:611 build_audio_mix_command`, `routing.py` · p41 p42 p52 p82 p89 |

### Màu, đồ họa và nhiều camera

| Phạm vi | Trạng thái | Thao tác AstroCut | Kỳ vọng | Thực tế | Ảnh hưởng | Mã và bằng chứng |
|---|---|---|---|---|---|---|
| 19. Color Correction & Lumetri | **PARTIAL** | Color → Basic Correction, Curves, Wheels, HSL, Scopes | Chỉnh màu, lấy mẫu, so khớp và giữ màu ra | Có kiểm SDR, LUT, HSL, bypass, ghép vùng và xuất. Hiệu quả Color Match phụ thuộc mẫu. Đường dựng 8 bit/kênh. Kiểm WB, tông, curve, wheel, LUT, scopes và xuất trong mẫu SDR. r46. | Phù hợp chỉnh SDR mẫu. Không chứng nhận độ sâu cao hay tương đương Lumetri. | `panels/color_fx.py:334 LumetriPanel`, `color.py:414 apply_lumetri`, `color.py:207 region_grade` · p4 h2 p45 p51 p81 |
| 20. Masking & Tracking | **VERIFIED** | Effect Controls → mask → Track Forward / Backward | Giới hạn hiệu ứng theo vùng, theo đối tượng hoặc dừng an toàn | Đã thử theo hai chiều, sửa và hủy. Draw Mask trên Invert bám 20 khung, kiểm Opacity độc lập, lưu/mở, undo và hai đường dựng. Cần người dùng khoanh đối tượng. p66 ghi nhận sai số tâm tối đa 0 px và không thêm key sau mất dấu trên mẫu. Chưa kiểm mọi cảnh che khuất. | Giữ tracking trên mẫu đã thử. Kiểm lại thủ công nếu đối tượng thật bị che. | `tracking.py:72 track`, `mainwindow.py:2283 track_mask`, `effects.py:1050 _masked` · k10 k11 p47 p66 |
| 21. Text & Graphics | **VERIFIED** | Graphics → New Text, Rectangle, Layers → Program | Sửa chữ, thứ tự, nhóm, khóa và giữ lớp khi lưu | Thử chữ Việt, nhóm lồng, ẩn/khóa, thao tác Program, dọc/ngang và mở lại. | Giữ đường làm tiêu đề, hình và lớp hiện tại. | `panels/text_panels.py:219 EssentialGraphics`, `panels/graphic_layers.py`, `graphics.py` · p43 p62 p99 |
| 22. Captions & Subtitles | **VERIFIED** | Captions → SRT, chỉnh cue → Export burn / sidecar | Hai ngôn ngữ đúng mốc, sửa cue, lưu và xuất đúng track | Thử VI/EN, dấu tổ hợp, cue giao nhau, tách gộp và kiểm hình giải mã. Nhận dạng giọng xét riêng. | Giữ phụ đề thủ công và file rời. | `panels/text_panels.py:417 CaptionsPanel`, `model.py:2022 parse_srt`, `model.py:2055 make_srt` · p44 p78 p79 p99 |
| 23. Multicam | **VERIFIED** | Clip → Create Multi-Camera Source Sequence → Program → MC | Đổi góc, theo đúng nguồn tiếng và bảo toàn khi mở, xuất | Có mẫu 3 nguồn, lưới 2/4/9, master hoặc follow, so mã frame và proxy. Chưa thử nhiều máy quay 4K thật. | Dùng được chuyển góc trên mẫu đã kiểm. | `multicam.py:121 switch`, `multicam.py:112 follow_video`, `clip_tools.py:107 synchronize` · p31 p40 p42 p74 p77 p100 |

### Giao file, lịch sử và tài nguyên

| Phạm vi | Trạng thái | Thao tác AstroCut | Kỳ vọng | Thực tế | Ảnh hưởng | Mã và bằng chứng |
|---|---|---|---|---|---|---|
| 24. Export & Encoding | **VERIFIED** | Export → H.264 / Queue → QC | Xuất đúng đoạn, giải mã được hình và tiếng, xử lý hủy/lỗi | H.264/AAC, caption, queue, retry và tệp cũ được kiểm tra. Chỉ xác nhận codec/cấu hình đã chạy. R3 giải mã đủ 54.000 khung H.264 kèm AAC 48 kHz. exporthd. G4 giải mã đủ 900 giây, đúng mã và nguồn tại 11 mốc. hour2. | Có đường giao file mẫu. Không bảo chứng encoder phần cứng. | `panels/export.py:123 ExportJob`, `panels/export.py:593 ExportQueue`, `output_verify.py:31 FullCheck` · e2e p50 p67 p83 p93 p100 |
| 25. Keyboard Shortcuts | **VERIFIED** | Edit → Keyboard Shortcuts, focus Project / Timeline | Đổi phím chính, phụ, báo xung đột, không ăn phím nhập chữ | Thử ghi nhớ, reset, undo, phạm vi panel và focus. Bảng lệnh ghi nhận riêng, không ngụ ý đã bấm hết. | Dùng và tùy biến phím theo panel. | `shortcuts.py:82 Registry`, `shortcuts.py:32 PanelKeys`, `mainwindow.py:912 _build_menus` · n6 p35 p60 p96 |
| 26. Undo & Redo | **VERIFIED** | Edit → Undo / Redo, History | Phục hồi thao tác, không trộn state giữa các sequence | Thử kéo, trim, khóa, key, mix và chuyển clip giữa hai vùng, có đối chiếu trạng thái. | Quay về trước và làm lại trong phiên thử. | `model.py:1946 History`, `session.py:455 undo`, `session.py:460 redo`, `session.py:155 restore` · r3 p38 p41 p143 @flow |
| 27. Save, Load & Recovery | **VERIFIED** | File → Save, Open Project, Recover Project | Mở lại đúng nội dung, bảo vệ file cũ nếu ghi lỗi | Thử Unicode, ghi lỗi, hai phiên tranh chấp, autosave, bản P-84 và khôi phục. Không cắt điện thật. R3 chạy tự động 45 phút 29 giây gồm đổi sequence, autosave, undo, mở lại và xuất. Một lần Play quá hạn trước đó chưa xác định nguyên nhân. session3. G4 session4 chạy hơn một giờ gồm xuất và mở lại, không quá hạn Play. G5 session5 chạy 90 phút 51 giây, 552 clip, 99 lượt phát, autosave và Undo/Redo khớp, xuất 30 phút giải mã đủ 108.000 khung + AAC. G5-08 opt9, 90 phút 47 giây với vòng lặp Qt, 83 lượt dài không thấy suy giảm cuối phiên. Bản xuất trùng SHA-256. | Giữ cơ chế lưu nguyên tử và cảnh báo xung đột. | `model.py:1246 Project`, `recovery.py:36 atomic`, `mainwindow.py:1661 save_project`, `mainwindow.py:1395 open_project` · p55 p70 p84 p100 @flow |
| 28. CPU, GPU & Memory Management | **PARTIAL** | Program → Hardware Decoding (GPU) / Playback Diagnostics, Export → Performance | Chặn tăng cache vô hạn, có dự phòng khi decoder lỗi, theo kịp tác vụ | Có giới hạn khung, hủy và đường CPU dự phòng. Đã đo chậm trên CPU. G4 FFmpeg trên Iris Xe khớp SHA-256 CPU ở ba mẫu. HEVC 4K nhanh hơn trên D3D11VA, H.264 HD và 4K chậm hơn. G5-03 trên StreamReader, Iris Xe, giảm trung vị tỷ lệ thời gian GPU xử lý 180 khung lần lượt 8,19%, 4,48%, 4,73% ở H.264 HD, H.264 4K, HEVC 4K so với đường GPU cũ. Tiết kiệm CPU nhưng khởi phát vẫn chậm hơn phần mềm. 4.320 khung trùng CPU. Chưa kiểm trình chiếu GPU trong Qt và không kết luận hết rò nhớ. Thu hồi reader sau mỗi khung xuất. Quan sát tối đa 65 → 3 tiến trình FFmpeg con trên cùng timeline trước và sau sửa. p25, exporthd. | Không cam kết 60 fps chỉ theo tên thiết bị. | `frame_budget.py:7 FrameBudget`, `playback.py`, `avc_seek.py`, `render.py` · p87 p90 p91 p117 p154 @frames |

### Đối chiếu bổ sung

| Phạm vi | Trạng thái | Thao tác AstroCut | Kỳ vọng | Thực tế | Ảnh hưởng | Mã và bằng chứng |
|---|---|---|---|---|---|---|
| 29. Sequence · tùy chọn chất lượng | **VERIFIED** | Sequence → Sequence Settings → Maximum Bit Depth / Maximum Render Quality / Composite in Linear Color | Lựa chọn đang bật phải tác động đúng bước dựng hoặc báo chưa hỗ trợ | Đã khóa cả ba ô ở New Sequence và Sequence Settings, hiển thị giới hạn bằng tiếng Anh. Ba tổ hợp cờ cũ được giữ. | B4 đạt mục tiêu thông báo và bảo toàn dữ liệu. Ba phép dựng này vẫn chưa hỗ trợ. | `panels/new_sequence.py NewSequenceDialog` · t4 |
| 30. Program → Export · thu nhỏ nguồn | **VERIFIED** | Đặt 1280×720 vào sequence 640×360 → Program Full → Export | Trùng raster trước nén ở cùng thời điểm và kích thước theo cam kết nội bộ | Cả hai reader giữ nguồn 1280 px đến khi ghép. 13/13 khung kết hợp, 3/3 khung đơn và 13/13 cùng cỡ trùng trước nén. | B5 đạt khi dừng trên mẫu HD. Không cam kết mọi proxy, ảnh lúc phát, 4K hoặc file nén mất dữ liệu. | `render.py _native_hd`, `render.py _shown_width` · p110 b5 combined native |
| 31. Export · Render at Maximum Depth | **PLACEHOLDER** | Export → Video → Render at Maximum Depth | Nêu rõ giới hạn độ sâu khả dụng | Ô bị vô hiệu hóa có tooltip ghi 8 bit/kênh, không hứa khả năng xử lý sâu hơn. | Giới hạn hiển thị công khai, không phải lỗi mất dữ liệu đã xác nhận. | `panels/export_dialog.py:838` · @code |
| 32. Captions · nhận dạng tiếng nói | **UNVERIFIED** | Text → Transcribe Sequence | Nhận âm, sinh lời rồi tạo caption theo thời gian | Có đường gọi Whisper cục bộ, venv thiếu cả hai backend. From Captions không chứng minh ASR. | Chưa thể dựa vào tự chép lời trên môi trường này. | `mainwindow.py:3527 transcribe`, `panels/transcript_panel.py`, `transcript.py` · p64 @env |
| 33. Thiết bị thật | **UNVERIFIED** | Voice-over, Program → Play, Export → hardware | Nghe đồng bộ, thu và xuất qua thiết bị thực | Runner dùng âm giả và chặn thiết bị. Các phép thử lỗi phần cứng dùng dữ liệu mô phỏng. | Chưa biết độ trễ trong phòng dựng. | `voiceover.py:182 VoiceOver`, `playback.py`, `avsync.py` · k14 p89 p90 p91 @env |
| 34. Motion · Auto Reframe | **MISSING** | Tra Effects, menu Sequence và Clip | Tự phân tích hành động để căn khung theo tỉ lệ đích như bản 2021 | Không thấy lệnh, registry hay đường tự phân tích và pan/crop tương đương. Scale, key tay và mask tracking có mục đích khác. | Phải tự chỉnh khung. Chỉ ghi nhận khác biệt, không đề nghị thêm. | `effects.py`, `fx_registry.py`, `mainwindow.py:912 _build_menus`, `tracking.py` · @code @ui |
| 35. Ngoài mốc 15.4 | **OUT OF SCOPE** | Không có yêu cầu UI | Không chấm theo tính năng xuất hiện sau 15.4, dịch vụ hay hệ sinh thái ngoài phạm vi | Các tiện ích đã có vẫn được bảo vệ. Không dùng chúng để bù hoặc trừ vào mốc tham chiếu. | Không tạo nghĩa vụ phát triển mới. | — · @scope |

---

## Tư liệu lịch sử giữ nguyên bên dưới

Bản kiểm kê ban đầu và ghi chú bổ sung qua P-32 dùng thang và ký hiệu cũ. Không dùng để chấm trạng thái hiện tại hoặc tự chạy prompt. Ví dụ xác nhận stopwatch, Favorites và Audio Follows Video đã có bằng chứng mới ở t2, c1 và p42.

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
