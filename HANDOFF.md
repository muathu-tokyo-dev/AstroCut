# AstroCut — Handoff (17/12/2026)

AstroCut là trình dựng video kiểu Premiere Pro, viết bằng Python 3.14, PyQt6, OpenCV và FFmpeg. Giao diện bằng **tiếng Anh**. Repo GitHub **private**: `muathu-tokyo-dev/AstroCut`, nhánh `main`. Commit mới nhất: xem `git log` (phần ưu tiên Thấp cuối cùng là `fb929cb`).

Công việc đang làm là hiện thực file đặc tả *"Giao diện Premiere Pro toàn bộ thành phần và chức năng.pdf"*. Màn hình Home và các nhóm ưu tiên **Cao**, **Trung bình**, **Thấp** trong bảng gap của PDF đều đã xong (mục 3). Phần còn lại là các giới hạn ghi trong từng mục.

---

## 1. Môi trường và quy tắc làm việc (bắt buộc)

- **Chạy Python** bằng `.venv\Scripts\python.exe`. Lệnh `python` trần trên máy này là bản stub của Microsoft Store. Python thật là 3.14, gọi bằng `py`.
- **FFmpeg** cài qua winget (gói Gyan.FFmpeg). `editor/ffmpeg_utils._find` tự tìm được kể cả khi PATH chưa cập nhật.
- **Sửa nhiều chỗ cùng lúc**: viết script Python, `assert` mỗi chuỗi cũ xuất hiện đúng 1 lần rồi mới thay. Không thay hàng loạt bằng mảng lồng trong PowerShell: cách đó từng làm hỏng file.
- **Cài đặt (QSettings)**: mặc định ghi vào registry thật `HKCU\Software\AstroCut`. Mọi chỗ đọc/ghi cài đặt đều qua `editor/recent.settings()`.
  - Khi chạy test, **luôn** đặt biến môi trường `ASTROCUT_SETTINGS=<file .ini tạm>`. Các test trong `tests/manual` đã tự làm việc này.
  - Sau khi chạy test, so `reg query` trước và sau để chắc registry không đổi.
- **Kiểm tra mã thoát của test**, đừng chỉ grep chữ FAIL: tiến trình bị abort thì không in gì cả, grep sẽ trông như "đạt".
- **Chạy test với `python -u`**. Trong PyQt6, một exception xảy ra trong `paintEvent` sẽ làm **cả tiến trình bị abort** (thường thấy mã thoát 127) và mất toàn bộ output đang nằm trong bộ đệm.
  - Widget mới phải được hiển thị và vẽ thật trong test.
  - Mảng numpy lấy từ `image_view(QImage)` dùng chung bộ nhớ với ảnh: phải `.copy()` mảng **trước khi** ảnh bị giải phóng, nếu không sẽ segfault.
