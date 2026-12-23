# AstroCut — Test Guide

Đọc khi chạy test, gỡ lỗi, hoặc sửa một chức năng (để biết test nào phủ nó). Bối cảnh chung: [HANDOFF.md](HANDOFF.md). Chi tiết code: [TECHNICAL_MAP.md](TECHNICAL_MAP.md).

### Kiểm Effect Controls sau G7

Chạy graph_test, t2_test, p143_test qua runner ở tỉ lệ 100% và 150%. Kiểm tra controls.png và options.png. graph_test kiểm khoảng cách timecode ở 5 giây, 10 phút và 20 giờ, số vạch nhỏ, dấu vận tốc và hàng Rotation dưới đồ thị. t2_test kiểm bảy lựa chọn trực tiếp, nhiều keyframe, hoàn tác và chế độ Signed Velocity. p143_test kiểm thứ tự chữ sau Anchor Point Y.

### Kiểm VO và giao diện sau G7

Chạy h4_test k6_test q4_test n3_test p143_test qua runner. Cấp nguồn giả cho VO, thử đầu vào lỗi và giữ chặn thiết bị thật. p143 kiểm nút khóa qua chuỗi press và double-click, hai cặp tay nắm dọc, neo 40%, hộp nhập, chữ ở V2 và V3, lưu và mở lại tab. Ảnh text.png và workspace.png ở out/p143, recording.png ở out.

### Kiểm Giai đoạn 7

Dùng runner bên dưới, từng nhóm một. q4 cấp mẫu giả và giải mã lại WAV, không mở mic. p65 kiểm Mix 5.1 và đầu ra 44,1 kHz. p130 kiểm pha bước lùi, p141 kiểm mốc dừng. p150 kiểm cấp khung trong Nest. m2 và p141 kiểm giới hạn zoom. o2 đặt thêm clip ở phút 10 để kiểm tay nắm trên clip 8,8 px. p143 kéo tab, kiểm hover và đóng tab. t1 kiểm độ rõ khối chuyển cảnh. p154 so vẽ sóng âm toàn vùng và vùng hẹp.

Dữ liệu gameplay mô phỏng và log cục bộ ở unz/work/stage7. Đối chiếu ffbase/ff2 và rev0/rev2 bằng mã khung sau paint, p95 và đỉnh giữa hai hình khác nhau, độ trễ PCM đầu tiên và thời gian hụt đệm tiếp theo. nest0/nest1 kiểm riêng gốc và proxy. integrated kiểm 1×. Xem unz/outputs/AstroCut-Stage7.md.

## 1. Chạy

```bash
# Git Bash, ở gốc repo
bash tests/manual/run_all.sh <SCR>                     # cả bộ (181 script)
bash tests/manual/run_all.sh <SCR> k1_test o3_test     # chỉ vài script
```

- `<SCR>` là thư mục tạm (vd. scratchpad của phiên). Script tự tạo `<SCR>/sample.mp4` (1280×720, 30 fps, 8 s, testsrc2 + sine 330 Hz) bằng `editor/ffmpeg_utils` nếu chưa có, đặt `ASTROCUT_SETTINGS=<SCR>/out/t.ini`, `QT_QPA_FONTDIR`, `PYTHONIOENCODING=utf-8`, dùng `.venv/Scripts/python.exe -u`.
- CPU runner kiểm tra đường dẫn INI nằm trong thư mục thử trước khi tạo thiết lập. Git Bash giữ nguyên đối số `/s` của `reg.exe`. Nếu không đọc được khóa AstroCut hoặc kết quả thiếu tiêu đề, bộ chạy dừng với `REG_QUERY_FAILED`. Không dùng hai thông báo lỗi giống nhau để xác nhận registry.
- Log từng script: `<SCR>/out/run_<tên>.log`. Mỗi dòng in `<tên> rc=<mã> <dòng FAILS/OK cuối>`; cuối cùng in `REG_SAME`/`REG_CHANGED` (so `reg query HKCU\Software\AstroCut` trước/sau) và `FAILED SCRIPTS: <n>`.
- **Đạt** = `rc=0` **và** dòng `FAILS: 0` hoặc `OK`, cộng `REG_SAME`. Không chỉ grep "FAIL": exception trong `paintEvent` làm PyQt abort cả tiến trình (mã 127) và mất output — trông như "không có lỗi".
- Ngoại lệ: `e2e.py` không in `FAILS`/`OK` (chỉ xem mã thoát); `home_test.py` nhận đối số 2 là `<SCR>/out` (run_all tự lo).
- Cả bộ mất hơn 10 phút: chạy nền, **không sửa code khi đang chạy**, đọc kết quả trước khi commit. Nhiều người/agent chạy song song thì mỗi người một `<SCR>` riêng.
- Ngoài `run_all.sh`: `mic_test.py` thử **micro thật** — chỉ chạy khi người dùng cho phép (đã đạt 17/12/2026). `shot.py`: công cụ chụp màn hình, không phải test.

- P-180 chạy p176_test với PyAV mặc định. out/p176/timing.json chứa 7 mẫu mỗi phép xử lý ở 960×540, không tính thời gian đọc video. Chạy riêng p85_test p86_test p100_test p151_test p154_test với ASTROCUT_AVC_SEEK=0. P-93 so raster, YUV đầu vào encoder, PCM và video giải mã độc lập. Giữ cả tệp before.mp4 và partial.mp4 nếu lệch. Không thay phép so tuyệt đối bằng ngưỡng.
- Sau P-160 chạy p161_test và p162_test qua run_all.sh với cùng CPU guard. Xem out/p161/report.json để phân biệt ảnh tại giữa điểm cắt với các lần paint khi thực sự phát. Bài dùng video đỏ và xanh 320×180 ở 30 fps. Xem out/p162/film.json để so riêng thời gian hòa trộn với công thức tham chiếu ở 960×540. Chạy thêm f1_test, t1_test, c1_test, ui4_test và p25_test khi sửa transition.
- P-158–160 so bốn cặp AB BA AB BA tuần tự với cùng script và SHA-256 tệp mẫu. Đếm mã đúng trong cửa sổ, không tính ảnh cũ hoặc ngoài cửa sổ. Báo cả khoảng lớn nhất, lệch PCM giả, CPU tiến trình, RAM, lần thiếu và mã sai. Tính trung vị bốn tỷ lệ B/A rồi trừ một. Giữ cả log thất bại, không gộp P-85 lịch sử vào cặp. Trên d46ba72 và 1678b7d, 16/16 cửa sổ một lớp tại B đạt ≥ 99,5% mã đúng, gap p95 ≤ 20 ms, lệch PCM p95 ≤ 16,67 ms và không sai mã.
- P-144–160 dùng cùng môi trường CPU offscreen và INI riêng qua run_all.sh. Chạy p142_test p151_test p150_test với ASTROCUT_P145=1, ASTROCUT_60_BENCH=1. ASTROCUT_60_DATA trỏ bộ P-142 1080p60, ASTROCUT_P151_DATA trỏ bộ P-85 30 fps. Mỗi bộ gồm a.mp4 và proxy.mp4 có mã khung và bit proxy. Không trộn hai bộ. P-145 thêm waveform, 720 khung từ đầu và 240 từ khung 1171 mỗi nguồn, 480 khung qua 6 đoạn. Kiểm cả missing, wrong, over_two, drift95_ms, thời gian khởi động và CPU Python. P-151 đo đến hết paint, 8 đích đã giải mã, 96 lượt quay lại và 96 lượt lặp mỗi nhóm. Đối chiếu SHA-256 raster giữa các phiên bản.
- P-150 chạy 1.000 clip khi bật ASTROCUT_P145, kiểm số đo và cờ continuous, offset, dissolve, speed, disabled ở timings.json giữa hai bản. Chế độ hồi quy mặc định 180 clip kiểm trực tiếp cả 5 cờ. P-154 kiểm tuổi thọ bộ đệm, LRU, đích cũ, waveform, giới hạn giải mã trước, thay đổi dưới một pixel và hiển thị sau khi decoder lỡ hạn. Từ P-159, chi phí render_program ở 60 fps bao gồm paint đồng bộ nên không so như thời gian dựng thuần. P-86, P-100 chủ động tạo cache miss để thật sự kiểm nhánh lỗi. Chạy thêm với ASTROCUT_AVC_SEEK=0 để kiểm OpenCV. Chạy lại P-85 với ASTROCUT_P118_DATA trỏ bộ 30 fps để đo nguội và phát dài.
- P-141 và P-143 dùng QTest qua run_all.sh. Kiểm riêng p141_test p143_test p95_test với QT_SCALE_FACTOR lần lượt 1.25 và 1.5. Sau khi kích hoạt khung kia, tính lại tọa độ cục bộ khi thả theo vị trí toàn cục.
- P-142 chạy p142_test qua run_all.sh. ASTROCUT_60_BENCH=1 dùng 1080p60 dài 24 giây. ASTROCUT_60_DATA trỏ thư mục chứa a.mp4 và proxy.mp4 khi dùng lại mẫu đã tạo. Mỗi ca đo 240 khung từ đầu hoặc từ khung 1171, với sink PCM giả. Mặc định dùng 45 khung mỗi ca ở 640×360. Xem out/p142/trace.json.
- P-138 đo AB, BA, AB, BA trên hai git archive tách biệt (98151a5 và 8e5af08). Dùng cùng p85_test và ASTROCUT_P118_DATA. Mỗi lượt kiểm 480 đích và 60 giây phát. Đối chiếu mã, bit proxy, raster, backend, SHA-256 của từng ảnh, rồi lấy trung vị bốn tỷ lệ p95 B/A trừ 1.
- P-121–140 cài requirements.txt trong venv (đã đo PyAV 18.1.1). ASTROCUT_P123_SOURCE trỏ đến a.mp4 dài đã gắn mã để mở rộng p123_test, p126_test, p130_test. Chạy ngoài hồi quy. ASTROCUT_AVC_SEEK=0 chỉ để đối chứng ở các bài không yêu cầu backend mới. p85_test khi có ASTROCUT_P118_DATA ghi thêm SHA-256 raster sau khi đo paint và số packet bỏ qua.
- P-118 dùng ASTROCUT_P118_DATA trỏ tới cặp A dài cố định để chạy p85_test một lượt đủ 60 đích, 8 nhóm. Ghi SHA-256 media, Play trả về, hình đúng đầu và chuyển động đúng đầu. P-116 thêm ASTROCUT_P116_AB=1 cùng ASTROCUT_P98_AB=1 để so Project với b84bd3a. Xóa cờ riêng khi chạy hồi quy. CPU runner chỉ chấp nhận tham số bổ sung FFmpeg N_THREADS từ 1 đến 16, tiếp tục chặn thiết bị và tăng tốc.
- **Từ P-85** luôn chạy qua run_all.sh. tests/cpu_runner.py thay endpoint Qt trước khi nạp editor, cô lập capture và encoder, không mở Explorer. P-34 chuyển cả tiến trình con qua runner. O5 vẫn kiểm tùy chọn, T6 kiểm chính sách HEVC giả và so hai lượt CPU. Thử phần cứng thật còn chờ. Không dùng runner cho mic_test. Chỉ nhận log có CPU_RUNNER và không có DEVICE_BLOCKED.
- Chạy dài riêng với ASTROCUT_P85_BASELINE=1 và p85_test. Khảo sát riêng với ASTROCUT_P85_SURVEY=1 theo thứ tự p68_test p84_test p85_test trong cùng scratch mới. Bỏ cả hai biến khi hồi quy. Chỉ so cùng raster, seed, cache. Đo P-85 trên 318654f bằng cách mang các tệp tests của mốc này sang bản sao nguồn riêng. Kết quả ở out/p85. Scale E mô phỏng bằng kích thước logic, ảnh phóng theo tỷ lệ, không phản ánh DPI phần cứng.

