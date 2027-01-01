# AstroCut test guide

[Development setup](docs/development.md) · [Handoff](HANDOFF.md) · [Technical map](TECHNICAL_MAP.md) · [Measured results](docs/feature-matrix.md)

## Windows signing

Run `./tests/windows_signing.ps1 -ReleaseFolder 'C:\Build\AstroCut-1.6.0-Windows-x64'` in PowerShell on an extracted portable folder. It checks rejection of missing or conflicting configuration and a missing certificate, then counts the Authenticode report entries. No private key or signing service is used. A real provider test requires a signed build, timestamp and publisher verification for the installer, extracted EXE and native modules, plus a downloaded installation test on a machine with enforcement enabled.

## Windows offline Setup

Run `powershell.exe -NoProfile -File tests/windows_setup.ps1 -Exe C:\Build\AstroCut-1.5.0-Setup-x64.exe -Scratch C:\Tests\NewFolder` with an unused scratch folder. The test loads the compiled form without showing it, closes before installation, checks invalid and existing destinations, exercises both sides of the space threshold, interrupts extraction and installs into a Unicode directory. It hashes all installed files against the embedded ZIP and rejects a second installation over the first. It leaves this test installation in scratch. Desktop shortcut and live launch are separate interactive checks.

## Linux font coverage

[linux_fonts.py](tests/linux_fonts.py) disables system font discovery and checks the Home window and Qt glyph runs for Vietnamese, Latin, common symbols, Japanese, Chinese and Korean. The Linux workflow runs it offscreen and under Xvfb on Ubuntu, then tests the same extracted archive in distro containers using [test-linux-distro.sh](scripts/test-linux-distro.sh).

## Linux OpenGL compositor

[linux_composite.py](tests/linux_composite.py) runs from the extracted archive on Ubuntu with Mesa llvmpipe explicitly enabled for that test process. It checks eight blend modes against Qt, adjustment layers, tone effects, Gaussian Blur, rejected settings, the Auto timing comparison, worker termination and an H.264 export decoded with FFmpeg. Run the archive build with a physical EGL device and omit the test-only software overrides to assess device quality. Software GL timing is unsuitable for hardware speed claims.

## Linux hardware video checks

The Linux workflow runs [linux_gpu.py](tests/linux_gpu.py) against the extracted app after e2e. It compares 30 CPU frames with hardware disabled and with a deliberately invalid VA-API device, checks that the failed device stays disabled for the stream and verifies Auto recovery to a 30-frame H.264 file with AAC. Explicit failures must leave no published file. The dialog test simulates distinct H.264 and HEVC capabilities. A runner with hardware additionally checks H.264 playback against the CPU pictures and exports with each detected encoder.

For real-device acceptance, record the driver, FFmpeg version and GPU. Use the same project, viewport and resolution for both runs. Compare time to first frame, dropped frames and elapsed export time with hardware off and on. Verify Playback Diagnostics during playback, check the chosen encoder, then inspect cuts, color, motion and audio sync. Test a second export after changing codec. Record failures and fallback separately from successful hardware runs.

## Linux archive

The Linux desktop workflow runs `bash scripts/build-linux.sh` on Ubuntu 24.04 x86-64 with uv, FFmpeg, Xvfb and eSpeak NG. Use a fresh checkout. The job checks the extracted archive for external symlinks and uses an isolated INI. It exercises vo_cleanup_test and e2e with the CPU runner, verifies a 90-frame H.264 export with AAC, then uses [linux_desktop.py](tests/linux_desktop.py) for Home, project reopen, VO dialog, voice detection and a Vietnamese transcription smoke test with Whisper tiny. It also starts the actual launcher. These are separate checks from the Windows suite. No physical microphone is opened.

## Run safely

From Git Bash at the repository root, run one of these commands with a fresh scratch directory per run.

```bash
bash tests/manual/run_all.sh "$(mktemp -d)" frame_seek_test k1_test o3_test
bash tests/manual/run_all.sh "$(mktemp -d)"
```

The [runner](tests/manual/run_all.sh) uses the virtual environment's Python in unbuffered UTF-8 mode and creates sample.mp4 if absent (8 s, 1280×720 at 30 fps, testsrc2 and 330 Hz sine). The current suite contains 185 scripts (182 in 1.1.2) and can take over ten minutes. Keep the source unchanged until it finishes and inspect results before committing.

- **Protect user settings.** The [CPU runner](tests/cpu_runner.py) checks that ASTROCUT_SETTINGS points inside the scratch directory (out/t.ini) before initializing settings. Git Bash must preserve the reg.exe /s argument. A failed registry read or missing header means REG_QUERY_FAILED. Two identical errors cannot prove isolation.
- **Require a clean result.** Inspect each `out/run_<name>.log` and the summary. Require exit 0, the final `FAILS: 0` or `OK` marker, zero failed scripts and REG_SAME for HKCU\Software\AstroCut. Stop and investigate REG_CHANGED. A paintEvent exception can abort PyQt with 127 before any text appears. e2e.py uses exit status only. The runner supplies out as the second argument for home_test.py.
- **Keep devices isolated.** Since P-85 all regression runs go through the wrapper. Require CPU_RUNNER and no DEVICE_BLOCKED. The wrapper substitutes Qt endpoints before editor import, isolates capture and encoding and suppresses Explorer. P-34 also routes children through it. Only FFmpeg N_THREADS values 1–16 are allowed as extra thread settings. O5 and T6 cover options, simulated HEVC policy and CPU comparisons. Physical hardware requires separate validation.
- **Never include mic_test.py in automated runs.** It opens a physical microphone and requires specific permission. The historical check passed on 2026-12-17. Use fake recorders for voice-over. shot.py is a screenshot utility.

## Write a test

Follow [o3](tests/manual/o3_test.py) and [o4](tests/manual/o4_test.py). Add the script stem to ALL. Accept app_dir and scratch_dir, print PASS or FAIL per case, then `FAILS: <count>` and `sys.exit(1 if fails else 0)`.

