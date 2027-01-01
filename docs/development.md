# Running and building AstroCut

For the ready-to-run Windows app, see the [quick start](../README.md). The steps below are for contributors.

## Run from source

Install [64-bit Python 3.11 or later](https://www.python.org/downloads/windows/) and [FFmpeg 5 or later](https://ffmpeg.org/download.html). Put both `ffmpeg.exe` and `ffprobe.exe` on `PATH` or in the checkout's `ffmpeg\bin` folder.

```powershell
git clone https://github.com/muathu-tokyo-dev/AstroCut.git
Set-Location AstroCut
.\setup.bat
.\run.bat
```

Setup creates `.venv` and installs the [dependencies](../requirements.txt). Use `run.bat` for subsequent launches.

## Build the Windows executable

Run setup first. The [build script](../scripts/build-release.ps1) expects the **Gyan 9.1 full static x64 build** from [Gyan's FFmpeg builds](https://www.gyan.dev/ffmpeg/builds/). It verifies the SHA-256 hashes of both tools. Other versions may work for editing but will fail that check.

If `ffmpeg.exe` is on `PATH`, run this command from the repository root.

```powershell
.\scripts\build-release.ps1
```

For an extracted distribution, pass the directory containing `bin\ffmpeg.exe`, `bin\ffprobe.exe`, `LICENSE`, and `README.txt`.

```powershell
.\scripts\build-release.ps1 -FFmpegRoot "C:\Tools\ffmpeg-9.1-full_build"
```

The build also compiles five compute shaders with the Windows D3D compiler. These are bundled with the application. Running from source uses the same shader text. The optional color kernel in `native/core/color.cpp` is built by `native/core/build.sh`. The 1.3.1 test binary used Zig 0.14.1 with `zig c++ -target x86_64-windows-gnu -std=c++20 -O3 -ffp-contract=off -Wall -Wextra -Werror -shared -s native/core/color.cpp -o editor/astro_color.dll`. Removing this kernel selects the NumPy and OpenCV reference implementations.

The default build produces a portable ZIP and an offline Setup EXE with separate SHA-256 files. It requires the Windows .NET Framework 4.8 C# compiler. Setup embeds that ZIP as a resource. To wrap a previously verified portable ZIP without rebuilding the app, run `./scripts/build-setup.ps1 -Version 1.5.0 -Zip C:\Build\AstroCut-1.5.0-Portable.zip`. Use `-Single` on build-release.ps1 for the previous self-extracting one-file executable. Pass `-Folder` for a Windows executable that loads its bundled dependencies directly. Keep the entire output folder together, including `_internal`. This avoids unpacking the runtime and both FFmpeg tools at each launch. The adjacent checksum covers the EXE only. For portable delivery, archive the full output directory and checksum the ZIP separately. The folder build still uses the normal per-user settings and cache locations.

## Verify a download

Download the EXE and its `.sha256` file from the same [release](https://github.com/muathu-tokyo-dev/AstroCut/releases). In PowerShell, run the following in the download folder. A matching checksum returns `True`.

```powershell
$file = "AstroCut-1.5.0-Windows-x64.exe"
$expected = ((Get-Content "$file.sha256" -Raw) -split '\s+')[0]
(Get-FileHash $file -Algorithm SHA256).Hash -eq $expected
```

The Windows package runs FFmpeg and FFprobe as separate programs. Release 1.5.0 includes the [GPLv3 license](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.5.0/FFmpeg-GPLv3.txt), [build configuration](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.5.0/FFmpeg-9.1-build.txt), and [FFmpeg source archive](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.5.0/FFmpeg-9.1-source.tar.gz).

## Testing and contributions

Read the [test guide](../TEST_GUIDE.md) before running tests. Include the Windows and AstroCut versions, codec, frame rate, reproduction steps, and expected behavior in bug reports. For playback or export issues, include the preview resolution and the timecode of the problem.

Write GitHub documentation and release notes in English. Keep command names, API identifiers, and measurements intact.
