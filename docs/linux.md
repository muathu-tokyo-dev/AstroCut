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

Right-click the header of an unlocked audio track and choose **Voice Over Cleanup…**. The first use downloads the selected Whisper model. Choose **Long pauses only** to work without a model. Check the original and cleaned audio before applying. The Windows D3D11 and WASAPI paths are unavailable. Use software preview and export.

Settings use the Qt user configuration. The launcher puts recovery data under `$XDG_DATA_HOME/AstroCut` (default `~/.local/share/AstroCut`) and working files under `$XDG_CACHE_HOME/AstroCut/tmp` (default `~/.cache/AstroCut/tmp`). Keep generated WAVs and the original recordings with your project.
