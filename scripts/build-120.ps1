# Build and validate AstroCut 1.2.0 from the pinned release commit.
param([Parameter(Mandatory)][string]$Stage)
$ErrorActionPreference = 'Stop'
$repo = 'muathu-tokyo-dev/AstroCut'
$release = 'd617faa430cedae9f3b9fee8a2e4d2ed2cb21b55'
if ((git rev-parse HEAD) -ne $release) { throw 'Unexpected release commit' }
if (git status --porcelain --untracked-files=no) { throw 'Dirty release sources' }
New-Item -ItemType Directory -Path $Stage | Out-Null
$Stage = (Resolve-Path -LiteralPath $Stage).Path
$ff = Join-Path $Stage 'ffmpeg'
$assets = Join-Path $Stage 'assets'
$checks = Join-Path $Stage 'checks'
New-Item -ItemType Directory -Path "$ff/bin",$assets,"$checks/out" | Out-Null
$previous = 'AstroCut-1.1.2-Windows-x64.exe'
$hashes = @{
    $previous = '4BEE324D66ECA9687A58598D9D87EFC732568858654D73B0D9299FE58DF13BFF'
    'FFmpeg-9.1-build.txt' = '25B75C3AB76C07DDABC1D2312543B1D1795B1F745B349DB4C18E58A77E448EC8'
    'FFmpeg-9.1-source.tar.gz' = '4AE3618B0D38A14BB8F86A6B90DE63C4B6B55D4DE8E812A4900D07D2188B54DE'
    'FFmpeg-GPLv3.txt' = '8CEB4B9EE5ADEDDE47B31E975C1D90C73AD27B6B165A1DCD80C7C545EB65B903'
}
gh release download v1.1.2 --repo $repo --dir $Stage -p $previous -p 'FFmpeg-*'
if ($LASTEXITCODE) { throw 'Previous release download failed' }
foreach ($file in $hashes.Keys) {
    if ((Get-FileHash -LiteralPath "$Stage/$file").Hash -ne $hashes[$file]) { throw "Wrong hash for $file" }
    if ($file -ne $previous) { Copy-Item -LiteralPath "$Stage/$file" -Destination $assets }
}
Copy-Item "$Stage/FFmpeg-9.1-build.txt" "$ff/README.txt"
Copy-Item "$Stage/FFmpeg-GPLv3.txt" "$ff/LICENSE"
python -m venv .venv
if ($LASTEXITCODE) { throw 'venv failed' }
$py = (Resolve-Path .venv/Scripts/python.exe).Path
& $py -m pip install --only-binary=:all: -r requirements.txt pyinstaller==6.22.3
if ($LASTEXITCODE) { throw 'Dependencies failed' }
@'
import sys
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader
arc = CArchiveReader(sys.argv[1])
for name in ('ffmpeg.exe', 'ffprobe.exe'):
    key, = [k for k in arc.toc if k.replace(chr(92), '/') == 'ffmpeg/bin/' + name]
    (Path(sys.argv[2])/name).write_bytes(arc.extract(key))
'@ | & $py - "$Stage/$previous" "$ff/bin"
if ($LASTEXITCODE) { throw 'FFmpeg extraction failed' }
foreach ($tool in 'ffmpeg','ffprobe') {
    if (!(Select-String -LiteralPath scripts/build-release.ps1 -SimpleMatch (Get-FileHash "$ff/bin/$tool.exe").Hash -Quiet)) {
        throw "Unexpected $tool build"
    }
}
$env:PATH = "$ff\bin;$env:PATH"
$env:ASTROCUT_SETTINGS = "$checks/out/t.ini"
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = 'C:\Windows\Fonts'
$env:PYTHONIOENCODING = 'utf-8'
$env:ASTROCUT_SEEK_PROXY = '0'
$env:ASTROCUT_HW_DECODE = '0'
$env:OPENCV_OPENCL_RUNTIME = 'disabled'
function Get-AstroRegistrySnapshot {
    $parent = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Software')
    if (!$parent) { throw 'Cannot read registry' }
    try {
        if ('AstroCut' -notin $parent.GetSubKeyNames()) { return 'Key absent' }
    } finally { $parent.Close() }
    $lines = reg.exe query 'HKCU\Software\AstroCut' /s
    if ($LASTEXITCODE -or !($lines -match '^HKEY_CURRENT_USER')) { throw 'Registry read failed' }
    return ($lines -join [Environment]::NewLine)
}
$before = Get-AstroRegistrySnapshot
& "$ff/bin/ffmpeg.exe" -v error -f lavfi -i testsrc2=size=1280x720:rate=30:duration=8 -f lavfi -i sine=frequency=330:duration=8 -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$checks/sample.mp4"
if ($LASTEXITCODE) { throw 'Sample generation failed' }
foreach ($case in 'o3_test','r4_test','p150_test','p93_test','p100_test','frame_seek_test') {
    $log = "$checks/out/$case.log"
    & $py -u tests/cpu_runner.py "tests/manual/$case.py" $PWD.Path $checks *> $log
    $rc = $LASTEXITCODE
    Get-Content $log -Tail 12
    if ($rc -or !(Select-String $log -Pattern '^CPU_RUNNER ' -Quiet) -or (Select-String $log -Pattern '^DEVICE_BLOCKED' -Quiet) -or !(Select-String $log -Pattern '^(FAILS: 0|OK)$' -Quiet)) {
        throw "Failed $case"
    }
}
if ((Get-AstroRegistrySnapshot) -cne $before) { throw 'REG_CHANGED' }
Write-Output 'REG_SAME'
& ./scripts/build-release.ps1 -Output "$Stage/build" -FFmpegRoot $ff
if ($LASTEXITCODE) { throw 'Package build failed' }
$name = 'AstroCut-1.2.0-Windows-x64.exe'
$exe = "$Stage/build/$name"
if ((Get-FileHash $exe).Hash -ne ((Get-Content "$exe.sha256" -Raw) -split '\s+')[0]) { throw 'Invalid checksum' }
@'
import sys
from PyInstaller.archive.readers import CArchiveReader
a = CArchiveReader(sys.argv[1])
names = {n.replace(chr(92), '/') for n in a.toc}
assert {'ffmpeg/bin/ffmpeg.exe','ffmpeg/bin/ffprobe.exe','ffmpeg/LICENSE','ffmpeg/README.txt','assets/icon.ico'} <= names
modules = a.open_embedded_archive('PYZ.pyz').toc
assert {'editor.export_layers','editor.timeline','editor.panels.monitors','editor.panels.effect_controls'} <= modules.keys()
'@ | & $py - $exe
if ($LASTEXITCODE) { throw 'Incomplete package' }
Copy-Item $exe,"$exe.sha256" $assets
Copy-Item docs/releases/1.2.0.md "$Stage/notes.md"
