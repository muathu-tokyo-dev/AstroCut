# AstroCut — Handoff (17/12/2026)

AstroCut là trình dựng video kiểu Premiere Pro (Python 3.14, PyQt6, OpenCV, FFmpeg). Giao diện **tiếng Anh**. Repo GitHub **private** `muathu-tokyo-dev/AstroCut`, nhánh `main`; commit mới nhất xem `git log`.

Đặc tả gốc là file PDF *"Giao diện Premiere Pro toàn bộ thành phần và chức năng"*. Toàn bộ bảng gap trong PDF đã xong; phiên 17/12 làm tiếp các mục "còn thiếu", rồi 4 góp ý mới của người dùng (Media Offline, căn giữa cột Tools, New Item vào Project panel, sửa item trên timeline). Việc còn lại ở mục 5.

---

## 1. Môi trường và quy tắc (bắt buộc)

- **Python**: `.venv\Scripts\python.exe` (hoặc `py`). Lệnh `python` trần là stub Microsoft Store.
- **FFmpeg** cài qua winget (Gyan.FFmpeg); `ffmpeg_utils._find` tự tìm.
- **Sửa nhiều chỗ**: script Python, `assert` mỗi chuỗi cũ xuất hiện đúng 1 lần rồi mới thay. Không dùng mảng lồng trong PowerShell (từng làm hỏng file).
- **QSettings** đi qua `editor/recent.settings()`; mặc định ghi registry `HKCU\Software\AstroCut`. Test **luôn** đặt `ASTROCUT_SETTINGS=<file .ini tạm>` và so registry trước/sau.
- **Đánh giá test bằng mã thoát + dòng `FAILS: 0`/`OK`**, không chỉ grep FAIL: exception trong `paintEvent` làm abort cả tiến trình (mã 127) và mất output. Chạy `python -u`. Widget mới phải được vẽ thật trong test.
- Mảng numpy từ `image_view(QImage)` dùng chung bộ nhớ với ảnh: `.copy()` trước khi ảnh bị giải phóng.
- **Không bật micro thật** khi chưa hỏi người dùng. Bộ test tự động dùng bộ ghi giả; `tests/manual/mic_test.py` (không nằm trong `run_all.sh`) thử micro thật — người dùng đã cho phép và chạy đạt ngày 17/12/2026.
- Offscreen: `QT_QPA_PLATFORM=offscreen`, `QT_QPA_FONTDIR=C:\Windows\Fonts`.
- Commit message kết thúc bằng `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Mỗi phần một commit → push → báo cáo (tiếng Việt).

## 2. Test (`tests/manual/`)

**Chạy:** `bash tests/manual/run_all.sh <SCR>` trong Git Bash ở gốc repo (`<SCR>` = thư mục tạm). Script tự tạo `sample.mp4`, chạy mọi test (hoặc chỉ các tên truyền thêm: `run_all.sh <SCR> k1_test m3_test`), in `rc=` từng script, so registry (`REG_SAME`), kết thúc bằng `FAILED SCRIPTS: <n>`. Log ở `<SCR>/out/run_<tên>.log`. Test mới → thêm tên vào biến `ALL`.

- Cả bộ (54 script) mất hơn 10 phút: chạy nền (`run_in_background`), **đọc kết quả trước khi commit**, và **không sửa code khi đang chạy**.
- `e2e.py` không in `FAILS`/`OK`, chỉ xem mã thoát. `home_test.py` nhận đối số 2 là `<SCR>/out`.

| Script | Kiểm tra |
|---|---|
| interact / e2e / home_test | Hồi quy toàn UI; import–xem trước–xuất H.264 (đường dẫn tiếng Việt); màn hình Home, autosave |
| ui2 / ui3 / ui4 | Thả file vào Project, chiều cao Timeline, zoom monitor, render bar; nhiều track âm thanh, chiều cao track, dạng sóng; Effect Controls (keyframe, đồ thị, scrub) |
| p2 / p3 / p4 | Patching, targeting, sync lock, Lift/Extract; ô số kéo, Anchor, Blend, nội suy; Curves, Wheels |
| h1 / h2 / h3 / h4 | Tay xoay, Comparison View; HSL Secondary, Color Match; Mask, Time Remapping; Voice-over (bộ ghi giả) |
| m1 … m6 | Drag Video/Audio Only; thanh zoom timeline; công cụ (Track Select, Zoom, Rect/Ellipse, Pen); hiệu ứng video; Graphics Layers; Text-Based Editing |
| l1 … l5 | Markers/History/Info; Group, Subclip, Nest; Essential Sound (DeHum/DeEss/Reverb, đo FFT); Audio Track Mixer (rack, automation); Project panel (metadata, hover scrub, Freeform) |
| s1 / s2 | Nhiều sequence; Sequence Settings, đóng/mở tab, nest letterbox |
| k1 | Keyframe mask, tay nắm mask trên Program Monitor |
| k2 | Ultra Key + 8 hiệu ứng, preset, eyedropper, kéo đổi thứ tự hiệu ứng |
| k3 | Reduce Rumble/Reverb, Dynamics, chọn stream ở Source Monitor |
| k4 | Thumbnail slider, poster frame |
| k5 | Automation trên timeline (thêm/kéo/xóa điểm, chọn nhiều điểm, phím Delete) |
| k6 | Voice-over đếm ngược, pre-roll, hủy |
| k7 | Pen Bezier (kéo tạo tay cầm, Ctrl+click đổi góc/mượt, Alt tách tay cầm, render đường cong) |
| k8 | Transform effect, Warp Stabilizer (đo độ rung giảm), Track Forward cho mask (elip và path) |
| k9 | Trộn tiếng trực tiếp: stem từng track + fader/pan/automation/mute/solo khớp bản trộn FFmpeg; kéo fader khi đang phát không dừng và nghe ngay; sửa clip chỉ dựng lại stem của track đó |
| k10 | Xoay mask (render theo pixel, dòng Mask Rotation, tay xoay trên Program Monitor, Shift 15°, đổi cỡ theo khung đã xoay, keyframe) và Track Backward |
| k11 | Mask riêng của hiệu ứng (render trong/ngoài mask, pad, keyframe, dòng Effect Controls, sửa trên Program Monitor, xóa/undo, lưu) |
| k12 | Convolution reverb (không trễ, giữ mức, không gian lớn vang lâu hơn, reverb của rack track, stem live mix) và EQ preset (đo FFT), panel/preset/Paste Attributes |
| k13 | Freeform View: nhóm thẻ (khung + tiêu đề), kéo tiêu đề dời cả nhóm, Stack/Unstack, đổi tên, bỏ nhóm, undo, lưu/mở |
| k14 | Voice-over nhiều take: thu đè lên clip voice-over cũ = xếp take (`Clip.takes`), bỏ phần đuôi take cũ, đổi take (`Session.set_take`, undo, không đè clip kế), lưu/mở |
| k15 | Automation tham số hiệu ứng track (asendcmd theo thời gian sequence, đo High Cut quét bằng FFT, Off bỏ qua, khóa stem live mix, lane timeline thang log, Ctrl+click, xóa hiệu ứng thì xóa automation) |
| n1 | Bản xuất theo đúng đường cong keyframe âm lượng (Bezier/Ease/Linear/Hold, sai số < 0,01) |
| n3 | Cột Tools: nhóm công cụ (nút đại diện + tam giác, rê chuột hiện hàng ngang), kéo mép phải rộng ra (nhiều cột, lưu settings); cây Effects (k2) |
| n4 | Marker (hộp thoại Name/Color/Duration/Comments, M trên marker mở nó, menu chuột phải, nhấp đúp trên thước), Project panel (mặc định List, sọc màu theo loại, menu chuột phải New Item/View/New Sequence From Clip/Rename), bỏ nút + ở tab, đổi tên tab tại chỗ (F2/bấm tab đang mở), clip đầu tiên khớp sequence chưa dùng |
| n5 | Menu panel khi chuột phải (tiêu đề, tab, vùng trống trong panel) và nút ≡ (Maximize/Restore, Undock/Dock, Close, Close Other Panels in Group); Full Screen Program Monitor (Ctrl+`, nút, Esc, ← →, render theo cỡ màn hình); mở project thì đường giữa Video/Audio nằm giữa vùng track |
| n6 | Keyboard Shortcuts: mọi lệnh menu + công cụ, phím chính + phím phụ, phím trùng bị từ chối, Clear, Undo, Reset, OK lưu phần đổi, cửa sổ mới nạp lại, phím lưu bị trùng về sau thì bỏ |
| n7 | Trim to Playhead: Q/W ripple (đóng khoảng trống), Ctrl+Alt+Q/W (để khoảng trống), audio liên kết theo, bỏ qua track khóa, undo, menu clip > Trim to Playhead |
| n2 | Bus track: limiter giữ tổng hai clip chồng nhau, clip pan rồi track pan nối tiếp (bus và không bus) = live mix, ducking vẫn chạy khi track nhạc có rack |
| o1 | Media Offline: file bị chuyển/xóa khi đóng hoặc đang mở project → item Project đỏ "(offline)", clip timeline đỏ + chữ, khung "Media Offline" đỏ, tiếng câm, không thả/đặt/mở Source được; hộp Link Media tự mở (Locate + tự nối các file cùng thư mục, Search Folder, tìm thấy cạnh project, Remove Missing + undo/redo), lưu/mở lại, cảnh báo khi Export, file trở lại thì hết offline |
| o2 | New Item (synthetic): File > New / Project > New Item → hộp thoại (Video Settings, chọn màu, Counting Leader Setup) → vào Project panel, không vào timeline; render bars/matte/black/transparent/leader; tone 1 kHz −20 dBFS, 2-pop đúng 9 s; sửa item → mọi clip (cả sequence đóng) theo, đổi tên, xóa; trim clip hẹp, kéo dài tự do, menu chuột phải (Edit Color…, Enable, Reveal in Project, Properties…), Properties |
| o3 | Color Matte theo Motion/Opacity/keyframe; kéo clip đè lên clip bên cạnh = ghi đè (không đổi track); Linked Selection bật/tắt (chọn, dao cắt, trim, Alt đảo; nút timeline ↔ menu Sequence, lưu settings); thứ tự menu chuột phải Project (View đầu, Properties cuối); nút thư mục cạnh ô tìm kiếm (`last_folder`); tốc độ video chồng (giải mã song song, một decoder mỗi clip chồng, bỏ layer bị che — ảnh giống hệt); undo nhẹ (giữ decoder, zoom); giao diện kiểu Premiere (nút Home, ≡ cạnh workspace, tiêu đề panel "Project: …"/"Source: …"/"Program: …", dòng file dự án, "1 of N items selected", cột Frame Rate + Media Start, menu cờ lê của Program) |
| o4 | Hàng Mix (âm lượng master của sequence, dB): ngay dưới track cuối, kéo/gõ/Alt+click/bánh xe/menu chuột phải, một bước undo, mỗi sequence riêng, lưu/mở; fader Master của Audio Track Mixer cùng giá trị; live mix nhân theo (stem không đổi), bản xuất/bản trộn xem trước đo đúng −6 dB; nút S dưới đồng hồ âm thanh (nghe riêng kênh trái/phải, chỉ khi xem trước); nút thư mục Project là một nút (bấm = Import, chuột phải = menu) |
| u1 | Đổi workspace không làm min-width cửa sổ tăng dần; monitor kéo xuống được ≥ 75% chiều cao; track mặc định gọn; tên track bị cắt dần thay vì biến mất |