1. Before importing editor, set ASTROCUT_SETTINGS to a private INI under scratch/out, QT_QPA_PLATFORM to offscreen and QT_QPA_FONTDIR to `C:\Windows\Fonts`. Without isolation QSettings can erase the user's recent projects.
2. Prevent modal waits. Set `s.dirty = False` before closing a populated window. Stub `QMenu.exec = lambda self, *a: None` and inspect _last_menu. Use _dialog_hook, _link_hook, values= for new_synthetic or disconnect signals such as pp.importRequested.
3. Exercise paint with show and processEvents or grab. processEvents alone does not flush deleteLater. Send Drop events directly for QDrag.
4. On Windows use `cv2.imencode(...)[1].tofile(path)` for Unicode writes, os.path.normpath for relink comparisons and `w.renderer.close_idle(-1)` before moving or deleting media.

## Find the relevant tests

### Direct GPU export on Windows

Run [gpu_export_hardware](tests/gpu_export_hardware.py) with the project Python, a fresh directory and qsv, nvenc or amf outside run_all. Keep temporary INI, offscreen Qt and registry safeguards. Require OK, exit 0 and REG_SAME. Verify direct VBR H.264 with A to B to A cuts and B-frames on QSV, HEVC, 30000/1001 video-only CBR, Main10 SDR effects, PQ and HLG color metadata and pixel checks, cancellation preserving an existing file, and standard retry on a gap. Check 30 direct P010 and 15 FP16 frames across overlay boundaries, both fractional interpolation modes with a Unicode title, and neutral ramps against independent code values. The CPU gpu_preview_test covers the planner, modes, overrides, presets, mux arguments, DXGI pressure hysteresis and normalized curves.

For Program color, run [gpu_monitor_hardware](tests/gpu_monitor_hardware.py) in the same isolated hardware environment with a fresh directory. Verify SDR Main10, PQ and HLG gradients, SDR references, simulated scRGB values, priming and signal changes. On a real HDR desktop separately check moving Program between displays, HDR on/off, and the output reported in Playback Diagnostics. Simulated scRGB does not validate the physical display.

Use the portable EXE with --benchmark-preview PROJECT.hcproj NEW_DIRECTORY native 240 or replace native with fit. Use offscreen Qt and a fresh temporary INI as below. Use 2 to 1800 frames within the sequence. Fit limits the long edge to 960. Native uses sequence size within the 4K budget. This runs the Program GPU path with a hidden HWND and no audio or pacing. A GPU drain follows the first and last pictures. Report first_ms separately, fps including first, steady_fps excluding first, per-submit percentiles and local memory at the end. Do not infer visible refresh rate or audio sync from submission times.

For the 1.4.0 acceptance test use a separate working directory per invocation. Follow the isolated settings and registry checks above. Exercise New Sequence > 2K and both H.264 and HEVC preset lists. Save and reload 2560 × 1440 and 2048 × 1080 projects. Verify 240 preview frames at 30 fps, then probe each output for the requested dimensions, codec, duration and an encoded hardware attempt. On a UHD sequence with Full playback, qhd must fit 2560 × 1440 and dci must fit 1920 × 1080. On 4096 × 2160 the latter must yield 2048 × 1080. Also test portrait bounds, smaller media and legacy settings.

Run --benchmark-preview PROJECT.hcproj NEW_DIRECTORY native 54000 live and then adaptive 54000 live on a separate 4K30 run. The new qhd and dci options also work unpaced. Keep AC and the same endpoint. For the many-file variant use 90 AVC, 90 HEVC PQ and 60 HEVC HLG separate paths, cycling each set over the existing 30-minute pattern. Record the number of distinct source contents separately. Check decoder_rebinds, decoder_opens, evictions, power_changes, size_changes, resizes, peak local bytes, gap distribution, total presents plus skipped frames and per-second audio levels. Measure a real linked project separately without saving. Never infer physical display timing from a hidden Present.

For adaptive load use a 60 fps sequence with two overlapping 30 fps inputs (PQ and SDR), a title and live audio for 32 seconds. Compare 1920 scheduled frames at native and adaptive. Check that resize keeps device and decoder identity and that retries after an unsuccessful raise become less frequent. gpu_monitor_hardware checks real decoder reuse across two different pictures, incompatible inputs, HLG output parity, size changes and simulated power events. Check a real unplug and reconnect separately when available. For NVIDIA verify the adapter string and actual D3D11 hardware encode attempt with h264_nvenc. Do not count a software retry.

For the 1.3.9 4K test use AC power throughout and record any changes separately. Compare decoder_slices against the same source and driver (17 vs 20 on Iris Xe for the fixtures). Check direct_sdr and direct_hdr only when the input and desktop qualify. Inspect the first composite at frame 180. prime_call_ms is time spent scheduling the render client on the UI thread. endpoint_ms measures the worker, which overlaps other initialization. Do not add the two to ready_s. Check both first_primed_ms and audio_start_ms. Count all gaps including startup and keep interrupted or mixed-power runs labeled. For additional hardware verify the actual adapter in result.json, run with Windows HDR disabled and enabled, check modes and inspect a real panel separately. The standalone monitor suite tests direct SDR, FP16 output equivalence and simulated pressure recovery. p89_test covers idle audio ownership and both expiry races.

For real-time LiveMix use --benchmark-preview PROJECT.hcproj NEW_DIRECTORY native 54000 live on a 30-minute 2160p30 sequence. Use a fresh INI, offscreen Qt, an awake Windows session, no competing test jobs and a supported live mix. Check audio_path for WASAPI or Qt sink. The benchmark primes the render endpoint and generates stems before starting the clock. It mutes its own output only. Check ready_s (includes endpoint_ms), first_primed_ms, audio_start_ms and corrections separately. Verify frames + dropped = 54000 and, for shared playback, presents = frames = sum of modes. Inspect decoder_opens, evictions, warm_errors, direct_hdr, output_changes and DXGI budget and usage. Keep interrupted runs separate. A system sleep invalidates the continuous test.

For the synthetic 30-minute test use a 30 s cycle of ten 3 s base clips (SDR, PQ, PQ, PQ, PQ, HLG, SDR, SDR, SDR, PQ), repeated 60 times. Start all except the first at source time 0.5 s. Use a 0.4 s cross dissolve into the seventh clip, and add Lumetri, an SDR inset and text to clips 3, 4 and 8. Include a stereo 48 kHz 16-bit track with a peak of 20000 every tenth second starting at zero, otherwise 13000, at sample zero of each second. Check all 1800 [peak, offset] entries in levels.json against [amplitude / 32768, 0]. This verifies the pre-mute mix. Compare the render cursor minus padding against picture time separately. Neither measurement verifies loudspeaker timing.