## 2. Viết test mới

- Mẫu tốt nhất: `o3_test.py`, `o4_test.py`. Tên mới thêm vào biến `ALL` trong `run_all.sh`. Đối số: `app_dir scratch_dir`; in `PASS/FAIL <mô tả>`, cuối cùng `FAILS: <n>` và `sys.exit(1 if fails else 0)`.
- Bắt buộc đặt `os.environ["ASTROCUT_SETTINGS"]` (file .ini riêng trong `<SCR>/out`) **trước** khi import editor; `QT_QPA_PLATFORM=offscreen`, `QT_QPA_FONTDIR=C:\Windows\Fonts`. Thiếu nó, `QSettings` ghi registry thật (từng xóa danh sách dự án gần đây của người dùng).
- Đóng `MainWindow` có clip: đặt `s.dirty = False` trước, nếu không hộp "Save changes?" treo mãi. Mở menu: vá `QMenu.exec = lambda self, *a: None`; menu cuối cùng thường lưu ở `_last_menu`.
- Không mở hộp thoại thật: dùng hook có sẵn (`_dialog_hook`, `_link_hook`, truyền `values=` cho `new_synthetic`…) hoặc ngắt signal (vd. `pp.importRequested.disconnect()`), nếu không test treo.
- Widget mới phải được vẽ thật (`w.show()` + `processEvents`, hoặc `grab()`), vì lỗi trong `paintEvent` chỉ lộ khi vẽ. `processEvents()` không chạy `deleteLater()`.
- `cv2.imwrite` không ghi được đường dẫn Unicode trên Windows (im lặng): dùng `cv2.imencode(...)[1].tofile(path)`. So sánh đường dẫn: dựng bằng `os.path.normpath` (app chuẩn hóa khi relink).
- Kéo thả bằng chuột thật (QDrag) không test tự động được: gửi sự kiện Drop trực tiếp.
- Test đóng/xóa/di chuyển file media: gọi `w.renderer.close_idle(-1)` trước (decoder cv2 khóa file trên Windows).
- Voice-over chỉ dùng bộ ghi giả; không mở micro thật.

## 3. Danh mục test theo chức năng

**G5-02** p141 kiểm biên và hai dải đầu phát khi nhảy xa. p91 kiểm hoàn trả ưu tiên sau ngoại lệ. Trong unz/work/stage5, priorityP so với f2c152d chạy play_edit bốn cặp AB BA AB BA, 10 đoạn mỗi lượt, 270 clip 1080p60. validate.py so từng mã hình và bit proxy sau paint, không tính trùng. Đòi đủ 8.400, p95 từng đoạn ≤20 ms, đỉnh ≤33,4 ms, lệch PCM giả p95 ≤15 ms. Giữ cả thử nghiệm rhythmP vượt 0,1 ms.

**G5-03** p91 giả lập cờ GPU, lỗi và đổi đường CPU. Ngoài suite CPU, unz/work/stage5/gpu_final.py so edfeb30 với bản mới trên StreamReader, bốn cặp cho mỗi mẫu, 180 khung 960×540 mỗi lượt. Kiểm FFmpeg debug Format d3d11 chosen, CPU process time, SHA-256 BGR và bit HD. gpu_failure.py yêu cầu decoder không tồn tại rồi kiểm khung 60, 61, 120. REG_SAME.

**G5-05** p176 kiểm 65.536 cặp tại 257 mức cùng 134 hệ số khác, đường không có LUT, alpha, đối chiếu render trực tiếp với hàng đợi khi đổi mask, Motion, bypass, kích thước. combo6 dùng 6 tổ hợp effect4 thêm Motion/Opacity, Adjustment Layer tĩnh và động, đảo thứ tự, 240 khung mỗi lượt. validatefx.py kiểm mã sau paint, kích thước 960×540, bit nguồn và lệch PCM. Giữ cả combo1–5 chưa đạt.

**G6 phát tiến** Nền c696d02. s1 kiểm hàng Workspace và tiêu đề sequence. p88 kiểm hàng đợi, p141 kiểm chỉ mục, hẹn giờ, giải phóng MMCSS và ảnh Fit ở năm tỉ lệ DPI. p150 kiểm nạp trước AVC và FFmpeg dự phòng. p176 so mask và matte có alpha. Thử tắt lõi với ASTROCUT_CORE=0. Dữ liệu trong unz/work/stage6-forward, bốn cặp idle1A tới idle4B theo AB BA AB BA. So play_edit như G5-02 trên mã và bit proxy sau paint, cả p95 thời gian, đỉnh và lệch PCM. load6 đo riêng timeline 552 clip, có cả khởi động và lấy mẫu. Không suy độ mượt của màn hình thật từ Qt offscreen.

**G6** Nền 4e608a8. p130 kiểm ABI, tắt DLL, hủy, stride 1/2 và thứ tự FIFO phát ngược. p65 đối chiếu gain, pan, đường cong và PCM. p63 so đủ bốn biến thể Track Matte. p176 so mask, Film Dissolve, alpha, Preview/Export cùng raster và đường tắt lõi. Chạy lại với ASTROCUT_CORE=0 để thử fallback. Các dấu PASS native chỉ xuất hiện khi nạp được thư viện. Xem unz/work/stage6 với steady5.json, av_gate, parity và full. gpu.py là đối chứng D3D11 riêng, không kích hoạt bằng run_all. So tất cả byte, tính cả tải lên và đọc về. Kiểm p95 sau paint riêng với thời gian kernel.

