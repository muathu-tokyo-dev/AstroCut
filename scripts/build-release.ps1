# Run from a checkout with setup.bat completed. Build tools stay outside the app environment.
param([string]$Output = (Join-Path $env:TEMP ("AstroCut-" + [guid]::NewGuid())))
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
$oldPath = $env:PYTHONPATH
try {
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    if ((& $python -c "import platform; print(platform.machine())") -ne "AMD64") { throw "Use x64 Python" }
    $version = & $python -c "from editor import __version__; print(__version__)"
    if ($LASTEXITCODE -or !$version) { throw 'Cannot read AstroCut version' }
    New-Item -ItemType Directory -Path $Output | Out-Null
    $Output = (Resolve-Path $Output).Path
    $tools = Join-Path $Output 'tools'
    & $python -m pip install --only-binary=:all: --target $tools pyinstaller==6.22.3
    if ($LASTEXITCODE) { throw 'PyInstaller setup failed' }
    $env:PYTHONPATH = $tools
    $name = "AstroCut-$version-Windows-x64"
    & $python -m PyInstaller --onefile --windowed --noupx --name $name --icon "$PWD/assets/icon.ico" `
        --specpath $Output --workpath "$Output/work" --distpath $Output `
        --add-data "$PWD/assets:assets" --add-binary "$PWD/editor/astro_*.dll:editor" `
        --add-data "$PWD/native/avc/COPYING.LGPLv2.1:native/avc" --add-data "$PWD/native/avc/LICENSE.mimalloc:native/avc" `
        --collect-all av main.py
    if ($LASTEXITCODE) { throw 'PyInstaller build failed' }
    $exe = Join-Path $Output "$name.exe"
    $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $name.exe" | Set-Content -Encoding ascii -LiteralPath "$exe.sha256"
    Write-Output $exe
} finally {
    $env:PYTHONPATH = $oldPath
    Pop-Location
}