In gpu_monitor_hardware, exercise the native stack as well as separate devices. Require a single device across layers, unchanged swap chain during SDR/PQ/HLG edits and seeks, and fused SDR readback within two byte codes of the FP16 reference. Run gpu_hardware and gpu_export_hardware separately.

For timed A/V tests append av, for example --benchmark-preview PROJECT.hcproj NEW_DIRECTORY native 18000 av on a 600 s 30 fps sequence. Use the same isolated INI and offscreen settings. Supply generated audio, stereo output and a working playback endpoint. This mode allows up to 1,800 seconds. It renders a WAV using the sequence mixer, primes the GPU in parallel, mutes its own Qt output and anchors the video clock to the first advancing player timestamp. Confirm the expected duration, audio markers and presented plus dropped count. samples.jsonl records picture submits about once a second and gaps over 66 ms. Percentile arrays are p50/p95/p99/max. Compare memory at equivalent positions across cycles. The Qt position is a coarse clock sample. Neither acoustic sync nor physical monitor refresh is measured. Run timing checks away from concurrent encodes.

In gpu_monitor_hardware, compare the compact inset and conventional full-size result including repeated frames, seeking, fractional position, clipping and a graphic. Check that the converted base was invalidated and that the repeated frame has identical pixels.

For EXE export tests use the portable binary with --benchmark-export PROJECT.hcproj NEW_DIRECTORY auto h264_qsv. Requires QT_QPA_PLATFORM=offscreen and an isolated ASTROCUT_SETTINGS ending in .ini. Use generated media, a matching encoder and a sequence up to 1,800 seconds. The runner exports the whole sequence through ExportJob with audio and VBR 10/12 Mbps. For HEVC use hevc_qsv followed by sdr, main10, pq or hlg. On other hardware substitute an available encoder and use on to explicitly attempt D3D11. Check fp16_frames, direct_p010, direct_nv12, flow_layers, blend_layers, vector_rasters and decoder_evictions. The interpolation counters count layer instances, not output frames. Check separate linear opacity and HDR-to-SDR ramps, decoded tags, clean P010 cuts and a uniform pan with known midpoint. For long runs check every timestamp and known audio markers. Inspect result.json for pipeline D3D11, decoder counts and total job duration. samples.jsonl records process working set, private bytes and DXGI process memory every five timeline seconds and on the last picture. Integrated GPU memory may share RAM. These figures exclude child processes.

The 600-second acceptance fixture repeats an eight-second, 480-frame edit 75 times with three base sources, overlaid transitions, sampled remapping, selective curves and path masks. Two 48 kHz tracks mix voice and a 30 ms chirp at the half-second of every second. Check every decoded timestamp against i/60 and each visible binary ID against i modulo 480. Use the median of multiple luma rows across each stripe because a transition crosses one central scanline. Compare all 600 audio peaks by correlation with the source pulse. Compare short jobs separately with four pairs in alternating order. Include slow results. Never infer pure shader time from wall time at a GPU call.

For the 1.3.2 portable build, extract the entire directory. Check that Program > Enable Proxies displays a visibly marked proxy both paused and playing. Toggle back to the clean master. verify_retime checks 65 frames with a different proxy rate, sampled speed ramp and landscape source in a portrait sequence. verify_layers compares path and blur coverage to the CPU. verify_effects exercises all five selective curves separately and together. The CPU planner tests include missing codec metadata and limits at six and seven streams.

For visible FPS, alternate matched pairs with fresh settings. Keep immediate Play separate from a 1.5 second wait. Count increasing frame IDs over the first six seconds of motion and reject isolated misreads followed by a lower valid ID. Keep slow runs. Measure the GPU work separately from the desktop capture.

p143 covers the Text Inspector, title editing, style changes, held source text and reopening. Also check the color swatch and eyedropper, the three stroke positions, a second shadow, and Mask with Text over a shape inside one graphic.

[gpu_preview_test](tests/manual/gpu_preview_test.py) covers Auto, On, Off, stale probe results, native color parity, Program routing, masks, timing, device failure, immediate CPU handoff, live modeless diagnostics, re-entry, bounded retry and cleanup with a fake stream. For physical Windows GPU validation separately run .venv/Scripts/python.exe tests/gpu_hardware.py FRESH_SCRATCH outside the CPU runner. This uses a hidden HWND with generated fixtures, performs verification readbacks separately from timing, and needs working D3D11VA. It also calls tests/gpu_layers.py to compare one to four layers against CPU blur, mask and compositing oracles. It checks Lumetri against the same decoded pixels, Motion and Cross Dissolve against Renderer, and all four GPU scope arrays against CPU counts on the reduced image. p41 compares direct stereo PCM with FFmpeg and rejects trimmed or gain-adjusted clips. verify_transitions checks four phases of every video transition against Qt and CPU compositing, including nondefault settings. verify_waveforms checks four zoom levels, changed volume and source identity, and times redraw only after a cache hit. verify_scrub_grade checks D3D11 grade output and exact master rendering on release. p130 drives a second seek and a burst of moves during a blocked decode. The CPU test checks load-time priming, idle timers, partial handoff, lookahead, cancellation, parked slot reclamation, surface retention, expiry and source invalidation with fake streams and futures. For startup comparisons alternate four pairs, report immediate Play separately from a settled timeline and measure both cut frames and intervening frames. Include stale sources and rapid stops. Check the registry before and after as for the suite. A is the synchronous Renderer reference and B uses direct DXGI. These timings do not measure screen refresh or interactive playback. The hardware checks include graphics order, caption replacement, PNG alpha, texture reuse, external LUT intensity and vignette. verify_effects compares 13 blend modes over all byte pairs at partial opacity, video alpha/luma keys in both directions, a hidden source, a transformed PNG key, HSL correction and mask display, and separate adjustment opacity for grade and FX. For the EXE check, put HSL on an adjustment above the edit, key a Screen layer with an inverted PNG luma track and set a title to Soft Light. Count increasing visible IDs from the same marked timeline on both builds. gpu_preview_test and p89 cover routing, resource limits and simulated audio output failure.

