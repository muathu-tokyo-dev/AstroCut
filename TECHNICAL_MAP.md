# AstroCut — Technical Map

Đọc khi việc cần hiểu sâu một module. Luôn mở mã nguồn thật trước khi sửa; tài liệu này chỉ chỉ đường. Bối cảnh: [HANDOFF.md](HANDOFF.md). Test: [TEST_GUIDE.md](TEST_GUIDE.md).

## 1. Kiến trúc

- `main.py` → `editor/app.py` (`AppController`) chuyển giữa `home.py` (màn hình Home) và `mainwindow.py`. `recent.py`: dự án gần đây, cache thumbnail, `settings()` (mọi QSettings đi qua đây).
- `model.py` (dữ liệu, không Qt) ← `session.py` (thao tác + undo, signal Qt) ← UI (`mainwindow.py`, `timeline.py`, `editor/panels/*`).
- `render.py` dựng khung hình cho **cả** xem trước và xuất (giống nhau). `ffmpeg_utils.py` dựng lệnh FFmpeg (trộn tiếng, xuất). `livemix.py` trộn tiếng khi phát.
- `tempfiles.py`: mọi thư mục tạm (`make`/`remove`): MainWindow (mix, stem), `Assets` (thumbnail, `shutdown`), export; xóa khi đóng/xong và lúc thoát (`atexit`); `sweep_once` khi mở app dọn thư mục `astrocut_<8 ký tự>` cũ > 3 ngày (không đụng cache `astrocut_ir`/`astrocut_ui`). `fu.run` không bao giờ ném lỗi (trả returncode −1), luồng mix/stem luôn phát tín hiệu xong. Export ghi stderr encoder ra `encoder_log.txt` (không pipe). `fu.waveform` đọc stdout theo khối. `LiveMix._doomed`/`_sweep`: stem chưa xóa được (còn map) thử lại sau.
- Thêm hiệu ứng video = 1 mục `effects.EFFECT_DEFS` + 1 hàm `PROCESS` (mảng BGRA premultiplied; `TIME_AWARE` nhận thêm `tk`).

## 2. Dữ liệu (`model.py`)

- `Project`: các trường của sequence đang mở (width…transcript, `master_volume`) được đóng gói bằng `_pack_active`/`_unpack`; sequence khác nằm trong `packed[id]`; `seqs` = `[{id, name, bin}]`. Hàm: `switch`, `add_sequence`, `seq_data`, `reaches` (chống vòng lặp nest), `nest_source`, `all_clips`, `clip_uses`. File v3 `{"version": 3, "active", "sequences", "media", "bins", "subclips", "freeform", "synthetics"}`; v1/v2 vẫn mở được.
- `Clip.keyframes[attr] = [[t, v(, interp, infl)]]`. Tiền tố: `fx:<id>:<param>`, `mask:<trường>` (gồm `rotation`), `mask:pts`, `fx:<id>:mask:<trường>`; `base_value`/`set_base` hiểu các tiền tố. `mask_at(t)`, `fx_mask_at(e, t)`, `clear_mask()`, `remap_offset` (Time Remapping, bảng tích phân cache).
- Điểm Pen: `[x, y]` góc, `[x, y, ox, oy]` mượt, `[x, y, ox, oy, ix, iy]` tách tay cầm; `pt_handles`, `lerp_path`, `path_outline(pts, n)`. `mask_point`/`mask_local(m, …, aspect)`: mask elip/chữ nhật có xoay theo pixel — render, tay nắm và kéo cỡ dùng chung.
- `default_tracks()` = V2, V1, A1, A2 (không Captions: track phụ đề tạo khi có phụ đề đầu tiên). `Session.add_track(kind)` (không commit, video lên trên cùng + `_renumber_video_tracks`), `remove_empty_track`.
- `Track`: `effects` (≤ 5), `automation {"volume"|"pan"|"fx:<id>": [[t, v]]}`, `auto_mode`, `height` (0 = mặc định `timeline.TRACK_H`), `hidden/locked/muted/solo/targeted`.
- Tốc độ (dự án lớn): `model.asdict` thay `dataclasses.asdict` (field kiểu JSON, copy bằng `_plain`, không deepcopy từng lá); `from_dict(d, copy=False)` cho dict riêng (History); `_unpack(own=True)`; `seq_duration`/`seq_head` của sequence đang mở không đóng gói; `neighbor_finder(track_id)` = `neighbors` cho cả track bằng chỉ mục (render gọi mỗi khung).
- `master_volume` (dB; ≤ `MIX_MIN_DB` = câm), `db_gain`, `fmt_db`. `media_missing(path, fresh)` (cache 1 s; `seq:`/`sub:`/`syn:` không bao giờ offline). `describe_change` → nhãn History.