## 3. Bản đồ code

- `main.py` → `editor/app.py` (`AppController`) chuyển giữa `home.py` và `mainwindow.py`. `recent.py`: dự án gần đây, cache thumbnail, `settings()`.
- **`model.py`**
  - `Project`: các trường sequence đang mở (`SEQ_FIELDS`), sequence khác đóng gói trong `packed[id]`; `seqs`, `switch`, `add_sequence`, `seq_data`, `reaches` (vòng lặp), `nest_source`. File v3 `{"version": 3, "active", "sequences": [...], "media", "bins", "subclips", "freeform"}`; v1/v2 vẫn mở được.
  - `Clip.keyframes[attr] = [[t, v(, interp, infl)]]`. Tiền tố thuộc tính: `fx:<id>:<param>` (tham số hiệu ứng), `mask:<trường>` (gồm `rotation` độ, chỉ elip/chữ nhật), `mask:pts` (path, list điểm nội suy từng điểm). `base_value`/`set_base` xử lý các tiền tố; `mask_at(t)`, `clear_mask()`.
  - Điểm Pen: `[x, y]` (góc), `[x, y, ox, oy]` (mượt đối xứng), `[x, y, ox, oy, ix, iy]` (tách tay cầm); `pt_handles`, `lerp_path`, `path_outline(pts, n)`.
  - Mask riêng của hiệu ứng: `effect["mask"]` (elip/chữ nhật, cùng trường với mask clip), keyframe qua `fx:<id>:mask:<trường>` (`base_value`/`set_base` xử lý), `Clip.fx_mask_at(e, t)`. `effects.apply_stack(..., pad)` trộn kết quả hiệu ứng với ảnh trước nó qua `_masked`. `Session.mask_focus = (clip id, effect id)` cho Program Monitor sửa mask đó (`ProgramView.mask_target` trả `(mask, tiền tố)`); nút "Edit in Program Monitor" trong Effect Controls.