For an interactive A/V check, alternate four pairs of fresh EXE launches with separate scratch INIs and identical 1080p60 media. Include four overlapping videos, a base cut, animated title, PNG, changing captions, a cube and vignette, speech and a separate stereo cue track. Enable hardware decode and GPU preview on both. From Space, record desktop presentation timestamps for advancing frame IDs via DXGI and detect the eight scheduled cues on output loopback using the same performance counter. Keep every run, report startup separately, and flag skipped target IDs. A positive offset means the cue followed the picture. This measures digital output. For sustained testing, play a 608 s edit continuously with an eight-second repeating counter, 75 source changes, one cue per second and occasional speech. For obscured windows use Windows Graphics Capture for the EXE window only, activate the Program Play button, and keep that method constant across both arms. Count strictly advancing IDs after unwrapping cycles. Compare the median audio-minus-video times of the first and last 60 s and report absolute p95, exact target count and interpolated results separately. Compare identical builds in single-file and folder layouts with separate cold cache directories. Physical lip sync and other audio formats require separate verification.

To reproduce a timeline hover stall, fit the same 599-clip edit to the viewport. Compare four alternating EXE pairs with a fresh settings directory per process. During the first 24 seconds send 16 groups of 15 mouse moves across V1 cuts, 32 ms apart with 1.5 s between group starts. Verify all 240 messages reached the test window queue. Measure gaps between strictly increasing visible IDs. Report the per-run p95, largest gap, counts above 50.1 ms and counts at least 100 ms, FPS and first motion separately. Also run a full 608 seconds without pointer input. Do not assign the cause of an untraced historical gap solely from a matching duration.

For an explicitly requested visible Windows EXE comparison, use isolated INIs, a synthetic 60 fps timeline with unique frame IDs readable on the Program surface and no audio, and the Windows Qt platform. Alternate four fresh process pairs for immediate Play and another four for Play after 650 ms. Read the ID strip from the desktop output with DXGI Desktop Duplication. Use LastPresentTime to measure from Space to the first higher ID and count only increasing IDs per elapsed second between the first and last. Check stale IDs separately, including returns to frame zero. Record merged desktop updates and compare maximum gaps within 12 frames of each cut. Keep process launch, Play, observed FPS and hidden submission timing separate.

[tone_stack_test](tests/manual/tone_stack_test.py) checks exact BGRA bytes, stride, masks, keyframes and concurrent preview workers.

Names link to executable assertions and fixtures. Use the filename stem including _test when invoking the runner.