## 3. Session, undo (`session.py`)

- `commit()` đẩy cả dự án (JSON, trừ `active`) vào History (lưu nén zlib, ~0,15 MB/bước với 600 clip; `History.state(i)` giải nén; chỉ bước hiện tại giữ bản chữ); `live()` = đổi liên tục, commit sau 500 ms (`_hist_timer`); `undo()` commit thay đổi đang chờ trước. `structure()` = commit + `structureChanged`.
- `restore()` đặt `restoring = True` trong lúc phát `projectReset`: MainWindow không `renderer.clear()`/`zoom_fit`, Effect Controls và `center_tracks` bỏ qua (undo nhẹ, ~35–110 ms).
- `batch()` (context): `batching` > 0 rồi `batchDone` — Project panel hoãn `rebuild` tới cuối (nhập file, undo/redo). `import_files` ffprobe song song (≤ 8 luồng) rồi thêm theo thứ tự; `ensure_media(path, info)`.
- `audio_version` tăng khi tiếng có thể đổi (commit, `live(audio=True)`).
- Khác: `sequence_settings`, `closed_tabs`, `auto_view`, `graphic_layers`, `text_cut`, `place_sequence`, `sequence_from_media`, `conform_to_media` (chỉ gọi từ UI: `insert_paths`, `TimelineCanvas.dropEvent`), `clear_range` (kéo clip đè = ghi đè), `linked_selection` (settings `linked_selection`, signal `linkedSelectionChanged`), `set_master_volume`.

## 4. Hình: render, playback, hiệu ứng

- `Renderer.render`: dựng danh sách layer; `_covers()` = layer trên cùng phủ kín khung (video cùng tỉ lệ không biến đổi/opacity 1/blend Normal, color, bars, leader) → bỏ layer dưới; `_prefetch()` giải mã các layer song song (ThreadPoolExecutor ≤ 4); nhiều clip cùng file chồng nhau dùng decoder riêng (khóa `path#slot`); `stats = {"layers", "decoded"}`. `_draw_clip`: hiệu ứng → mask → Motion; nest render `transparent=True`, letterbox khi khác tỉ lệ. Đường tắt tô màu chỉ khi clip không biến đổi.
- Decoder: `CvReader` (OpenCV, xem trước, resize về `PREVIEW_DECODE_W` 960), `PipeReader` (FFmpeg tuần tự, xuất). `close_idle(10 s)` đóng decoder không dùng: **cv2 giữ khóa file trên Windows**.
- `editor/playback.py` — `StreamReader` (FFmpeg `-hwaccel d3d11va` + scale trong FFmpeg, luồng nền giải mã trước `AHEAD` khung), `hw_capture` (cv2 giải mã phần cứng, tự lùi về phần mềm), settings `hw_decode` / env `ASTROCUT_HW_DECODE`. `Renderer.streaming`/`stream_w`/`streams`/`preroll`/`stop_streams`/`_stream_job`; MainWindow bật khi phát tới, `preroll` trong `_tick`. `frame_at` không khởi động lại decoder đang khởi động vì bị tụt sau (lỗi 4K cũ: vòng lặp khởi động lại); `warm` chờ tới 1 s chỉ với file > 1440p. EOF không khung ≠ lỗi GPU. Trình điều khiển Intel trên máy dev không chạy được `scale_d3d11`/`vpp_qsv` (GPU scale) — đừng thử lại.
- `effects.py` (`apply_stack`, `_masked`, `transform_matrix`; `warp_stabilizer` xử lý riêng), `stabilize.py` (optical flow LK: `analyze`, `corrections`, `frame_matrix`), `tracking.py` (`mask_box`, `track` = template match theo khung, chỉ dịch; `t_to < t_from` = Track Backward: đọc xuôi một lần rồi đi ngược); MainWindow `analyze_stabilizer`/`track_mask` chạy nền (nút Analyze/Track trong Effect Controls), `fx_presets.py` (settings `fx_presets`), `color.py` (Lumetri). Mask của hiệu ứng: `effect["mask"]`, `Session.mask_focus = (clip, effect)`, `ProgramView.mask_target`.