- `mask_point(m, sx, sy, aspect)` / `mask_local(m, u, v, aspect)`: điểm của mask elip/chữ nhật có xoay (xoay theo pixel, `aspect` = rộng/cao layer). Render (`render._shape_alpha`), viền + tay nắm (`ProgramView.mask_handles`, thêm `rot`) và kéo đổi cỡ đều dùng chung.
- Sequence: `Session.sequence_from_media` (New Sequence From Clip), `conform_to_media` (clip đầu tiên thả vào sequence trống tên mặc định `Sequence NN` → lấy cỡ/fps/tên của clip; chỉ gọi từ UI: `insert_paths`, `TimelineCanvas.dropEvent`, không trong `place_media`). Marker: `TimelineCanvas.marker_at`/`edit_marker`/`marker_menu`, `info_panels.MarkerDialog`; test điền hộp thoại qua `canvas._dialog_hook`.
- **Media Offline** (o1): `model.media_missing(path, fresh)` (cache 1 s; đường dẫn `seq:`/`sub:`/`syn:` không bao giờ offline) dùng chung cho render (`render.draw_offline`), trộn tiếng (`audible_clips` bỏ clip offline; `livemix._clip_sig` có cờ offline), timeline (clip đỏ, `theme.OFFLINE_RED`), Project panel (`is_offline_key`). `Session.offline` (tập path) + `offlineChanged`, `check_offline()` (MainWindow gọi mỗi 2 s qua `offline_timer` và khi app được kích hoạt), `relink(old, new)` (đổi path ở mọi sequence, subclip, freeform; probe lại; undo được — `restore` dùng `_relinks`/`_removed` để không để lại item thừa), `remove_media(paths)`. Hộp thoại `panels/link_media.py` (`LinkMediaDialog`, `find_by_name` duyệt BFS ≤ 40000 file, `confirm_remove`); `MainWindow.link_media` (test: `_link_hook`), File > Link Media…. `Renderer.close_idle(10 s)` đóng decoder không dùng — **cv2 giữ khóa file trên Windows**, nếu không người dùng không xóa/chuyển được file khi app mở.
- **Synthetic items** (o2): `synthetic.py` (`TYPES`, `ORDER`, `make_item`, `bars_image`, `leader_image`, `audio_path`/`lavfi`). Item nằm ở `Project.synthetics` (lưu ở cấp project), khóa Project panel `syn:<id>`; clip có `Clip.syn_ref` (+ `fill` cho matte/black/transparent, `Clip.synth` cho leader) nên tự render được; kind mới `bars`, `leader` (leader thuộc `TIMED_KINDS`). Tiếng tạo sinh là clip audio có path tự mô tả (`syn:tone:1000:-20`, `syn:beeps:<fps>:<cờ out/2/all>:<dur>`) → `ffmpeg_utils.src_input` dùng nguồn lavfi (stereo, cắt bằng `atrim` bên trong, **không** dùng `-ss` cho lavfi: lệch 1024 mẫu). `Session.add_synthetic`/`update_synthetic` (mọi clip ở mọi sequence theo)/`place_synthetic`; `MainWindow.new_synthetic(t, values, color, leader)` (truyền giá trị = bỏ qua hộp thoại), `edit_synthetic`, `show_properties(key | clip_id)` (test: `_dialog_hook`), `reveal_in_project`. Hộp thoại ở `panels/new_item.py` (`SyntheticDialog`, `LeaderSetupDialog`, `pick_color`, `PropertiesDialog`, `*_rows`). Menu Graphics không còn Color Matte/Adjustment Layer; `new_item("color"|"adjust")` vẫn còn cho code/test cũ.
- **Tốc độ** (o3): `Renderer.render` dựng danh sách layer; `_covers()` = layer trên cùng phủ kín khung (video cùng tỉ lệ không biến đổi/opacity 1/blend Normal, color, bars, leader) → bỏ các layer dưới; `_prefetch()` giải mã các layer video song song (ThreadPoolExecutor ≤ 4) vào `_frame_readers`; nhiều clip cùng file chồng nhau dùng decoder riêng (khóa `path#slot`); `Renderer.stats = {"layers", "decoded"}`. Undo/redo: `Session.restoring` = True trong lúc `projectReset` của restore → MainWindow không `renderer.clear()`/`zoom_fit`, Effect Controls và `center_tracks` bỏ qua; `undo()` commit trước thay đổi đang chờ ở `_hist_timer`. `theme._ICON_CACHE`.
- Kéo clip (`_do_move`) đè lên clip khác → `d["overwrite"]`, thả = `Session.clear_range(track, a, b, ignore)` rồi đặt (như Premiere) thay vì từ chối. Linked Selection: `Session.linked_selection`/`set_linked_selection` (settings `linked_selection`, signal `linkedSelectionChanged`); `TimelinePanel.btn_link`, `MainWindow.link_action`.
- Giao diện: `MainWindow.home_button`, `ws_menu_button` (dời cạnh workspace đang mở trong `set_workspace`, `_fill_ws_menu`), `update_panel_titles` (đổi `windowTitle` + `d._label` của project/source/program; `d._base_title` là tên gốc cho menu Window; `SourceMonitor.loaded`). `ProjectPanel.proj_name`, `update_count`, cột `Media Start` lưu cuối `COLUMNS` nhưng hiện cạnh Frame Rate (`moveSection`) — chỉ số cột Scene… không đổi. `ProgramMonitor.wrench`/`_fill_settings`.
- **Mix (master)** (o4): `Project.master_volume` (dB, trường của sequence, `MIX_MIN_DB` = câm, `db_gain`, `fmt_db`), `Session.set_master_volume(db, commit)`. Áp ở `build_audio_mix_command` (cuối chuỗi, trước loudnorm), `LiveMix.mix` (nhân sau khi cộng; `stem_project` đặt về 0 nên không ở trong stem/`keys`). Timeline: `MIX_H`, `mix_y`, `mix_value_rect`, `in_mix_row`, `start_mix_edit` (`_mix_edit`), `_paint_mix_header`, kéo `mode "mix_vol"`. Mixer: `AudioMixer.master_fader`/`master_db`/`_sync_master`. Nút S: `AudioMeter(solo_buttons=True)` (`solo`, `solo_rect`, `set_solo`, `soloChanged`) → `MainWindow._meter_solo` → `LiveMix.channel_solo` (áp ở `_pump`, chỉ đầu ra) hoặc `monitor_solo` của bản trộn WAV (`fu.monitor_gains`; đổi thì `mixed_version = -1`). Bản xuất không bao giờ dùng S. Nest: Mix của sequence bên trong bị bỏ qua.
- Timeline: `_edge_at` cho clip hẹp (1/3 hai đầu + vài px bên ngoài), `_hover_edge` vẽ ngoặc trim, `clip_at` ưu tiên clip chứa con trỏ ở điểm cắt (trước đây bấm 2 px trong clip phải lại trim clip trái).
- `Track.effects` (≤ 5), `automation {"volume"|"pan": [[t, v]]}`, `auto_mode`, `height` (0 = `timeline.TRACK_H`).
  - `describe_change` → nhãn History.
