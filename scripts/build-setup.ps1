# Wrap the verified portable ZIP, preserving the standalone and portable outputs.
param([Parameter(Mandatory)][string]$Zip, [Parameter(Mandatory)][string]$Version,
      [switch]$SignInstaller)
$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Expected a numeric release version' }
if ($SignInstaller) {
    . "$PSScriptRoot\windows-signing.ps1"
    $signing = Get-AstroCutSigningOptions
}
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$dir = Split-Path -Parent $Zip
$hash = (Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash
if (Test-Path -LiteralPath "$Zip.sha256") {
    if (((Get-Content -LiteralPath "$Zip.sha256" -Raw) -split '\s+')[0] -ne $hash) {
        throw 'Portable ZIP checksum mismatch'
    }
}
$cfg = Join-Path $dir "SetupBuildInfo-$Version.cs"
$exe = Join-Path $dir "AstroCut-$Version-Setup-x64.exe"
$icon = (Resolve-Path (Join-Path $PSScriptRoot '../assets/icon.ico')).Path
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (!(Test-Path $compiler)) { throw 'Install the Windows .NET Framework 4.8 build tools' }
$source = 'internal static class BuildInfo { public const string Digest = "' + $hash + '"; public const string Version = "' + $Version + '"; }'
Set-Content -LiteralPath $cfg -Encoding ascii -Value $source
& $compiler /nologo /optimize+ /target:winexe /platform:x64 /codepage:65001 "/out:$exe" "/win32icon:$icon" `
    "/win32manifest:$PSScriptRoot\Setup.manifest" "/resource:$Zip,Portable.zip" `
    /reference:System.IO.Compression.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
    /reference:Microsoft.CSharp.dll "$PSScriptRoot\Setup.cs" $cfg
if ($LASTEXITCODE) { throw 'Setup compilation failed' }
if ($SignInstaller) { Invoke-AstroCutSignature -File $exe -Options $signing }
$digest = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
"$digest  $(Split-Path -Leaf $exe)" | Set-Content -LiteralPath "$exe.sha256" -Encoding ascii
Write-Output $exe