**G5-04 native** p130 so ảnh trên worker, tua lùi, đọc tiếp, gây lỗi để kiểm PyAV đọc lại và tắt DLL. Xem unz/work/stage5-fix. seek15x và seek15xdrag so với 39d9fdf theo AB BA AB BA. Mỗi lượt 60 đích mỗi chế độ, xóa reader, giữ nguyên cache hệ điều hành. Đo đến khi vẽ xong ảnh đúng. Kiểm SHA-256 nguồn, raster, mã khung và cờ proxy trên cả 4.800 mẫu. Trung vị bốn tỷ lệ p95 nhảy thẳng B/A trừ 1 là −21,80% Full và −20,62% ở 1/2 trên bản gốc. verify15 kiểm 1.080 khung YUV/BGR và từ chối multi-slice. bounded15 kiểm 2.100 khung playback và thu hồi RAM. fullNative15 đạt 181/181, REG_SAME, giải mã e2e 90 khung + AAC.

**G5-04** p130 giữ worker đang chờ khi thả đúng đích, từ chối 4 biến thể sai. unz/work/stage5/seekP chạy bốn cặp trên cùng 60 đích 1080p30 GOP 240. release5 xóa cả hai reader, giữ đích 70 ms trước thả, đo từ yêu cầu đầu và sau thả. sample_seek đo nhảy thẳng, tua lặp riêng. Kiểm mã, nguồn và SHA-256 tới sau paint. instant5 bấm Play ngay khi thả sau đổi hướng, transport, pair4, p65.

**G5-06** k8 kiểm dán khác khoảng nguồn, track khóa, Undo/Redo và phân tích lại. unz/work/stage5/effectsC có matrix.json cho 41 hiệu ứng, 9 thao tác gồm sự kiện thả Qt, mask ellipse, dán giữa hai clip, lưu/mở và 3 ảnh Preview so Export trước nén. Noise phụ thuộc thời gian sequence. Xem Video-Effects.md trong báo cáo G5.

**G5-07** p161 kiểm căn một khung và sai số ở năm điểm cắt. crossC ghép H.264 với MPEG-4 Part 2, 1,5× và 0,75× sát giới hạn nguồn, Invert có mask động, lớp nền, 17 lượt proxy, Reverse khi hỗ trợ. crossqc.py kiểm 630 ảnh khi phát và 245 ảnh tạm dừng so Export. Kiểm thêm 105 cách căn một khung. t1 và p176 kiểm thao tác sửa.

**G5-08** unz/work/stage5/longsrc/tests/manual/session5.py trên Qt offscreen và PCM giả. Dự án 30 phút, 552 clip, 4V/4A, hai sequence, lớp 4K có mask và Adjustment Layer. long90 kiểm autosave, Undo/Redo, mở lại và xuất. qc5.py kiểm H.264 1080p60 + AAC stereo 48 kHz, giải mã 108.000 khung và so 18 mã hình với nguồn gốc. replay5.py kiểm lại sáu điểm tụt fps, giữ cả hai bộ số. full7 qua 181/181 trên cùng mã editor. Chưa kiểm màn hình và loa thật.

**G5-08 opt9** trong unz/work/stage5-fix. p141 kiểm chỉ mục sau sửa clip, dải vẽ, hủy và khởi động lại bộ hẹn giờ. p176 so ảnh hai lớp có mask và chỉnh sáng. alarmAB bốn cặp đạt 8.400/8.400, p95 cao nhất 19,05 ms, đỉnh 31,98 ms, lệch PCM p95 tối đa 7,99 ms. Giữ verify có lượt hụt. full9 đạt 181/181 và e2e.

longFinal chạy session5 nguyên bản với QTest.qWait, 79/86 lượt dài dưới 55 fps. liveFinal chạy live90 cùng mã ứng dụng, dùng QEventLoop và QTimer.singleShot trong lúc phát với cùng thời lượng, không đổi kiểm tra. 0/83 dưới 55 fps. Trung vị 20 lượt đầu 58,93 và cuối 59,94 fps. Vẫn có khựng ngắn, hai mẫu 4K đầu phiên 35,66 và 34,82 fps. RSS đỉnh 782,66 MiB, đóng còn 361,42 MiB. Cả hai bản xuất đủ 108.000 khung + AAC, 18/18 mã hình, trùng SHA-256 với long90. Chưa kiểm màn hình và loa thật.

**Giai đoạn 4** dùng lại 181 bài. p41, p91, p176 bổ sung kiểm PCM, chính sách decoder và raster hiệu ứng. Dữ liệu ngoài suite trong `unz/outputs/AstroCut-Stage4-Final-15.4` gồm bốn cặp AB BA AB BA trên dự án thử 270 clip, điểm đo sau paint, PCM mô phỏng và phiên dựng tối thiểu một giờ. Đọc riêng kết quả sáu tổ hợp FX và FFmpeg D3D11VA, không suy ra tốc độ màn hình thật.

**Giai đoạn 3** bổ sung ca trong 181 bài. p41 kiểm đúng clip sau cut. n7 kiểm Q/W qua nhạc nền, khoảng trống, track khóa, khung đơn và Undo. p23b chờ đủ bốn ảnh và kiểm Escape. p25 kiểm thu hồi decoder qua tám cut, giữ lớp phủ. k3 kiểm Paste Attributes khi chọn từ hai phía A/V. p130 kiểm Full 100% và Fit trên HD. Chạy cùng t6 để bảo vệ kích thước giải mã nhỏ khi xuất. Bài dựng 15 phút, kiểm mã sau paint, so ảnh và PCM ngoài suite nằm trong gói chứng cứ Giai đoạn 3.

**Stabilization 15.4** giữ 181 bài. B1 dùng p176 và t1 cho giới hạn thời lượng, đổi loại, kéo và hoàn tác, p161 cho 35 loại. B5 dùng p110 cho kích thước reader. B2 dùng p162 cho LUT alpha và đổi tham số, p142 cho thời điểm vẽ. B3 dùng p85 và p151 đợi kết quả đến hết paint, p130 chặn worker, kiểm timer giao diện, đổi sequence và tháo kết nối. p133 xác nhận H.264 4:4:4 dùng dự phòng đúng ảnh, o1 và t7 kiểm mở lại và proxy. B3 so bốn cặp AB BA AB BA trên 60 đích mỗi chế độ cùng nguồn GOP 240. Lấy trung vị bốn tỷ lệ p95 B/A trừ 1, mỗi mức master Full và 1/2 phải giảm ít nhất 10%. B4 dùng t4 cho hai hộp thoại và cờ cũ. Các ca bổ sung ngoài suite nằm trong gói bằng chứng Stabilization gồm so 13+3 ảnh trước nén, cùng cỡ 13 ảnh, phát ba FX, đổi đích và Undo khi ảnh đang chờ. Chỉ so tốc độ theo cặp cùng nguồn và cấu hình.