| Script | Coverage |
|---|---|
| [frame_seek](tests/manual/frame_seek_test.py) | Ruler clicks, drags and Shift at fractional and integer frame rates |
| [interact](tests/manual/interact.py), [e2e](tests/manual/e2e.py), [home_test](tests/manual/home_test.py) | Full UI, import and Home |
| [u1](tests/manual/u1_test.py) | Workspace minimum width and monitors |
| [n5](tests/manual/n5_test.py) | Shift+1–7, tab menu, focus border and maximize |
| [n6](tests/manual/n6_test.py) | Shortcut inventory, alternate bindings and conflicts |
| [ui5](tests/manual/ui5_test.py) | Nested bins and legacy projects |
| [ui2](tests/manual/ui2_test.py), [ui3](tests/manual/ui3_test.py), [ui4](tests/manual/ui4_test.py) | Project drop, panel sizing and UI basics |
| [p2](tests/manual/p2_test.py) | Patching, targeting, sync lock, Lift and Extract |
| [m1](tests/manual/m1_test.py), [m2](tests/manual/m2_test.py), [m3](tests/manual/m3_test.py) | Video/audio-only drags and timeline zoom |
| [n3](tests/manual/n3_test.py) | Tool groups, column resizing and persistence |
| [n4](tests/manual/n4_test.py) | Marker dialog, M, ruler double-click and Project |
| [n7](tests/manual/n7_test.py) | Q/W and Ctrl+Alt+Q/W trim with linked audio, transition retention, short clips, undo/redo and reopen |
| [k5](tests/manual/k5_test.py) | Timeline automation point editing and multiple selection |
| [l2](tests/manual/l2_test.py) | Groups, subclips and nesting |
| [s1](tests/manual/s1_test.py), [s2](tests/manual/s2_test.py) | Multiple sequences, settings and tab lifecycle |
| [l5](tests/manual/l5_test.py) | Metadata, hover scrubbing and Freeform |
| [k4](tests/manual/k4_test.py), [k13](tests/manual/k13_test.py) | Thumbnail sizing, poster frames and Freeform groups |
| [o1](tests/manual/o1_test.py) | Offline indicators, placeholder frames and relinking |
| [o2](tests/manual/o2_test.py) | Synthetic items from dialog through rendering |
| [p3](tests/manual/p3_test.py), [p4](tests/manual/p4_test.py) | Numeric drags, anchors, blending and interpolation |
| [d1](tests/manual/d1_test.py) | Nine filters including Flip, Corner Pin and blur |
| [c1](tests/manual/c1_test.py) | Effect registry completeness, unique IDs and metadata |
| [h1](tests/manual/h1_test.py), [h2](tests/manual/h2_test.py), [h3](tests/manual/h3_test.py) | Rotation handles, Comparison View and HSL Secondary |
| [m4](tests/manual/m4_test.py), [m5](tests/manual/m5_test.py) | Video filters and Graphics Layers |
| [k1](tests/manual/k1_test.py), [k2](tests/manual/k2_test.py), [k7](tests/manual/k7_test.py) | Mask keys, handles, Ultra Key and filters |
| [k8](tests/manual/k8_test.py), [k10](tests/manual/k10_test.py), [k11](tests/manual/k11_test.py) | Transform, Warp Stabilizer, tracking and attribute paste |
| [l3](tests/manual/l3_test.py), [l4](tests/manual/l4_test.py) | Essential Sound, DeHum, DeEss and reverb |
| [d2](tests/manual/d2_test.py) | Six track effects measured in the final mix |
| [k3](tests/manual/k3_test.py), [k9](tests/manual/k9_test.py), [k12](tests/manual/k12_test.py), [k15](tests/manual/k15_test.py) | Rumble, reverb reduction, dynamics and routing |
| [g1](tests/manual/g1_test.py) | Dip to Black/White, Push and Wipe pixels and performance |
| [p17](tests/manual/p17_test.py) | Sequence duplication via shortcut and Project |
| [p19](tests/manual/p19_test.py) | Automatic and manual queue QC, reports, cancellation and streams |
| [p20](tests/manual/p20_test.py) | Project Manager filtering, nested dependencies and proxies |
| [p16](tests/manual/p16_test.py) | Match Frame with tracking, speed, remap, reverse and holds |
| [p04](tests/manual/p04_test.py) | Copy and paste Effect Controls keys on linked media |
| [keynav](tests/manual/keynav_test.py) | Property arrows and playhead position |
| [graph](tests/manual/graph_test.py) | Position X axis and labels on paired media, timing and velocity |
| [p23a](tests/manual/p23a_test.py) | Shift+T, two source frames, Ripple and Rolling |
| [p32](tests/manual/p32_test.py) | Preflight, missing fonts, proxy detach, batch and retry |
| [p37](tests/manual/p37_test.py) | Frame-accurate Extract and Lift at 29.97 DF and 25 fps |
| [p38](tests/manual/p38_test.py) | Add Edit, trim, extension, Bezier velocity and Position |
| [p39](tests/manual/p39_test.py) | 8/16 kHz WAV sync on channel two after three minutes and silence |
| [p40](tests/manual/p40_test.py) | 2/4/9 angle grids, offline slots, cuts and history |
| [p41](tests/manual/p41_test.py) | Scrubbing across clips, cuts and gaps with stereo WAV. Compare pre-fader PCM before and after short and packed cache hits, corrupt data, change source timestamps, and confirm active maps survive eviction. |
| [p42](tests/manual/p42_test.py) | Stereo PCM impulses, pre/post, FX, looping, solo and mute |
| [p43](tests/manual/p43_test.py) | Program text drag, locking, undo, duplication and reordering |
| [p44](tests/manual/p44_test.py) | Multiline Vietnamese SRT, split, merge and two tracks |
| [p45](tests/manual/p45_test.py) | Five curves, hue wraparound, gray, three-point sampling and bypass |
| [p46](tests/manual/p46_test.py) | Duplicate names, mismatches, history and nested markers and keys |
| [p47](tests/manual/p47_test.py) | Eight-frame occlusion, cancellation and bidirectional correction |
| [p48](tests/manual/p48_test.py) | Two segments, handles, duplicate names and pixel parity after relocation |
| [p50](tests/manual/p50_test.py) | Three projects, undo/redo, relocation and two exports |
| [p49](tests/manual/p49_test.py) | Simulated CMX reader, reel collisions, cuts, dissolves and drop frame |
| [p51](tests/manual/p51_test.py) | Anamorphic circle, color chart and moving test pattern |
| [p52](tests/manual/p52_test.py) | Synthetic 5.1, WAV24 decode, phase, submix and peaks |
| [p53](tests/manual/p53_test.py) | SQLite previews, LUT changes with unchanged size and mtime and two-level nests |
| [p54](tests/manual/p54_test.py) | 100 items, synthetic metadata, duplicate names and cancellation |
| [p55](tests/manual/p55_test.py) | Fake clock, failed writes, corrupt versions, collisions and Save As |
| [p56](tests/manual/p56_test.py) | Clip length change from one to two seconds, relocated package and wrong project |
| [p57](tests/manual/p57_test.py) | Pan, frame IDs, long GOP, proxies, pause and sequence switch |
| [p58](tests/manual/p58_test.py) | 1080p pixels, corrupt or missing cache and captions |
| [p59](tests/manual/p59_test.py) | Handles and recovery after package moves and missing MOV files |
| [p60](tests/manual/p60_test.py) | Floating panels, secondary shortcuts, application scope and conflicts |
| [p61](tests/manual/p61_test.py) | Ten cuts, flashes, dissolves, cancellation and before/after images |
| [p62](tests/manual/p62_test.py) | Graphic tree moves, duplication, nested locks and visibility |
| [p63](tests/manual/p63_test.py) | Alpha, Luma, Reverse, gradients, animated text and previews |
| [p64](tests/manual/p64_test.py) | Vietnamese text, Razor, ripple, copy, nested changes and Review |
| [p65](tests/manual/p65_test.py) | 440/880 Hz stereo at 0.5× and forward/reverse 1/2/3/4/8× with pitch checks |
| [p66](tests/manual/p66_test.py) | Lighting, rotation, eight-frame occlusion and similar objects |
| [p67](tests/manual/p67_test.py) | Three snapshots, Pause, Duplicate, Skip, order and interruptions |
| [p68](tests/manual/p68_test.py) | Three cameras, proxy relink, portrait burn-in and sidecars, 120 s export |
| [p69](tests/manual/p69_test.py) | Open and closed duplicates, two nests, stale state and 50% matte |
| [p70](tests/manual/p70_test.py) | Unicode paths, dump/fsync/replace failures and existing temporary files |
| [p71](tests/manual/p71_test.py) | 100 v1 items, corrupt records, cancellation and same-size LUT replacements |
| [p72](tests/manual/p72_test.py) | Rational CFR, B-frames, shifted or absent PTS and VFR |
| [p73](tests/manual/p73_test.py) | Ten minutes of CFR at 15 fps, 9,000 frames, 600 pulses and cancellation |
| [p74](tests/manual/p74_test.py) | Nested multicam, 12 marked proxy frames and original PCM |
| [p75](tests/manual/p75_test.py) | Half-open intervals, single-frame overlap, two folders and 1,500 clips |
| [p76](tests/manual/p76_test.py) | Flashes and impulses at 25 and 29.97 DF, ±1 and ±12 frames, J/L trims |
| [p77](tests/manual/p77_test.py) | Angle checks with angle_media.py as a fixture only |
| [p78](tests/manual/p78_test.py) | VI/EN time and name collisions, reordering and hidden or missing tracks |
| [p79](tests/manual/p79_test.py) | 60 VI/EN cues, 20 expected issues, combining marks and Japanese |
| [p80](tests/manual/p80_test.py) | Hold, reverse, 2×, cuts, transitions and DF minutes 1 and 10 |
| [p81](tests/manual/p81_test.py) | Color matching with ≥20% MAE improvement across 12 pairs |
| [p82](tests/manual/p82_test.py) | Mono, stereo and 5.1 PCM against FFmpeg loudnorm |
| [p83](tests/manual/p83_test.py) | 60 MP4 frames, 96,000 audio samples, SHA-256 and reopen |
| [p141](tests/manual/p141_test.py) | Late frames at 2/3/4/8×, queue reuse, stopping, zoom limits and pixel parity for distant trim bracket, transition and playhead updates |
| [p143](tests/manual/p143_test.py) | Four-way tab drags, scaling, merge, paired A/V, locks, text and restoration |
| [p150](tests/manual/p150_test.py) | Layer selection cost, continuity, frozen export pixel parity and repeatable frame schedules |
| [p151](tests/manual/p151_test.py) | Warm jump and release seeks, repeats and returns |
| [p161](tests/manual/p161_test.py) | Transitions on linked audio, short clips and one-frame alignment |
| [p162](tests/manual/p162_test.py) | 41 filters, bypass, RGB, alpha, keys and blend parity |
| [p176](tests/manual/p176_test.py) | Clip End/Start, locking, undo, search, processors and native comparisons |
| [p154](tests/manual/p154_test.py) | Preview lifetime, worker caches, memory bounds and waveform redraw |
| [p142](tests/manual/p142_test.py) | Fresh-frame intervals, true IDs, proxy bit and simulated PCM |
| [p133](tests/manual/p133_test.py) | 30000/1001, BT.709, short GOP, 4K and alternate codecs |
| [p130](tests/manual/p130_test.py) | Packet cancellation, dual monitors, Play handoff and reverse cadence |
| [p126](tests/manual/p126_test.py) | IDR boundaries, repeats, reverse steps, OpenCV pixel parity and LRU |
| [p123](tests/manual/p123_test.py) | Per-packet OpenCV and PyAV profiles with and without frame skipping |
| [p117](tests/manual/p117_test.py) | Python and FFmpeg working sets measured separately |
| [p110](tests/manual/p110_test.py) | Program, scopes, proxies, resolution and opacity pixels |
| [p106](tests/manual/p106_test.py) | Sequential and reverse reads at edges and resize |
| [p101](tests/manual/p101_test.py) | CPU OpenCV profile and hashes with ASTROCUT_P101_DATA |
| [p100](tests/manual/p100_test.py) | Synthetic flow and two sets of 120 IDs with ASTROCUT_P100_P84 |
| [p99](tests/manual/p99_test.py) | 100 key edits, raster, Bezier, undo/redo and Vietnamese text |
| [p98](tests/manual/p98_test.py) | 5,000 rows, 50 identically named images, 20 queries and drops |
| [p97](tests/manual/p97_test.py) | 1,000 clips on eight tracks, 100 pan/zoom operations and three-frame drags |
| [p96](tests/manual/p96_test.py) | Focus, JKL, Space, Step, timecode and button order |
| [p95](tests/manual/p95_test.py) | QTest horizontal divider in Graphics and Editing |
| [p94](tests/manual/p94_test.py) | Fake clock, three angles, pause, zoom and proxy |
| [p93](tests/manual/p93_test.py) | Faults around writes, incompatible encoder retry, H.264 Main10 rejection before opening a pipe, cancellation and existing files |
| [p92](tests/manual/p92_test.py) | 128 rasters with ASTROCUT_P92_DATA |
| [p91](tests/manual/p91_test.py) | Startup and mid-stream errors, frames 29/30, EOF and CPU failure |
| [p90](tests/manual/p90_test.py) | Missing encoder, failure and multiple simulated profiles |
| [p89](tests/manual/p89_test.py) | Three rates, ±100/300 ms offsets, jitter and clock loop |
| [p88](tests/manual/p88_test.py) | 30 cuts, simulated 900 ms startup, EOF and shared waits |
| [p87](tests/manual/p87_test.py) | Two-frame LRU, 20 nest cycles, file changes and live references |
| [p86](tests/manual/p86_test.py) | 200 requests, sequence changes and half-size release on cuts |
| [p85](tests/manual/p85_test.py) | Inject ID 119 at 120 and verify paint, ID and coalescing |
| [p84](tests/manual/p84_test.py) | Four acceptance cases A–D in out/p84/acceptance.json |
| [p36](tests/manual/p36_test.py) | Independent playback and paused resolution |
| [p35](tests/manual/p35_test.py) | Panel-scoped Ctrl+C/V for Project and Effect Controls |
| [p34](tests/manual/p34_test.py) | Editing tab overflow and tooltips |
| [p33](tests/manual/p33_test.py) | Match Source, cropped size and first unlock |
| [p31](tests/manual/p31_test.py) | Multicam source, live cuts, switching and continuous master |
| [p30](tests/manual/p30_test.py) | Custom workspaces, detached dock recovery and graphics |
| [p29](tests/manual/p29_test.py) | Program handles, masks, tracking, Levels, wipes and presets |
| [p28](tests/manual/p28_test.py) | Nest audio, waveform, child mix, clip mixer and send |
| [p27](tests/manual/p27_test.py) | Clip Marker, Synchronize, Merge Clips, Modify and Make Offline |
| [p26](tests/manual/p26_test.py) | Project bins, Find, Search Bin, Label and copy/paste |
| [p25](tests/manual/p25_test.py) | Preview cache, Enter, Render In to Out, cancellation, deletion and undo |
| [p24](tests/manual/p24_test.py) | DF/NDF timecode at minutes 1 and 10 and hour 1, Start Time |
| [p23b](tests/manual/p23b_test.py) | Loop across cuts, J/K/L, Esc and four-frame Slip/Slide |
| [g2](tests/manual/g2_test.py) | H.264/AAC decode at three 60 fps boundaries |
| [f1](tests/manual/f1_test.py) | Transition endpoints at 0% A and 100% B |
| [e1](tests/manual/e1_test.py) | Constant Power, Constant Gain and Exponential audio curves |
| [n1](tests/manual/n1_test.py), [n2](tests/manual/n2_test.py) | Volume automation in exports |
| [o4](tests/manual/o4_test.py) | Per-sequence Mix row dB edits and undo |
| [o5](tests/manual/o5_test.py) | StreamReader frames against CvReader and decoder options |
| [q1](tests/manual/q1_test.py) | Replace Footage via context menu |
| [q2](tests/manual/q2_test.py) | Mix rubber-band dB keys |
| [q3](tests/manual/q3_test.py) | Timeline title and sequence naming |
| [q4](tests/manual/q4_test.py) | Voice-over latency compensation, raw sample formats and WAV fallback |
| [r1](tests/manual/r1_test.py) | FFmpeg command failure handling |
| [r2](tests/manual/r2_test.py) | Sample-accurate lane mixing with overlaps |
| [r3](tests/manual/r3_test.py) | Model serialization against dataclasses.asdict and independent lists |
| [r4](tests/manual/r4_test.py) | Render segment sweep, ordered group lookup, drag overlaps and cancellation |
| [r5](tests/manual/r5_test.py) | Chunked waveform reads against full files and encoder output |
| [t1](tests/manual/t1_test.py) | Transition selection, dragging and alignment |
| [t2](tests/manual/t2_test.py) | Temporal interpolation, Linear default, Bezier modes and velocity |
| [t3](tests/manual/t3_test.py) | Project columns, fps, Media End and badges |
| [t4](tests/manual/t4_test.py) | New Sequence tabs, preset groups and timebases |
| [t5](tests/manual/t5_test.py) | Clip menu, 50% speed, reverse audio and video, blending, optical flow, holds, scaling, Remove Attributes, four gain modes, −12 dB, subsequences and scene detection |
| [t7](tests/manual/t7_test.py) | Seek proxies for eligible timeline clips after 3 s idle, 960 px GOP 8, LRU, scrub-only use, original paused frames and shutdown |
| [t6](tests/manual/t6_test.py) | HEVC hardware policy simulation, CPU frame parity, rate arguments, YUV/BGRA, file estimates and 25 fps 44.1 kHz 192 kbps export |
| [vo_cleanup](tests/manual/vo_cleanup_test.py) | Track isolation, quiet speech protection, synthetic transcript decisions, pitch, PCM24 joins, preview controls, file protection, apply, save/reopen, undo/redo. Standard run needs no downloaded model. Optional scratch fixtures `speech.wav` (English small) and `vietnamese.wav` (Vietnamese medium) each repeat an island introduction twice, then state that a door opens at 7 and does not open at 8. Vietnamese adds the code 1234. Check the resulting words and one removed take using cached models. |
| [h4](tests/manual/h4_test.py), [k6](tests/manual/k6_test.py), [k14](tests/manual/k14_test.py) | Fake voice-over, countdown, pre-roll, cancellation and multiple takes |
| [m6](tests/manual/m6_test.py) | Text-based editing |
| [o3](tests/manual/o3_test.py) | Razor, Ctrl+K, one-sided locks, history, Color Matte, overwrite, Linked Selection, Project menu, overlapping decode and workspace |
| [l1](tests/manual/l1_test.py) | Markers, History and Info |

