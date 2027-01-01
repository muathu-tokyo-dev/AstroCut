<p align="center">
  <img src="docs/banner.svg" alt="AstroCut · Multitrack video editor for Windows" width="100%">
</p>

<h1 align="center"><img src="assets/icon.png" width="40" height="40" alt=""> AstroCut</h1>

<p align="center">
  Turn gameplay, streams, and long recordings into highlights on Windows and Linux.
</p>

<p align="center">
  <strong><a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.5.0/AstroCut-1.5.0-Portable.zip">Windows x64 portable ZIP · 385 MB</a></strong>
  · <a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.5.0/AstroCut-1.5.0-Windows-x64.exe">Single EXE · 373 MB</a>
  · <a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.5.0/AstroCut-1.5.0-Linux-x86_64.tar.gz">Linux x86-64 · 350 MB</a>
  · <a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/tag/v1.5.0">What's new in 1.5.0</a>
  · <a href="docs/README.md">Documentation</a>
</p>

**New Windows Setup builds** · Run the file ending in `-Setup-x64.exe`. Choose a parent directory with Browse or enter a new destination folder. Check the space estimate and choose Install or Cancel. Setup includes the application and requires no additional download. Launch from the installed folder or desktop shortcut. To remove the app, delete that folder and shortcut after closing it. Keep projects and recordings outside the installation folder. The original 1.5.0 single EXE linked above does not contain this wizard.

**Linux** · Follow the [Linux instructions](docs/linux.md), extract the entire archive and run `./AstroCut`. The Linux package includes Python and uses system FFmpeg and FFprobe.

**Windows** · Extract the portable ZIP and run the EXE inside. Keep the `_internal` folder next to the EXE. You can also run the single EXE, which unpacks at startup. Both builds include Python, FFmpeg and FFprobe. See the [release notes](docs/releases/1.5.0.md) for checks and known limits.

![The Solar Ridge project in AstroCut with Glow controls, the Program Monitor, and a multitrack timeline](docs/editor.png)

## Make your first cut

1. Press **Ctrl+I** to import media. Drag a clip from **Project** to the **Timeline**.
2. Press **Space** to play or pause. Use **C** for the Razor tool and **V** to return to Selection.
3. Drag a transition from **Effects** onto a cut. Adjust its timing in **Effect Controls**.
4. Press **Ctrl+S** to save your `.hcproj` and **Ctrl+M** to export. Keep your original media alongside the project.

GPU Preview defaults to **Auto**. Choose **GPU Preview → Preview Size** for lightweight playback, QHD, DCI 2K or sequence resolution up to 4K. Open the Program Monitor wrench menu and choose **GPU Preview → Auto, On or Off**. Your choice is saved on this computer. **Hardware Decoding (GPU)** must be enabled. **Playback Diagnostics** shows the active device and any fallback.

AstroCut remembers each sequence’s playhead, zoom, and scroll position on this computer. If playback stutters, try **1/2** preview resolution or proxies. Your export resolution stays the same.

## Voice Over Cleanup

Right-click an unlocked audio track header, choose **Voice Over Cleanup…** and press **Auto Clean**. Use a dedicated stereo-sequence voice track before syncing to picture. No script is required. Only enabled, unmuted clips on this track are included. Render nested sources to a WAV first.

Vietnamese and Whisper medium are selected initially. The first use downloads the chosen model. Recognition runs locally on CPU. Choose **Long pauses only** to skip recognition. The app looks for long quiet gaps, isolated hesitations, incomplete restarts and repeated takes. Ambiguous words and rapid stutters may remain. Deliberate repeats can be mistaken for retakes. Listen before applying.

Double-click an edit to hear it in the original. Switch between **Original** and **Cleaned** to compare. **Export WAV** saves a new stereo 48 kHz, 24-bit file. **Apply** creates a WAV under `Voice Overs` beside the project (under `Music/AstroCut` for an unsaved project), mutes the source track and adds **VO Cleaned** at the first included clip. Keep the WAV with the project. Other tracks stay in place, so later narration can move ahead of video or captions. Undo restores the original mix.
