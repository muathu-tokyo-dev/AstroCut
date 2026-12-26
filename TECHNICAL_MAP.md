# AstroCut technical map

[Documentation](docs/README.md) · [Architecture](docs/architecture-map.md) · [Regression guide](TEST_GUIDE.md) · [Performance evidence](docs/feature-matrix.md) · [Current handoff](HANDOFF.md)

Paths below start in `editor/` unless stated otherwise. P numbers identify historical changes and their regression tests. Use the current implementation for defaults that changed after those checkpoints.

## Application and project state

`main.py` starts AppController in [app.py](editor/app.py). It switches between Home and MainWindow. The UI calls [Session](editor/session.py) for edits, history and Qt signals. [The model](editor/model.py) stays independent of Qt. [Renderer](editor/render.py) composites both preview and export. [FFmpeg utilities](editor/ffmpeg_utils.py) build commands and audio graphs. Use tempfiles.make and remove for temporary mixes, stems and asset work.

### Documents, clocks and tracks

- Project exposes the active sequence directly, including master_volume and settings. _pack_active and _unpack move sequence data between these fields and packed[id]. seqs stores ID, name and bin. seq_data, switch, add_sequence, all_clips and clip_uses handle navigation. Check reaches before nesting. Version 3 stores active, sequences, media, bins, subclips, freeform and synthetics. Versions 1 and 2 remain readable.
- Removing the last sequence leaves an empty active object. no_seq hides it, visible_seqs returns an empty list and the canvas ignores mouse edits. New Sequence, conform_to_media or committing a populated sequence restores visibility.
- Use Project.clock.fps for calculations. The UI rate can read 29.97. FrameClock converts seconds, frame numbers and DF/NDF labels. Project.seq_clock resolves other sequences. Ruler clicks, drags and Shift must resolve to the displayed frame before editing. See [frame_seek](tests/manual/frame_seek_test.py). Existing off-grid cuts keep their saved times.
- **Clip.src_time(t)** maps sequence time through speed, remap, reverse and hold. Renderer.source_time, stabilization and nests depend on it. Split reverse sources in reverse order. hold = −1 means no hold. interp selects sampling, blending or flow. keep_pitch, gain in dB, fit and color_label are independent.
- The basic default_tracks layout is V2, V1, A1, A2. Sequence settings can specify counts. Captions create their first track on demand. Session.add_track inserts video at the top and renumbers it without committing. Track height zero selects TRACK_H. Keep hidden, locked, muted, solo and targeted independent. Track supports five rack effects and time/value automation for volume, pan and `fx:<id>`.
- model.asdict copies JSON-compatible fields via _plain. Use from_dict(copy=False) and _unpack(own=True) only with private data. seq_duration and seq_head avoid packing the active sequence. neighbor_finder indexes an entire track. media_missing caches for one second and excludes seq:, sub: and syn: identifiers.

### Keyframes, paths and masks

`Clip.keyframes[attr]` stores time and value plus optional interpolation and influence. New keys default to Linear. Missing modes preserve legacy flat Bezier via seg_ease. INTERPOLATIONS includes linear, bezier, auto_bezier, continuous, hold, ease_in and ease_out.

- key_tangent, seg_curved and curve_value evaluate cubic time and value. Clip.value and export _dense_keys share keys_value. Influence i/o ranges from 0 to 1. si/so stores side speeds in units per second and s stores shared Continuous speed. Dragging Auto handles converts to Continuous and dragging Linear or Ease converts to Bezier. set_interp clears incompatible speeds.
- keys_velocity takes a second-order derivative estimate inside the segment. Hold, exterior, zero-length and mask segments return zero. velocity_split uses relative tolerance 1e-4. set_velocity joins as Continuous or splits to Bezier while retaining the opposite speed. KeyLanes shows magnitude and preserves direction through _direction and _drag_speed. Signed Velocity restores both signs. The graph measures each axis separately.
- Clip.spatial maps four-decimal time keys to Bezier i/o offsets. Missing entries use Linear. pos_times merges X/Y times. position projects the temporally interpolated point onto the chord and samples the cubic by length with bezier_at_length. Use path_handle, set_spatial_handle, move_spatial and motion_path. Session._split_clip copies keys. _shift_keys moves unrounded times and shifts spatial data once, including Trim Monitor edits. Keep keys outside the new visible interval.
- Pen points use two coordinates for corners, four for smooth points and six for split handles. pt_handles, lerp_path and path_outline share this format. mask_point and mask_local account for pixel aspect during drawing and interaction. base_value and set_base recognize `fx:<id>:<param>`, `mask:pts`, rotation and `fx:<id>:mask:<field>`. Use mask_at and fx_mask_at to evaluate. remap_offset caches integrated timing.
- MainWindow._copy_paste follows focus. KeyLanes copies independent relative keys including Position paths. _paste_row uses FX ID on the original clip and type plus ordinal elsewhere. Linked volume uses @a:volume. Clip.key_at merges within 1 ms. Commit once. Unpinning the ruler extends it to the last key without extending the clip.
- EcRuler.ticks chooses time spacing from label width and fps, with integer frame subdivisions and a 16 px clip band. GraphScale and GraphRect share row heights. _AttrKeys.sync_navigation updates previous/next controls. EffectControls.eventFilter includes sizeHint when graphs expand so Rotation and linked audio rows remain clear. Vector Motion uses the existing transform, with Text immediately below. Temporal choices are direct and Position retains its Spatial submenu.

### History and persistence

