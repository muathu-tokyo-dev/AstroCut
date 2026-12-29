# AstroCut for Linux x86-64

Target desktop: Ubuntu 24.04 x86-64 with X11 or XWayland. This package includes Python, PyQt6, headless OpenCV, PyAV and faster-whisper. FFmpeg and FFprobe come from your distribution.

Install the dependencies on Ubuntu 24.04.

```bash
sudo apt update
sudo apt install ffmpeg libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xinerama0 libxcb-render-util0 libgl1 libegl1 libopengl0 libpulse0 libasound2t64 libglib2.0-0t64 libpipewire-0.3-0t64
```

Download the Linux archive and its checksum from the private release. Run these commands in your download directory.

```bash
sha256sum -c AstroCut-1.5.0-Linux-x86_64.tar.gz.sha256
tar -xzf AstroCut-1.5.0-Linux-x86_64.tar.gz
./AstroCut-1.5.0-Linux-x86_64/AstroCut
```

Keep the folder together. Run as a regular desktop user. To open a project, pass a .hcproj path to the launcher. For a Windows project, copy your media and relink paths on Linux. Work on a copy to preserve the original links.

Right-click the header of an unlocked audio track and choose **Voice Over Cleanup…**. The first use downloads the selected Whisper model. Choose **Long pauses only** to work without a model. Check the original and cleaned audio before applying. The Windows D3D11 and WASAPI paths are unavailable.

## GPU preview and export

Use the Linux GPU build from the **Linux desktop** workflow. The original 1.5.0 release archive predates this feature. Extract the new build in a separate directory.

- **Program Monitor → Hardware Decoding (GPU)** enables hardware playback. Keep **Prefer GPU for H.264 Playback** checked for AVC. On startup AstroCut tests H.264, HEVC, VP9 and AV1 separately. It tries accessible VA-API render nodes first, then NVIDIA CUDA device 0. Decoding and scaling happen on the device before frames return to the CPU. Open **Playback Diagnostics** during playback to see the active path. A stream that fails or takes over five seconds to start switches to software.
- **Export → Encoding Settings → Performance → Auto** selects a working encoder for H.264 or HEVC. FFmpeg tests NVENC, VA-API and QSV before offering them. If the selected encoder fails during an automatic 8-bit export, AstroCut retries once from the beginning in software. Explicit hardware selections report errors. Choose **Software Encoding** to bypass hardware encoding.
- Install the video drivers for your GPU and use an FFmpeg build with the corresponding decoder, scaling filter and encoder. For Intel or AMD, check access to `/dev/dri/renderD*` and test with `vainfo`. NVIDIA requires NVDEC, CUDA scaling and NVENC for both paths. Restart AstroCut after a driver change.
- The accelerated preview path targets ordinary SDR video with even preview dimensions. Proxies, paused seeks and unsupported media can use other readers. Export composition and effects run on the CPU. Direct D3D11 rendering and Main10 HDR export remain Windows features.

Settings use the Qt user configuration. The launcher puts recovery data under `$XDG_DATA_HOME/AstroCut` (default `~/.local/share/AstroCut`) and working files under `$XDG_CACHE_HOME/AstroCut/tmp` (default `~/.cache/AstroCut/tmp`). Keep generated WAVs and the original recordings with your project.