## 5. Âm thanh

- `sound.py`: `clip_filters` (Essential Sound: DeHum, DeEss, Rumble, `dereverb`, Gate/Comp/Limiter, `EQ_PRESETS`, Reverb), `TRACK_FX`, `track_filters(tr, tag)`, `track_auto`, `write_auto`, `thin_auto`. Reverb = convolution: `impulse()` tổng hợp IR (cache WAV `%TEMP%/astrocut_ir`), `reverb_filter` trả marker `@afir=<file>` mà `ffmpeg_utils._chain` đổi thành input riêng + `afir`. Automation tham số hiệu ứng: `track_filters` đặt tên instance (`lowpass@tfx<tag>x<n>`) rồi chèn `asendcmd` (bậc 50 ms, `fx_command_times`, chỉ loại trong `FX_COMMANDS`; Reverb không có); trong live mix nó nằm trong stem.
- `ffmpeg_utils.build_audio_mix_command`: mỗi clip cắt/đệm đúng số mẫu rồi xếp lên **làn** (`_lanes`: `concat` + khoảng lặng chính xác, không `adelay` → thời gian tuyến tính theo độ dài sequence); dòng lệnh > `CMDLINE_MAX` thì dựng lại với nguồn `amovie` trong script (`src_filter`, `fesc` escape 2 cấp; `sources="inputs"|"movie"` để test); tên script `audio_graph_<pid>_<n>` (đừng dùng `id()`: bị tái dùng). Track có hiệu ứng/automation là **bus thật** (cộng clip trước, rồi rack → fader → pan); file dùng nhiều lần mở **một lần** + `asplit`/`atrim`; độ dài do nền `anullsrc`; Cuối chuỗi: Mix master, `monitor_solo` (chỉ bản xem trước), `loudnorm` tùy chọn khi xuất. Keyframe âm lượng có ease → `_dense_keys`, trước `volume` biểu thức là `SMALL_FRAMES`. Nguồn tạo sinh `syn:` → `src_input` dùng lavfi + `atrim` bên trong.
- `livemix.py`: mỗi track audio = stem pre-fader (raw float32, memmap), nest = stem `__rest__`; `keys()` băm nội dung (không gồm fader/pan/automation/mute/solo/Mix) → chỉ dựng lại stem đổi. `LiveMix.mix` áp volume/pan/automation/mute/solo/Mix; `_pump` áp `channel_solo` (nút S) chỉ ở đầu ra; `QAudioSink` push, đệm 0,12 s. Ducking nhạc theo thoại khác track → `supported()` False → đường cũ: WAV trộn sẵn (`_start_mix`, `mixed_version`).
- MainWindow: `play` → `_start_stems`/`_begin_live`; `_on_changed` chỉ dừng khi stem đổi (live) hoặc khi WAV trộn sẵn đang phát đã cũ. `_meter_solo`.
- Voice-over (`voiceover.py`): `MicRecorder`, `VoiceOver` (arm → đếm ngược `overlay_text` → pre-roll → ghi), `SettingsDialog`. Thu đè lên clip voice-over cũ (punch-in nằm trong clip, cùng track) thay hẳn clip cũ và xếp take (`Clip.takes`, badge `[take n/m]`, menu clip > Takes, `Session.set_take` không đè clip kế). Take thật ngắn hơn ~0,1–0,3 s (micro khởi động), chưa bù.
- **Keyframe Mix** (q2): `Project.mix_keys` = `[[t, dB]]` (trường sequence, nội suy tuyến tính theo dB, cộng thêm vào `master_volume`; `model.mix_curve_gain`). Áp ở `build_audio_mix_command` (`volume` biểu thức theo thời gian sequence, trước `atrim`), `LiveMix.mix` (nhân sau `master_volume`; `stem_project` xóa nên không ở trong stem/`keys`). Timeline: `MIX_ID`, `mix_band_y`/`mix_band_db` (thang `AUTO_DB_TOP/BOT`), `mix_curve_db`, `_paint_mix_band`, `mix_hit`, `_mix_press`; dùng chung `_auto_sel` (`(MIX_ID, {chỉ số})`), drag `"autopt"` (`_auto_move` rẽ nhánh theo `MIX_ID`), `delete_auto_selection`.
- **Bù trễ voice-over** (q4): `MicRecorder.latency` (s) = nhỏ nhất của `now − duration` trong 2 s đầu (`note_duration`, nối `durationChanged` + đọc `duration()` trong `_check`). `voiceover.latency_setting`/`save_latency` (settings `vo_latency`, −1 = Auto), ô "Latency compensation (ms)" trong `SettingsDialog`. `VoiceOver.compensation(rec)` → `_finished` đặt take tại `start_t + last_latency`; nhận take cũ với dung sai `last_latency + 0.1 s`. Bộ ghi không có `latency` (bộ giả cũ) → không dời.