- **`session.py`**: thao tác + undo (trạng thái History = cả dự án trừ `active`). `sequence_settings`, `closed_tabs`, `auto_view` (trạng thái xem), `graphic_layers`, `text_cut`, `place_sequence`…
- **`render.py`** (dùng chung xem trước và export): `_draw_clip` (hiệu ứng → mask → Motion; nest render `transparent=True`, letterbox khi khác tỉ lệ), `_path_alpha` (`path_outline(pts, 24)`).
- **`effects.py`**: `EFFECT_DEFS` + `PROCESS` (mảng BGRA premultiplied); `TIME_AWARE` nhận thêm `tk`; `warp_stabilizer` xử lý riêng trong `apply_stack` (cần dữ liệu phân tích). `transform_matrix`. Thêm hiệu ứng = 1 mục `EFFECT_DEFS` + 1 hàm `PROCESS`.
- **`stabilize.py`**: `analyze` (optical flow LK theo cặp khung), `corrections`, `frame_matrix`. `MainWindow.analyze_stabilizer` chạy nền → signal `stabilized`.
- **`tracking.py`**: `mask_box`, `track` (template match theo khung; `t_to < t_from` = Track Backward: đọc xuôi một lần rồi đi ngược). `MainWindow.track_mask(cid, backward)` → signal `maskTracked` → đặt keyframe mask.
- **`fx_presets.py`**: preset hiệu ứng (settings key `fx_presets`).
- **`sound.py`**: `clip_filters` (Essential Sound: DeHum, DeEss, Rumble, Dereverb, Gate/Comp/Limiter, EQ preset `EQ_PRESETS`/`Clip.eq`, Reverb), `PRESETS`, `TRACK_FX`, automation (`track_auto`, `write_auto`, `thin_auto`).
  - Reverb là convolution: `impulse(kind, amount)` tổng hợp IR (trực tiếp + phản xạ sớm + đuôi nhiễu tắt dần theo RT60, tối dần, trái/phải khác nhau; cache WAV int32 trong `%TEMP%/astrocut_ir`); `reverb_filter` trả marker `@afir=<file>`, `ffmpeg_utils._chain` biến marker thành input `-i` riêng cho mỗi lần dùng + `afir=irnorm=-1`.
  - Automation tham số hiệu ứng track: khóa `Track.automation["fx:<id>"]`; `track_filters(tr, tag)` đặt tên instance (`lowpass@tfx<tag>x<n>`) và chèn `asendcmd` (bậc 50 ms, `fx_command_times`); chỉ các loại trong `FX_COMMANDS` (Reverb không có). Lane timeline: `TimelineCanvas.fx_spec`/`_fx_unit` (tần số thang log). Trong live mix, automation hiệu ứng nằm trong stem (sửa = dựng lại stem đó).