commit serializes project JSON except active into zlib-compressed History (about 0.15 MB per step for 600 clips). Only the current step keeps text. History.state decompresses on request. live batches continuous edits with a 500 ms timer. Undo first commits pending work. structure commits and emits structureChanged. describe_change supplies labels.

During restore, restoring stays true through projectReset. Avoid clearing renderer state, fitting zoom or recentering tracks during a lightweight undo. batch defers Project rebuilds until batchDone. import_files probes up to eight sources concurrently then inserts in order. audio_version advances on commits or live(audio=True).

MainWindow._remember_tabs uses normalized project paths in QSettings. Save the current ID, order, closed tabs and per-sequence view before changing projects. Restore the playhead, zoom and visible range locally. Dock layouts and split panes are local UI state. Keep saved project content independent of user preferences.

## Timeline and editing

- [Timeline](editor/timeline.py) indexes rows by track using prefix maxima. Playhead movement invalidates narrow strips at the old and new positions. Avoid repainting the full timeline on each tick. TOOLS feeds shortcuts and the vertical toolbar. TOOL_GROUPS, ToolGroupButton and _ToolPopup control grouping. _ToolsGrip adjusts neighboring docks at minimum width.
- TimelineCanvas.bounded_zoom allows less than 1 px/s. Use zoom_extent for Ctrl+wheel, handles and slider. Subtract HEADER_W in time conversions even where the slider covers the header. set_zoom normally positions the playhead one third across, clamped at zero. Fit, range selection and handles have separate anchors. Preserve the 40% handle anchor in the mid-sequence case.
- TimelinePanel._anchor records vertical position from 0 to 1. _apply_view restores it after resize and structure changes. center_tracks uses 0.5. TrackZoom separates audio and video heights. displayed_tracks filters CC rows without changing hidden flags.
- SequencePanes owns Timeline widgets. Drag SequenceTabs into the outer 14% to split or toward the center to join. Target tabs take priority. Only the main Session writes. Activating the unpacked secondary view swaps editor and sequence before forwarding the event. Preserve global coordinates across mouse grabs. Blue marks the active tab.
- Restore provisional source moves before crossing panes. Session.transfer_plan maps track kinds, locks, links and nest cycles. transfer_clips uses _paste_items in one history step, allocates new clip, group and link IDs and leaves the clipboard intact. Reject unsafe Track Matte transfers. _paste_dest maps upward from V1 and downward from A1. Escape restores drag snapshots. Ctrl-drop uses ripple_insert_space.
- pads centers the V1/A1 boundary, leaving space above video and below Mix. rows and mix_y include the top pad. pad_at selects the temporary track type. take_temp_track fills spare space without shifting existing rows. drop_temp_track removes abandoned empty tracks. On drop, recreate the track after conform_to_media to keep empty rows out of its history entry.
- Drag the ruler to seek. Drag empty space for marquee selection with NoBrush. Click a gap and use Delete through ShortcutOverride and Session.close_gap_at. TransitionEditor shares drawing, hit testing, drag and menu geometry. fade_handles edits audio_fade_in/out or cross trans_in/out. Keep fx at the visible right edge of the name strip.
- **Razor and Add Edit** check locks on each target immediately before splitting. Filtering selection early can cause an unintended fallback to other tracks. Linked Razor guides follow synchronized clips from the same source. Former links stored in Clip.sync_pair_id support offset display after reopening. They confer no linked editing rights. Remap these IDs consistently on copies and splits.
- For P-76 sync correction, avsync uses sync_origin = start − in_point at placement, link or pair synchronization. Relative displacement survives J/L trims. Check both locks, groups, handles and overwrites before a single commit. The original correction path covers one forward 1× video/audio pair. Older projects may need Set Sync Point. Offset labels clear on realignment.

## Playback, seeking and rendering

### Scheduling

