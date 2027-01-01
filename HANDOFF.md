# AstroCut — Handoff

This file replaces PROJECT_STATUS. Read [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md), and the [current matrix](docs/feature-matrix.md) before proposing changes. Check Git first. Consult the [technical map](TECHNICAL_MAP.md) by module and the [test guide](TEST_GUIDE.md) before testing. Follow the astrocut-workflow and RTK skills. Retain logs and exit codes. Commit each approved completed part with accurate attribution, push, and report.

## Windows signing

The v1.6.0 Setup and app are unsigned. The portable payload audit found 117 valid signatures and 109 unsigned EXE, DLL or PYD files. No matching Code Integrity event was found on the build PC with Smart App Control off. See [signed builds](docs/development.md) and [preflight tests](TEST_GUIDE.md). A trusted publisher identity, vendor dependency review and a test on an enforcing machine are still needed. The release has not been replaced.

## Offline Setup and Linux fonts

The Windows Setup wraps the verified portable ZIP. [Development](docs/development.md) explains the new build defaults. The 1.5.0 test installed and verified 625 files in a Unicode folder. The setup-150/regression suite passed 185 scripts with REG_SAME including g1_test at 506.7 ms. Earlier timing variance is recorded below. [Linux build 3506f30](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/53071343174) passed Ubuntu 24.04 checks and started Home with working glyphs under Xvfb on Debian 13 and Fedora 43. Release files have not been replaced.

## Linux effects and compositing

[Build a83e80c](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/52646992746) includes the isolated EGL compositor for Program and Export. See [Linux controls and limits](docs/linux.md). The Ubuntu archive checks passed with real shaders on Mesa llvmpipe. Physical Linux device speed and stability still require verification. Existing release assets remain unchanged.

The Windows software suite (egl-win1) passed 184 of 185 scripts with REG_SAME. g1_test recorded 1525 ms for Undo/Redo against 1500 ms. Separate checks on the same machine measured 1548.5 ms for 49d3b5a and 1622.7 ms for a83e80c (egl-check-before and egl-check-after). Both missed the limit. The timing issue remains open. No thresholds were changed.

## Linux GPU preview and export

[Build 13c32a4](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/52556251528) packages the changes from 007d4bd with [setup instructions](docs/linux.md). The existing release remains unchanged. Preview probes hardware decode and scaling by codec. Export tests hardware encoders independently. Effects and composition stay on CPU. Ubuntu 24.04 passed the extracted archive tests including VA-API failure recovery. Windows run_all passed all 185 scripts with REG_SAME (linuxgpu-win1). Physical Linux GPU speed, image quality and driver stability remain unverified. See [test guide](TEST_GUIDE.md).

## Linux 1.5.0 · Ubuntu 24.04 x86-64

The existing private v1.5.0 release now includes a Linux archive and checksum. The original tag stays on e1e0395. Packaging revision dfddbb7. SHA-256 a1b10331d87cc5c58ee2e38f02b07a4d77603dc81ba71d155c45bd17d0bf8964. [Build and tests](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/52552156922) ran from an extracted archive. [Upload verification](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/52553266258) matched both asset digests. See [Linux setup](docs/linux.md). Real devices, other distributions and the default medium model on Linux remain unverified.

## Windows 1.5.0 · Voice Over Cleanup

[Private Windows x64 release](docs/releases/1.5.0.md) on top of 9a3ceb3. Portable ZIP SHA-256 37c0897bdd6cc5c8786d0fdc038c250985786ec9059055fe6e5b9b722e095075. Single EXE SHA-256 34dacd98ba852fcf0f146322df56ecd7b78bc9bcbc1dfb32d64e5465e6585273. Four focused scripts passed with REG_SAME. A separate offscreen launcher using the packaged modules processed the synthetic Vietnamese sample offline via the audio track menu, matched the reference WAV, saved the project and completed undo/redo. Both release builds exported this project with Intel QSV. Each decoded to 447 H.264 frames with AAC. Muting the original retains the longer sequence duration.

## Voice Over Cleanup · source after 57efaa8