- **`livemix.py`**: trộn tiếng khi phát. Mỗi track audio = một stem pre-fader (FFmpeg, raw float32, `np.memmap`), tiếng trong nest = stem `__rest__`. `keys(project)` băm nội dung từng stem (không gồm fader/pan/automation/mute/solo) → chỉ dựng lại stem đổi. `LiveMix.mix` áp volume/pan/automation (`np.interp`)/mute/solo theo model hiện tại, phát qua `QAudioSink` (push, bộ đệm 0,12 s). `MainWindow.play` → `_start_stems`/`_begin_live`; `_on_changed` chỉ dừng khi stem đổi. Ducking nhạc theo thoại khác track → `supported` False → dùng đường cũ (WAV trộn sẵn `_start_mix`).
- **`ffmpeg_utils.py`** — keyframe âm lượng có ease được chia thành đoạn thẳng ngắn theo đúng `seg_ease` (`_dense_keys`; hình dạng một đoạn phụ thuộc kiểu ra của key đầu **và** kiểu vào của key sau); trước mỗi `volume` có biểu thức là `SMALL_FRAMES` (frame 10 ms, nếu không biểu thức chỉ tính mỗi frame dài và trễ ~60 ms): Track có hiệu ứng/automation là **bus thật**: clip của track được cộng trước (theo nhóm vai trò cho ducking), rồi rack → fader → pan chạy một lần trên tổng. File dùng cho nhiều clip được mở **một lần** rồi `asplit` + `atrim`; độ dài bản trộn do nền im lặng `anullsrc` quyết định — **không dùng `apad` sau `amix`** (FFmpeg 9.1 treo khi một nguồn tỏa nhiều nhánh có `adelay`). `build_audio_mix_command`, `audible_clips` (+ `_nest_audio`), `scrub_sprite`, `_keyframe_expr`.
- **`voiceover.py`**: `MicRecorder`, `VoiceOver` (arming → đếm ngược trên Program Monitor `overlay_text` → pre-roll → ghi), `SettingsDialog`. Take mới thu đè lên clip voice-over cũ (cùng track, punch-in nằm trong clip; clip có `takes` hoặc file thuộc thư mục Voice-over) thay hẳn clip cũ, `takes` = các take cũ + take mới; menu clip > Takes, badge `[take n/m]`, `Session.set_take`.
- **`timeline.py`**: `TOOLS` (nguồn duy nhất cho cột Tools và phím tắt), `TOOL_GROUPS` (mỗi nhóm một `ToolGroupButton`; `tool_buttons[k]` là nút từng công cụ, nằm trong `_ToolPopup` của nhóm), `set_tools_width` (`_ToolsGrip`, `TOOLS_W`, settings `tools_width`), `TRACK_H` (video 40, audio 38), `TimelineCanvas` (`rows()`, `_paint_headers`, `_paint_auto`/`auto_hit`/`_auto_sel`), `ZoomScrollBar`, `TimelinePanel` (tab sequence, `center_tracks` khi `projectReset`).
- **`shortcuts.py`**: `Registry` (id `Menu/Sub/Lệnh`, mặc định lấy từ `QAction.shortcuts()`, settings `shortcuts` = JSON chỉ các lệnh đã đổi; menu có `_dynamic` bị bỏ qua), `ShortcutsDialog` (Edit > Keyboard Shortcuts…, Ctrl+Alt+K, F1). `MainWindow.tool_actions`. Lệnh mới thêm bằng `act(...)` trong `_build_menus` tự có mặt trong trình sửa.
- **`mainwindow.py`**: `fill_panel_menu`/`panel_menu`/`dock_at` + `contextMenuEvent` (chuột phải trong panel không có menu riêng → menu panel), `toggle_fullscreen` (`monitors.FullScreenView`), `set_workspace` (gỡ và dựng lại dock rồi `resizeDocks`), `_dock` (panel trừ monitor có min-height `PANEL_MIN_H` = 72 để monitor kéo xuống được).
- **Panels** (`editor/panels/`): `monitors.py` (`ProgramView`: tay xoay, Comparison, tay nắm mask, Pen/Bezier `path_handles`, eyedropper `start_pick`), `effect_controls.py` (trái thuộc tính, phải `KeyLanes` + `EcRuler`; `_FxHeaderDrag`; nút Analyze/Track), `project_panel.py` (List/Icon/Freeform, khóa `path`/`sub:<id>`/`seq:<id>`, poster frame; nhóm Freeform lưu ở `project.freeform["__groups__"]` = `[{id, name, keys, stacked, color}]`, `_Free.group_rects`/`paintEvent` vẽ khung, kéo tiêu đề dời cả nhóm, `ProjectPanel.group_selected`/`stack_group`/`rename_group`/`ungroup`), `audio_panels.py` (`EssentialSound`, `AudioMixer`), `info_panels.py`, `transcript_panel.py`, `text_panels.py` (Graphics, Layers, Captions), `seq_settings.py`, `color_widgets.py`.

