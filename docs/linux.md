# AstroCut for Linux x86-64

Use an x86-64 desktop with X11 or XWayland. Ubuntu 24.04 passed the packaged app tests. Debian 13 and Fedora 43 passed the Home and font checks with the same archive in containers. This package includes Python, PyQt6, headless OpenCV, PyAV and faster-whisper. FFmpeg and FFprobe come from your distribution.

Install the dependencies on Ubuntu 24.04 or Debian 13. Mesa is optional on systems with a working vendor EGL driver.

```bash
sudo apt update
sudo apt install ffmpeg libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xinerama0 libxcb-render-util0 libgl1 libegl1 libegl-mesa0 libgl1-mesa-dri libopengl0 libpulse0 libasound2t64 libglib2.0-0t64 libpipewire-0.3-0t64
```

On Fedora 43, install the runtime packages with DNF.

```bash
sudo dnf install ffmpeg-free xcb-util-cursor libxkbcommon-x11 xcb-util-wm xcb-util-keysyms xcb-util-renderutil libglvnd-glx libglvnd-egl libglvnd-opengl pulseaudio-libs alsa-lib glib2 pipewire-libs fontconfig
```

Available codecs vary by distribution and FFmpeg build. Check `ffmpeg -encoders` for the formats you need. The Fedora and Debian checks cover desktop startup and text rendering. They do not certify encoding or hardware acceleration.

Use the font-enabled Linux archive and matching checksum from the private Linux desktop build. The original release archive predates bundled fonts. Run these commands in your download directory.

```bash
sha256sum -c AstroCut-1.5.0-Linux-x86_64.tar.gz.sha256
tar -xzf AstroCut-1.5.0-Linux-x86_64.tar.gz
./AstroCut-1.5.0-Linux-x86_64/AstroCut
```

Keep the folder together. Run the new launcher from a fresh extraction. The launcher locates bundled DejaVu and Noto Sans CJK fonts in `assets/fonts`. Qt also registers these fonts in the application, including substitutions for Segoe UI and Consolas. This does not change the system font configuration. The font licenses are next to the fonts. Run as a regular desktop user. To open a project, pass a .hcproj path to the launcher. For a Windows project, copy your media and relink paths on Linux. Work on a copy to preserve the original links.

Right-click the header of an unlocked audio track and choose **Voice Over Cleanup…**. The first use downloads the selected Whisper model. Choose **Long pauses only** to work without a model. Check the original and cleaned audio before applying. The Windows D3D11 and WASAPI paths are unavailable.

## GPU preview and export

Use the Linux GPU build from the **Linux desktop** workflow. The original 1.5.0 release archive predates this feature. Extract the new build in a separate directory.

- **Program Monitor → Hardware Decoding (GPU)** enables hardware playback. Keep **Prefer GPU for H.264 Playback** checked for AVC. On startup AstroCut tests H.264, HEVC, VP9 and AV1 separately. It tries accessible VA-API render nodes first, then NVIDIA CUDA device 0. Decoding and scaling happen on the device before frames return to the CPU. Open **Playback Diagnostics** during playback to see the active path. A stream that fails or takes over five seconds to start switches to software.
- **Export → Encoding Settings → Performance → Auto** selects a working encoder for H.264 or HEVC. FFmpeg tests NVENC, VA-API and QSV before offering them. If the selected encoder fails during an automatic 8-bit export, AstroCut retries once from the beginning in software. Explicit hardware selections report errors. Choose **Software Encoding** to bypass hardware encoding.
- Install the video drivers for your GPU and use an FFmpeg build with the corresponding decoder, scaling filter and encoder. For Intel or AMD, check access to `/dev/dri/renderD*` and test with `vainfo`. NVIDIA requires NVDEC, CUDA scaling and NVENC for both paths. Restart AstroCut after a driver change.
- The accelerated preview path targets ordinary SDR video with even preview dimensions. Proxies, paused seeks and unsupported media can use other readers. Direct D3D11 rendering and Main10 HDR export remain Windows features.

### Effects and compositing

Choose **Program Monitor → GPU Preview** or **Export → Encoding Settings → GPU Rendering**. These settings are independent of video decoding and encoding. The archive bundles ModernGL. Install a working EGL driver with OpenGL 3.3 or newer. The normal application rejects software GL renderers.

- **Auto** warms up the shader for eligible scenes of at least 640 × 360 pixels. A second trial compares elapsed rendering time and pixels with CPU output using the same decoded frames. It keeps OpenGL if faster and the largest channel difference is at most 4 out of 255. The trial includes upload and readback. Results are cached per renderer and layer combination.
- **On** requests OpenGL even for smaller or slower scenes. **Off** selects the CPU renderer. Playback Diagnostics shows OpenGL under Image Processing when active. The export summary identifies jobs that used OpenGL.
- Supported inputs include up to eight fitted, opaque SDR video or still layers and adjustment layers. Supported operations include opacity, integer-aligned positioning and scaling, horizontal and vertical flips, basic Lumetri tone controls, curves, exposure, gamma, levels, brightness/contrast, invert, solarize, posterize and final black and white. Blend modes include Normal, Multiply, Screen, Darken, Lighten, Difference, Exclusion and Add.
- A final Gaussian Blur on a normal video or still layer supports horizontal, vertical and both axes, with or without repeated edges, up to six source pixels of sigma. Larger blurs, masks, alpha sources, rotations, text, nested sequences, advanced color settings and unsupported effect combinations use the existing CPU renderer. Plain video backgrounds retain CPU area filtering before upload when reduced.
- The graphics worker runs in a separate process. If startup or rendering fails, AstroCut redraws on the CPU and stops using that worker. The current path uploads decoded pixels and reads back one finished picture per frame.

Settings use the Qt user configuration. The launcher puts recovery data under `$XDG_DATA_HOME/AstroCut` (default `~/.local/share/AstroCut`) and working files under `$XDG_CACHE_HOME/AstroCut/tmp` (default `~/.cache/AstroCut/tmp`). Keep generated WAVs and the original recordings with your project.