## Reproduce targeted checks

### UI and transport

- Run graph_test, t2_test and p143_test at 100% and 150%. Inspect controls.png and options.png. Check 5 s, 10 min and 20 h rulers, minor ticks, velocity signs, Rotation clearance, seven interpolation choices, multiple keys, undo, Signed Velocity and text below Anchor Point Y.
- Run h4_test, k6_test, q4_test, n3_test and p143_test with fake and failing inputs. Inspect out/p143/text.png, workspace.png and out/recording.png. Check lock press and double-click sequences, both vertical handles, the 40% anchor, text on V2/V3 and tab restoration.
- Repeat p141, p143 and p95 via QTest at QT_SCALE_FACTOR 1.25 and 1.5. Recompute local release coordinates from global position after switching panes. For G7 also check q4 WAV decode, p65 5.1 and 44.1 kHz output, p130 reverse phase, p141 stop position, p150 nests, m2 zoom limits, o2 handles on an 8.8 px clip with media at minute ten, t1 transition contrast and p154 partial waveform paints.
- Local G7 fixtures under unz/work/stage7 compare ffbase/ff2 and rev0/rev2 using painted IDs, p95 and peak gaps between distinct frames, first PCM latency and subsequent underruns. nest0/nest1 separate proxies and originals. integrated checks 1×. See unz/outputs/AstroCut-Stage7.md.