## 6. Timeline (`timeline.py`)

- Vẽ nhanh: `playheadChanged` → `_on_playhead` chỉ `update` 2 dải 19 px; `selectionChanged` → `_on_selection` chỉ vùng các clip đổi trạng thái chọn (> 40 thì vẽ hết); `paintEvent` bỏ qua hàng/clip ngoài `e.rect()`; `render_segments` = đường quét O(n log n); kéo clip: snapshot `model.clone`, `_restore` chỉ trả clip có `__dict__` khác. Effect Controls dựng mọi section trên một trang (`rebuild` dời một widget). Test PyQt6: đừng lặp `QRegion` (crash), dùng `contains`.
- `TOOLS` (nguồn duy nhất cho cột Tools + phím tắt), `TOOL_GROUPS`/`ToolGroupButton`/`_ToolPopup`, `set_tools_width` (settings `tools_width`). `TimelineCanvas`: `rows()`, `_paint_headers`, `_header_buttons`, `clip_at` (ưu tiên clip chứa con trỏ ở điểm cắt), `_edge_at` (clip hẹp: 1/3 hai đầu), `_hover_edge`, automation (`_paint_auto`, `auto_hit`, `fx_spec`, `_fx_unit` thang log), marker (`marker_at`, `edit_marker`, `marker_menu`), `_do_move` (đè → `overwrite`). Hàng Mix: `MIX_H`, `mix_y`, `mix_value_rect`, `in_mix_row`, `start_mix_edit`, drag `mix_vol`.
- `TimelinePanel`: tab sequence (`seq_tabs`, đổi tên tại chỗ), `btn_link`, `center_tracks`, `ZoomScrollBar`, đồng hồ âm thanh `AudioMeter(solo_buttons=True)`. Timecode ở trên, hàng nút (snap/link/marker/cờ lê) ngay dưới; Zoom bên phải hàng timecode.
- **Khoảng trống + track mới khi kéo** (t1): `TimelineCanvas.pads()` = khoảng trống trên video / dưới hàng Mix, lớn lên để đường V1/A1 nằm giữa (`view_h` do panel đặt qua `eventFilter` viewport); `rows()`/`mix_y()` cộng `pads()[0]`; Mix ngay dưới audio cuối. `pad_at(y)` → "video"/"audio". Kéo clip (`_do_move`) hoặc thả media (`dragMoveEvent`) vào đó → `take_temp_track(kind)` tạo track thật nhưng tạm (`_temp_track`, chiếm chỗ khoảng trống nên track cũ không xê dịch); thả ngoài/rời đi → `drop_temp_track()` xóa nếu trống. `dropEvent` xóa track tạm rồi tạo lại **sau** `conform_to_media` (bước History riêng không được chứa track trống).
- Vị trí dọc giữ nguyên: `TimelinePanel._anchor` (0..1 của vùng track, nhớ khi người dùng cuộn qua `actionTriggered`), `_apply_view` sau resize viewport / `structureChanged` (đổi workspace không đẩy lên trên cùng). `center_tracks` = 0.5.
- Chuột: playhead chỉ kéo trên thước; vùng trống = chọn hình chữ nhật (drag `"marquee"`, `marquee_ids`); click vùng trống chọn khoảng trống (`gap_sel`, `gap_at`) → Delete (`ShortcutOverride`) = `delete_gap` → `Session.close_gap_at`. Fade handle (`FADE_HANDLE`, `fade_handles`, `fade_handle_at`, drag `"fade"`): audio = `audio_fade_in/out`, hình = `trans_in/out` kiểu `cross` (`fade_len`/`set_fade`). Nhãn fx ở mép phải thanh tên. `_ToolsGrip`: kéo trái quá cột 1 icon → `resizeDocks` thu panel bên trái Timeline.