- **Không bật micro thật trong test** nếu chưa hỏi người dùng. Voice-over mới chỉ được test bằng bộ ghi giả (`h4_test.py`).
- **Ảnh chụp offscreen** cần đặt `QT_QPA_PLATFORM=offscreen` và `QT_QPA_FONTDIR=C:\Windows\Fonts`.
- **Commit message** kết thúc bằng dòng `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Git identity chỉ đặt trong config của repo.
- Người dùng giao tiếp bằng tiếng Việt. Làm theo từng phần, mỗi phần một commit, rồi push và báo cáo.

## 2. Test (thư mục `tests/manual/`)

Lệnh chạy mẫu, trong Git Bash, đứng ở thư mục gốc repo:

```
export PYTHONIOENCODING=utf-8 QT_QPA_FONTDIR='C:\Windows\Fonts' ASTROCUT_SETTINGS="$SCR/out/t.ini"
.venv/Scripts/python.exe -u tests/manual/h3_test.py "$(pwd -W)" "<SCR>"
```

`<SCR>` là thư mục làm việc tạm. Phần lớn test cần `<SCR>/sample.mp4` (video 8 giây, 1280×720, 30 fps, có tiếng) và thư mục con `<SCR>/out`. `home_test.py` và `shot.py` có sẵn lệnh ffmpeg (nguồn `testsrc2` và `sine`) để tạo file mẫu. Riêng `home_test.py` nhận đối số thứ 2 là `<SCR>/out`.

| Script | Kiểm tra |
|---|---|
| interact.py | Hồi quy toàn UI (in ra `errors: 0`, `OK`) |
| e2e.py | Import, xem trước và xuất H.264 với đường dẫn tiếng Việt |
| home_test.py | Màn hình Home, danh sách gần đây, New Project, khôi phục autosave |
| ui2_test.py | Thả file từ Explorer vào Project, chiều cao tối thiểu Timeline, zoom monitor, bấm chỗ trống để dời playhead, render bar |
| ui3_test.py | File nhiều track âm thanh, kéo đổi chiều cao track, dạng sóng, khử trùng đường dẫn |
| ui4_test.py | Timecode đậm, ruler cố định, bấm khi đang phát thì dừng, vị trí transition, Effect Controls mới (chọn/kéo keyframe, khung chọn, đồ thị, scrub) |
| p2_test.py | Source patching, targeting, sync lock, Lift/Extract |
| p3_test.py | Ô số kéo được, Anchor Point, Blend Mode, nội suy keyframe |
| p4_test.py | RGB Curves, Color Wheels |
| h1_test.py | Tay xoay và Comparison View trên Program Monitor |
| h2_test.py | HSL Secondary, Color Match |
| h3_test.py | Mask, Time Remapping |
| h4_test.py | Voice-over (dùng bộ ghi giả) |
| m1_test.py | Drag Video Only / Drag Audio Only từ Source Monitor |
| m2_test.py | Thanh zoom hai đầu dưới Timeline (kéo thân, kéo hai đầu, bấm nhảy, nhấp đúp vừa khít) |
| m3_test.py | Track Select Forward, Zoom tool, Rectangle/Ellipse, Pen mask (vẽ, đóng, kéo điểm, Enter/Esc/Backspace, render) |
| m4_test.py | Hiệu ứng video: xử lý từng hiệu ứng, render, keyframe tham số, Effect Controls (bật/tắt, đổi thứ tự, xóa, reset), undo, lưu/mở, adjustment layer |
| m5_test.py | Essential Graphics > Layers: thứ tự, chọn, ẩn/hiện (Shift+E), đổi thứ tự (đổi track / thêm track), đổi tên, clip tắt không render/không mix |
| m6_test.py | Text-Based Editing: transcript, chọn chữ → In/Out, bấm chữ → tua, Delete → Extract, Lift, tìm kiếm, From Captions, luồng Speech to Text, undo, lưu/mở |
| l1_test.py | Panel Markers (sửa tên/In/Duration/Comment, lọc màu, đổi màu, xóa, undo), History (nhãn từng bước, bấm để nhảy, Step Backward/Forward), Info |
| l2_test.py | Group / Ungroup (chọn cả nhóm, Alt chọn lẻ, dán thành nhóm mới), Make Subclip (từ Source In/Out hoặc clip đang chọn, hiện ở Project panel, kéo/Overwrite dùng đúng đoạn, xóa, undo), Nest / Un-nest (hình và tiếng giống hệt trước khi lồng, cắt đầu, Motion và hiệu ứng trên nest, tốc độ, trong suốt chỗ trống, nest lồng nest, lưu/mở) |
| l3_test.py | Essential Sound: preset theo loại âm thanh, DeHum (đo FFT: 50 Hz và hài giảm > 15 dB, 1 kHz không đổi), DeEss (đo ở 7 kHz), Reverb (đuôi vang, mức gần như giữ nguyên), panel (Custom, undo, lưu/mở, Paste Attributes, tự làm mới) |
| l4_test.py | Audio Track Mixer: rack hiệu ứng track (thêm, giới hạn 5 ô, bypass, đổi thứ tự, xóa, undo; đo High Cut, Compressor), automation (đo mix theo keyframe âm lượng / pan, Off bỏ qua; ghi bằng Write, Touch, Latch khi phát giả lập; Read cho fader chạy theo; tỉa điểm; lưu/mở; xóa automation) |
| l5_test.py | Project panel: cột metadata sửa được (Name, Scene, Shot, Description, Log Note; cột khác không sửa được), tìm theo metadata, sắp xếp, ẩn cột, undo, lưu/mở; hover scrub (dải khung hình nền, khung khớp video thật, subclip, di chuột thật, rebuild an toàn); Freeform View (đặt vị trí, giữ qua rebuild/resize, lưu/mở, reset, undo) |
| s1_test.py | Nhiều sequence: mở file v2 (chuyển sang v3, nest cũ thành sequence), tab sequence, đổi sequence (không thành bước undo, giữ playhead riêng), đặt sequence vào sequence khác (hình và tiếng giống hệt), chặn vòng lặp, sửa trong sequence con thì nest cập nhật, undo giữ sequence đang mở, double-click nest mở sequence con, Nest tạo sequence mới, đổi tên (tab, Project panel), Overwrite bằng sequence, quy tắc xóa và undo, lưu/mở, `recent.project_meta`, nhãn History |
| shot.py | Chụp ảnh UI theo workspace |

Chạy với `PYTHONIOENCODING=utf-8` (ui4 và e2e in ký tự ngoài cp1252).

**Cách nhanh nhất (từ 17/12/2026):** `bash tests/manual/run_all.sh <SCR>` trong Git Bash ở thư mục gốc repo. Script tự tạo `sample.mp4` nếu thiếu, chạy mọi test (hoặc chỉ các tên truyền thêm, ví dụ `bash tests/manual/run_all.sh <SCR> k1_test m3_test`), in `rc=` từng script, so registry (`REG_SAME`) và kết thúc bằng `FAILED SCRIPTS: <n>`. Log từng script ở `<SCR>/out/run_<tên>.log`. Thêm test mới thì thêm tên vào biến `ALL` trong script.

| Script mới (17/12) | Kiểm tra |
|---|---|
| s2_test.py | Sequence Settings (hộp thoại, đổi cỡ/fps/tên, undo, sequence đang đóng), đóng/mở tab sequence, nest khác tỉ lệ được letterbox |
| k1_test.py | Keyframe mask (trường elip/chữ nhật và path Pen), tay nắm mask trên Program Monitor, render, razor, undo, lưu/mở |
| k2_test.py | Ultra Key và 8 hiệu ứng mới (đo trên mảng), preset hiệu ứng, eyedropper, kéo thả đổi thứ tự hiệu ứng |
| k3_test.py | Reduce Rumble / Reduce Reverb / Dynamics (đo FFT/RMS), panel Sound, Paste Attributes; chọn stream tiếng ở Source Monitor |
| k4_test.py | Project panel: thanh trượt cỡ thumbnail, Set / Clear Poster Frame, undo, lưu/mở |
| k5_test.py | Automation trên timeline: hiện Volume/Pan, Ctrl+click thêm điểm, kéo, Shift+kéo, Alt+click xóa, Off → Read |
| k6_test.py | Voice-over: đếm ngược, pre-roll, hủy khi đang đếm, take đặt đúng điểm punch-in (bộ ghi giả) |

Toàn bộ bộ test giờ mất hơn 10 phút (31 script): chạy `run_all.sh` ở chế độ nền (`run_in_background`) rồi đọc kết quả, đừng chạy foreground với timeout 10 phút. Trong lúc bộ test chạy **đừng sửa code** (mỗi script nạp code lúc khởi động, sửa giữa chừng sẽ test lẫn code cũ/mới).

Cách cũ, chạy tay (25 script, khoảng 6–8 phút) và so registry, trong Git Bash ở thư mục gốc repo, với `SCRW` là đường dẫn Windows của `<SCR>`:

```
reg query 'HKCU\Software\AstroCut' /s > "$SCR/reg_before.txt" 2>&1
export PYTHONIOENCODING=utf-8 QT_QPA_FONTDIR='C:\Windows\Fonts' ASTROCUT_SETTINGS="$SCRW/out/t.ini"
for f in e2e interact home_test h1_test h2_test h3_test h4_test m1_test m2_test m3_test m4_test m5_test m6_test \
         l1_test l2_test l3_test l4_test l5_test p2_test p3_test p4_test ui2_test ui3_test ui4_test s1_test; do
  .venv/Scripts/python.exe -u tests/manual/$f.py "$(pwd -W)" "$SCRW" > "$SCR/out/run_$f.log" 2>&1
  echo "$f rc=$? $(grep -E 'FAILS|^OK' "$SCR/out/run_$f.log" | tail -1)"