### Benchmark controls

Use isolated offscreen CPU runs. Remove benchmark flags for regression. Keep both successful and failed logs. Compare identical raster sizes, seeds, caches and media hashes. For paired measurements alternate AB, BA, AB, BA sequentially and report the median of the four B/A ratios minus one. Count unique correct in-window IDs after paint. Report misses, wrong IDs, peak gap, simulated PCM drift, process CPU and RAM.

| Scope | Configuration and evidence |
|---|---|
| P-85 | Run p85 with ASTROCUT_P85_BASELINE=1 for the long sample. Separately use ASTROCUT_P85_SURVEY=1 for p68, p84, p85 in that order in a new scratch directory. Historical comparison uses tests copied into an isolated 318654f tree. See out/p85. Scale E simulates logical sizes only. |
| P-116/118 | Compare Project against b84bd3a with ASTROCUT_P116_AB=1 and ASTROCUT_P98_AB=1. For p85 point ASTROCUT_P118_DATA to fixed long pair A at 30 fps. Check eight groups of 60 targets, hashes, Play return, first correct frame and first correct motion. |
| P-121–140 | Install requirements in the venv (PyAV 18.1.1 measured). Point ASTROCUT_P123_SOURCE to the long marked a.mp4 for extended p123, p126 and p130. p85 records post-paint hashes and skipped packets. P-138 compares isolated 98151a5 and 8e5af08 archives using identical p85 scripts, 480 targets and 60 s playback per run. Check backend, proxy bits, IDs and per-frame hashes. |
| P-142 | Default 45 frames per case at 640×360. ASTROCUT_60_BENCH=1 uses a 24 s 1080p60 clip, 240 frames from start or frame 1171 with a fake sink. Reuse ASTROCUT_60_DATA containing a.mp4 and proxy.mp4. See out/p142/trace.json. |
| P-144–160 | Run p142, p151 and p150 with ASTROCUT_P145=1 and ASTROCUT_60_BENCH=1. Keep P-142 60 fps media separate from ASTROCUT_P151_DATA (P-85 30 fps pair). Both need marked originals and proxies. P-145 adds waveform, 720 initial frames and 240 from 1171 per source plus 480 over six cuts. Inspect missing, wrong, over_two, drift95_ms, startup and Python CPU. |
| P-150–159 | Compare timings.json with 1,000 clips and continuous, offset, dissolve, speed and disabled flags. Default 180 clips covers all five. P-151 measures through paint with eight decoded targets, 96 returns and 96 repeats per group. Compare raster hashes. P-154 stresses LRU lifetime, stale work, waveform, predecode, subpixel changes and late recovery. Since P-159 render_program includes synchronous 60 fps paint. |
| P-158–160 | At d46ba72 and 1678b7d all 16 single-layer B windows delivered ≥99.5% correct IDs, p95 gaps ≤20 ms, p95 PCM drift ≤16.67 ms and no wrong IDs. Keep historical P-85 outside the pairs. |
| P-161/162 | Inspect out/p161/report.json for midpoint versus live paints on red and blue 320×180 clips at 30 fps. Compare out/p162/film.json to the 960×540 reference formula. Also run f1, t1, c1, ui4 and p25 for transition changes. |
| P-180 | Use default PyAV for p176. out/p176/timing.json records seven 960×540 samples per operation excluding decode. Separately set ASTROCUT_AVC_SEEK=0 for p85, p86, p100, p151 and p154 to check OpenCV. Force misses in p86 and p100. P-93 compares exact raster, encoder YUV, PCM and independently decoded video. Preserve before.mp4 and partial.mp4 on mismatch. |