### Bẫy đã gặp (đọc trước khi sửa)

- `MainWindow._on_changed` **dừng phát** khi `Session.audio_version` đổi; ghi automation sửa model trực tiếp và chỉ `commit` khi đã dừng.
- Sửa ở mức track trong lúc phát (fader, pan, mute, solo, automation) phải **không** đổi `livemix.keys`; nếu thêm trường mới ở Track ảnh hưởng tiếng trước fader, đưa nó vào `keys` (nếu không stem cũ sẽ bị dùng lại).
- `processEvents()` trong test không chạy `deleteLater()`.
- Khi rebuild panel, chuyển widget cũ vào `_trash` rồi `deleteLater()`; đừng `setParent(None)` (sập nếu đang trong signal của chính nó). Menu bấm từ nút sắp bị dựng lại: `QTimer.singleShot(0, ...)`.
- `KeyLanes`/view nhận `ShortcutOverride` cho Delete, nếu không Delete sẽ xóa clip.
- `QTreeWidget.itemChanged` bắn cả khi `setIcon`: dùng cờ `_building`. Đổi tên sequence trong `itemChanged` rồi dựng lại cây → segfault: `_on_sequences` hoãn khi `_in_item_change`.
- Panel ẩn vẫn nhận signal; `EssentialSound` nạp lại ở `showEvent`.
- **Không `setFixedWidth` theo bề rộng widget khác bên trong dock** (lỗi cũ ở `EffectControls._sync`): min-width của dock bị khóa theo cỡ lúc dock bị giãn, mỗi lần đổi workspace cửa sổ rộng thêm và che mép phải. Dùng `setMaximumWidth` + min 0.
- PyQt6 6.12 **không connect được signal có tham số enum** của QtMultimedia (`QMediaRecorder.recorderStateChanged`, `errorOccurred`: "connect() failed … unislot()" với mọi kiểu slot). `MicRecorder` vì vậy dò `recorderState()`/`error()` bằng QTimer. Bộ ghi giả không phát hiện được lỗi này — voice-over với micro thật trước đây chưa từng chạy.
- Khóa input `_Graph.add` của audio mix là `(clip.id, in_point, source_duration)` (hai bản sao nest có cùng id clip).
- `cv2.imwrite` không ghi được đường dẫn Unicode trên Windows (im lặng): test dùng `cv2.imencode(...)[1].tofile(path)`.
- So sánh đường dẫn trong test: app chuẩn hóa path khi relink (`os.path.normpath`) — test nên dựng path bằng `normpath`.

