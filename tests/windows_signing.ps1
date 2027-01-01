# Run in a fresh Windows PowerShell process. These checks never sign a file.
param([Parameter(Mandatory)][string]$ReleaseFolder)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. "$root\scripts\windows-signing.ps1"

function Assert-AstroCutRejection([scriptblock]$Build, [string]$Reason) {
    try { & $Build }
    catch {
        if ($_.Exception.Message -notlike "*$Reason*") { throw }
        Write-Output "OK rejected: $Reason"
        return
    }
    throw "Expected rejection: $Reason"
}

$oldThumb = $env:ASTROCUT_SIGN_THUMBPRINT
$oldMetadata = $env:ASTROCUT_SIGN_METADATA
$dir = Join-Path $env:TEMP ("AstroCut-sign-test-" + [guid]::NewGuid())
try {
    $env:ASTROCUT_SIGN_METADATA = $null
    $env:ASTROCUT_SIGN_THUMBPRINT = $null
    Assert-AstroCutRejection { & "$root\scripts\build-release.ps1" -Signed -Output $dir } 'select one signing identity'
    Assert-AstroCutRejection { & "$root\scripts\build-release.ps1" -Signed -Single -Output $dir } 'signed folder'
    Assert-AstroCutRejection { & "$root\scripts\build-setup.ps1" -SignInstaller -Zip 'missing.zip' -Version '1.0.0' } 'select one signing identity'
    $env:ASTROCUT_SIGN_THUMBPRINT = 'invalid'
    Assert-AstroCutRejection { Get-AstroCutSigningOptions } 'Invalid certificate thumbprint'
    $env:ASTROCUT_SIGN_METADATA = 'example.json'
    Assert-AstroCutRejection { Get-AstroCutSigningOptions } 'select one signing identity'
    $env:ASTROCUT_SIGN_METADATA = $null
    $env:ASTROCUT_SIGN_THUMBPRINT = '0' * 40
    Assert-AstroCutRejection { Get-AstroCutSigningOptions } 'trusted code-signing certificate'
    if (Test-Path -LiteralPath $dir) { throw 'Unexpected build output after failed preflight' }
    $report = "$dir.csv"
    Export-AstroCutSignatureReport -Folder $ReleaseFolder -Report $report
    $rows = Import-Csv -LiteralPath $report
    $expected = @(Get-ChildItem -LiteralPath $ReleaseFolder -Recurse -File | Where-Object { $_.Extension -in '.dll','.exe','.pyd' })
    if (!$rows -or $rows.Count -ne $expected.Count) { throw 'Missing signature records' }
    foreach ($row in $rows) {
        if (!$row.Status -or $row.SHA256 -notmatch '^[0-9a-f]{64}$' -or [IO.Path]::IsPathRooted($row.Path)) {
            throw "Bad signature record for $($row.Path)"
        }
    }
    Write-Output "OK $($rows.Count) signature records in $report"
} finally {
    $env:ASTROCUT_SIGN_THUMBPRINT = $oldThumb
    $env:ASTROCUT_SIGN_METADATA = $oldMetadata
}
