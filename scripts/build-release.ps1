# Run from a checkout with setup.bat completed. Build tools stay outside the app environment.
param([string]$Output = (Join-Path $env:TEMP ("AstroCut-" + [guid]::NewGuid())),
      [string]$FFmpegRoot,
      [switch]$Folder,
      [switch]$Single,
      [switch]$Signed)
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
$oldPath = $env:PYTHONPATH
try {
    if ($Folder -and $Single) { throw 'Choose either -Folder or -Single' }
    if ($Signed) {
        if ($Single) { throw 'Use signed folder or Setup builds so native modules can be signed before packaging.' }
        . "$PSScriptRoot\windows-signing.ps1"
        $signing = Get-AstroCutSigningOptions
    }
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    if ((& $python -c "import platform; print(platform.machine())") -ne "AMD64") { throw "Use x64 Python" }
    $version = & $python -c "from editor import __version__; print(__version__)"
    if ($LASTEXITCODE -or !$version) { throw 'Cannot read AstroCut version' }
    # Use the matching static pair from Gyan 9.1 full, including its notices.
    if (!$FFmpegRoot) {
        $FFmpegRoot = Split-Path (Split-Path (Get-Command ffmpeg.exe -CommandType Application | Select-Object -First 1).Source)
    }
    $FFmpegRoot = (Resolve-Path -LiteralPath $FFmpegRoot).Path
    $expected = @{
        ffmpeg = '3AB4A9C404504EBFF6662D6A48661DB952F88EE7FB7D5949A711CAD7A763B2CF'
        ffprobe = 'FF181A5B52664AAE7A9F673C3A718440706B33511E8A3E38064FF4F21F1A7BED'
    }
    foreach ($tool in $expected.Keys) {
        $path = Join-Path $FFmpegRoot "bin/$tool.exe"
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected[$tool]) {
            throw "Unexpected $tool build. Use Gyan FFmpeg 9.1 full for Windows x64."
        }
    }
    if (!(Test-Path "$FFmpegRoot/LICENSE") -or !(Select-String -LiteralPath "$FFmpegRoot/README.txt" -Pattern '74e4393595' -Quiet)) {
        throw 'Expected the matching FFmpeg license and build notes.'
    }
    New-Item -ItemType Directory -Path $Output | Out-Null
    $Output = (Resolve-Path $Output).Path
    $tools = Join-Path $Output 'tools'
    & $python -m pip install --only-binary=:all: --target $tools pyinstaller==6.22.3
    if ($LASTEXITCODE) { throw 'PyInstaller setup failed' }
    $env:PYTHONPATH = $tools
    $shaders = Join-Path $Output 'shaders'
    & $python -m scripts.compile_shaders $shaders
    if ($LASTEXITCODE) { throw 'Compute shader compilation failed' }
    $name = "AstroCut-$version-Windows-x64"
    $layout = if ($Single) { '--onefile' } else { '--onedir' }
    & $python -m PyInstaller $layout --windowed --noupx --name $name --icon "$PWD/assets/icon.ico" `
        --specpath $Output --workpath "$Output/work" --distpath $Output `
        --add-data "$PWD/assets:assets" --add-binary "$PWD/editor/astro_*.dll:editor" `
        --add-data "$PWD/native/avc/COPYING.LGPLv2.1:native/avc" --add-data "$PWD/native/avc/LICENSE.mimalloc:native/avc" `
        --add-data "$FFmpegRoot/bin/ffmpeg.exe:ffmpeg/bin" --add-data "$FFmpegRoot/bin/ffprobe.exe:ffmpeg/bin" `
        --add-data "$FFmpegRoot/LICENSE:ffmpeg" --add-data "$FFmpegRoot/README.txt:ffmpeg" `
        --add-data "${shaders}:editor/shaders" --collect-all av --collect-data faster_whisper `
        --collect-binaries ctranslate2 --collect-binaries onnxruntime --copy-metadata faster-whisper main.py
    if ($LASTEXITCODE) { throw 'PyInstaller build failed' }
    $dist = if ($Single) { $Output } else { Join-Path $Output $name }
    $exe = Join-Path $dist "$name.exe"
    if ($Signed) {
        foreach ($module in 'astro_avc','astro_color','astro_core','astro_export','astro_matte') {
            Invoke-AstroCutSignature -File (Join-Path $dist "_internal/editor/$module.dll") -Options $signing
        }
        Invoke-AstroCutSignature -File $exe -Options $signing
        Export-AstroCutSignatureReport -Folder $dist -Report (Join-Path $Output 'windows-signatures.csv')
    }
    $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $name.exe" | Set-Content -Encoding ascii -LiteralPath "$exe.sha256"
    if ($Folder -or $Single) {
        Write-Output $exe
    } else {
        $zip = Join-Path $Output "AstroCut-$version-Portable.zip"
        & $python -c "import pathlib,shutil,sys; p=pathlib.Path(sys.argv[1]); shutil.make_archive(sys.argv[2][:-4],'zip',root_dir=p.parent,base_dir=p.name)" $dist $zip
        if ($LASTEXITCODE) { throw 'Portable ZIP creation failed' }
        $zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
        "$zipHash  $(Split-Path -Leaf $zip)" | Set-Content -Encoding ascii -LiteralPath "$zip.sha256"
        Write-Output $zip
        & "$PSScriptRoot\build-setup.ps1" -Version $version -Zip $zip -SignInstaller:$Signed
    }
} finally {
    $env:PYTHONPATH = $oldPath
    Pop-Location
}