done
reg query 'HKCU\Software\AstroCut' /s > "$SCR/reg_after.txt" 2>&1; diff "$SCR/reg_before.txt" "$SCR/reg_after.txt" && echo REG_SAME
```

`e2e.py` không in dòng `FAILS`/`OK` (in thông tin file xuất), chỉ xem mã thoát. Các test `l*` tự tạo file âm thanh thử bằng `aevalsrc` trong `<SCR>/out/l3`, `l4`, `l5`. Lần chạy cuối (16/12/2026, phần Nhiều sequence): cả 25 script mã thoát 0, in `FAILS: 0`/`OK`, registry không đổi.

## 3. Tiến độ theo PDF (đã xong toàn bộ bảng gap)

Mọi mục dưới đây đã làm. Phần "Giới hạn" / "Chưa có" trong từng mục là việc có thể làm tiếp (tổng hợp ở mục 5).

### Ưu tiên Trung bình

1. ~~**Source Monitor: kéo riêng hình hoặc tiếng.**~~ **Đã xong.** `DragHandle` trong `monitors.py`; MEDIA_MIME giờ là `path|in|out|part` (part `v`/`a`/rỗng, dạng 3 trường cũ vẫn đọc được).
2. ~~**Timeline: thanh zoom hai đầu.**~~ **Đã xong.** `ZoomScrollBar` trong `timeline.py` (vẫn tên `TimelinePanel.hbar`). Phát `rangeChanged(start, end)` theo giây; `_on_hbar` đổi thành `pps = (width-HEADER_W)/(end-start)` (kẹp 1..1200) và `offset = start`. Kéo thân thanh để cuộn, kéo một đầu để zoom (đầu kia giữ nguyên), bấm ngoài thanh để nhảy tới đó, nhấp đúp để `zoom_fit`. Thanh luôn rộng tối thiểu `MIN_W` px.
   - Render bar đã xong (`timeline.render_segments`, `clip_cost`): xanh = không hiệu ứng, vàng = có hiệu ứng, đỏ = nhiều hiệu ứng/lớp chồng. Chưa có bộ nhớ đệm render nên "xanh" nghĩa là "không cần render".
   - Code liên quan: `TimelineCanvas.pps`, `offset`, `viewChanged`, `sync_scroll`.
3. ~~**Công cụ mới.**~~ **Đã xong.**
   - `timeline.TOOLS` là nguồn duy nhất: cột Tools và phím tắt trong `mainwindow` đều đọc từ đây (công cụ có phím rỗng thì không gán phím). `SELECT_LIKE` = các công cụ hành xử như Selection trong Timeline (pen, rect, ellipse, type).
   - Track Select Forward (A): `_track_select_forward` chọn mọi clip có `end > t` (Shift: chỉ track đó, bỏ qua track khóa), rồi kéo kiểu move với `same_track=True` (không đổi track).
   - Zoom (Z): bấm = ×2 quanh chỗ bấm, Alt+bấm = ÷2, kéo = zoom vừa khoảng đó (drag mode `zoomrect`, có vẽ vùng chọn). Con trỏ vẽ từ icon (`tool_cursor`).
   - Rectangle/Ellipse: kéo trong Program Monitor → `ProgramView.shapeDrawn` → `MainWindow._shape_drawn` → `new_item(key, pos, size)`. Shift = hình vuông/tròn; bấm không kéo = cỡ mặc định. Công cụ vẫn giữ sau khi vẽ (giống Premiere).
   - Pen (P): bấm các điểm lên clip đang chọn (tọa độ theo layer, qua `layer_pts`/`to_layer`/`from_layer`, nên đúng cả khi clip bị xoay/scale). Bấm điểm đầu hoặc Enter để đóng; Backspace bỏ điểm cuối; Esc hủy; đổi công cụ/clip thì hủy. Đóng → `maskDrawn` → `_mask_drawn` đặt `mask = {"shape": "path", "pts": [[x, y], ...]}`. Khi đang dùng Pen, kéo một điểm của mask path để di chuyển nó (có undo).
   - Render: `render._path_alpha` (cv2.fillPoly có khử răng cưa; expansion = dilate/erode theo tỉ lệ bề rộng; feather = Gaussian blur). Effect Controls có mục "Free Draw (Pen)" (tạo path 4 điểm mặc định và chuyển sang Pen), ẩn Center/Size khi là path.
   - Chưa có: Pen vẽ hình (shape layer dạng path) khi không chọn clip; đường cong Bezier cho điểm Pen; keyframe cho mask path.
4. ~~**Thêm hiệu ứng.**~~ **Đã xong.** Gaussian Blur, Sharpen, Crop, Mirror, Lens Distortion, Black & White, Tint.
   - `editor/effects.py`: `EFFECT_DEFS` (tên, nhóm, tham số kiểu `num`/`bool`/`choice`/`color`), `PROCESS` (hàm xử lý trên mảng BGRA premultiplied), `apply_stack`. Thêm hiệu ứng mới = thêm một mục vào `EFFECT_DEFS` + một hàm vào `PROCESS`; panel Effects và Effect Controls tự hiện.
   - `Clip.effects = [{"id", "type", "on", "params"}]`. Tham số số đặt keyframe được qua tên thuộc tính `fx:<id>:<param>`; `Clip.base_value`/`set_base` xử lý tên này, nên `value`/`set_value`/`toggle_animation` và lanes keyframe dùng chung.
   - Render (`render._draw_clip`): chạy hiệu ứng trước mask và Motion (như Premiere). Tham số tính bằng pixel sequence, đổi sang pixel ảnh bằng `k = (H / project.height) / fit`. Layer chữ/hình được thêm lề trong suốt (`effects.blur_pad`) để blur lan ra ngoài; khung transform vẫn giữ kích thước cũ. Adjustment layer: hiệu ứng áp lên toàn bộ ảnh bên dưới, trộn theo opacity.
   - Áp hiệu ứng: key `vfx:<type>` trong `apply_effect_to` (thả lên nửa audio thì gắn vào clip video liên kết). Effect Controls: mỗi hiệu ứng một section với nút fx bật/tắt, lên/xuống, xóa (xóa luôn keyframe), reset. Paste Attributes chép cả `effects`.
   - Chưa có: kéo thả để đổi thứ tự; preset hiệu ứng; mask riêng cho từng hiệu ứng.
5. ~~**Graphics: danh sách layer.**~~ **Đã xong.** Mỗi chữ/hình ở đây là một clip riêng, nên "layer" = các clip text/shape đang nằm dưới playhead, xếp theo track (trên cùng đứng đầu).
   - `text_panels.LayersBox` (giữ nguyên qua các lần `EssentialGraphics.rebuild`, được gắn lại vào body mới). Tự làm mới khi playhead/selection/project đổi, chỉ dựng lại khi danh sách thật sự khác (`_sig`).
   - Bấm hàng = chọn clip; con mắt = `Clip.enabled`; mũi tên/kéo thả/menu chuột phải = đổi thứ tự; chuột phải > Rename đặt `Clip.label`.
   - `Session.graphic_layers(t)`, `Session.move_layer(cid, up)`: đổi track với layer kề nếu vừa; nếu không, dời sang track trống đầu tiên phía bên kia, hoặc chèn track mới ngay đó rồi đánh số lại V1..Vn (`_renumber_video_tracks`, chỉ đổi tên dạng `V<số>`).
   - `Clip.enabled` (Clip > Enable / Disable Clip, Shift+E, `Session.toggle_enabled`): clip tắt không render, không vào audio mix (`audible_clips`), hiện tối kèm nhãn `[disabled]` trên Timeline.
   - Chưa có: layer bên trong một graphic (nhiều chữ/hình trong cùng một clip như Premiere).
6. ~~**Text-Based Editing.**~~ **Đã xong.** Panel **Text** (`panels/transcript_panel.py`, dock key `text`; nằm cùng nhóm tab Source ở workspace Editing và cạnh Captions ở workspace Captions).
   - `Project.transcript = [{"s", "e", "words": [[s, e, w], ...]}]` theo giây của sequence; hàm trong `editor/transcript.py` (`from_segments`, `from_captions`, `cut`, `word_at`, `flat`). Lưu trong project nên undo/lưu/mở đều theo.
   - Nguồn: "Transcribe Sequence" (Whisper với `word_timestamps=True`; `MainWindow.transcribe(target)`, `target="text"` chỉ lưu transcript, `"captions"` lưu transcript + tạo caption như cũ) hoặc "From Captions" (thời gian từng chữ ước lượng theo độ dài chữ).
   - Bôi đen chữ → đặt In/Out (không ghi undo); bấm một chữ → tua tới; chữ đang phát được gạch chân và tự cuộn khi đang phát; ô tìm kiếm tô vàng kết quả, Enter/mũi tên chọn kết quả.
   - Delete/Backspace (view nhận ShortcutOverride nên không xóa clip) hoặc nút Extract → `Session.text_cut(a, b, ripple=True)` = Extract trên các track targeted + cắt transcript, một bước undo. Nút Lift = `ripple=False`.
   - Giới hạn: transcript gắn với thời gian sequence lúc tạo; nếu sửa timeline ở chỗ khác (không qua panel Text) thì transcript có thể lệch, cần Transcribe lại. Chưa có nhận diện người nói, chưa sửa chữ trong transcript.

### Ưu tiên Thấp

1. ~~Panel Markers, History, Info~~ (xong, `editor/panels/info_panels.py`):
   - Markers: bảng Name / In / Duration / Comment sửa trực tiếp, lọc theo màu, menu chuột phải đổi màu (`MARKER_COLORS`), bấm dòng → tua. Marker có thêm `dur` và `comment`; marker có độ dài vẽ thành thanh trên thước timeline.
   - History: `History.labels` lưu nhãn mỗi bước (`describe_change` so sánh hai trạng thái), `History.goto(i)`; bấm một dòng → `Session.goto_history(i)`. Bước đã undo hiện màu xám.
   - Info: clip đang chọn, sequence, các clip dưới playhead.
   - Ba panel nằm chung tab với Project trong workspace Editing; menu Markers có "Markers Panel".
2. ~~Menu Clip: Group, Make Subclip, Nest~~ (xong):
   - Group (Ctrl+G) / Ungroup (Ctrl+Shift+G): `Clip.group_id`. `Session.select(..., grouped=True)` thêm cả nhóm; Alt+click chọn một clip. Dán tạo nhóm mới. Timeline hiện huy hiệu `[group]`.
   - Make Subclip (Ctrl+U): `Project.subclips` = `{"id", "name", "path", "in", "out", "bin"}`. `MainWindow.subclip_range()` lấy In/Out của Source Monitor (khi timeline không giữ focus), nếu không thì đoạn nguồn của clip đang chọn. Project panel hiện subclip với khóa `sub:<id>`; kéo thả mang theo `path|in|out`; mở trong Source thì đặt In/Out.
   - Nest: clip `kind="nest"` trỏ tới một sequence qua `Clip.seq_ref` (trước đây là `Clip.nested` nội tuyến; file cũ được chuyển khi mở, xem mục Nhiều sequence bên dưới). `Project.nest_project(c)` dựng lại sequence bên trong (dùng chung media). Render: `Renderer.render(..., transparent=True)` cho sequence con rồi vẽ như một layer (Motion, Opacity, mask, hiệu ứng, Time Remapping đều dùng được). Tiếng: `ffmpeg_utils._nest_audio` chuyển các clip tiếng bên trong ra thời gian ngoài (cắt theo in/out, nhân tốc độ nest); âm lượng/pan của track bên trong nằm ở `clip._tr`. `TIMED_KINDS` = video, audio, nest (có in point, cắt/slip được).
   - Un-nest (thêm, Premiere không có): trả các clip về timeline, chỉ phần nest đang hiện; hiệu ứng của chính clip nest bị bỏ. Không cho un-nest khi nest đổi tốc độ hoặc có Time Remapping.
   - Giới hạn: Nest không có clip tiếng riêng trên track audio; tiếng bên trong không hiện trên Audio Track Mixer và không có dạng sóng. Time Remapping trên nest chỉ tác động lên hình.
3. ~~Essential Sound: preset, DeHum, DeEss, Reverb~~ (xong, `editor/sound.py`):
   - Trường mới của `Clip`: `dehum` ("" | "50" | "60"), `deess` (0..1), `reverb` (0..1), `reverb_type` (room | hall | outdoor).
   - `sound.clip_filters(c)` dựng chuỗi filter FFmpeg và được `build_audio_mix_command` gọi (xem trước và xuất đều dùng). Với Dialogue: highpass → DeHum (`bandreject` ở tần số điện và 3 hài) → Reduce Noise → Clarity → DeEss (`deesser`). Với mọi loại có Audio Type: Reverb (`aecho` nhiều tap, hạ mức đầu ra để âm lượng gần như giữ nguyên).
   - Preset: `sound.PRESETS` theo loại âm thanh. Mỗi preset đặt đủ mọi trường của loại đó (`_BASE`), nên chọn preset khác sẽ thay hẳn preset cũ. Combo tự hiện "(Custom)" khi giá trị lệch preset.
   - Panel tự làm mới khi dự án đổi từ nơi khác (Paste Attributes…) và khi được hiện lại.
   - Giới hạn: Reverb là tiếng vang mô phỏng bằng `aecho`, không phải convolution reverb. DeEss không có ô chọn tần số. Chưa có Reduce Rumble, Reduce Reverb, Dynamics, EQ preset riêng.
4. ~~Audio Track Mixer: rack hiệu ứng theo track, automation~~ (xong):
   - `Track.effects` = `[{"id", "type", "on", "v"}]` (tối đa `sound.TRACK_FX_SLOTS` = 5): Low Cut, High Cut, Bass, Treble, Compressor, Hard Limiter, Reverb. Mỗi loại có một tham số (`sound.TRACK_FX`). Ô hiệu ứng trên strip: bấm để sửa giá trị, Bypass, Move Up/Down, Remove.
   - `Track.automation` = `{"volume" | "pan": [[t, v], ...]}` theo thời gian sequence, và `Track.auto_mode` = off | read | write | touch | latch.
   - Mix: track có hiệu ứng hoặc automation thì xử lý sau chuỗi riêng của clip (sau `adelay`, nên `t` là thời gian sequence). Thứ tự: hiệu ứng (pre-fader) → âm lượng track (biểu thức `_keyframe_expr`) → pan. Pan automation tách hai kênh, mỗi kênh một `volume` theo biểu thức, rồi `join`. Track không có hiệu ứng/automation thì chuỗi lọc giữ nguyên như cũ.
   - Ghi: `AudioMixer.ctl` = MainWindow; ghi ở mỗi tick `playheadChanged` khi đang phát tốc độ 1×. Write ghi cả lượt; Touch ghi khi đang giữ fader hoặc núm pan; Latch ghi từ lúc chạm đến khi dừng. Đầu mỗi đoạn có điểm neo giữ đường cũ; cuối đoạn trượt về đường cũ sau 0,25 s (`AUTOMATCH`). Khi dừng (`MainWindow.stop` → `playback_stopped`): tỉa điểm (`sound.thin_auto`), một bước undo "Track Automation", Write chuyển thành Touch. Read: fader và núm chạy theo automation khi phát.
   - Giới hạn: bản xem trước là file mix dựng sẵn nên khi đang ghi không nghe được thay đổi; nghe ở lượt phát sau. Hiệu ứng track chạy riêng trên từng clip của track, không phải trên bus: hiệu ứng tuyến tính thì như nhau, Compressor/Limiter thì khác một chút khi các clip chồng nhau. Chưa có automation cho tham số hiệu ứng, chưa vẽ automation trên timeline, chưa có send/submix.
5. ~~Project panel: hover scrub ở Icon View, cột metadata sửa được, Freeform View~~ (xong):
   - Metadata: `MediaInfo` thêm `label` (tên hiển thị, rỗng = tên file; `display`), `scene`, `shot`, `description`, `log_note`; subclip dùng cùng khóa trong dict. List View có các cột `COLUMNS`; chỉ cột trong `META_COLS` sửa được (`_MetaDelegate`). Sửa: bấm lần nữa vào ô đang chọn, F2, hoặc nhấp đúp ở cột metadata (nhấp đúp ở cột khác vẫn mở Source). Bấm tiêu đề cột để sắp xếp; chuột phải tiêu đề để ẩn/hiện cột. Tìm kiếm khớp cả metadata. Đổi tên trong Project không đổi tên clip đã có trên timeline (giống Premiere).
   - Hover scrub (Icon View và Freeform View): `Assets.request_scrub` chạy một lệnh FFmpeg (`fu.scrub_sprite`: `fps`, `scale`, `tile`) ở luồng nền, tạo `SCRUB_FRAMES` = 20 khung nằm cạnh nhau. `_Grid.mouseMoveEvent` → `ProjectPanel._scrub` cắt khung theo vị trí chuột (subclip thì trong khoảng in/out), vẽ thanh vị trí, tooltip hiện timecode; rời chuột thì trả ảnh cũ. `scrub_time()` cho biết thời điểm đang xem.
   - Freeform View (nút thứ ba ở thanh dưới): `_Free`, QListWidget `Movement.Free` + `ResizeMode.Fixed`. Kéo thẻ trong view thì đổi chỗ (thả từ view khác hoặc từ Explorer vẫn như cũ); vị trí lưu ở `Project.freeform` (`key → [x, y]`, một bước undo "Freeform Layout"). Mục mới xếp thành hàng bên dưới các thẻ đã đặt. Menu chuột phải có "Reset Freeform Layout".
   - Giới hạn: chưa có thanh trượt cỡ thumbnail, chưa có nhóm/stack trong Freeform, chưa đặt poster frame. Kéo thả thật trong Freeform chưa được test tự động (QDrag cần chuột thật); test kiểm phần đặt vị trí, lưu và đọc lại.

### Nhiều sequence (gợi ý 1 của phiên trước, xong)

- Model: các trường sống của `Project` (`SEQ_FIELDS`: width, height, fps, tracks, clips, markers, in/out, patch, transcript) là của sequence đang mở `Project.seq_id`. Các sequence khác nằm đóng gói trong `Project.packed[id]` (dict như khi lưu). `Project.seqs` = `[{"id", "name", "bin"}]` theo thứ tự. Hàm: `switch(sid)`, `add_sequence`, `remove_sequence`, `seq_data(sid)` (sequence đang mở thì đóng gói mới), `seq_duration`, `refs_of`, `reaches` (phát hiện vòng lặp), `used_sequences`, `nest_source(clip)`.
- File phiên bản 3: `{"app", "version": 3, "active", "sequences": [{id, name, bin, ...SEQ_FIELDS}], "media", "bins", "subclips", "freeform"}`. File v1/v2 (phẳng) vẫn mở được và thành "Sequence 01"; nest nội tuyến cũ được `_migrate_nests` tách thành sequence riêng ("Nested Sequence NN").
- Undo: trạng thái History là toàn bộ dự án (mọi sequence) nhưng bỏ khóa `active`, nên đổi sequence không thành bước undo; undo/redo giữ nguyên sequence đang mở (`Session.restore` gọi `switch` lại). `describe_change` cho nhãn New Sequence / Delete Sequence / Rename Sequence / Nest.
- `Session`: signal `sequencesChanged`; `switch_sequence` (chốt thao tác đang dở, nhớ playhead riêng từng sequence trong `_playheads`), `new_sequence`, `rename_sequence`, `delete_sequence` (không xóa sequence cuối cùng hoặc sequence đang được nest), `place_sequence` (đặt sequence thành clip nest; từ chối vòng lặp và sequence rỗng). `nest_selected` tạo sequence mới.
- UI: thanh tab sequence trên timeline (`SequenceTabs`) có nút "+" và menu chuột phải New / Rename / Delete; menu Sequence có New Sequence (Ctrl+N), Rename Sequence…, Delete Sequence. Project panel liệt kê sequence (khóa `seq:<id>`) ở đầu: nhấp đúp mở, đổi tên ở cột Name, chuyển bin, xóa, kéo vào timeline hoặc Insert/Overwrite. Double-click clip nest mở sequence con. Tiêu đề hiện `Project › Sequence`. Info panel có tên sequence.
- Sửa sequence con thì mọi nest dùng nó cập nhật (cache render khóa theo `nest_source`). Un-nest vẫn giữ.
- Giới hạn: sequence con có cỡ khung khác thì bị kéo giãn theo khung sequence cha. Mọi sequence luôn hiện thành tab, chưa có mở/đóng tab. Tiếng trong nest vẫn không nằm trên track audio. Chưa có Sequence Settings để đổi cỡ/fps sau khi tạo (New Sequence lấy theo sequence đang mở).

### Phần cao đã làm nhưng còn giới hạn

- **Mask**: elip, chữ nhật và path vẽ bằng Pen (kéo được từng điểm trên Program Monitor). Chưa có keyframe cho mask, chưa theo dõi chuyển động (tracking), chưa kéo được khung elip/chữ nhật trực tiếp trên Program Monitor (chỉ chỉnh số trong Effect Controls).
- **Time Remapping**: chỉ tác động lên hình; tiếng giữ tốc độ của clip. Cắt một đoạn có ease thì không giữ chính xác hình dạng đường cong (Linear và Hold thì giữ chính xác).
- **Nội suy keyframe âm lượng khi xuất**: chỉ có tuyến tính hoặc Hold, các kiểu ease bị xấp xỉ thành tuyến tính (`ffmpeg_utils._keyframe_expr`).
- **Color Match**: chỉ khớp trung bình và độ tương phản theo từng kênh, chưa nhận diện khuôn mặt.
- **Nhiều track âm thanh**: mỗi audio stream thành một clip riêng (`Clip.stream`, `MediaInfo.audio_streams`), xếp xuống A1, A2… Source Monitor vẫn chỉ phát stream đầu tiên.
- **Dạng sóng**: 200 đỉnh/giây, thang log (sàn -54 dB, `timeline.wave_display`), đỉnh theo từng cột pixel (`peak_columns`). Khóa cache: `wave_key(path, stream)`.
- **Chiều cao track**: `Track.height` (0 = mặc định), kéo viền dưới ở phần header hoặc double-click header.
- **Voice-over**: chưa thử với micro thật; chưa có đếm ngược, pre-roll hay ghi đè lần thu (take).

### Phiên 17/12/2026 (làm theo mục 5, tự động)

1. **Sequence Settings** (`ecb488b`): `panels/seq_settings.py` (`SequenceSettingsDialog`: tên, preset cỡ khung, W/H tùy ý làm tròn số chẵn, timebase). `Session.sequence_settings(sid, name, w, h, fps)` sửa được cả sequence đang đóng (thay dict mới trong `packed` để cache nest nhận ra thay đổi), một bước undo "Sequence Settings". Mở từ menu Sequence, menu tab, menu Project panel (mục sequence) và File > Project Settings. Program Monitor đặt lại `aspect` mỗi lần render.
   - Tab sequence đóng được (nút x, menu tab, Sequence > Close Sequence Tab): `Session.closed_tabs` (trạng thái xem, không lưu, không undo). Mở lại sequence (Project panel, double-click nest…) thì tab hiện lại. Tab cuối cùng không đóng được.
   - Nest khác tỉ lệ khung: render sequence con ở cỡ vừa khít (letterbox) thay vì kéo giãn (`render._draw_clip`, nhánh nest).
2. **Mask nâng cao** (`916a7fb`): thuộc tính keyframe `mask:<trường>` (x, y, w, h, feather, expansion, opacity) và `mask:pts` (path Pen, giá trị là list điểm, nội suy từng điểm khi cùng số điểm, khác số điểm thì giữ). `Clip.base_value/set_base` xử lý tiền tố `mask:`; `Clip.mask_at(t)` trả mask đã tính keyframe (render và Program Monitor dùng hàm này); `Clip.clear_mask()`. Effect Controls: các trường mask là dòng `_row` bình thường (đồng hồ, keyframe, đồ thị); mask Pen có dòng "Mask Path" (ô số hiện số điểm, bị tắt). Đổi kiểu mask thì bỏ keyframe mask cũ; vẽ lại bằng Pen cũng vậy.
   - Program Monitor (công cụ Selection/Track Select): mask elip/chữ nhật có 9 tay nắm (`ProgramView.mask_handles`, `_mask_drag`): tâm = dời, cạnh = đổi rộng/cao, góc = cả hai, Shift + góc = giữ tỉ lệ. Kéo ở thời điểm khác khi trường đang animate thì thêm keyframe.
   - Sửa lỗi có sẵn: clip màu (color matte) trước đây bỏ qua mask và hiệu ứng; giờ có mask/hiệu ứng thì đi qua đường layer chung.
3. **Hiệu ứng** (`a6f50dd`): thêm Ultra Key (Keying), Brightness & Contrast, Invert, Mosaic, Posterize, Find Edges, Noise (`effects.TIME_AWARE`: hàm nhận thêm `tk`, hạt nhiễu cố định theo khung), Drop Shadow (có `blur_pad` cho text/shape). Helper `_unpremul/_premul`. Clip màu nhận hiệu ứng (`VFX_KINDS`).
   - Ultra Key: khoảng cách sắc độ (Cb/Cr BT.709) tới màu khóa; Tolerance/Softness/Pedestal/Choke/Soften/Spill Suppression; Output Composite/Alpha Channel/Color Channel.
   - Preset hiệu ứng: `editor/fx_presets.py` (lưu trong app settings key `fx_presets`, JSON; mang theo keyframe). Nút preset trên header mỗi hiệu ứng trong Effect Controls → `EffectControls.save_preset`. Effects panel có thư mục "Presets" (chuột phải: Apply / Delete). Áp dụng: key `preset:<tên>` trong `apply_effect_to` (double-click hoặc kéo lên clip).
   - Eyedropper cạnh ô màu của hiệu ứng: `ProgramView.start_pick(cb)`; lần bấm trái kế tiếp gửi (u, v); chuột phải hủy. `EffectControls.fx_eyedropper` render lại khung với hiệu ứng đó và các hiệu ứng sau nó tắt, lấy trung bình 3×3.
   - Kéo header hiệu ứng thả lên header hiệu ứng khác để đổi thứ tự (`_FxHeaderDrag`, MIME `application/x-astrocut-fx`, `EffectControls.fx_drop`; thả nửa dưới = đặt sau). Test gửi DragEnter/Drop thẳng vào header; bản thân `QDrag.exec` chưa test tự động được.
4. **Âm thanh** (`3c76af7`): `Clip.rumble`, `dereverb`, `dyn_gate`, `dyn_comp`, `dyn_limit` (dB, 0 = tắt), chỉ cho Dialogue. Bộ lọc trong `sound.clip_filters`: Reduce Rumble = hai tầng highpass 60..150 Hz; Reduce Reverb = `agate` kiểu expander nhẹ; Auto Gate = `agate` ratio 20 (ngưỡng -60..-20 dB, release 50 ms); Compressor = `acompressor` + makeup; Limiter = `alimiter`. Preset mới "Broadcast Voice", "Reduce Room Echo". Panel Sound có các thanh trượt + Limiter. Source Monitor: combo chọn stream tiếng (`SourceMonitor.stream`, `set_stream` → `QMediaPlayer.setActiveAudioTrack`), chỉ hiện khi file có nhiều stream.

5. **Project panel** (`8213ac8`): thanh trượt cỡ thumbnail ở thanh dưới (`ProjectPanel.thumb_size`, `set_thumb_size`, `THUMB_MIN..THUMB_MAX` = 80..300, nhớ trong settings key `project_thumb`). Thumbnail giờ tạo ở bề rộng 320. Poster frame: `MediaInfo.poster` (giây, -1 = tự động); `ProjectPanel.set_poster_frame(key, t)` (Shift+P khi đang hover scrub dùng thời điểm scrub; không scrub thì dùng thời điểm Source Monitor nếu đang mở clip đó), `clear_poster_frame`; `Assets.poster_time`, `refresh_poster`. Menu chuột phải có Set/Clear Poster Frame. Có undo, lưu theo project.
6. **Automation trên timeline** (`fe8f8a9`): menu chuột phải header track audio > Show Track Keyframes > Track Volume / Track Panner (`Session.auto_view`, trạng thái xem, không lưu). `TimelineCanvas._paint_auto` vẽ đường (volume theo dB +6..-48, pan -1..1), `auto_hit`, `_auto_press`, `_auto_move`. Ctrl+click (hoặc công cụ Pen) lên đường = thêm điểm; kéo điểm = đổi thời gian + giá trị (Shift = chỉ giá trị, không vượt điểm kề); Alt+click = xóa. Track đang Off thì chuyển sang Read khi thêm điểm. Mỗi thao tác một bước undo "Track Automation".
7. **Voice-over đếm ngược và pre-roll**: `voiceover.settings_values()` / `save_settings()` (settings `vo_countdown` mặc định 3 s, `vo_preroll` mặc định 0, kẹp 0..5), `voiceover.SettingsDialog` (menu header track audio > Voice-over Record Settings…). `VoiceOver.toggle` → giai đoạn `arming` (QTimer 30 ms): Program Monitor hiện số đếm ngược (`ProgramView.overlay_text`), pre-roll phát từ `playhead - preroll`, hết lead thì `_begin` bắt đầu ghi; take vẫn đặt tại punch-in. Bấm mic lần nữa khi đang đếm = hủy. `h4_test` đặt (0, 0) để giữ hành vi ghi ngay. Vẫn chưa thử micro thật.

## 4. Bản đồ code (các phần mới)

- `main.py` gọi `editor/app.py` (`AppController`). Bộ điều phối này chuyển giữa `editor/home.py` (StartScreen, NewProjectDialog) và `editor/mainwindow.py`.
- `editor/recent.py`: danh sách dự án gần đây (JSON trong QSettings), cache thumbnail trong `%LOCALAPPDATA%\AstroCut\thumbs`, kiểm tra autosave, và `settings()`.
- `editor/model.py`:
  - `Track` có thêm `targeted` và `sync_lock`.
  - `Project` có thêm `patch_video`, `patch_audio`, `patched()`, `targeted_ids()`.
  - `Clip` có thêm `anchor_x/y`, `blend`, `mask`, `remap`, `remap_offset()`.
  - Mỗi keyframe có dạng `[t, v]` hoặc `[t, v, interp]`; xem `key_interp` và `ease`.
- `editor/session.py`: `ripple_tracks()` (quy tắc sync lock), `lift()`, `extract()`.
- `editor/render.py`: `BLEND_QT`, `mask_alpha` và `apply_mask`, `source_time`. Mọi thứ trong file này dùng chung cho cả xem trước và export.
- `editor/color.py`:
  - Curves và Wheels: `grade_lut`.
  - HSL Secondary: `hsl_*`.
  - Color Match: `match_curves`.
  - Thứ tự áp dụng: Basic → Creative LUT → Curves và Wheels → HSL → Vignette.
- `editor/widgets.py`: `ScrubSpin` (ô số kéo ngang được), `Section`.
- `editor/panels/effect_controls.py` (viết lại): trái là thuộc tính, phải là `KeyLanes` (timeline keyframe chung) + `EcRuler` (scrub). Lane căn theo vị trí ô số của từng dòng (`lanes()`). Chọn keyframe lưu bằng `id()` của list key. Nút ▸ mở đồ thị giá trị; tay cầm đổi `key_infl` (phần tử thứ 4 của key: `{"o", "i"}`), `model.seg_ease` dùng cubic-bezier khi có tay cầm, không có thì giữ `ease()` cũ.
  - Khi rebuild, widget cũ được chuyển sang `self._trash` rồi `deleteLater()`. Đừng `setParent(None)`: Python xoá ngay và làm sập app nếu widget đang trong signal của chính nó.
  - `KeyLanes.event` nhận `ShortcutOverride` cho Delete/Ctrl+A, nếu không phím Delete sẽ xoá cả clip.
- `timeline.py`: ruler vẽ ở `ruler_y()` (đỉnh vùng đang nhìn) nên luôn hiện khi cuộn; `transition_spot()` quyết định Clip start / Clip end / Between clips.
- `editor/panels/color_widgets.py`: `CurveEditor`, `ColorWheel`.
- `editor/panels/monitors.py`: trong `ProgramView` có tay xoay, Comparison View và vẽ viền mask.
- `editor/voiceover.py`: `MicRecorder` (QMediaRecorder ghi WAV) và `VoiceOver`.
- `editor/shortcuts.py`: bảng phím tắt (F1).
- `editor/effects.py`: hiệu ứng video (`EFFECT_DEFS`, `PROCESS`, `apply_stack`), xem mục 3 › Trung bình 4.
- `editor/sound.py`: Essential Sound (`clip_filters`, `PRESETS`, `REVERB_TYPES`) và Audio Track Mixer (`TRACK_FX`, `track_filters`, `track_auto`, `auto_value`, `write_auto`, `thin_auto`).
- `editor/transcript.py` + `editor/panels/transcript_panel.py`: Text-Based Editing.
- `editor/panels/info_panels.py`: `MarkersPanel`, `HistoryPanel`, `InfoPanel`, `parse_tc`.
- `editor/panels/audio_panels.py`: `EssentialSound` (tự làm mới qua `_on_changed`/`showEvent`, sửa của chính nó bọc trong `_edit`), `AudioMixer` (strip dựng lại toàn bộ bằng `build()`; tham chiếu widget trong `self._w[track_id]`).
- `editor/panels/project_panel.py`: `Assets` (thumbnail, dạng sóng, proxy, dải hover scrub), `_Tree`/`_Grid`/`_Free` (List, Icon, Freeform), khóa mục là đường dẫn media, `sub:<id>` hoặc `seq:<id>`.
- `editor/model.py` (thêm sau phần trên): `TIMED_KINDS`; `Clip.group_id`, `nested`, `enabled`, `effects`, `dehum`/`deess`/`reverb`/`reverb_type`; `Track.effects`, `automation`, `auto_mode`; `Project.subclips`, `freeform`, `transcript`, `subclip()`, `nest_project()`, sequence (`seq_id`, `seqs`, `packed`, xem mục Nhiều sequence); `MediaInfo.label`/`scene`/`shot`/`description`/`log_note`; `describe_change` (nhãn History).
- `editor/ffmpeg_utils.py`: `audible_clips` (bỏ clip tắt, mở rộng tiếng trong nest qua `_nest_audio`), `build_audio_mix_command` (chuỗi lọc từng clip; track có hiệu ứng/automation thì thêm xử lý track sau `adelay`), `scrub_sprite`.

### Bẫy đã gặp (đọc trước khi sửa)

- `MainWindow._on_changed` **dừng phát** khi `Session.audio_version` đổi. Thao tác nào chạy trong lúc phát mà gọi `s.live(audio=True)`/`s.commit()` sẽ làm dừng phát; ghi automation vì vậy sửa model trực tiếp và chỉ `commit` khi đã dừng (`AudioMixer.playback_stopped`).
- Tiếng khi xem trước là một file WAV trộn sẵn (`_start_mix`), không phải trộn trực tiếp: không thể nghe thay đổi từng track ngay khi đang phát.
- `QApplication.processEvents()` trong test **không** chạy `deleteLater()`; widget tạo tay trong test phải `hide()` nếu không muốn nó lộ trong ảnh chụp.
- Panel bị ẩn (dock chưa hiện) vẫn nhận signal; `EssentialSound` bỏ qua cập nhật khi ẩn và nạp lại ở `showEvent`. Test kiểm tra hiển thị nên dùng `isVisibleTo(panel)` hoặc cho dock nổi (`setFloating(True)`) trước khi chụp.
- Menu bấm từ một nút trên strip mixer mà dựng lại strip ngay sẽ xóa chính nút đó: dùng `QTimer.singleShot(0, self.build)`.
- `QTreeWidget.itemChanged` cũng bắn khi `setIcon` sau khi item đã vào cây: `ProjectPanel` dùng cờ `_building` để bỏ qua.
- Đổi tên sequence ngay trong List View: `rename_sequence` phát `sequencesChanged` khi đang ở trong `itemChanged` của chính item; dựng lại cây lúc đó gây segfault ngẫu nhiên (s1_test). `ProjectPanel._on_sequences` hoãn rebuild khi `_in_item_change`.
- Khóa input trong `_Graph.add` của audio mix là `(clip.id, in_point, source_duration)` vì clip bên trong hai bản sao của cùng một nest có cùng id.

## 5. Gợi ý cho phiên sau

Bảng gap trong PDF đã hết. Hỏi người dùng muốn làm gì tiếp; các hướng hợp lý (gom từ các mục "Giới hạn"/"Chưa có"):

1. ~~**Nhiều sequence**~~ (xong). ~~Sequence Settings, đóng/mở tab, nest giữ tỉ lệ~~ (xong 17/12).
2. **Trộn tiếng trực tiếp khi phát** (thay file WAV trộn sẵn): cho nghe ngay khi kéo fader/ghi automation, và cho hiệu ứng track chạy trên bus thật.
3. **Automation trên timeline**: ~~vẽ và sửa automation volume/pan trên track audio~~ (xong 17/12). Còn: automation cho tham số hiệu ứng track, khung chọn nhiều điểm, xóa bằng phím Delete.
4. **Mask nâng cao**: ~~keyframe cho mask, kéo khung elip/chữ nhật trên Program Monitor~~ (xong 17/12). Còn: đường cong Bezier cho Pen, tracking (theo dõi chuyển động), xoay mask.
5. **Hiệu ứng**: ~~kéo thả đổi thứ tự, preset, Ultra Key + 8 hiệu ứng~~ (xong 17/12). Còn: Warp Stabilizer (cần phân tích chuyển động cả clip), mask riêng cho từng hiệu ứng, Transform effect.
6. **Âm thanh**: ~~Reduce Rumble / Reduce Reverb / Dynamics; Source Monitor chọn stream~~ (xong 17/12). Còn: convolution reverb (`afir`), EQ preset, Reduce Reverb thật (hiện là expander).
7. **Project panel**: ~~thanh trượt cỡ thumbnail, poster frame~~ (xong 17/12). Còn: nhóm/stack trong Freeform View.
8. **Voice-over**: ~~đếm ngược và pre-roll~~ (xong 17/12). Còn: thử với micro thật (phải hỏi người dùng trước), nhiều take.
