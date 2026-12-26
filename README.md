<p align="center">
  <img src="docs/banner.svg" alt="AstroCut · Multitrack video editor for Windows" width="100%">
</p>

<h1 align="center"><img src="assets/icon.png" width="40" height="40" alt=""> AstroCut</h1>

<p align="center">
  Turn gameplay, streams, and long recordings into highlights on Windows.
</p>

<p align="center">
  <strong><a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.3.0/AstroCut-1.3.0-Windows-x64.exe">Download for Windows x64 · 320 MB</a></strong>
  · <a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/tag/v1.3.0">What's new in 1.3.0</a>
  · <a href="docs/README.md">Documentation</a>
</p>

**Run the EXE and choose New Project.** Python, FFmpeg, and FFprobe are included. Startup may take a few seconds while the app unpacks its files.

![The Solar Ridge project in AstroCut with Glow controls, the Program Monitor, and a multitrack timeline](docs/editor.png)

## Make your first cut

1. Press **Ctrl+I** to import media. Drag a clip from **Project** to the **Timeline**.
2. Press **Space** to play or pause. Use **C** for the Razor tool and **V** to return to Selection.
3. Drag a transition from **Effects** onto a cut. Adjust its timing in **Effect Controls**.
4. Press **Ctrl+S** to save your `.hcproj` and **Ctrl+M** to export. Keep your original media alongside the project.

The [1.3.0 download](docs/releases/1.3.0.md) uses **GPU Preview (Experimental)** for the current session. Newer builds default to **Auto**. Open the Program Monitor wrench menu and choose **GPU Preview → Auto, On or Off**. Your choice is saved on this computer. **Hardware Decoding (GPU)** must be enabled. **Playback Diagnostics** shows the active device and any fallback.

AstroCut remembers each sequence’s playhead, zoom, and scroll position on this computer. If playback stutters, try **1/2** preview resolution or proxies. Your export resolution stays the same.