Right-click an unlocked audio track header and choose Voice Over Cleanup. Vietnamese and Whisper medium are the defaults. Models run locally on CPU. A first use may need network access. Long pauses only bypasses ASR. Apply writes a persistent WAV, mutes the original and adds VO Cleaned in one history step. Later speech can shift against video. See [usage and limits](README.md#voice-over-cleanup) and [test coverage](TEST_GUIDE.md). All 185 scripts passed with REG_SAME. Packaged offscreen verification exercised the Timeline menu, Apply and undo/redo on synthesized Vietnamese. No real microphone or listening test was performed. This change is outside the published 1.4.0 downloads.

## Windows 1.4.0 release

Owner-approved [private GitHub release](docs/releases/1.4.0.md) for Windows x64. Application revision 0403b31. Portable ZIP SHA-256 3c37002426656c28091c62eeb7f948c3d5a2a7d63e545db2d713518f068e4fe6. Single EXE SHA-256 6b13b187132860ee20e56c3b38f84a9cb4180fe763529cde64add20cc424beeb. With only Windows directories on PATH, the single EXE opened Unicode project paths, submitted 900/900 UHD frames with muted WASAPI and encoded a QHD sample via QSV. All 240 exported frames decoded successfully.

- New Sequence > 2K, H.264 / HEVC presets and Program > GPU Preview > Preview Size now cover QHD and DCI 2K. Full caps fit the aspect ratio. Lightweight stays the default. Program settings leave project and export dimensions alone. The final EXE submitted 300/300 frames at the QHD cap and produced eight-second 2560 × 1440 AVC and 2048 × 1080 HEVC files through D3D11 and Intel QSV.
- Shared preview reuses compatible inactive MP4 decoders via the existing native flush API. AC changes slow speculative work. DXGI pressure sheds idle surfaces. Optional adaptive scaling preserves the decoder and device. HLG has a direct SDR display pass. Rapid sequence switches defer preparation. The seek cache retains small exact pictures under the shared cap.
- Windows Intel Iris Xe, AC, SDR, muted WASAPI. A 30-minute UHD30 fixture used 240 separate paths copied from three generated sources, 961 clips including text, PiP, grades and dissolves. Same first minute, 1.3.9 versus fixed 1.4.0, 68 versus 2 skipped, 27 versus 6 opens, 106.73 versus 42.94 ms p99 Present gap. The fixed 30-minute EXE run submitted 53,990/54,000 with 2837.2 MiB peak sampled DXGI local usage, one gap at least 100 ms and no audio correction. After tuning adaptive retry only, the final adaptive EXE submitted 53,977/54,000 with 2793.6 MiB peak, five such gaps (198.47 ms worst) and one correction. Neither changed size. Both had 6 opens, 774 rebinds, zero evictions, zero warm errors and 1,800 matching audio markers. Absolute clock offset p95 was 10.00 / 22.94 ms at periodic samples and worst offsets including stall events were 80 / 147.06 ms. Hidden Present measures submissions, not scanout.
- At 60 fps with PQ, SDR and text for 32 seconds, fixed skipped 311/1,920. Initial adaptive skipped 91 with seven resizes. The final retry delay reduced this to 42 with three resizes, at the cost of more time at 1080p. Three alternating 240-frame unpaced pairs per scene gave median steady HLG 113.41 to 131.30 fps. Two SDR layers with text fell from 63.95 to 59.59 fps and the separate eight-second live sample skipped 0 versus 3. Mixed layers and PQ were also slightly slower. One linked HD project measured 318.46 to 316.55 steady fps. No large original 4K project was available.
- Repeated two-source seeks at 960 px improved from 98.54 to 0.33 ms median. Cold requests can still exceed 100 ms. OpenCV hardware probes for Main10 failed on this driver and successfully fell back to CPU for stopped frames. Using the hidden DXGI test surface, 30 switches across three sequences ended at the correct source and playhead. First offscreen-only attempt could not enable the native window. Physical unplug/replug, Windows HDR and GTX 1660 Super decode / NVENC still need hardware verification.
- All 184 runner scripts passed across the full run and two focused reruns. The initial t4 and p106 assertions assumed the old group list and a cache miss on a retained frame. Test-only updates now select all 16 presets and check an exact hit, a changed stamp and a real miss. All three standalone GPU suites passed on Intel including QSV export. Registry checks matched.

## Windows 1.3.9 portable candidate

Owner-approved GPU memory efficiency and frame pacing. Local Windows x64 portable folder and ZIP in Downloads. ZIP SHA-256 ce84427f80dadbea44aed8ec01494804fb85a34edc51571229524b633475245c. No public release.

- Profiled the first graded PQ inset and title. Mixer setup and drawing glyphs accounted for 279 and 49 ms respectively in a source trace. Prepare them during initial preroll, share mixer scratch by working format, and use libavcodec's own frame requirements for the preview-only C++ pool. Direct SDR output and a clean SDR rewind avoid a copy and a redundant decoder. Start WASAPI initialization alongside stem preparation on compatible devices.
- Same 961-clip 2160p30 synthetic timeline and muted WASAPI as 1.3.8, Intel Iris Xe, Windows SDR. On stable AC the packaged app submitted 53,999 of 54,000 frames in 1800.005 s. One missed deadline vs 14 previously. First composite gap 45.10 vs 207.69 ms. Gap p95 35.25 ms, p99 39.71 ms, worst 99.23 ms. Six decoders, 17 surfaces each vs 20. Sampled peak DXGI local 2781.1 vs 3032.5 MiB. Ready 2.159 s including a 554 ms endpoint open (4.07 ms caller time), first primed picture 29.63 ms, audio clock advancing 11.43 ms later. No sync correction. Absolute cursor offset p95 rose from 5 to 10 ms, max fell from 120 to 40 ms.
- Also retained the 30-minute run that began on battery and switched to mains. 30 skips, seven gaps at least 100 ms, worst 254.19 ms, two audio corrections, peak 2849.4 MiB, audio start 271.78 ms. Both runs matched all 1800 pre-mute markers. Hidden DXGI submissions and cursor observations do not verify physical refresh, panel color or acoustic delay. A separate development trace had one 701 ms gap during scene evaluation. It did not recur in either EXE endurance test.
- Three alternating 240-frame EXE pairs per 4K case on AC, 1.3.8 to 1.3.9 median steady fps. Single SDR 114.29 to 183.37, layered SDR 61.73 to 62.51, mixed PQ 45.27 to 44.49, PQ 112.73 to 112.11, HLG 114.74 to 111.02. Sampled end memory fell in all five cases. Do not generalize to other GPUs.
- All 184 manual scripts passed with unchanged user settings. Additional timeline resume and WASAPI expiry checks passed. GPU playback, monitor and QSV export passed. The EXE opened the 961-clip project. A local portable test kit was checked on Iris Xe under concurrent CPU suite load (277 submitted, 23 skipped of 300). GTX 1660 Super, physical HDR and sustained low-memory hardware remain unverified.

## Windows 1.3.8 portable candidate

Owner-approved Native GPU Playback and Color Switching. Windows x64 portable EXE and ZIP in Downloads. ZIP SHA-256 6548c806016cf70cb4184b8eef18745726ee40c6ddcb5cd8aa81d775fe4ad3bc. No public release.

- Reuse the native C++ D3D11 decoder API for eligible Windows Program sequences above 1080p area. Keep one device and an independent display across color changes. Decode future inputs into inactive slots, monitor DXGI pressure and fuse simple HDR-to-SDR playback. Prepare audio at project open for more frame rates. See TECHNICAL_MAP and TEST_GUIDE for limits and measurement modes.
- Iris Xe, Windows SDR, same synthetic 961-clip 2160p30 timeline. First minute with muted Qt playback in both packaged versions, 1.3.7 to 1.3.8. Skipped deadlines fell from 72 to 8 of 1800. Gaps of at least 100 ms fell from 12 to 2, worst 1160.00 to 233.58 ms. Peak sampled local MiB rose from 1975.84 to 2978.65. Qt clock start remained slow at 1142 ms. Startup and disk caches can differ.
- Full 30 minutes on 1.3.8 with LiveMix and WASAPI. 53,986 Presents, 14 missed deadlines (0.026%, below 0.1%), 29.992 submissions/s. Gap p95 35.29 ms, p99 40.48 ms, three gaps at least 100 ms, max 207.69 ms on the first graded PQ inset and title. Six decoder opens, no evictions, preload errors or display reattachments. Sampled local peak 3032.5 MiB, plateau after minute ten. Ready 2.829 s including endpoint preparation, primed first frame 28.85 ms, advancing audio 19.99 ms later. All 1800 pre-mute markers matched. Absolute cursor vs picture time sampled once per second had p95 5 ms, p99 15 ms, max 120 ms with one automatic correction. Hidden DXGI and muted output do not measure visible refresh or acoustic sync. A first attempt interrupted by Windows Modern Standby (165 s gap) was stopped and retained separately. The complete test requested temporary wakefulness.
- Three alternating pairs per 240-frame 4K scene, median steady fps without pacing, 1.3.7 to 1.3.8. PQ 57.81 to 112.21, HLG 56.62 to 114.08, mixed PQ 41.58 to 44.35, layered SDR 59.60 to 62.71, single SDR 120.61 to 116.93. Single SDR first picture 469 to 513 ms. Extra warm slots trade memory for stability. No physical HDR, GTX 1660 Super or low-budget GPU validation.
- All 184 manual scripts, an additional timeline resume check and the standalone playback, monitor and export hardware suites passed. Verified same-device composition and compared fused output with FP16 stills. Packaged application opened the 961-clip fixture. Check the first layered PQ cut, SDR startup and memory cost before broadening the default.

## Windows 1.3.7 portable candidate

Owner-approved GPU Playback Stability and Memory Optimization. Local Downloads portable EXE and ZIP, SHA-256 of ZIP 25dd5ee1f40a3e9e03fc6af4dc0e26e190fd23815ed827990397188b126086cb. No public release.

- Start priming as soon as the probe completes. Avoid opening a duplicate decoder when Play interrupts a valid warmup. Look ahead up to 1.45 s for large sources, retain the incoming decoder when a mixed-transfer dissolve ends and retire window and compute resources separately. Park large secondary streams for 450 ms. Use compact FP16 neighborhoods on eligible static small inserts and reuse the private conversion target on eligible overlays.
- Three pairs of EXE runs per synthetic 240-frame 4K case, 1.3.6 to 1.3.7, median steady fps. Mixed PQ 27.56 to 31.37, SDR 88.48 to 92.83, layered SDR 40.12 to 44.92, PQ 43.99 to 40.43, HLG 35.25 to 31.36. Mixed final DXGI local usage went from 1279.18 to 1093.87 MiB.
- Intel Iris Xe, Windows SDR, hidden native DXGI surface, real-time muted Qt audio. Observed 17,845 of 18,000 video submissions on the 10-minute 2160p30 EXE test, 155 skipped deadlines, 2000.8 MiB maximum sampled DXGI local usage. Frame gap p95 36.25 ms, max 274.74 ms. Synthetic 30 s pattern repeated 20 times with cuts, seeks, HLG to SDR dissolves, color and text. No measurement of physical display timing or acoustic latency. The old unpaced EXE stopped at frame 90 on one run of this fixture. The long test is new in 1.3.7. GTX 1660 Super unavailable.
- All 184 manual scripts passed in three isolated groups. Compact versus full-reference playback differed by at most one byte code. Monitor and export suites passed. The playback suite exceeded a seek deadline under simultaneous CPU tests and passed in isolation. The first A/B batch was excluded after the recent projects registry value changed while separate 1.3.1 sessions were active. No settings were restored or overwritten. The repeated comparisons used per-pair and full-run registry guards. The packaged application opened the 321-clip test project. See TEST_GUIDE for av benchmark mode.

## Windows 1.3.6 portable candidate

Owner-approved FP16 and HDR Program playback, SDR optimization and 4K measurements. The local Downloads folder and ZIP contain the same tested Windows x64 portable build. ZIP SHA-256 4234b7597295f30c6ca3d699c07c44d9a8f27fd9e9e156adb1967d0c79a2585d. No public release.

- GPU Preview Auto recognizes HEVC Main10. Program uses FP16 across devices, linear BT.2020 for PQ and HLG and scRGB on eligible active HDR displays. SDR desktops use tone mapping. Settled GPU editing frames and scopes remain SDR references. See Playback Diagnostics. Use Sequence Resolution (up to 4K) is opt-in. Choose Full and disable Adaptive Playback for full-size tests.
- Iris Xe, three EXE runs per generated 2160p30 timeline, 240 frames. Median steady hidden-window throughput was 123.51 fps plain SDR, 51.68 layered SDR, 56.96 PQ, 57.57 HLG, 56.79 graded PQ and 29.99 layered PQ. The last case ranged from 27.75 to 30.03 fps. Its median submit p95 was 37.41 ms and the default 960 × 540 path reached 121.03 fps. One cold SDR first frame took 4.04 s. No physical refresh or audio pacing measurement. Windows reported SDR. Checked scRGB shader values with simulated capability. Verify on an actual HDR panel and discrete adapters separately.
- Direct NV12 transfer, cached color curves and bounded overlay work. Four alternating portable EXE pairs, 1.3.5 to 1.3.6, 8 s H.264 QSV jobs. Medians went from 4.60 to 3.10 s plain 4K, 7.62 to 7.06 s layered 4K and 4.75 to 4.67 s on the 1080p60 effects fixture. The first PQ direct cut took 5.65 vs 5.89 s. Four subsequent paired QSV runs gave 5.73 vs 5.68 s median. All 1,200 IDs and PTS across five 4K outputs passed. Three Main10 PQ outputs kept the expected color tags.
- GPU monitor, playback and export hardware suites passed. SDR reference gradient errors stayed under 0.60 of a byte. All 184 manual scripts passed including an isolated rerun of g1_test. Under concurrent load, 1,504-clip commit and undo/redo exceeded limits at 436 and 1,941 ms. Isolated times were 118 and 487 ms with unchanged limits. REG_SAME throughout. The portable EXE opened a synthetic project. See TEST_GUIDE for the new --benchmark-preview command.

## Windows 1.3.5 portable candidate

Export > Video > Encoding Settings > HEVC Output selects Main10 SDR, PQ or HLG. Use hardware HEVC and GPU Rendering. Main10 uses FP16 video and composite targets or direct P010 for matching clean HDR cuts. The export path now supports mixed PQ/HLG and SDR, HDR-to-SDR tone mapping, 4096-entry tone and RGB curves, simple GPU vector fills, forward clip interpolation and DXGI-aware idle decoder trimming. Program is still SDR. See [technical limits](TECHNICAL_MAP.md) and [acceptance checks](TEST_GUIDE.md). Dynamic metadata, HDR monitoring, NVENC and AMF remain unverified or unsupported. Keep the portable build local.

On Iris Xe the packaged EXE exported 600 s of synthetic 720p30 HEVC QSV Main10 PQ with 1,202 clips in 181.82 s. Every video timestamp and all 600 audio markers matched. The 8 s 1080p60 SDR job median increased 2.2% across four pairs. All 184 CPU scripts passed in three isolated groups with unchanged registry snapshots. Both standalone hardware suites passed. The portable app opened a generated sequence and the packaged EXE and native DLL hashes matched the tested versions.

## Windows 1.3.4 portable candidate

GPU Rendering defaults to Auto in Export > Video > Encoding Settings. Direct rendering reuses Program shaders, one D3D11 device, a bounded decoder cache and a hardware encoder with reordered packets. Use On to attempt supported hardware explicitly or Off for standard rendering. Old preset choices are preserved. Auto targets compatible QSV timelines. Check [the technical map](TECHNICAL_MAP.md) and [hardware acceptance](TEST_GUIDE.md). NVENC and AMF still need tests on their own hardware.

An Intel Iris Xe portable EXE exported a 600-second 1080p60 marked QSV timeline in 388.04 seconds. All 36,000 IDs and timestamps and all 600 audio cues matched. The four-pair 1.3.3 comparison is in the matrix. Encoder opening alone got slightly slower. Overlap with audio preparation, device sharing and reuse improved time to first submission. GPU Rendering can produce slightly different color and edges. Incompatible 8-bit sequences restart from frame zero with standard rendering. Main10 stops on incompatibility. SDR composition uses 8-bit RGB. PQ and HLG preserve matching limited-range BT.2020 P010 footage at native size without graphics or grading. Do not assume HDR metadata or mixed-source grading support.

Both standalone GPU suites passed. The CPU run passed 183/184. P93 expected a pipe on an invalid H.264 Main10 job. It now tests rejection before open separately from incompatible pipe failure. All five targeted reruns passed with isolated settings and unchanged registry snapshots. Keep this as a local portable candidate. No GitHub release.

## Windows 1.3.2 portable candidate r2

Build with scripts/build-release.ps1 -Folder and keep _internal alongside the executable. This is a local candidate. GPU Preview still defaults to Auto. See the technical map for proxy selection, retiming limits, presentation pacing and fallback. The Text Inspector edits the base text layer. Source Text holds content until the next change. Mask with Text uses the other layers inside one graphic. Kerning remains automatic.

Three local projects were sampled read-only. Missing codec metadata accounted for 26,521 of 27,750 samples on one sequence. All 26,521 became eligible and five 60-frame excerpts presented through D3D11. Another project had 4,076 samples with missing media and 43 unsupported layers. The third kept 386/386 eligible samples. Proxy verification used a marked synthetic source in the EXE and a 30 fps source in a 60 fps portrait hardware test.

Intel Iris Xe, 1080p60 marked playback with audio, four alternating pairs per case, 1.3.1 single EXE versus 1.3.2 r2 folder build. Median first visible frame fell from 8.83–9.73 s to 2.36–2.57 s. Immediate Play to motion went from 912 to 80 ms on cuts, 673 to 100 ms on transitions and 1008 to 119 ms on a speed ramp with transitions, pen masks and selective curves. Visible FPS during six seconds from motion went from 58.83 to 58.58, 58.00 to 57.58 and 10.00 to 58.33 respectively. One 1.3.1 retime run ended early after the measurement window and was retained. Median worst transition gap went from 50 to 33 ms. With a 1.5 s delay before Play, transition FPS was 58.17 versus 57.50. Do not claim a general FPS increase or long-run sync.

Isolated transition work fell from 2.90 to 2.35 ms per frame before pacing. A separate sync interval experiment improved capture cadence but added about 8 ms of median render-to-capture delay. The hardware suite passed, including 39 transitions. The pre-pacing candidate passed 184/184 CPU scripts. The r2 run passed 182/184, REG_SAME. Both graph_test and p100_test also failed in isolation on 05f6029. During linked A/V graph growth the axis overlapped Position X by 25 px on the first pass and cleared after 40 ms. After switching to Editing the divider still occupied its old position. An extra 20 ms in a diagnostic copy allowed the full p100 export and package checks to pass. Original assertions are unchanged.

## Windows 1.3.1 candidate

GPU Preview now defaults to Auto. This supersedes earlier opt-in notes. The user can select Auto, On or Off on the Program wrench menu. The current GitHub release is still 1.3.0. Keep the hardware decoding switch, per-codec NV12 checks, frame validation and automatic fallback. Short neutral stereo PCM16 files can supply pre-fader samples without spawning FFmpeg. Any different graph uses the original path. On supported high-rate projects, prepare the idle output at open and skip a duplicate first GPU draw.

On Intel Iris Xe, compare single-file 1.3.0 with GPU Preview forced on to the 1.3.1 default, four alternating pairs per project with isolated settings. All 12 immediate Play trials of the new build showed a native Program surface. A separate Off run did not. Median Play to visible motion changed from 1019 to 415 ms for basic edits, 635 to 178 ms for seven transitions and 649 to 110 ms for a matte and graphics composite. Launch to first frame increased by 0.58–1.31 s. Median visible FPS over six seconds from first motion was 55.08 to 57.75, 56.08 to 51.42 and 53.92 to 55.17 respectively. The transition result warrants investigation. Waiting 1.5 s before Play gave 54.17 to 52.42 FPS and 105 to 79 ms. Both builds detected 32/32 output cues in those short runs. None of this establishes long-run sync or performance on another adapter.

One hundred paired short drags ended on matching IDs. Median mouse release latency fell from 86.1 to 68.6 ms and p95 from 104.3 to 86.4 ms. The 184 CPU scripts passed with unchanged registry snapshots. The first standalone hardware check read the scopes before nonblocking Map returned a result. The test now waits up to one second for that same submission, with all checks preserved. The hardware rerun passed. The preview still polls without waiting.

## Windows 1.3.0

[Windows x64 release](https://github.com/muathu-tokyo-dev/AstroCut/releases/tag/v1.3.0) packages the application at af72f86 with updated version metadata. See the [release notes](docs/releases/1.3.0.md). The single-file EXE is unsigned. SHA-256 is `db43a4f23924010038607680d0598fc57a44b4c562eb109cfa1cce2df3bba915`. All 184 CPU scripts passed with unchanged registry snapshots on the versioned source. The EXE was tested separately.

Before the GPU work, f3b8bd9 had the same application code as the published 1.2.0 at d617faa. On Iris Xe, four alternating pairs of single-file builds were tested per scene with fresh settings and 1080p60 media. Hardware decoding was allowed on both versions and GPU Preview enabled in 1.3.0. Median visible FPS over six seconds from first motion went from 57.50 to 57.08 on basic cuts, 17.17 to 56.50 on seven transitions and 5.83 to 53.00 on a matte, graphics and adjustment timeline. Median Play latency on the transition edit fell from 1126 to 512 ms, while launch to the first tagged image rose from 10.17 to 10.83 seconds. During a six-second drag, median image changes rose from 11.5 to 220.5. All eight releases reached frame 12. Use the new figures only for this single-file comparison. Earlier folder-build comparisons below have different baselines.

## Windows 1.2.0 · d617faa

[Windows x64 release](https://github.com/muathu-tokyo-dev/AstroCut/releases/tag/v1.2.0) includes title positioning, Ctrl selection, batch effect edits and large-timeline optimizations. [Build 51553237526](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/51553237526) passed o3, r4, p150, p93, p100 and frame_seek with REG_SAME. The unsigned package and the five uploaded assets were checked during [publication](https://github.com/muathu-tokyo-dev/AstroCut/actions/runs/51554307690). The full regression suite and end-to-end performance on user media remain unverified for this version.

## Windows 1.1.2 · 64b550c

Timeline ruler clicks and drags now use the displayed frame after snapping. The regression suite passed 182/182. A 60-second H.264/AAC export from the bundled EXE contained 3,600 frames. All 36 synthetic cues aligned on both channels at 1 ms resolution. The Windows package has included FFmpeg and FFprobe since 1.1.1. See [build instructions](docs/development.md).

## R6 · Source Monitor

On import, Source can use valid XMP startTimecode if MP4 lacks a timecode tag. Existing projects are not rescanned. Link Media refreshes the tag when switching between XMP and tagged sources. FX-001 shows 16:20:22:08, steps five frames to 16:20:22:13 and back with matching raster. Program still starts at zero. p24 covers bounded reads, DF/NDF, tag priority, and relinking. R5–R6 regression passed 181/181.

## R5 · Effect Controls

The scroll area reserves enough space for open graphs, including linked audio. K5 passed 54 layouts and 162 drag/input pairs at 100/125/150%. WF-05 matched 53 pre-encode frames between two AstroCut builds with the same font. Qt offscreen chose Arial Bold for Arial Black. The Black style was checked separately.

## R4 · Program

Switching L from 1× to 2× reuses a sufficiently fast queue for matching 50–60 fps sources and sequences. Late frames are skipped during forward shuttling. Four offscreen LLKJJK pairs on a 1080p60 master reduced +2× mismatches from 7/258 to 0/340. Long p142 passed 2,400/2,400. Some reverse runs slowed. Session peak memory rose from 682 to 758 MiB on switching to J. Physical display and speaker latency remain unmeasured. R5–R6 were pending at this checkpoint.

## R3 · Export Settings

Match displays effective cropped size and sequence rate. Unlocking retains displayed values or restores per-field overrides. K3 covered 60 and 59.94 fps, both uncheck orders, preset reopening, and 12 exports. Regression in p33.

## R2 · Export

MP4 H.264 with a finite mix retains all pictures in [In, Out) when AAC ends between frames. G2 decoded the results. CPU and QSV both produced 1,017 frames at 16.944783 s and 177 frames at 1080p60 over 2.944783 s. Optical Flow frame-rate conversion and other codecs retain their earlier stop logic.

## R1 · Timeline · baseline 97e0889

Razor and Add Edit respect track locks after expanding links. A locked-only selection creates no Undo step. Across 64 cases at 60 and 24000/1001, including save/reopen, failures fell from 16 to zero. Regression in o3.

## Effect Controls · baseline 38edb4f

Vector Motion comes first. Ruler labels adapt to available space. Velocity defaults to magnitude with Signed Velocity in the context menu. CPU offscreen passed 180/181. t7_test missed a proxy seek and later passed 3/3 isolated runs. See unz/work/ecmotion.

## Post-G7 feedback · baseline b050115

Updated VO, Recording indicator, locks, per-project tabs, double-click entry, compact Timeline, CC, two vertical rails, and zoom anchoring. New text uses a free upper track and creates a reusable Project Graphic editable in Effect Controls. CPU offscreen passed 181/181 and e2e decode. See unz/work/uiVO. VO used a fake source. Never open a real microphone without permission.

## Stage 7 · baseline 2436aef

Voice-over writes WAV from Qt samples without the implicit high-pass filter. J/L maintains cadence across cuts, preloads reverse playback, and supports Mix 5.1 monitoring. A 1:1 nest uses child clip scheduling. Zoom limits are shared. Changes include a smaller tab detach zone, drop hints, close button, transition blocks, and waveforms.

CPU Qt offscreen with fake PCM at 1080p60 matched 1,008 forward and 1,264 reverse frames, 360/360 original nest frames, 240/240 proxy frames, and 2,100/2,100 normal playback frames. Regression passed 181/181 plus e2e decode. Physical microphones, speakers, displays, and driver noise suppression remain unverified. See unz/outputs/AstroCut-Stage7.md and unz/work/stage7. Approved scope complete.

## Stage 6 · C++20 core · baseline 4e608a8

Simplified the Workspace bar while preserving Home, tabs, menus, and Export. Project names appear in the title bar and Project panel. Sequence names appear in Program and Timeline.

Forward playback work started at c696d02. C++ selects clips, dequeues frames, rasterizes masks, and blends transition mattes. Windows preserves paint deadlines while waiting and prepares pictures ahead of the clock. Post-paint codes matched 8,400/8,400 at 1080p60, peak 25.394 ms, regression 181/181. CPU offscreen with fake PCM. 4K PiP gaps still reached 75.69 ms. See unz/outputs/AstroCut-Stage6-Forward.md and unz/work/stage6-forward/idle*.

Parts of reverse AVC, audio mixing, Track Matte, masks, Film Dissolve, and Adjustment Layers moved to native code. UI stays in Python. Matched 3,072 reverse frames, 2,100/2,100 playback frames, 181/181 tests, and e2e. GPU Track Matte is optional due to slow readback. Disable the core with `ASTROCUT_CORE=0`. See unz/outputs/AstroCut-Stage6-Report.md and unz/work/stage6. Results do not guarantee 60 fps for every scene.

## Stage 5 · baseline 7afa802 · private main

Approved order was 01, 02, 03, 05, 04, 06, 07, 08. Each issue was closed individually against Premiere Pro 2021 (15.4), English UI, Vietnamese user reports. Data in unz/work/stage5.

All eight items passed within the tested scope. G5-01 Play with a ready preview fell from 263 to 11 ms. G5-02 delivered 8,400 frames. G5-03 Iris Xe matched CPU. G5-05 passed 4,320 frames. Against 39d9fdf, G5-04 cold direct AVC 1080p30 GOP 240 seek p95 fell 21.80% at Full and 20.62% at 1/2. Peak RAM rose about 77 MiB. See unz/outputs/AstroCut-G5-04-native.md. G5-06 covered 41 effects and G5-07 covered 105 transition cases. G5-08 opt9 ran 90 min 47 s with 83 long runs at 57.03 fps or higher. QTest.qWait remains slow. Short 4K stalls persist. See unz/work/stage5-fix.

### Stages 2–4

See unz/outputs/AstroCut-Stabilization-15.4, AstroCut-B3-15.4, AstroCut-Stage3-15.4, and AstroCut-Stage4-Final-15.4. Checked B1–B5, R1–R6, J/L, Draw Mask, and Track Object with manually drawn regions. Two Timelines per session. Rendering uses 8 bits/channel. No automatic background removal.

## Decisions to preserve

D3D11 preview supports all 39 video transitions on eligible clips. Hardware checks compared four phases each to CPU compositing and waveform height to the Qt reference at four zoom levels. Timeline waveform bitmaps use a bounded cache and immediate Qt fallback. Keep the current Program decode alive during a drag, then sample the newest pointer position. Use the original ungraded frame on release. The p85 and p151 timing hooks forward sample_time.

On Iris Xe, four alternating EXE pairs vs c705125 showed 6.50 to 52.58 visible FPS in the first six seconds of a seven-transition overlay. The last old run stopped progressing at ID 417. None of the four new runs had a 100 ms gap on that edit. The separate optical timeline reached 49.15 FPS with one unexplained 250 ms gap in the first run. A six-second 60 Hz drag showed a median 126 image changes vs zero, with the correct release frame in all eight runs. Play latency rose from 266 to 314 ms, launch to first tagged frame from 3.71 to 4.06 s and release to final frame from 144 to 173 ms. GPU defaults, export and audio mixing are unchanged. The hardware check and 184 CPU scripts passed with unchanged registry snapshots after updating the timing hooks and the p86 drag invariant.

Q/W now preserve transitions on the moving edit. Keep the separate overwrite behavior of Session.clear_range. The n7 test checks custom alignment, frame limits, outgoing-only transitions, undo/redo and reopening. On the final folder EXE each shortcut trimmed one frame at 60 fps, preserving a half-second Cross Dissolve after saving and reopening. A separate eight-second run reached 53.73 visible FPS with a 50.04 ms maximum gap. The hardware rerun and all 184 CPU scripts passed with unchanged registry snapshots. The initial suite exposed a lifetime bug in p150. Hold both QImages through the pixel comparison because the NumPy arrays borrow their storage. Earlier overlapping focused runs saw settings change with unknown origin. No settings were restored.

The D3D11 Program preview now supports all 13 blend modes, Track Matte (alpha/luma and Reverse), adjustment layers and HSL Secondary. A Windows Iris Xe test compared four alternating pairs of fresh folder EXE launches against bde0c62. The same eight-second 1080p60 timeline used speech, timed chirps, Screen video with inverted PNG luma, Soft Light text, captions and an HSL adjustment. Median increasing window IDs per second rose from 5.47 to 50.19. Median Play to motion fell from 839 to 188 ms, p95 frame gap from 259 to 33 ms and worst gap around the five-second cut from 183 to 33 ms. The new maximum gap was 66.72 ms. Median launch to first tag increased from 2.93 to 3.86 s. Digital loopback detected 32/32 new cues, 28 with exact visual IDs (median audio lag 16.63 ms, absolute p95 23.95 ms). Only two old cues met cadence checks. Short window captures cannot establish physical sync, long-run drift or NVIDIA behavior. Four additional pairs on the prior graphics timeline measured 54.52 vs 53.54 visible FPS, 135 vs 151 ms to motion and unchanged 33 ms p95 gaps. Keep GPU Preview opt-in. The benchmarks precede the separate Q/W change.

Standard preview and export share render.py. Direct GPU export and Program share the Windows D3D11 shaders. The GPU update on 9645f83 passed 184/184 CPU scripts with unchanged registry settings. Hidden Iris Xe checks now cover Motion, Cross Dissolve, Lumetri Basic, GPU scopes, diagnostics and automatic GPU return as well as four layers, blur, masks and decoder reuse. Keep it opt-in. D3D11 now supports up to eight interleaved graphics over video, pooled textures, 3D LUTs and vignette. A short Iris Xe speech and cue EXE comparison against 5832fd0 reached 57.63 vs 22.29 visible FPS with 755 vs 1493 ms to first changed frame. Launch plus probe setup took 1.13 s longer. Shared WASAPI prefills compatible outputs for high-rate GPU preview. Two of 32 cues went undetected in the main comparison. Short independent tracks now warm alongside video and can reuse bounded pre-fader PCM. The optional -Folder build reached the first paused picture in 3.71 s vs 17.12 s on 784c197 and changed frames 190 ms vs 624 ms after Play on four Windows Graphics Capture pairs. A separate cold-cache comparison held the code constant and changed only the packaging. A 608 s folder EXE run detected 608 cues with 43.41 ms median digital audio lag and 0.93 ms change from the first to last minute. The largest gap was 116.76 ms. See the matrix for conditions. Keep first-use performance, physical sync and other devices under review. EXE traces exposed full timeline repaints on trim hover. Limit updates to old and new trim or transition bounds, and respect disjoint paint regions. Four Windows EXE pairs with V1 pointer activity had 6 vs 0 visible gaps of at least 100 ms against fd6b9ae. A separate no-input comparison ran 608 s per build. Old vs new FPS was 57.66 vs 57.92, maximum gap 50.04 vs 66.72 ms and digital audio lag 18.80 vs 18.19 ms with 608 cues on each. The original untraced stalls cannot all be attributed to hover. Playback Diagnostics now retains worst Program tick and timeline paint timing after Stop. GPU Preview now starts preparing the opening frame during project reset, reclaims idle overlay slots ahead of cuts and overlaps the two native surfaces at a base change. On a visible Iris Xe EXE, median immediate Play to first changed frame fell from 254 to 40 ms vs f0716a8. Some cuts can still exceed a frame. See the feature matrix for the launch cost and visible FPS. See [GPU limits](TECHNICAL_MAP.md#d3d11-program-preview-on-windows). Compare at equal dimensions before encoding. Different sampling can still produce different images. Keep whole-project JSON history, Session.restoring, pre-fader stems, and exclusion of fader/pan/automation/mute/solo/Mix from livemix.keys. Retain readers across continuous cuts, raster LRU, Adaptive Playback, and AVC with OpenCV fallback (`ASTROCUT_AVC_SEEK=0` for new readers). Consider GPU only when measurements justify it. Use at least four interleaved pairs due to laptop variability.

P-93 showed packet differences despite identical YUV. P-179 uses one x264 thread up to 76,800 pixels. Encoder cause unknown. Intel drivers previously failed on scale_d3d11 and vpp_qsv. Avoid -ss on lavfi input and apad after amix.

Still unverified at the original checkpoint were physical display and speakers, mouse drags for bins and motion paths, multiple monitors, Qt GPU presentation, and real VO. Ask before opening a microphone. Earlier limits include SDR in P-51 samples, unlocked bins, Timecode FX, and Bars and Tone waveforms. These notes record history and do not authorize implementation.