## 7. Project panel, Media Offline, synthetic

- `panels/project_panel.py`: List/Icon/Freeform; khóa item: đường dẫn, `sub:<id>`, `seq:<id>`, `syn:<id>`; `COLUMNS` (Media Start lưu cuối nhưng hiện cạnh Frame Rate — chỉ số cột Scene… không đổi), `META_COLS`, `update_count`, `proj_name`, nút `browse` (`last_folder`, `browse_menu`). Nhóm Freeform ở `project.freeform["__groups__"]`.
- Media Offline: `Session.offline` + `offlineChanged`, `check_offline()` (MainWindow `offline_timer` 2 s + khi app được kích hoạt), `relink`, `remove_media`; `restore` dùng `_relinks`/`_removed`. Hộp thoại `panels/link_media.py` (`LinkMediaDialog`, `find_by_name` BFS ≤ 40000 file). `render.draw_offline`.
- Synthetic: `synthetic.py` (`TYPES`, `make_item`, `bars_image`, `leader_image`, `audio_path`, `lavfi`); `Project.synthetics`; `Clip.syn_ref` (+ `fill`, `synth`); kind `bars`, `leader`. `Session.add_synthetic`/`update_synthetic`/`place_synthetic`; MainWindow `new_synthetic(t, values, …)`, `edit_synthetic`, `show_properties`, `reveal_in_project`; hộp thoại `panels/new_item.py`.
- **Replace Footage** (q1): `Session.replace_footage(old, new)` (giống `relink` nhưng file cũ còn online: đổi path ở mọi sequence/subclip qua `_replace_path`, kẹp `in_point`/`duration` của clip video/audio và `in`/`out` subclip theo độ dài mới, bỏ proxy/poster cũ, cùng loại media; `_relinks` cho undo). `MainWindow.replace_footage(key=None)` (key = path hoặc `sub:<id>`, None = clip đang chọn; test: `_replace_hook(old) -> new`), Clip > Replace Footage… (Ctrl+H), menu Project panel, menu clip timeline.

## 8. Khung cửa sổ, panel, phím tắt

- `mainwindow.py`: `_dock` (title widget, `_base_title`, `_label`), `update_panel_titles` ("Project: …", "Source: …", "Program: …"), `set_workspace` (gỡ/dựng lại dock + `resizeDocks`), `_fill_ws_menu`, `home_button`, `fill_panel_menu`/`panel_menu`/`dock_at`/`contextMenuEvent`, `toggle_fullscreen`, `toggle_maximize`. Nội dung mọi panel `setMinimumSize(1, 1)` (đặt trên widget nội dung, không phải QDockWidget — layout của dock bỏ qua min đặt trên chính dock): kéo thanh chia tới tận dải tiêu đề/tab. Tên panel tránh thương hiệu Adobe ("Color", "Scopes", "Sound", "Graphics"); khóa nội bộ như `lumetri` giữ nguyên.
- `shortcuts.py`: `Registry` (id `Menu/Sub/Lệnh`, settings `shortcuts` chỉ lưu lệnh đã đổi; menu `_dynamic` bỏ qua), `ShortcutsDialog`. Lệnh thêm bằng `act(...)` trong `_build_menus` tự vào trình sửa.
- `panels/monitors.py`: `ProgramView` (tay xoay, Comparison, tay nắm mask, Pen, eyedropper), `ProgramMonitor.wrench`/`_fill_settings`, `SourceMonitor.loaded`, `FullScreenView`. Khác: `effect_controls.py` (`KeyLanes`, `EcRuler`, `_FxHeaderDrag`), `audio_panels.py` (`EssentialSound`, `AudioMixer` + `master_fader`, `AudioMeter`), `info_panels.py`, `transcript_panel.py`, `text_panels.py`, `seq_settings.py`, `color_widgets.py`. Widget dùng chung: `widgets.Section`; `theme.icon(name, size, color, on_color)` (cache `_ICON_CACHE`).
- Tiêu đề panel Timeline (q3): `update_panel_titles` thêm `"timeline": "Timeline: <seq_name>"`.