### Stabilization and historical performance runs

The 181-script baseline predates frame_seek. See the [feature matrix](docs/feature-matrix.md) for measurements and scope.

- B1 used p176, t1 and p161 for duration, replacement, drag, undo and 35 transition types. B5 used p110 for reader sizes. B2 used p162 for LUT alpha and parameters and p142 for paint timing. G3 added cut identity, Q/W, trim cancellation and decoder cleanup in p41, n7, p23b and p25. G4 extended p41, p91 and p176 with PCM, decoder and raster checks. See unz/outputs/AstroCut-Stage4-Final-15.4.
- G5-02 used p141 for jump boundaries and p91 for priority restoration after errors. Compare unz/work/stage5/priorityP with f2c152d on 270 clips, ten windows per run. validate.py requires 8,400 unique frames, each p95 ≤20 ms, maximum ≤33.4 ms and simulated PCM p95 ≤15 ms. Keep the rhythmP miss by 0.1 ms.
- G5-03 uses p91 for simulated GPU fallback. Separate hardware evidence in gpu_final.py compared edfeb30 with four pairs per source, 180 frames at 960×540. Check d3d11 selection, CPU, BGR SHA-256 and HD flag. gpu_failure.py checks 60, 61 and 120 after a missing decoder.
- G5-04 uses p130 for exact worker reuse, four rejection variants, reverse and continued reads, injected PyAV recovery and disabled DLL. seekP uses 60 targets at 1080p30 GOP 240. release5 clears both readers, holds 70 ms and measures request and release separately. Compare stage5-fix/seek15x and seek15xdrag with 39d9fdf.
- G5-05 p176 covers 65,536 pairs at 257 levels and 134 extra factors, alpha, no LUT and queued versus direct output after changes. G5-06 k8 checks source range changes, locks, history and reanalysis. effectsC/matrix.json covers 41 effects, nine operations and three preview/export comparisons each. G5-07 p161 covers single-frame alignment at five cuts. crossC combines H.264 and MPEG-4 Part 2 at 1.5× and 0.75× with moving masks, background, proxies and Reverse. Check 630 frames with crossqc.py.
- G5-08 session5 uses simulated PCM, two sequences, 552 clips, 4V/4A, 4K masks and adjustment layers over 30 minutes. Check long90 saves, history, reopen and export. opt9 p141 and p176 check index invalidation, timer restart and compositing. alarmAB delivered 8,400 frames with worst p95 19.05 ms and peak 31.98 ms. longFinal with QTest.qWait fell below 55 fps on 79/86 runs. liveFinal using QEventLoop and QTimer.singleShot fell below on 0/83.
- G6 at 4e608a8 checks ABI, DLL opt-out, cancellation, stride and FIFO (p130), gain/pan/PCM (p65), four matte variants (p63), masks, Film Dissolve and alpha (p176). Forward comparison at c696d02 covers workspace (s1), queues (p88), indexing, timers, MMCSS release and Fit at five DPI settings (p141), AVC preloading and FFmpeg fallback (p150).

## Historical acceptance samples

### P-68

Keep p50 as a control. Use fresh scratch for p68 with synthetic seven-bit IDs and 48 kHz pulses at 250 ms each second. Inspect out/p68/acceptance.json, matching PNG positions and SRT. Simulate interrupted workers.

On 2026-12-19 Windows 11 offscreen passed 132/132 with REG_SAME. Eight MP4s passed QC, 4,200 decoded IDs and angles matched, and 25 pre-encode images matched exactly after relocation. Maximum sampled encoded MAE was 1.8387/255. The 120 s timeline had 1,800 frames and 120 pulses within 10 ms, −24.3 LUFS and −8.1 dBTP. Physical sync, a second computer without the source drive, removable drives, mixed DPI and 4K remain unverified.

### P-50

At 3cc9df6, Windows 11 build 26300, Core i7-1165G7 (eight threads), 15.8 GiB RAM, Iris Xe, Python 3.14.10 and offscreen Qt passed 113/113 with exit 0 and REG_SAME. P-50 added tests and documentation.

Load a v2 color clip, verify backward compatibility, replace with synthetic color and sine, add a marker, undo/redo, save, reload and export. Package, rename the original folder, relocate locally, check the manifest, reopen and export. All six H.264/AAC files passed QC. All 19 pre-encode checks matched exactly. Decoded peak tolerance was 0.0001 per 10 ms with no 100 ms silence. Portrait Vietnamese SRT checked.

| Sample | Size | Export before → after | RAM before → after | Maximum encoded MAE |
|---|---|---|---|---|
| Three angles, 4 s, three cuts | 320×180 | 0.826 → 0.665 s | 172.3 → 182.4 MiB | 0.333/255 |
| Graphic and captions, 4 s | 180×320 | 0.405 → 0.398 s | 182.0 → 185.0 MiB | 0.702/255 |
| 20 nests and two submixes, 120 s | 320×180 | 5.391 → 5.833 s | 188.2 → 190.3 MiB | 0/255 |

One original-first pair per sample. RAM means Python working set after QC excluding FFmpeg. No trend can be inferred. Separate bench_playback.py via the runner used 60 s at 1080p30. P-36 dropped 2/1,791 with seek p95 near 323 ms. P-50 dropped 0/1,785 with p95 of 343.5 ms Full and 394.2 ms half. Audio mode none precluded sync measurement. This JSON benchmark used exit 0 and REG_SAME without suite markers. Cross-machine and cross-drive moves, physical 4K, mixed DPI, calibrated displays and microphones remained untested. P-49, P-51 and P-52 were on hold at this checkpoint.
