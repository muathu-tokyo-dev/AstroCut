# Win64, Zig 0.14.1. Only the public headers are needed from FFmpeg.
param(
    [Parameter(Mandatory=$true)][string] $Archive,
    [string] $Zig = 'zig'
)
$ErrorActionPreference = 'Stop'
$sha = '8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac'
if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $sha) {
    throw 'Expected the official ffmpeg-8.1.4.tar.xz'
}
$work = Join-Path ([IO.Path]::GetTempPath()) ('astro-headers-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
tar.exe -xf $Archive -C $work ffmpeg-8.1.4/libavcodec ffmpeg-8.1.4/libavutil
if ($LASTEXITCODE) { throw 'Cannot extract headers' }
$src = Join-Path $work 'ffmpeg-8.1.4'
Set-Content "$src/libavutil/avconfig.h" -Encoding ascii -Value @(
    '#define AV_HAVE_BIGENDIAN 0', '#define AV_HAVE_FAST_UNALIGNED 1'
)
& $Zig cc -x c++ -target x86_64-windows-gnu -fno-exceptions -fno-rtti -std=c++17 -O2 -s -shared -I $src `
    "$PSScriptRoot/encoder.cpp" -o "$work/astro_export.dll"
if ($LASTEXITCODE) { throw 'Cannot compile GPU export' }
Copy-Item -LiteralPath "$work/astro_export.dll" -Destination "$PSScriptRoot/../../editor/astro_export.dll"