## 9. Bẫy đã gặp

**Qt / PyQt**
- Exception trong `paintEvent` làm abort cả tiến trình.
- Rebuild panel: chuyển widget cũ vào `_trash` rồi `deleteLater()`; `setParent(None)` xóa ngay và sập nếu đang trong signal của chính nó. Menu mở từ nút sắp bị dựng lại: `QTimer.singleShot(0, …)`.
- `QTreeWidget.itemChanged` bắn cả khi `setIcon`: bọc bằng cờ `_building` (thiếu nó ở `_refresh_icon` từng tạo bước History rỗng và dừng phát). Đổi tên sequence trong `itemChanged` rồi dựng lại cây → segfault: `_on_sequences` hoãn khi `_in_item_change`.
- `KeyLanes`/view nhận `ShortcutOverride` cho Delete, nếu không Delete xóa clip. Panel ẩn vẫn nhận signal (`EssentialSound` nạp lại ở `showEvent`).
- Không `setFixedWidth` theo bề rộng widget khác trong dock: min-width của dock bị khóa, cửa sổ rộng dần sau mỗi lần đổi workspace. Dùng `setMaximumWidth` + min 0.
- PyQt6 6.12 không connect được signal có tham số enum của QtMultimedia (`recorderStateChanged`, `errorOccurred`): `MicRecorder` dò `recorderState()`/`error()` bằng QTimer.
- Mảng từ `render.image_view(QImage)` dùng chung bộ nhớ ảnh: `.copy()` trước khi ảnh bị giải phóng.

**Windows**
- cv2 giữ khóa file đang mở (`close_idle`). `cv_path` đổi đường dẫn có dấu sang tên 8.3 cho OpenCV. `cv2.imwrite` không ghi đường dẫn Unicode.

**FFmpeg / tiếng**
- Không `-ss` cho input lavfi (lệch 1024 mẫu): dùng `atrim` trong nguồn. Không `apad` sau `amix` (FFmpeg 9.1 treo khi một nguồn tỏa nhiều nhánh có `adelay`). Mono → stereo mặc định giảm 3 dB: dùng `pan=stereo`. Biên độ nguồn `sine` là 1/8.
- Khóa input `_Graph.add` của bản trộn là `(clip.id, in_point, source_duration)` (hai bản nest có cùng id clip).
- `_on_changed` dừng phát khi stem đổi; ghi automation sửa model trực tiếp và chỉ `commit` khi đã dừng. Thêm trường Track ảnh hưởng tiếng trước fader → đưa vào `livemix.keys`, nếu không stem cũ bị dùng lại.

## 10. Giới hạn đã biết

Time Remapping chỉ tác động hình. Tiếng trong nest không lên track audio/mixer/dạng sóng; Mix của sequence lồng bị bỏ qua. Reduce Reverb là expander; chưa có send/submix. Color Match chỉ khớp trung bình/tương phản. Transcript không tự cập nhật khi sửa timeline ngoài panel Text. Graphics một chữ/hình mỗi clip; Pen chưa vẽ shape layer. Warp Stabilizer: dịch + xoay + scale (không rolling shutter); tracking chỉ dịch; mask path không có trường xoay; mask của hiệu ứng chỉ elip/chữ nhật.