## 4. Giới hạn còn lại (đã biết, chưa làm)

- Time Remapping chỉ tác động lên hình (giống Premiere).
- Nest: tiếng bên trong không có trên track audio / mixer / dạng sóng.
- Reduce Reverb là expander. Chưa có send/submix.
- Color Match chỉ khớp trung bình/tương phản. Transcript không tự cập nhật khi sửa timeline ngoài panel Text.
- Graphics: mỗi clip một chữ/hình (chưa có nhiều layer trong một graphic). Pen chưa vẽ shape layer.
- Warp Stabilizer chỉ bù dịch + xoay + scale (không rolling shutter); tracking chỉ dịch (không xoay/scale). Mask path (Pen) không có trường xoay (sửa bằng điểm); mask của hiệu ứng chỉ có elip/chữ nhật.
- QDrag thật (kéo thả bằng chuột) không test tự động được; test gửi sự kiện Drop trực tiếp.

## 5. Việc tiếp theo

12 góp ý UI của người dùng ngày 17/12/2026 đã xong hết (test n3–n7). 4 góp ý tiếp theo (Media Offline, cột Tools căn giữa, New Item vào Project panel, sửa item trên timeline) xong (test n3, o1, o2). 8 góp ý vòng 2 (Color Matte + Effect Controls, undo giật, video chồng lag, kéo clip đè, menu Project, Linked Selection, nút thư mục, giao diện kiểu Premiere) xong (test o3). Hàng Mix và nút S đã có (o4). Giao diện còn có thể gần Premiere hơn: keyframe âm lượng trên hàng Mix, hai hàng nút transport, nút "+" (Button Editor) trên monitor, tab timeline mang tên sequence. Có thể làm thêm: Offline File (New Item), Replace Footage, Pixel Aspect Ratio khác vuông, hiệu ứng Timecode cho Transparent Video, dạng sóng thật trên Project panel cho Bars and Tone. Có thể làm thêm (mục 4): tiếng trong nest lên track audio, send/submix, nhiều layer trong một graphic, tracking xoay/scale. Take thu thật ngắn hơn thời gian bấm khoảng 0,1–0,3 s (micro khởi động); chưa bù.