1. MainWindow._prime_stems prepares compact audio during project open for 50–60 Hz material, up to four tracks and 90 s of unique regions per track. Renderer.warm includes transition handles. _begin prerolls before starting the clock. At 1× high frame rates prepare the first frame before starting the live sink and painting.
2. _play_timeout schedules the next frame boundary. _tick renders immediately after set_playhead. At 50–60.1 Hz FrameAlarm uses Windows timing with a Qt fallback. Scope MMCSS Playback to active Qt playback. MsgWaitForMultipleObjectsEx allows event wakeups. presentation_priority temporarily raises normal-priority threads outside trim and restores priority even on exceptions.
3. PlaybackIndex validates geometry and keeps immutable row snapshots. Release it in finally. Renderer._prepare_cuts and _layers include transition boundaries, playback rate and RAM. _playback_sequence maps compatible single 1:1 nests for warmup and preroll while the compositor still renders the nest. playback.ahead_limit allows up to 16 frames at high cadence.
4. J/L shuttles through 1, 2, 3, 4 and 8×. _paced_shuttle derives steps from the initial time at source cadence. A compatible 1× reader that has delivered frames can survive the switch to 2×. StreamReader skips before scaling and retains stride-based indices. Hold the last painted image during startup. Distinguish real gaps, EOF and decoder failure.
5. AdaptivePlayback tracks 1× losses in one-second windows. AudioSync.observe retains up to 256 clock, 48 kHz position and drift samples. Playback Diagnostics separates decode, image processing and encode. Measure fresh frames after paint, including synchronous paint cost since P-159. See the [benchmark procedures](TEST_GUIDE.md#benchmark-controls).

### Readers and cache ownership

| Path | Contract |
|---|---|
| CvReader | OpenCV preview with a 960 px normal decode target, 24 recent frames and a 12-frame short backward fill. FrameBudget accounts for nbytes across nested readers. Preserve HD source detail until compositing when comparing paused Full with export. |
| PipeReader | Sequential FFmpeg export at _shown_width. Use popen_out with a large pipe and floor seeks to microseconds. Rounding 29/30 to 0.9667 can skip frame 29. Release readers only after the complete output frame including nests and mattes. |
| ReverseReader | Reverse clips decode one-second chunks under a per-clip rev: key in preview and export. For interpolated frames use separate a: and b: readers. Optical Flow uses DIS at up to 480 px. |
| StreamReader | Forward background decoding with its own queue. Large pipes previously worsened p95 by 1 ms. Exclude reverse, holds and interpolation. Avoid restarting a decoder still warming up. Allow up to 1 s warmup for sources above 1440p. _take applies deadlines and distinguishes short reads, pipe failures and exit codes. |
| LatestSeek | One serial executor slot per monitor, one running job and the latest immutable Target. Worker completion uses a queued signal and backup timer. Validate the entire target before callback replacement or reader handoff. Cancellation closes the slot. |
| Program previews | _PreviewFrames caches eligible paused single layers. repeat_preview borrows the Program image and scope copy for one refresh. _ready_reader and _resume_layers require matching source, slot, next frame and speed before StreamReader.adopt takes ownership. |

On stopped playback, timer-driven playhead changes may dispatch a single-layer AVC miss. Drag and release have separate eligibility. _finish_seek keeps work alive until LatestSeek.finish_drag compares targets. Keep proxy refresh and synchronous reads on their existing paths. For direct original seeks after 6d67591, repeated Qt wakes under 0.25 ms can yield up to 3 ms per batch. Disconnect after completion or close. Exclude continuous drag and proxies.

**AVC eligibility.** The original P-121–137 path uses progressive 8-bit 4:2:0 avc1 with B-frames in MP4/MOV/M4V, matching zero-based integer PTS grid, fps and length. Check actual IDRs, packet integrity and cadence. A skipped pre-target packet must contain one matching non-reference NAL 0x01 and no side data. Verify DEFAULT skip_frame and real yuv420p frames. Use up to eight decode threads and four for large worker color conversions. CvReader owns BGR resize and LRU. Open/read errors fall back to OpenCV. Propagate cancellation. Set ASTROCUT_AVC_SEEK=0 for comparison. Later eligibility also recognizes attached proxies and the exact seek proxy selected by Renderer. Keep export and color-managed SDR separate.

**Seek proxies.** seekproxy.needed examines the first 12 s for GOP over 2 s, resolutions above 1080p and hard codecs. After 3 s idle, request proxies for timeline video or the open Source clip through a dedicated single worker. Import-time work can lock Windows media. make writes low-priority 960 px H.264 CRF 20 with `-g 8 -bf 0 -coder 0 -refs 1` to a part file then renames it. Cache by path, size, mtime and cavlc-1 in %TEMP%/astrocut_seek or ASTROCUT_SEEK_CACHE. Prune LRU at 8 GB and stop_all on close. seek_proxies and ASTROCUT_SEEK_PROXY control use. Tests normally disable it. Scrub through a separate reader when requests arrive within SETTLE_MS + 50 ms and move over 1.5 frames. Restore original frames after 200 ms. Historical long seeks dropped from 110 to 10 ms for HD and 337 to 17 ms for 4K HEVC.

**Hardware policy.** Windows defaults to CPU for Program AVC. Hardware Decoding and Prefer GPU for H.264 Playback are separate. Respect hw_decode and ASTROCUT_HW_DECODE. StreamReader limits D3D11VA filter threads to two with bilinear BGR24. OpenCV capture and export acceleration target HEVC/AV1/VP9. Normalize NV12 via yuv420p for CPU parity. The tested Intel driver failed scale_d3d11 and vpp_qsv. Historical QSV 4K HEVC improved from 52.7 to 58.3 fps. H.264 CPU reduced paused latency from 11.0 to 6.4 ms and open time from 105 to 7 ms on that machine.

### D3D11 Program preview on Windows

Program wrench → GPU Preview (Experimental) opts in for this session. Hardware Decoding must be enabled. ASTROCUT_GPU_PREVIEW=1 selects the same path at launch. The CPU runner always disables it. At normal forward Play, gpu_preview.scene checks the visible layers and rejects unsupported operations. A private PyAV D3D11VA decoder exposes NV12 texture slices. gpu_d3d11.Presenter borrows one slice, copies it on-device to a shader-readable texture and runs scaling, limited-range YUV conversion and optional byte curves in one compute pass. It copies the result to a DXGI flip swap chain on a native child of ProgramView. Keep PyAV frames alive through the copy and use the decoder's device. No full-frame CPU readback in playback.

One to four full-frame progressive H.264 or HEVC SDR layers, matching aspect, normal blend, opacity, byte tones and a final Gaussian Blur (sigma up to 6 preview pixels, above which the CPU uses a downsampled algorithm) are supported. Clip and blur masks accept animated rectangles and ellipses. gpu_composite uses keyed mutexes to share RGBA across decoder devices, a separable blur with a half-float intermediate and alternating composite targets. Extra layers park for up to two seconds of active playback, within the same four-slot limit and a combined source area of 2 × 4096 × 2160 pixels. Pause hides the native surface and retains at most one stack for six seconds. Check source signatures, output, project and PTS before reuse. A project reset, timeout, device failure or closing the window releases the stack. CPU scopes, unsupported overlays, proxy, interlaced, ten-bit, unsupported timing, output changes and unprepared base changes return to normal playback until the next Play. The first handoff frame is rendered directly while the regular queue is cold. Export, paused inspection and scrubbing continue to use Renderer. GPU chroma resampling can differ from CPU. At rest the 120 ms debounce starts a cancellable Preload. Audio preparation can start it earlier. The six-second idle timeout includes preparation. A single worker receives source metadata, frame indices, byte curves and output dimensions. Each private device transfers once, after its future completes. Only the UI thread creates or releases swap chains. Play takes a ready prefix without waiting for unfinished jobs. A cold multi-layer start overlaps opening the last layers with the first. Missing layers still open synchronously.

During playback ProgramGPU checks for nearby clip starts and ends at most every 100 ms of timeline time in a stable scene, looking up to 550 ms ahead. Speculation shares the four-slot and area limits with active and parked streams. At a cut, validate project, sequence, size, file signatures, common prefix and frame positions. Only consume prepared streams from the predicted frame through eight frames later. A prepared base uses a fresh native child. Retired decoders close on the worker after their presenters detach. Cancelled work in a driver call can finish later. Never wait for an unfinished preload in the UI. Verify hidden-window timings separately from visible playback.

### Native implementations

**G5 AVC decoder.** On Windows x64 with x86-64-v3, avc_native.Decoder accelerates worker reads of eligible originals from target 64 onward. Require progressive CFR avc1 with B-frames, 8-bit 4:2:0, one slice per picture, width above 960, area at most 2560×1440 and no inset. PyAV owns demux, PTS and color conversion. Native code handles stationary P_SKIP runs with the same reference and preserves prefilter borders. On rejection or failure retry the same PTS through PyAV. Propagate cancellation. Reclaim idle pages after 2.2 s. Export and proxies bypass this DLL. Set ASTROCUT_NATIVE_AVC=0 before launch to disable it.

The native/avc directory includes patches, PGO data and FFmpeg LGPL 2.1 and mimalloc MIT licenses. The tested build used MSYS2 UCRT64 x64, GCC 16.2.0, Clang/LLVM/LLD 23.1.8, NASM 3.02, make 4.4.1, [static mimalloc 3.7.2](https://github.com/microsoft/mimalloc/tree/v3.7.2) and [FFmpeg 8.1.4](https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz). Build into a new external directory.

```bash
bash native/avc/build.sh /path/ffmpeg-8.1.4.tar.xz /absolute/newdir
```

Compare frames and benchmark before replacing editor/astro_avc.dll. Tested SHA-256 `03b95f8e1ddd17aff76faa3296e677c7a98246fb8959970bd8f3f1ccb53875ff`.

**G6 C++20 core.** From Git Bash at the root run `bash native/core/build.sh` with MSYS2 UCRT64 g++ 16.2.0 on PATH, x64 Python 3.14 in .venv and base CPython headers and libs/python3.lib. Keep -ffp-contract=off for NumPy rounding parity. Close the app before replacing DLLs, compare hashes and run the regression checks. native_core.py validates ABI 1 of astro_core.dll, dimensions, dtype and contiguous memory. Buffers are borrowed only during calls. Missing or incompatible components fall back. ASTROCUT_CORE=0 disables this path independently of AVC.

- _Backfill uses the limited-API _ac_reverse.pyd for iteration, cancellation and delivery. PyAV retains metadata when resizing. AvcSeek.reverse_frames checks PTS and skips only off-stride non-reference packets without side data. Start with 24 frames then 64. With 32 left move unread frames to the FIFO tail before refilling. Keep the 96-frame local bound and global FrameBudget. Equal YUV bytes can still yield different resized BGR, so avoid rebuilding this path through the G5 DLL.
- ac_shape preserves float32 rounding on unrotated ellipses and rectangles. ac_transition blends premultiplied BGRA and borders via SSE2. effects.blend_mask retains OpenCV bounds. composite_adjustment uses SSE2 on large rasters.
- ac_matte defaults to CPU. ASTROCUT_CORE_GPU=1 enables astro_matte.dll from 512×512 to 4096×2160 pixels with one D3D11 device per thread. Write only after successful mapping and fall back on failure. CPU tests block GPU access. Transfers outweighed benefits on the test system.

### Compositing and effects

Opaque clips with two or more unmasked Exposure, Gamma, Invert or Solarize effects and no other active effects share a 128-entry byte LUT cache keyed by the ordered resolved parameters. The preview worker applies it before BGR expansion. In apply_effects the const QImage view stays local, and apply_stack copies borrowed pixels before the general path. Never reuse a mutable worker result as a cached LUT.

Renderer.render builds visible layers. _covers skips fully obscured layers only when coverage is guaranteed. _prefetch runs up to four parallel decoders. Overlapping uses of the same file have separate path#slot keys. _draw_clip applies effects, masks and Motion. Nests render transparently and letterbox across aspect ratios. _plain_full and _blit bypass QPainter for eligible bottom layers. _fit preserves native pixels when scaling is disabled.

Register a video filter in effects.EFFECT_DEFS and PROCESS. Use premultiplied BGRA and accept tk for TIME_AWARE operations. apply_stack handles the ordered stack. _ahead_layer can queue four frames using private worker buffers. Apply Motion and Opacity after filtering. Color and gamma paths approximate SDR. Historical counts of 41 filters and 35 transitions refer to their test matrices.

- Warp Stabilizer uses LK optical flow in stabilize.analyze, corrections and frame_matrix. Preserve analysis only for compatible source_range values including kind, path, in_point, duration and speed. Reanalyze after changing the range. tracking.track uses template position, optical flow and RANSAC for rotation and scale. Stop on flat samples or correlation below 0.5. Backward reads use forward-decoded blocks of 48. MainWindow runs Analyze and Track in the background.
- transitions.video_target resolves hints, drops and shortcuts. Linked audio resolves to video. Reject standalone audio and locked video. The incoming clip owns trans_in at shared cuts. bounded_duration enforces limits. visible_span includes handles for warmup. transition_short warns about repeated frames with red stripes. Adjacent halves of identical footage can remain visually identical. Invalidate preview.spans signatures at changed transitions.
- model.TRANSITIONS and TRANSITION_PARAMS define defaults and bounds. transition_mods produces offsets, wipes, signed distance mattes, pieces and Film Dissolve. render_lead places a one-frame End at Cut sample before the cut and other alignments at the cut. Both sides sample 50%. composite_offscreen processes 32-row strips including a short final strip and blends borders only at nonzero weights.
- _reveal_cache stores two timing maps up to HD and _angle_cache one angle field. Seven wipes share alpha and border work. Band Slide and Center Split use pieces, Whip translates, Cross Zoom scales and Non-Additive combines weighted channel maxima with interpolated alpha. Opaque Film Dissolve uses two 64 KiB tables. Retain floating-point alpha handling. f1 compares against whole-frame math.

## Audio and recording

**Sample clock.** Use 48 kHz sample counts for trimming, padding and silence. _Graph.add keys include clip ID, in point and source duration because nested instances may share IDs. build_audio_mix_command assembles _lanes via concat and exact gaps. Open shared sources once and use asplit/atrim. anullsrc defines length. Above CMDLINE_MAX switch to amovie in a graph script with two levels of escaping. Use unique `audio_graph_<pid>_<counter>` names to avoid object ID reuse.

- Mix clips before track rack, fader and pan. Master comes last with preview-only monitor_solo and optional export loudnorm. _dense_keys expands eased volume curves before SMALL_FRAMES expression evaluation. mix_keys stores sequence time and additive dB values linearly interpolated by mix_curve_gain. Apply before export atrim and after master gain in LiveMix. Remove from stem_project. MIX_MIN_DB and below means silence. MIX_ID shares timeline automation selection, drag and deletion.
- sound.clip_filters covers Essential Sound. TRACK_FX takes primary v and secondary x clamped by fx_params and TRACK_FX_PARAMS. fx_dialog commits once. Delay tap n occurs at n × Delay with level Mix × Feedback^(n−1). Distortion uses gain around tanh asoftclip. Stereo Width uses extrastereo m = Width/100. impulse caches IR WAVs in %TEMP%/astrocut_ir. _chain turns @afir markers into separate inputs.
- Only automate FX_COMMANDS through named instances and asendcmd at 50 ms intervals. FFmpeg 9.1 accepts agate threshold commands without applying them. Compressor threshold, limiter limit, equalizer gain, volume and stereo width work. Reverb and gate stay outside automation. Rack automation is part of the stem.
- audio_fade_plan computes pre/post handle extension and fin/fout timing. Shift volume keys by pre. Old and Gain use linear afade, Power uses qsin and Exponential uses a dB expression at 2 ms intervals. FFmpeg exp reaches only 0.003 at midpoint. MainWindow.set_audio_transition handles both adjoining clips.
- LiveMix uses pre-fader float32 memory-mapped stems and __rest__ for nests. livemix.keys omits live fader, pan, mute, solo and Mix changes. Include new pre-fader inputs in invalidation. _compact reuses identical regions and represents silence with _Regions when savings reach 25%. Python handles automated pan and pre-send. Native code can apply post matrices and pack PCM. _pump applies channel_solo only at output. QAudioSink uses a 0.12 s buffer. Cross-track dialogue ducking falls back to a premixed WAV.
- play starts stems and _begin_live. _on_changed stops only for changed stems or stale premixes. ClipMixer.follow updates compatible strips. strip_samples compensates gain while writing. Commit automation on playback_stopped. Touch returns after one frame.
- VoiceOver arms, counts down, runs pre-roll and records. MicRecorder drains mono/stereo QAudioSource into WAV via readyRead, polls state and errors every 30 ms and drains again before stop. This avoids PyQt6 6.12 enum signal problems. _WaveRecorder provides a QMediaCaptureSession fallback when input format or delivery fails. raw_voice retains Dialogue without an automatic 80 Hz high-pass. User-selected filters still apply.
- Punching into an existing same-track recording replaces it with a take stack. Session.set_take protects the next clip. note_duration estimates latency as the minimum elapsed time minus written PCM duration during the first two seconds. vo_latency = −1 selects Auto. Place at start_t + last_latency and match prior takes within last_latency + 0.1 s. Legacy mocks without latency apply no shift.

## Project, media and delivery

ProjectPanel supports List, Icon and Freeform. Keys are paths or sub:, seq: and syn: IDs. COLUMNS preserves stored indices and SHOWN controls display order. _BadgeDelegate draws badges. Delete and Shift+Delete route to remove_selected. Always confirm sequence deletion.

Project.bins stores flat paths such as Footage/B-Roll. normalize_bins fills missing parents. Invalid item bins resolve to root. Use bin_parent, bin_leaf, bin_join and bin_within. Session._rebin must update descendants, item paths, Freeform keys and groups. MainWindow.open_bin_panel shares Session across views. Assets prioritizes viewport thumbnails with two outstanding requests.

- Session.check_offline runs every two seconds and on activation. offlineChanged updates placeholders. LinkMediaDialog.find_by_name searches up to 40,000 files breadth-first. Restore uses _relinks and _removed. Replace Footage (Ctrl+H) also handles online media. _replace_path updates all sequences and subclips, clamps ranges to the new duration and clears stale proxy and poster data. Keep media types compatible.
- synthetic.py supplies TYPES, make_item, bars_image, leader_image, audio_path and lavfi. Session adds, updates and places Project.synthetics via Clip.syn_ref. MainWindow._text_track finds a track with enough free time. New text refers to a reusable Graphic. parse_srt accepts minutes and fractional seconds and strips tags. decode_srt requires a BOM for UTF-16. make_srt removes empty caption lines.
- ExportDialog owns Source/Output, crop preview, sections and export/presets in QSettings. export_settings.py implements compose, render_size, Fit/Fill/Stretch, effects and LUTs. _sync_match updates locked controls from _size and _fps without overwriting custom values or triggering feedback. Save matched preset values as null so they follow the sequence.
- ExportJob snapshots settings and project. _can_retry is limited to single-pass Auto H.264/HEVC 8-bit yuv420p. Preserve attempts and timings. encode_command uses one libx264 thread through 320×240 by area to avoid inconsistent restart bitstreams. Larger rasters retain multiple threads.

### Implementation index

The first column links to the regression case for each change. External references describe the relevant editing behavior.

| Test | Implementation contract |
|---|---|
| [P-16](tests/manual/p16_test.py) | Match Frame resolves targeted video from the top down before other candidates. |
| [P-17](tests/manual/p17_test.py) | Session.duplicate_sequences uses seq_data for active and packed content. |
| [P-19](tests/manual/p19_test.py) | ExportQueue.enqueue serializes ExportJob and export QC. |
| [P-20](tests/manual/p20_test.py) | MainWindow.project_manager opens ProjectManager to select sequences and collect dependencies. |
| [P-23A](tests/manual/p23a_test.py) | MainWindow.trim temporarily replaces Program with a two-frame TrimMonitor. |
| [P-23B](tests/manual/p23b_test.py) | TrimMonitor.start_dynamic, advance and stop_dynamic coordinate the clock and edit point. |
| [P-24](tests/manual/p24_test.py) | FrameClock converts DF/NDF labels and sequence start offsets. |
| [P-25](tests/manual/p25_test.py) | preview.spans partitions layers and transitions at visible_span boundaries. |
| [P-26](tests/manual/p26_test.py) | ProjectPanel shares Session for bin tabs, searches and bulk operations. |
| [P-27](tests/manual/p27_test.py) | MediaInfo.markers uses source seconds. Clip.marker_time inverts src_time. |
| [P-28](tests/manual/p28_test.py) | Session._pair_nest creates audio with seq_ref. split_audio prevents double mixing. |
| [P-29](tests/manual/p29_test.py) | ProgramView.fx_handles maps layer coordinates into the view. tracking.similarity estimates transforms. |
| [P-30](tests/manual/p30_test.py) | save_as_workspace persists settings and _recover_docks checks screen placement. |
| [P-31](tests/manual/p31_test.py) | clip_tools.merge records multicam in seq_meta for Session.place_sequence. |
| [P-32](tests/manual/p32_test.py) | delivery.preflight scans dependencies recursively through PreflightScan. |
| [P-33](tests/manual/p33_test.py) | ExportDialog separates immediate modal EncodingDialog work from queueing. |
| [P-34](tests/manual/p34_test.py) | PanelChrome._overflow places DockTabOverflow in the space reserved by the stylesheet. |
| [P-35](tests/manual/p35_test.py) | jkl.JKL.press handles non-repeating actions. Route editing shortcuts by panel focus. |
| [P-36](tests/manual/p36_test.py) | ProgramMonitor.quality and paused_quality select independent playback and still resolutions. |
| [P-37](tests/manual/p37_test.py) | Session.paste uses track-kind mapping for overwrite and insert, following the [2021 convention](https://kb.plu.edu/100575). |
| [P-38](tests/manual/p38_test.py) | Session._shift_keys preserves subframe times and spatial handles through trims. [Adobe](https://helpx.adobe.com/premiere/desktop/add-video-effects/control-effects-and-transitions-using-keyframes/edit-keyframes-graphs.html) |
| [P-39](tests/manual/p39_test.py) | AudioReview rejects changed projects. AudioAnalysis uses FFmpeg and correlation on a snapshot. Inspect secondary peaks beyond 20 ms. [Adobe](https://helpx.adobe.com/premiere/desktop/add-audio-effects/basic-audio-editing/synchronize-clips-in-the-timeline-panel.html) |
| [P-40](tests/manual/p40_test.py) | Clip.camera_id references the video track. Legacy nests use camera. multicam.display_order reads camera_layout. [Adobe Edit Cameras](https://helpx.adobe.com/premiere/desktop/edit-projects/set-up-multi-camera-sequences-for-editing/change-the-order-of-cameras-in-source-and-program-monitors.html) |
| [P-41](tests/manual/p41_test.py) | ClipMixer follows the current clip and commits written gain when transport stops. [Adobe](https://helpx.adobe.com/premiere/desktop/add-audio-effects/apply-audio-effects/set-automation-modes-for-audio-clip-mixer.html) |
| [P-42](tests/manual/p42_test.py) | routing.returns rejects cycles. routes shares pre/post matrices across FFmpeg and LiveMix. followed_angles derives audio from video when enabled. [Adobe](https://helpx.adobe.com/ca/premiere/desktop/edit-projects/set-up-multi-camera-sequences-for-editing/create-a-multi-camera-source-sequence.html) |
| [P-43](tests/manual/p43_test.py) | graphics.parts shares draw and hit geometry. Layer keys use `layer:<id>:<field>`. LayerStack retains parent groups. [Responsive Graphics](https://helpx.adobe.com/uk/premiere/desktop/add-text-images/insert-images-and-graphics/create-responsive-graphics.html) |
| [P-44](tests/manual/p44_test.py) | Track.caption_style and Clip.caption_overrides resolve cue formatting. transcript_stale compares sources. [Track Style](https://helpx.adobe.com/premiere/desktop/add-text-images/insert-captions/create-styles-for-captions.html) |
| [P-45](tests/manual/p45_test.py) | selective_grade samples HSV from one input with 709 luma. Hue vs Luma changes V. SelectiveCurve wraps hue. ScopesPanel receives last_frame even when hidden. [Adobe](https://helpx.adobe.com/premiere/desktop/correct-color/adjust-and-grade-color/correct-color-using-hue-and-saturation-curves.html) |
| [P-46](tests/manual/p46_test.py) | media_links verifies paired replacements before _replace_path. Assets.changed_sources checks size and mtime_ns and rejects stale workers. |
| [P-47](tests/manual/p47_test.py) | curve_lut groups dependent controls via visible_if and retains hidden Intensity keys. |
| [P-48](tests/manual/p48_test.py) | packaging.source_plan merges gaps up to 0.5 s after handles. split_ranges precedes In subtraction. Preserve originals for nests, multicam, retiming, FX, subclips and markers. |
| [P-49](tests/manual/p49_test.py) | edl.build uses eight-character reels, exclusive source/record Out, DF/NDF and two-line dissolves. EdlDialog rejects unsupported nests, retiming and transitions. |
| [P-50](tests/manual/p50_test.py) | The v2 relocation fixture compares 19 pre-encode frames, decoded waveforms and six QC results. |
| [P-51](tests/manual/p51_test.py) | video_format reads FFprobe, deinterlaces via bwdif and preserves field, SAR, matrix and range in software H.264. Optional sdr709 bypasses proxies. |
| [P-52](tests/manual/p52_test.py) | surround.mix assembles FL FR FC LFE BL BR as three stereo pairs. Native input requires that order on the first stream. Apply effects, ducking and pan per pair. |
| [P-53](tests/manual/p53_test.py) | lut_refs.references includes disabled Lumetri and curve_lut assets when packaging. Refresh both table and fingerprint caches before reevaluation. |
| [P-54](tests/manual/p54_test.py) | folder_links.Scan ranks folder suffixes and leaves duplicate names undecided. Recheck source, proxy, destination and project before apply_links. |
| [P-55](tests/manual/p55_test.py) | recovery.Writer stores snapshots outside the package keyed by absolute path or unsaved UUID. Rotate only matching auto_save_id after success. |
| [P-56](tests/manual/p56_test.py) | packaging.collect writes project.path and SHA-256 into manifest v2. verify distinguishes project changes from media, font and manifest faults. |
| [P-57](tests/manual/p57_test.py) | ASTROCUT_MOTION_BENCH=1 measures 60 s of CvReader.frame_at and offscreen repaint in motion.json. Child memory and A/V sync are outside this measurement. |
| [P-58](tests/manual/p58_test.py) | PreviewJob(full=True) writes opaque BGRA PNGs to export_frames. export_previews.Reader verifies signature, settings, sources and checksum and reports fallback reasons. |
| [P-59](tests/manual/p59_test.py) | replacement.replace requires progressive 1× video with matching fps. Clip.unrendered retains source, offset and Lumetri. Protect originals when packaging. |
| [P-60](tests/manual/p60_test.py) | PanelKeys installs a filter only for panel_shortcuts. Keep Application scope independent. |
| [P-61](tests/manual/p61_test.py) | scene_review.Scan suppresses one-frame flashes. Recheck source, range and sequence before apply_scenes. Use razor and make_subclip without intermediate commits. |
| [P-62](tests/manual/p62_test.py) | LayerTree derives groups from parents. graphic_groups stores inherited visibility and locks. Collapse is local. Alt selects a child. Deep-copy with fresh IDs. |
| [P-63](tests/manual/p63_test.py) | track_matte multiplies premultiplied BGRA after Motion/Opacity and before blend. A hidden or empty matte contributes zero before Reverse. |
| [P-64](tests/manual/p64_test.py) | transcript.sources records track, source clock and nest digest. Reconcile word midpoints before History.push, favor audio and flag ambiguous changes for review. |
| [P-65](tests/manual/p65_test.py) | Stereo Audition defaults to audible pitch-preserved shuttle and silent scrub. Respect saved preferences. |
| [P-66](tests/manual/p66_test.py) | Draw Mask targets Opacity or supported effects via mask_target. Track Object supports single-frame steps, Both and Protect. |
| [P-67](tests/manual/p67_test.py) | queue_store writes queue.json atomically under LocalAppData/AstroCut or beside the test INI. Pause preserves pending jobs. Review interrupted jobs on reopen. |
| [P-68](tests/manual/p68_test.py) | PipeReader floors seek timestamps. The acceptance test verifies decoded frame IDs and camera switches. |
| [P-69](tests/manual/p69_test.py) | duplicate_sequences remaps clip and track IDs in signatures while retaining stale state and seq_ref. Block transfers that would lose matte mapping. |
| [P-70](tests/manual/p70_test.py) | recovery.atomic uses NamedTemporaryFile and fsync. Session.saved_revision holds SHA-256. Project.save rechecks expected before replace without an interprocess lock. |
| [P-71](tests/manual/p71_test.py) | queue_store.dependencies traverses nests, LUTs and overlays. SourceScan hashes in the background. Recheck before encode, confirm v1 jobs and back up corrupt records. |
| [P-72](tests/manual/p72_test.py) | cadence.scan sorts packet PTS into presentation order with one-tick tolerance. Properties scans on demand and caches by file signature. |
| [P-73](tests/manual/p73_test.py) | cfr.convert handles a shared progressive 1× source with at most one mono/stereo stream. Output MOV uses H.264, PCM16, rational fps and PTS-aligned audio. |
| [P-74](tests/manual/p74_test.py) | Use Proxies defaults off. review_sources validates the tree including PAR at review and run. review_paths changes video only and excludes seek proxies. |
| [P-75](tests/manual/p75_test.py) | through.index records frame boundaries per path on changes. Paint reads cached intervals. Navigation uses source frames. |
| [P-76](tests/manual/p76_test.py) | avsync tracks relative origin for forward pairs. See the separate unlink display rules above. |
| [P-77](tests/manual/p77_test.py) | flatten.plan duplicates without an intermediate commit. Resolve one source covering the full angle range by ID, preserve angle_name and retain complex nests. |
| [P-78](tests/manual/p78_test.py) | caption_track controls burn-in. caption_files stores ID and suffix pairs. caption_plan validates before writing. Hidden tracks require explicit choice. |
| [P-79](tests/manual/p79_test.py) | CaptionCheck reads before empty-cue filtering, clips by In/Out and counts with QTextBoundaryFinder. Project.caption_limits applies across sequences. Review before repair. |
| [P-80](tests/manual/p80_test.py) | Reference Track uses IDs. Keep the source QImage alive until the overlay copy completes. FramePlan obtains original source_labels through Renderer.source_time and resolves visible nested video. |
| [P-81](tests/manual/p81_test.py) | MatchDialog renders a full-resolution snapshot without top-level captions. Filter alpha and extreme brightness before region_grade combines channel percentiles and neutrals. |
| [P-82](tests/manual/p82_test.py) | Measurement uses a 48 kHz stereo or 5.1 snapshot without normalization. LoudnessDialog groups EBU R128 violations at 100 ms intervals. |
| [P-83](tests/manual/p83_test.py) | FullCheck serializes FFmpeg decode, FFprobe counts, SRT comparison and SHA-256 checks against the snapshot and previous result. Keep verify_runs. |
| [P-84](tests/manual/p84_test.py) | Synthetic A–D cover reversed matte recovery, VFR with 0.25 s origin converted to CFR, flattened master/proxy IDs, portrait relocation and routing. |

## Window, shortcuts and common failure modes

- MainWindow._dock and update_panel_titles keep Project and Timeline titles in sync with the active document and sequence. shortcuts.Registry uses stable menu paths and saves changed bindings only. monitor_controls shares Timecode and Scrubber between Source and Program. Transport.arrange selects by priority then restores the user's order. ProgramView handles rotation, Comparison, masks, Pen and sampling.
- mp4_xmp.mp4_start_timecode reads UUID XMP or XMP_ in moov/udta within 256 boxes and 256 KiB. probe stores a fallback when tags are absent. Only Source uses source_clock with use_xmp=True. Keep EDL, synchronization and export clocks independent. Do not rescan on project load.
- PanelChrome paints mouse-transparent borders and attaches menus to active tabs. Check tab geometry against the dock because restoreState can retain obsolete QTabBar instances. _finish_workspace waits for layout before adjusting the bottom row. Save version 1 state under `layouts/<workspace>` separately from .hcproj. Temporary maximize must preserve the saved layout.
- Quote PNG paths inside QSS url() because TEMP can contain # or braces and break subsequent rules. Use ElideNone and scrolling only on dock tabs. Avoid copying another widget's width into setFixedWidth. Use a zero minimum and setMaximumWidth to prevent growth across workspace switches.
- Exceptions in paintEvent can abort the process. Move replaced widgets into _trash and call deleteLater. Detaching the sender inside its own signal can crash. Defer menus with QTimer.singleShot(0, …). Guard setIcon and _refresh_icon with _building because itemChanged can add empty history and stop playback. Defer _on_sequences during _in_item_change.
- KeyLanes must accept ShortcutOverride for Delete to protect the clip. Hidden panels still receive signals. EssentialSound refreshes at showEvent. [Keyframe graph reference](https://helpx.adobe.com/premiere/desktop/add-video-effects/control-effects-and-transitions-using-keyframes/edit-keyframes-graphs.html).
- render.image_view shares QImage memory. Copy before releasing the owner. FramePlan.picture keeps self._keep = img for the plain path. Paint onto owned QImage storage before copying back to NumPy. Otherwise cv2.cvtColor may read invalid memory.
- Windows OpenCV readers hold file locks. close_idle normally retires them after 10 s. Close before moving media. cv_path uses short names where possible. Use imencode and tofile for Unicode paths.
- Use atrim inside lavfi sources. Input -ss can shift 1,024 samples. Avoid apad after amix on FFmpeg 9.1 when a source branches through adelay. Explicit pan=stereo prevents a default 3 dB mono loss. Synthetic sine amplitude is 1/8.

## Known limits

Time Remapping changes video only. Legacy nests can lack separate audio clips. Reduce Reverb uses expansion. Submix support includes a limited stereo return. Color Match is approximate. Warp Stabilizer corrects translation, rotation and scale without rolling-shutter compensation. Occlusion can break tracking. Export lacks SDR Conform, Time Tuner and Publish. Use Previews depends on P-58 validation. Maximum Depth is disabled. Two-pass VBR requires Software Encoding.