| Nhóm | Script | Kiểm tra |
|---|---|---|
| Toàn cục | interact / e2e / home_test | Hồi quy toàn UI; import → xem trước → xuất H.264 (đường dẫn tiếng Việt); màn hình Home, autosave |
| | u1 | Đổi workspace không làm min-width cửa sổ tăng dần; monitor kéo xuống được ≥ 75% chiều cao; track mặc định gọn; tên track bị cắt dần |
| | n5 | Focus và viền xanh với Shift+1…7, menu tab, phóng to và thu nhỏ, mở lại panel đúng nhóm, lưu và khôi phục workspace. Menu panel (chuột phải tiêu đề/tab/vùng trống, nút ≡: Maximize/Restore, Undock/Dock, Close, Close Other); Full Screen Program (Ctrl+`, Esc, ← →); đường giữa Video/Audio nằm giữa vùng track khi mở project |
| | n6 | Keyboard Shortcuts: mọi lệnh menu + công cụ, phím phụ, trùng phím bị từ chối, Clear/Undo/Reset, lưu, cửa sổ mới nạp lại |
| Project panel (redesign 5) | ui5 | Bin lồng nhau (dự án cũ mở được), New Bin/đổi tên tại chỗ (List + Icon, rỗng/trùng/"/"/Esc), mở bin tại chỗ, đường dẫn + Navigate Up, kéo item/bin vào bin (List, Icon, Freeform, nút New Bin), Explorer vào bin, một bước undo mỗi lần chuyển, Clear Bin (hỏi, giữ media đang dùng và sequence, không xóa file), giữ lựa chọn/cuộn qua rebuild và đổi view, lọc loại, Sort Icons, phím panel thắng phím Timeline, thả sang Source Monitor, lưu/mở lại, ảnh 1366 và 1920 |
| UI cơ bản | ui2 / ui3 / ui4 | Thả file vào Project, chiều cao Timeline, zoom monitor, timecode, focus, J/K, kéo In/Out, Safe Margins, Button Editor, render bar; nhiều track âm thanh, chiều cao track, dạng sóng; Effect Controls (keyframe, đồ thị, scrub) |
| Timeline & sửa | p2 | Patching, targeting, sync lock, Lift/Extract |
| | m1 / m2 / m3 | Drag Video/Audio Only; thanh zoom timeline; công cụ (Track Select, Zoom, Rect/Ellipse, Pen) |
| | n3 | Cột Tools: nhóm công cụ, kéo rộng (nhiều cột, lưu settings), căn giữa; cây Effects |
| | n4 | Marker (hộp thoại, M, menu, nhấp đúp thước); Project panel (List mặc định, sọc màu, menu New Item/View/New Sequence From Clip/Rename); đổi tên từ Sequence, nhấn tab không đổi tên; clip đầu khớp sequence trống |
| | n7 | Trim to Playhead (Q/W ripple, Ctrl+Alt+Q/W), audio liên kết, track khóa, undo |
| | k5 | Automation trên timeline (thêm/kéo/xóa điểm, chọn nhiều, Delete) |
| Sequence | l2 | Group, Subclip, Nest |
| | s1 / s2 | Nhiều sequence; Sequence Settings, đóng/mở tab, nest letterbox |
| Project panel | l5 | Metadata, hover scrub, Freeform |
| | k4 / k13 | Thumbnail slider, poster frame; Freeform nhóm thẻ (Stack/Unstack, đổi tên, bỏ nhóm, undo, lưu) |
| Media & items | o1 | Media Offline: item/clip đỏ, khung đỏ, tiếng câm, không thả/đặt/mở được; Link Media (Locate, tự nối cùng thư mục, Search Folder, Remove Missing + undo/redo), lưu/mở, cảnh báo Export, file trở lại |
| | o2 | New Item synthetic (hộp thoại → Project panel); render bars/matte/black/transparent/leader; tone 1 kHz −20 dBFS, 2-pop đúng 9 s; sửa item → mọi clip theo; trim clip hẹp, menu clip, Properties |
| Hiệu ứng & hình | p3 / p4 | Ô số kéo, Anchor, Blend, nội suy; Curves, Wheels |
| | d1 | 9 hiệu ứng video mới (Flip ngang/dọc, Corner Pin, Directional/Radial Blur, Unsharp Mask, Levels, Color Key, Luma Key): kiểm điểm ảnh từng tham số, đường nhanh layer đục = đường float (±1), keyframe qua `apply_stack`, registry + Effects panel, dòng keyframe trong EC, lưu/mở, preview = export. Chép khung render: giữ QImage tới khi copy (`frame_copy`) |
| | c1 | Registry hiệu ứng (đủ mục, id duy nhất, loại/mô tả/version, `accepts`), alias type khi mở dự án/preset cũ, type lạ giữ qua lưu/mở; Effects panel: Favorites, Recently Used (10, xóa), tìm theo từ khóa, tooltip, giữ thư mục mở/đóng qua rebuild + tìm; áp nhiều clip = 1 undo + báo bỏ qua; preset: cập nhật tại chỗ, hỏi khi trùng tên, đổi tên (theo Favorites), xóa (Cancel), export/import `.acpreset` (trùng tên, file sai), effect lạ bị bỏ qua + báo, key cắt theo clip ngắn; settings lưu qua panel mới |
| | h1 / h2 / h3 | Tay xoay, Comparison View; HSL Secondary, Color Match; Mask, Time Remapping |
| | m4 / m5 | Hiệu ứng video; Graphics Layers |
| | k1 / k2 / k7 | Keyframe mask + tay nắm; Ultra Key + 8 hiệu ứng, preset, eyedropper, kéo thứ tự; Pen Bezier |
| | k8 / k10 / k11 | Transform, Warp Stabilizer, Track Forward; xoay mask + Track Backward; mask riêng của hiệu ứng |
| Âm thanh | l3 / l4 | Essential Sound (DeHum/DeEss/Reverb, đo FFT); Audio Track Mixer (rack, automation) |
| | d2 | 6 hiệu ứng track mới đo trong bản trộn thật: Parametric EQ (+12 dB tại 1 kHz, dải xa ±1 dB, cắt −12 dB), Noise Gate (giảm > 30 dB dưới ngưỡng, tone qua ±1 dB, Reduction), Delay (echo +300/+600 ms, mức Mix/Feedback), Chorus (dao động mức, Mix 0 = khô), Distortion (hài bậc 3, trần = Output), Stereo Width (0 % mono, 200 % side +6 dB, 100 % y nguyên); automation Drive/Width/EQ gain; stem live mix; lưu/mở; Mixer: hộp thoại nhiều tham số = 1 undo, tooltip, menu + Effect, làn automation |
| | k3 / k9 / k12 / k15 | Reduce Rumble/Reverb, Dynamics, chọn stream; live mix (stem, fader khi phát); convolution reverb + EQ preset; automation tham số hiệu ứng track |
| | g1 | Tích hợp/hiệu năng: pixel Dip to Black/White, Push, Wipe, Zoom (mặc định) ở 0/25/50/75/100 % và ngoài vùng; Ripple (cạnh phải ±, cạnh trái tới đầu media, đẩy clip track khác), Rolling (giới hạn media B / độ dài tối thiểu), Slip (giới hạn đầu/cuối media), Slide (giới hạn in của C, kéo qua lại, khớp khung) — kéo chuột thật, mỗi lần 1 undo; SRT parse/make/decode (UTF-8/16/cp1258/Latin-1), import/export qua MainWindow; đo commit, undo+redo, EC rebuild trên dự án 1500 clip (dòng `INFO`) |
| | p17 | Duplicate Sequence qua phím tắt và menu Project, sequence đang mở/đóng, bin con, List/Icon/Freeform, nhiều bản sao, liên kết, automation, undo/redo, lưu/mở |
| | p19 | Export Queue QC tự động/thủ công, report, hủy, stream, duration, LUFS, true peak, lỗi file |
| | p20 | Project Manager, lọc sequence và media, nested, proxy, LUT, take, trùng tên, hủy, di chuyển gói và lưu lại |
| | p16 | Match Frame theo track đích, speed/remap/reverse/hold, Replace With Clip từ Source/Bin, khớp playhead, Alt+thả, clip liên kết, track khóa, thiếu nguồn, undo và render |
| | p04 | Copy/Paste keyframe trong Effect Controls, linked audio, FX trùng loại, spatial, Pin To Clip, track khóa, undo/redo, focus Timeline |
| | keynav | Mũi tên trước/sau theo từng thuộc tính, vị trí playhead, FX, audio, rebuild và undo |
| | graph | Position X trên cặp A/V, kiểm giao trục và điểm nhận click ở 20/50/80% chiều cao. Đổi chiều cao từng graph, Esc, chỉnh giá trị và tốc độ không đổi thời gian, số đọc, retime, tay nắm dốc, tốc độ âm, Hold và panel hẹp |
| | p23a | Trim Mode, hai frame nguồn, Shift+T, Ripple/Rolling, Ctrl, kéo, Esc, linked A/V, Sync Lock, undo/redo, lưu mở |
| | p32 | Preflight, missing fonts, proxy detach, batch and retry, ProRes handles and relink |
| | p37 | Timeline từng frame ở 29.97 DF và 25 fps: Extract/Lift theo track target (sync lock kéo theo, Sync Lock off và track khóa đứng yên, A/V liên kết giữ lệch), Add Edit chỉ cắt track target, ↑/↓ dừng ở điểm cắt track target, Paste xuống track target thấp nhất (không lên track khóa), Paste Insert (Ctrl+Shift+V) đẩy track target + sync lock, Ripple Delete, Insert/Overwrite từ Source khi A1 ngắt patch; mỗi lệnh 1 undo, undo hết về đúng ban đầu; chuột: Alt+kéo nhân bản (cặp liên kết đã chọn thì nhân cả hai, bản sao liên kết riêng), Alt+click chọn một nửa, snapping bật/tắt; clip Reverse / Frame Hold / Time Remapping (key linear) giữ đúng frame nguồn sau Add Edit, Extract và trim chuột; Extract qua đuôi clip bỏ transition ở đó |
| | p38 | Add Edit, trim và kéo dài clip, vận tốc Bezier, Position, Scale, Opacity, so pixel trước và sau lưu, Undo/Redo, điều hướng khi ghim, Delete, zoom và ảnh panel 560/820/1150 px |
| | p39 | Đồng bộ WAV 8/16 kHz kênh 2 sau phút 3, im lặng, hai đỉnh, hủy, đổi sequence, kiểm tra offset ±1 frame và Undo/Redo. |
| | p40 | Lưới 2/4/9 góc, offline, số theo ô, cắt, Undo/Redo, re-order nguồn, so 120 frame khi mở lại, bỏ thumbnail cũ. |
| | p41 | Tua trong clip, điểm cắt, khe trống, WAV stereo so stem, peak, Base/Read/Touch/Latch, Undo, xuất 300 key Pan. Đọc PCM rút gọn qua điểm nối và vùng im lặng. Kiểm giới hạn chuẩn bị trước, hủy Play và đổi nội dung. |
| | p42 | PCM stereo, xung, pre/post, FX, vòng lặp, solo, mute, automation, nest hai tầng, master và Audio Follows Video qua ba góc. |
| | p43 | Kéo chữ trong Program, khóa, Undo, duplicate, reorder, nhóm lồng, lề trái 16:9 và 9:16, alpha, save/load, render. |
| | p44 | SRT tiếng Việt nhiều dòng, tách gộp, hai track, kế thừa và override, ripple, cảnh báo transcript, ẩn/disable, round trip. |
| | p45 | Năm đường, màu sát 0°, xám, lấy mẫu 3 điểm, Reset/Bypass, so pixel xuất và đo chi phí All Scopes. |
| | p46 | Trùng tên, mismatch, Undo/Redo, marker, key trong nest, cảnh báo proxy, thay video và waveform thật |
| | p47 | Che khuất 8 frame, Cancel, sửa rồi track hai chiều, EQ, ẩn key, lưu và áp preset, so pixel |
| | p48 | Hai đoạn, handles, trùng tên, đổi thư mục, so pixel và audio, phát hiện file biến đổi, mất file, thiếu font và hủy |
| | p50 | Ba dự án, Undo/Redo, chuyển thư mục, export hai lần, QC file thật, so pixel và audio, lưu acceptance.json |
| | p49 | Bộ đọc CMX giả lập, reel trùng, cut, dissolve, DF phút 1/10, từ chối nest, retime và graphics |
| | p51 | Vòng tròn anamorphic, bảng màu, tín hiệu chuyển động TFF/BFF và metadata H.264. |
| | p52 | Tín hiệu giả 5.1, giải mã WAV24, phase, submix, peak, LFE, downmix và undo. |
| | p53 | Preview SQLite, LUT cùng size và mtime, nest hai tầng, LUT thiếu, lỗi, tắt, Undo/Redo. |
| | p54 | 100 mục gồm ảnh giả lập metadata, tên trùng, hủy, đổi nguồn và đích, audio, nest, Undo và mở lại. |
| | p55 | Đồng hồ giả, lỗi ghi, bản hỏng, trùng tên, Save As, đóng khi ghi và gói portable. |
| | p56 | Đổi clip 1 sang 2 giây, di chuyển gói, sai project, v1, thiếu proxy và font, LUT đổi, hủy và báo cáo. |
| | p57 | Pan, mã frame, GOP dài, proxy, dừng và đổi sequence. ASTROCUT_MOTION_BENCH=1 chạy riêng 60 s, xem out/motion.json. |
| | p58 | 1080p đối chiếu pixel, cache hỏng và thiếu, caption burn/sidecar, so cả hình và âm thanh giải mã. |
| | p59 | Handles, phục hồi sau chuyển gói và mất MOV, so codec riêng, hủy, trùng tên, thiếu chỗ. |
| | p60 | Panel nổi, phím phụ, che Application, xung đột, nhập liệu, preset, Undo và snapshot. |
| | p61 | 10 cut đúng, flash, dissolve, hủy, ảnh trước sau, stale, subclip, audio link và Undo. |
| | p62 | Graphic tree, di chuyển, nhân bản, khóa và ẩn lồng nhau, Program, lưu mở. |
| | p63 | Alpha, Luma, Reverse, gradient, chữ động, khóa preview, reorder, xóa track, so raster trước encode kể cả nest. |
| | p64 | Sửa chữ Việt, razor, ripple, copy, nest đổi, Review, Undo/Redo, Estimated và SRT In/Out. |
| | p65 | 440/880 Hz stereo, 0,5×, tiến/lùi 1/2/3/4/8×, giữ cao độ 2/3/4/8×, đoạn phút 14, scrub, đổi hướng và J/L lúc trộn. Sink giả trễ ban đầu 100 ms, 3 xung đúng frame, dừng và mất focus. |
| | p66 | Đổi sáng, xoay nhẹ, che 8 frame, vật giống nhau. Sai số tâm tối đa 0 px, dừng sớm 0/1 trên mẫu che, 0 key sau mất dấu. Protect, Undo/Redo và hủy giữa hai hướng với Pen. Vẽ mask Invert trong Program, bám qua 20 khung, kiểm riêng Opacity, lưu/mở và dựng hai đường. |
| | p67 | Ba snapshot, Pause, Duplicate, Skip, thứ tự, gián đoạn encode/QC, Review, MP4 và SRT cũ, lỗi nguồn/LUT, QC đổi file và JSON hỏng. |
| | p68 | Ba camera và proxy relink, dọc burn/sidecar, 120 giây 20 nest, Render and Replace/Restore, queue gián đoạn, lỗi ghi và recovery. Xem out/p68/acceptance.json và ảnh cùng frame. |
| | p69 | Duplicate mở/đóng, hai nest, stale, 50% matte, Undo/Redo, reorder, thiếu track. |
| | p70 | Tên Unicode, lỗi dump/fsync/replace, tệp .tmp có sẵn, Cancel, Save As và Overwrite khi hai phiên sửa. |
| | p71 | 100 mục v1 và một record hỏng, hủy, đổi LUT cùng size và mtime, Review, thiếu nguồn. |
| | p72 | CFR hữu tỉ, B-frame, PTS lệch gốc hoặc thiếu, VFR cuối nguồn, cache, hủy và Preflight. |
| | p73 | CFR 10 phút 15 fps, 9.000 frame và 600 xung, hủy, hết dung lượng, Undo/Redo và Restore sau đóng gói. |
| | p74 | Multicam trong nest, 12 frame proxy đánh dấu, PCM gốc, PAR/rate/layout/offline, khôi phục queue. Dùng thư mục riêng để tránh trùng P-56. |
| | p75 | Khoảng nửa mở, chồng 1 frame, hai thư mục, 1.500 clip, không lập lại chỉ mục khi vẽ, Razor và Join khớp raster và PCM, Undo/Redo. |
| | p76 | Flash và xung 25, 29.97 DF ở ±1, ±12 frame, trim J/L, chặn va chạm, link cũ, Duplicate, Undo/Redo và save/load. |
| | p77 | Dùng angle_media.py làm dữ liệu phụ trợ, không chạy riêng. Ba camera, tên và thứ tự tùy chỉnh, 120 frame mã hóa độc lập, cut 30/32/90, PCM master và follow, bus, gap, offline, Undo/Redo, mở lại. k6_test lần đầu 16,25 s, chạy lại 1,00 s và 1,02 s, chưa rõ nguyên nhân. |
| | p78 | VI/EN trùng giờ và tên, đảo thứ tự, track ẩn và mất, In/Out, SRT riêng, burn so raster và video giải mã, trùng hậu tố, khóa SRT thứ hai, ảnh hai cỡ. |
| | p79 | 60 cue VI/EN với 20 lỗi dự kiến, Việt tổ hợp, Nhật, emoji, CRLF, nhảy cue, Cancel, Undo/Redo, style, transcript, mở lại ngưỡng và khóa. |
| | p80 | Hold, reverse, 2×, cut và transition, DF phút 1/10, qua giờ, In 1,5 s, proxy, nest, preview khớp raster, master sạch, MAE vùng chữ sau giải mã. |
| | p81 | 12/12 cặp giảm MAE ít nhất 20%, trung bình 18,46 → 1,55. Mean/std cùng vùng 0,97 và tốt hơn ở 7 cặp. Kiểm clipping, Undo, Cancel, alpha, vùng phẳng, chữ ký preview và MP4. |
| | p82 | PCM mono, stereo và 5.1 so FFmpeg loudnorm, tối đa 0,04 LU và 0,05 dBTP. True peak AAC thấp hơn PCM 1,10 dBTP trên mẫu. Xung từng kênh, đoạn ngắn, im lặng, submix, automation, hủy và chuyển sequence. |
| | p83 | MP4 60 frame, audio 96.000 sample, SHA-256, mở lại, hủy, JSON không đường dẫn, thay SRT và tệp đồng kích thước, hỏng giữa MP4, cắt WAV, GIF đổi độ trễ, thay khi đo. |
| | p141 | Frame đến trễ ở 2/3/4/8×, giữ hàng đợi 1× khi lên 2× ở pha lẻ. Kéo hai tay nắm, thân thanh và zoom fit 930,4 giây, kiểm pixel trong vùng chọn và click tab. Kiểm zoom theo playhead, đợi hình 1–4×, khoảng trống và 194 khung lùi qua nhiều cửa sổ. |
| | p143 | Kéo tab bốn hướng, đổi tỷ lệ, gộp, kéo cặp A/V từ cả khung chưa có focus, track khóa, Undo/Redo, lưu mở lại. |
| | p150 | Chi phí chuẩn bị và chọn lớp khi có nhiều clip, điều kiện dùng lại decoder qua điểm cắt. |
| | p151 | Tua ấm trực tiếp và khi thả chuột, lặp hoặc quay lại khung khác, xác nhận ảnh và reader. |
| | p161 | Thả Video Transition lên audio liên kết, clip ngắn, track khóa, so Program với export và chạy timer qua 35 chuyển cảnh. |
| | p162 | 41 video effect, tắt/mở, RGB, alpha, keyframe và 65.536 cặp giá trị cho Film Dissolve. |
| | p176 | Clip End/Start, lock, undo, tìm kiếm, 11 bộ xử lý, alpha, proxy không B-frame, đường dẫn worker và so viền mềm với công thức float. So đủ bộ ba byte khi ghép mask, viền alpha, mask ngoài hình, đổi tham số, bypass và keyframe trên worker. |
| | p154 | Vòng đời ảnh xem trước, giới hạn bộ nhớ, cache worker và pixel waveform. |
| | p142 | Khoảng cách giữa hình mới, mã hình thật và bit proxy, tiếng 48 kHz giả lập, phát đầu và sau tua. |
| | p133 | Nguồn 30000/1001, BT.709, GOP ngắn, 4K và codec khác qua điều kiện chọn, kiểm fallback khi thiếu frame. |
| | p130 | Hủy khi đọc gói, hai monitor, nhận reader lúc Play, kiểm chuyển tiếp sau tua xa. Mã trên hình cần nguồn dài. |
| | p126 | Biên IDR, lặp và bước lùi, so pixel với OpenCV, LRU nhỏ, lỗi mở hoặc seek. |
| | p123 | Profile theo packet, đo OpenCV, PyAV đủ gói và bỏ ảnh trung gian, kiểm SHA-256. |
| | p117 | Đỉnh working set Python và tiến trình FFmpeg riêng. ASTROCUT_P117_DATA tùy chọn có libx264.mp4, libx265.mp4 4K tổng hợp. Đọc 12 ảnh, đóng và đợi child. |
| | p110 | So pixel Program, scope, proxy, độ phân giải, opacity, cache lùi, phát lại và bàn giao cho queue đến đúng khung. |
| | p106 | Đọc liên tiếp và lùi ở biên, thay kích thước và chữ ký tệp, hủy trước đọc, lỗi, đóng slot. |
| | p101 | Profile OpenCV CPU và SHA-256. ASTROCUT_P101_DATA tùy chọn trỏ tới a.mp4 và proxy.mp4 dài P-85. Có 12 đích mỗi cấu hình, đối chiếu pixel và mã. |
| | p100 | Luồng tổng hợp và 2×120 mã. ASTROCUT_P100_P84 trỏ thư mục package Portrait gốc để kiểm thêm bản sao có SHA cố định. out/p100/acceptance.json. |
| | p99 | Sửa 100 key, so raster, Bezier, Undo/Redo, chữ Việt, sáu cỡ Export và Queue hai SRT. out/p99/controls-export.json. |
| | p98 | 5.000 dòng và 50 ảnh cùng tên, 20 truy vấn, kéo thả, poster đến muộn, hủy. ASTROCUT_P98_AB=1 đối chiếu d8b7657. |
| | p97 | 1.000 clip, 8 track, 100 pan/zoom, kéo 3 frame tại 29,97 DF, Undo. ASTROCUT_P97_AB=1 cần lịch sử Git P-85. |
| | p96 | Focus, JKL, Space, Step, timecode, thứ tự nút. ASTROCUT_P96_A trỏ master A P-85 để đo 60 paint. |
| | p95 | Kéo vạch ngang bằng QTest trong Graphics và Editing, 6 cấu hình E, mở lại, reset, overflow. out/p95/layout.json. |
| | p94 | Clock giả, ba góc, pause, zoom và proxy. ASTROCUT_P94_BENCH=1 đo 4 cặp, out/p94/quality-trace.csv. |
| | p93 | Lỗi trước/sau ghi, Cancel, encoder chỉ định, cũ, 10 bit, QC 30 khung, SHA-256 từng khung đưa vào encoder, PCM, VI/EN và khôi phục queue. |
| | p92 | 128 raster. Đặt ASTROCUT_P92_DATA tới thư mục out của lượt khảo sát P-85 để chạy 4 cặp B/C, out/p92/backend.json. |
| | p91 | Lỗi giả trước và giữa dòng, khung 29/30, EOF, CPU lỗi, đổi nguồn và proxy, xuất thiếu byte. out/p91/fallback.json. Ưu tiên GPU cho AVC trên Windows và giữ HEVC. Kiểm phục hồi đúng PTS khi reader AVC từ chối nguồn. |
| | p90 | Bộ giả cho thiếu encoder, thất bại, nhiều profile, timeout, hủy, đóng, sao chép bỏ đường dẫn. out/p90/capabilities.json. |
| | p89 | Ba tốc độ, lệch ±100/300 ms, jitter, vòng lặp clock giả 600 s, PCM hai bus 120 s, mất sink và ghi ngắn. out/p89/sync.json. |
| | p88 | 30 cut, giả lập startup 900 ms, EOF, chờ chung và 29/30. ASTROCUT_P88_BENCH=1 lưu 4 cặp lịch cũ/mới trên ba mẫu, out/p88/cut-trace.json. |
| | p87 | LRU 2 khung, 20 vòng nest, đổi file, tham chiếu sống. ASTROCUT_P87_BENCH=1 chạy dài A/B, ghi out/p87/cache.csv. |
| | p86 | 200 yêu cầu, đổi sequence, thả tại cut ở 1/2, so ảnh hai monitor, đảo thứ tự hoàn tất, fallback và đóng. Xem out/p86/seek-trace.json. |
| | p85 | Tiêm 119 tại 120, xác minh paint, ID, yêu cầu gộp, khôi phục và replay. baseline.json và survey.json trong chế độ dài. |
| | p84 | Bốn ca A–D ghi out/p84/acceptance.json. 5 MP4, 1.740 frame, 120 xung hai bus, chuyển gói cùng máy. Chạy riêng p84_test với ASTROCUT_P84_4K=1 trong scratch mới để thử 24 frame 3840×2160 phần mềm, bỏ biến khi chạy cả bộ. |
| | p36 | Monitor: Playback / Paused Resolution riêng (dừng thì vẽ lại theo Paused, nhớ qua lần mở), chỉ báo dropped frames (đếm, vàng, tooltip, click/lần phát sau reset; Source cũng có), rulers + guides (kéo từ ruler, di chuyển, kéo ra ngoài để xóa, Lock, Clear, Undo/Redo, không có trong ảnh render), đổi resolution/proxy giữ playhead và timecode. Đo tay: `tests/manual/bench_playback.py <repo> <scratch> [giây]` (không nằm trong run_all) |
| | p35 | Phím theo panel: Ctrl+C/V tới Project / Effect Controls / Timeline theo focus, đổi tên bin và sửa caption thì Space/Delete chỉ gõ chữ, Shift+1..7, ` phóng to, J/K/L (K giữ + chạm L/J = 1 frame, K + L/J giữ = phát chậm, thả phím hoặc mất focus thì dừng, không auto-repeat), Keyboard Shortcuts: Reassign + Undo |
| | p34 | Bố cục Editing: nút » và tooltip cho nhóm tab chật, lăn chuột đổi panel, thay đổi workspace được giữ khi chuyển/mở lại đến khi Reset to Saved Layout (Alt+Shift+0), rút/đổi màn hình đưa panel nổi và cửa sổ về vùng nhìn thấy, 1366×768 và 1920×1080 ở 100/125/150 % (màn hình ảo offscreen `configfile`) |
| | p33 | Match Source, kích thước sau crop, lần mở khóa đầu và phục hồi custom. Export Settings kiểu Premiere 2021 (Source/Output, Source Scaling, crop, ruler, preset, bitrate, Summary, Effects), lệnh VBR/CBR/2-pass, ProRes, PCM 24, audio-only, phụ đề cắt theo [In,Out), sidecar/burn-in, ghi qua file tạm (Cancel/lỗi encoder/lỗi .srt/file xuất hiện giữa chừng), xung đột tên, Retry, Export ngay + Import into project |
| | p31 | Multi-camera source, live cut, switch, continuous master, undo and export |
| | p30 | Custom workspaces, detached dock recovery, graphics layers, group, paragraph, Pen |
| | p29 | Program handles, mask, tracking, Levels, wipe and preview/export parity |
| | p28 | Nest audio, waveform, child mix, clip mixer, send and audio alignment |
| | p27 | Clip Marker, Synchronize, Merge Clips, Modify, Make Offline |
| | p26 | Project Panel, tab bin, Find, Search Bin, Label, Copy/Paste, Automate To Sequence và Remove Unused |
| | p25 | Preview cache, Enter, Render In to Out, hủy, xóa, Undo, nest, LUT, chuyển cảnh, so sánh pixel và tốc độ |
| | p24 | Timecode DF/NDF, phút 1/10 và giờ 1, Start Time, Timeline/Program, Source và timecode MP4, XMP giới hạn, xung đột, ưu tiên tag, Link Media |
| | p23b | Loop quanh cut, J/K/L, Esc, Slip/Slide bốn khung, linked A/V và lịch sử |
| | g2 | Giải mã H.264/AAC tại ba mốc sát biên 60 fps, kiểm số hình, PTS và thời lượng audio. Xuất: MP4 có tiếng, MP4/ProRes chỉ hình (không có luồng audio, không mix, vẫn ghi .srt), GIF, MP3/WAV chỉ tiếng (ffprobe), hủy giữa chừng (Cancelled, không còn file dở, xuất lại được); hộp Export Audio trong dialog (tóm tắt, settings, tắt với WAV/MP3/GIF); dòng lệnh `encode_command` |
| | f1 | Transition video: mọi loại A ở 0 % / B ở 100 %, loại cũ ở mặc định giữ hình cũ, Film Dissolve (tuyến tính, 25/50 %), Iris Round/Box (tâm, Reverse, viền), Band Wipe (ngang/dọc), Slide vs Push (4 hướng), Split (dọc/ngang), Edge Softness, Border, transition ở cuối clip, adapter params, lưu/mở, preview = export, so pixel matte theo dải, tốc độ 1080p; EC: menu loại + hàng tham số, 1 undo |
| | e1 | Audio transition: Constant Power/Gain/Exponential đo bằng DC trong bản trộn thật (25/50/75 %), crossfade giữa điểm cắt (A²+B² = 1, A+B = 1, nghe được clip A sau điểm cắt), cửa sổ trượt khi thiếu media, fade cũ không kiểu giữ nguyên filter; adapter `transitions` (list/update/remove, video align); áp từ Effects panel/Default Audio Transition (hai clip, 1 undo); menu đường cong EC; stem live mix; lưu/mở. Mức đo chia cho mức khô (file mono ra stereo = −3 dB) |
| | n1 / n2 | Bản xuất theo đường cong keyframe âm lượng (sai số < 0,01); bus track (limiter, pan nối tiếp, ducking) |
| | o4 | Hàng Mix (dB, kéo/gõ/Alt/bánh xe/menu, undo, mỗi sequence riêng, lưu); fader Master; live mix + bản xuất đúng −6 dB; nút S trên đồng hồ âm thanh; nút thư mục Project một nút |
| Phát video | o5 | `StreamReader` (khung đúng như `CvReader`, đọc trước `AHEAD`, nhảy ngắn không khởi động lại, lùi/nhảy xa thì khởi động lại, quá cuối file, lùi về phần mềm, đóng tiến trình); `hw_capture` (H.264 dùng CPU); `CvReader` lùi từng khung (khung đúng, nhanh); Renderer warm/preroll ở điểm cắt/`stop_streams`; MainWindow phát bằng stream, thumbnail không dừng phát / không tạo bước History, công tắc GPU |
| Media & tiếng (18/12) | q1 | Replace Footage (menu chuột phải Project, menu Clip Ctrl+H, menu clip timeline): mọi clip ở mọi sequence (cả sequence đóng) và subclip dùng file mới, in/out kẹp theo độ dài mới, khác loại bị từ chối, một bước undo/redo, lưu/mở |
| | q2 | Keyframe âm lượng trên hàng Mix (dải cao su dB): Ctrl+click/Pen thêm điểm, kéo, Ctrl+click chọn nhiều, Delete/Alt+click xóa, undo; mỗi sequence riêng, lưu/mở; không vào stem; live mix và bản xuất đo đúng (0/−6/−12 dB, cộng với Mix) |
| | q3 | Tiêu đề panel Timeline = "Timeline: <tên sequence>" (đổi tên, sequence mới/chuyển/xóa, undo, đổi workspace, mở project); menu Window vẫn là "Timeline" |
| | q4 | Bù trễ voice-over: `MicRecorder.note_duration` đo trễ (không mở micro), cài đặt "Latency compensation (ms)" (Auto/số cố định/0), take dời muộn hơn, take vẫn xếp chồng (bộ ghi giả) |
| Sửa từ báo cáo kiểm tra | r1 | `fu.run` không ném lỗi (lệnh quá dài/không có chương trình); trộn tiếng hỏng/không dựng được/stem lỗi → `_mixing` hết, phát câm; đóng cửa sổ xóa thư mục tạm + thumbnail; export xóa thư mục làm việc (cả khi lỗi); dọn thư mục cũ chỉ đúng tên của mình; xóa khi thoát |
| | r2 | Trộn tiếng theo làn: clip vào đúng mẫu, clip chồng trên một track cộng đúng, 200 clip = 1 làn (không `adelay`); nguồn `amovie` trong script = cùng tiếng với `-i` (bus, duck, fade, keyframe, file dùng chung, đường dẫn có dấu/nháy/ngoặc); 400 file không vượt dòng lệnh và trộn đúng |
| | r3 | `model.asdict` = `dataclasses.asdict` (không chung list); `from_dict` không giữ list của đầu vào, `copy=False`; History nén zlib, undo/redo trả đúng mọi bước; `seq_duration`/`seq_head`; `neighbor_finder` = `neighbors`; nhập nhiều file (song song, đúng thứ tự, file hỏng báo lỗi) và undo/redo chỉ dựng lại Project panel 1 lần |
| | r4 | `render_segments` (đường quét) = bản cũ trên 25 sequence ngẫu nhiên; playhead/chọn clip chỉ vẽ lại dải hẹp, vẽ một phần = vẽ toàn bộ (so pixel, `render(img, r.topLeft(), QRegion(r))`); `clone`; `_restore` chỉ trả clip đã đổi; Effect Controls một trang |
| | r5 | `waveform` đọc theo khối = đọc cả file; encoder in nhiều MB ra stderr không chặn export, encoder lỗi vẫn báo log; stem đang map được xóa sau (`LiveMix._doomed`) |
| Góp ý 18/12 | t1 | Chọn và kéo transition, căn chỉnh và kiểm tra thời gian render, sơ đồ A/B, nhập số frame, xóa/undo, lưu/mở lại, fade tiếng, Shift+lock, Shift/Alt+click, Ctrl+kéo chèn và Esc. Track mặc định V1 V2 / A1 A2; kéo/thả quá track cuối tạo V3/A3 (chỉ khi thả ở đó, undo một bước), Mix ngay dưới audio; đường V1/A1 ở giữa, giữ chỗ khi đổi workspace; playhead chỉ trên thước, vùng trống = chọn hình chữ nhật, click khoảng trống + Delete = đóng khoảng trống; phím = / + / -; fade handle (audio fade, dissolve hình); nhãn fx bên phải; nút dưới timecode, timecode/nút ở đầu trái dải thước, tab sequence = tiêu đề panel, không thanh Zoom; Project/Timeline giữ chỗ khi đổi workspace, Reset về mặc định; panel kéo được tới dải tiêu đề; kéo mép Tools thu Project panel; Adjustment Layer trống |
| | t2 | Nội suy kiểu Premiere (Linear mặc định, Auto/Continuous/Bezier, tay cầm = ảnh hưởng + tốc độ, kéo tay cầm trong đồ thị, undo); đồ thị vận tốc; zoom vùng keyframe (thanh, Ctrl+lăn, -, mở clip khác = cả clip); nút reset từng thông số (cả khi có keyframe); menu chuột phải Motion / hiệu ứng (Clear, Copy/Paste); mục Audio của clip liên kết; thả hiệu ứng chọn clip; stream transition khởi động sớm (không giật); cảnh báo thiếu media; B1: rê ô giá trị EC không hiện khung (style chỉ trong EC), tắt stopwatch có key → hỏi (`_confirm_hook`; Cancel/Esc giữ nút, key, history; OK giữ giá trị tại playhead, 1 undo; không hỏi khi bật / nút ◆ / rebuild; Level audio liên kết, tham số fx; hộp thật: Cancel mặc định), menu Temporal Interpolation (mode hiện tại / Mixed, 7 mode, nhiều key, undo); B2: Velocity Graph (`keys_velocity` hữu hạn, = đạo hàm số; marker key + chọn đồng bộ; đơn vị px/s, °/s, %/s; kéo dọc hai phía → Continuous, kéo ngang = influence, Ctrl+kéo tách, Ctrl+click nối, Esc hủy không thêm bước, thả = 1 undo; Keyframe Velocity… `_velocity_hook` + hộp thật; Position Y, Scale, Rotation, Opacity, tham số fx với 4 key; lưu/mở + render preview = export; ảnh `t2_velocity.png`); B3: Spatial Interpolation (không có `spatial` = giá trị y hệt trước, dự án cũ không có trường; key X/Y lệch thời điểm gộp `pos_times`; menu chỉ ở key Position; Bezier cong nhưng qua đúng mọi key; Program Monitor: đường đi + 2 tay nắm, kéo = đối xứng + 1 undo, Ctrl = một phía, Esc hủy; dời key giữ spatial; lưu/mở; preview = export trên đường cong, khác đường thẳng; ảnh `t2_path.png`). Lưu ý: mảng từ `Renderer.render` là view vào QImage — giữ `.copy()` |
| | t3 | Project panel: thứ tự cột, "30 fps", Media End; badge loại + tooltip nhiều dòng ở Icon View; Properties nền trắng (Image Size, Source Audio Format, codec); Delete hỏi khi là sequence, xóa sequence cuối → "(no sequences)" (lưu/mở, undo/redo, New Sequence, thả media tạo lại), xóa media undo được, Shift+Delete không |
| | t4 | Hộp New Sequence (tab, nhóm preset, danh sách Timebase, Editing Mode, mô tả preset, Custom khi sửa, codec theo định dạng preview), tạo sequence qua hộp (kích thước, fps 29.97 → `rate`, số track, settings lưu/mở, Cancel), Sequence Settings (chỉ tab Settings, undo), Clip Mismatch Warning (hỏi một lần, Change / Keep, clip khớp không hỏi, nhớ lựa chọn) |
| | t5 | Menu clip (mục + thứ tự Premiere, Label), Speed/Duration (50 %, Reverse — hình đúng khung soi gương, tiếng areverse/asetrate, undo), Frame Blending / Optical Flow (`blend_frames`), Add Frame Hold / Insert Frame Hold Segment / Frame Hold Options, Scale / Set to Frame Size (điểm ảnh gốc), Remove Attributes, Audio Gain (4 chế độ, Peak Amplitude, nghe nhỏ đi -12 dB), Make Subsequence, Cut, Scene Edit Detection (cắt + marker) |
| | t7 | Seek proxy (bộ test tắt nó cho mọi script khác: `ASTROCUT_SEEK_PROXY=0` trong run_all.sh): chỉ clip trên timeline, sau 3 s yên; file nào cần (GOP dài / > 1080p / HEVC), proxy 960 px GOP 8 cùng khung với gốc, cache (khóa theo file, prune LRU), tua xa nhanh hơn, Program và Source monitor chỉ dùng khi đang tua (khung dừng từ gốc), bước một khung không tính, công tắc + menu cờ lê, đóng app dừng job |
| | t6 | Export: `export_hw` (GPU chỉ cho HEVC, khung GPU = khung CPU), `rate_arg`, encoder phần cứng được liệt kê đều chạy, lệnh encode (fps, bitrate/sample rate âm thanh, đầu vào YUV / BGRA), ước lượng cỡ file, `popen_out` đủ byte, đường nhanh (OpenCV chép khung toàn màn, PIP giải mã nhỏ, YUV của OpenCV) = khung vẽ bằng QPainter, tốc độ dựng (lỏng), hộp Export (Frame Rate, Summary, Estimated File Size, mặc định phần cứng), xuất 25 fps / 44.1 kHz / 192 kbps thật |
| Voice-over | h4 / k6 / k14 | Voice-over (bộ ghi giả); đếm ngược, pre-roll, hủy; nhiều take (`Clip.takes`, `Session.set_take`) |
| Text | m6 | Text-Based Editing |
| Tổng hợp 17/12 | o3 | Razor và Add Edit (menu, Ctrl+K), khóa một phía, chọn riêng clip khóa, Undo/Redo. Color Matte theo Motion; kéo clip đè = ghi đè; Linked Selection; menu Project (View đầu, Properties cuối); tốc độ video chồng (song song, decoder mỗi clip chồng, bỏ layer bị che — ảnh giống hệt); undo nhẹ; UI kiểu Premiere (Home, ≡ workspace, tiêu đề panel, "1 of N items selected", cột Frame Rate/Media Start, menu cờ lê) |
| Tổng hợp | l1 | Markers / History / Info |

## AstroCut · Nghiệm thu P-68

Giữ nguyên p50_test để chạy đối chứng. Chạy p68_test trong scratch mới. Dữ liệu sinh tự động, mã frame 7 bit và tín hiệu 48 kHz có xung ở 250 ms mỗi giây. Xem out/p68/acceptance.json, ảnh PNG trước/sau tại cùng frame và SRT. Thử ngắt job bằng worker giả. Không dùng thiết bị thật.

Lượt Windows 11 offscreen ngày 19/12/2026 đạt 132/132, REG_SAME. P-68 có 8 MP4 qua QC, 4.200 frame giải mã đúng mã và góc, 25 điểm so pixel trước encode trùng tuyệt đối khi mở gói đã di chuyển. MAE lớn nhất trong các ảnh mẫu sau encode là 1,8387/255. Timeline 120 s có 1.800 frame, 120 xung không lệch cửa sổ 10 ms, −24,3 LUFS và −8,1 dBTP. Không suy ra đồng bộ A/V vật lý. Chưa kiểm trên máy thứ hai không gắn ổ gốc, ổ rời, hai màn hình DPI khác nhau hay 4K.

## AstroCut · Nghiệm thu P-50

Trên Windows 11 build 26300, Intel Core i7-1165G7, 8 luồng, RAM 15,8 GiB, Iris Xe, Python 3.14.10 và Qt offscreen. Bộ hồi quy đạt 113/113, mã thoát 0, REG_SAME. Mã ứng dụng tại 3cc9df6. P-50 bổ sung test và tài liệu.

### Chuyển gói

Các mẫu dùng nguồn màu và sóng sin tổng hợp. Nạp file v2 có clip màu, kiểm tra clip cũ, thay bằng nội dung thử, thêm marker, Undo/Redo, lưu, nạp lại và xuất. Đóng gói, đổi tên thư mục gốc, chuyển gói trong cùng máy, kiểm manifest rồi mở và xuất lần nữa. Sáu MP4 H.264/AAC đều đạt QC trên file thật. 19 frame trước mã hóa khớp từng pixel. So biên độ đỉnh audio sau giải mã theo từng 10 ms với sai số cho phép 0,0001. Không phát hiện đoạn im lặng 100 ms. Kiểm tra cả SRT tiếng Việt của mẫu dọc.

| Mẫu | Kích thước | Xuất gốc → sau chuyển | RAM gốc → sau chuyển | Sai số trung bình lớn nhất ở frame đã mã hóa |
|---|---|---|---|---|
| Phỏng vấn ba góc, 4 s, 3 cut | 320×180 | 0,826 → 0,665 s | 172,3 → 182,4 MiB | 0,333/255 |
| Graphic và phụ đề, 4 s | 180×320 | 0,405 → 0,398 s | 182,0 → 185,0 MiB | 0,702/255 |
| 20 nest và hai submix, 120 s | 320×180 | 5,391 → 5,833 s | 188,2 → 190,3 MiB | 0/255 |

Mỗi cặp chạy một lần, bản gốc trước. RAM là working set Python tại thời điểm sau QC, không tính tiến trình FFmpeg. Chưa có mốc RAM và thời gian xuất lịch sử tương đương. Không suy ra xu hướng hiệu năng từ một lượt đo.

### Phát lại

Chạy riêng tests/manual/bench_playback.py qua run_all.sh, 1080p30 trong 60 s. Mốc P-36 trong HANDOFF cũ rớt 2/1791 frame và seek p95 khoảng 323 ms. Lượt mới rớt 0/1785, Full p95 343,5 ms và 1/2 p95 394,2 ms. Chế độ audio là none nên không có số đo lệch A/V. Benchmark độc lập in JSON, không có marker FAILS hay OK. Mã thoát 0 và REG_SAME.

### Giới hạn

Chưa chuyển giữa hai máy hoặc hai ổ vật lý, chưa thử 4K thật, DPI hỗn hợp, màn hình hiệu chuẩn hay microphone. Tạm giữ P-49, P-51 và P-52 theo xác nhận của người dùng.
