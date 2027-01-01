# Authenticode release support. No certificate or private key is stored in this repository.
function Get-AstroCutSigningOptions {
    $thumb = $env:ASTROCUT_SIGN_THUMBPRINT
    $metadata = $env:ASTROCUT_SIGN_METADATA
    if ([bool]$thumb -eq [bool]$metadata) {
        throw 'For -Signed select one signing identity: ASTROCUT_SIGN_THUMBPRINT or ASTROCUT_SIGN_METADATA.'
    }
    if ($thumb) {
        if ($thumb -notmatch '^[0-9a-fA-F]{40}$') { throw 'Invalid certificate thumbprint.' }
        $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
            Where-Object { $_.Thumbprint -eq $thumb -and $_.HasPrivateKey }
        if (!$cert -or $cert.NotAfter -lt (Get-Date) -or $cert.NotBefore -gt (Get-Date) -or
            $cert.Issuer -eq $cert.Subject -or !$cert.Verify()) {
            throw 'Provide a current, trusted code-signing certificate with its private key in CurrentUser\My.'
        }
        $identity = @('/sha1', $thumb)
    } else {
        $metadata = (Resolve-Path -LiteralPath $metadata).Path
        $library = (Resolve-Path -LiteralPath $env:ASTROCUT_SIGN_DLIB).Path
        $identity = @('/dlib', $library, '/dmdf', $metadata)
    }
    $tool = (Get-Command signtool.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $timestamp = $env:ASTROCUT_TIMESTAMP_URL
    if (!$timestamp) { $timestamp = 'https://timestamp.acs.microsoft.com' }
    if ($timestamp -notmatch '^https://') { throw 'Provide an HTTPS RFC 3161 timestamp URL.' }
    return @{ Tool=$tool; Identity=$identity; Timestamp=$timestamp; Thumbprint=$thumb }
}

function Invoke-AstroCutSignature {
    param([Parameter(Mandatory)][string]$File, [Parameter(Mandatory)][hashtable]$Options)
    $target = (Resolve-Path -LiteralPath $File).Path
    $identity = $Options.Identity
    $tool = $Options.Tool
    & $tool sign /fd SHA256 /tr $Options.Timestamp /td SHA256 @identity $target
    if ($LASTEXITCODE) { throw "Signing failed for $target" }
    & $tool verify /pa /all /tw $target
    if ($LASTEXITCODE) { throw "Signature verification failed for $target" }
    $result = Get-AuthenticodeSignature -LiteralPath $target
    if ($result.Status -ne 'Valid' -or !$result.TimeStamperCertificate -or
        ($Options.Thumbprint -and $result.SignerCertificate.Thumbprint -ne $Options.Thumbprint)) {
        throw "Invalid publisher or missing timestamp on $target"
    }
}

function Export-AstroCutSignatureReport {
    param([Parameter(Mandatory)][string]$Folder, [Parameter(Mandatory)][string]$Report)
    $root = (Resolve-Path -LiteralPath $Folder).Path.TrimEnd('\')
    $rows = @(Get-ChildItem -LiteralPath $root -Recurse -File |
        Where-Object { $_.Extension -in '.exe','.dll','.pyd' } |
        ForEach-Object {
            $auth = Get-AuthenticodeSignature -LiteralPath $_.FullName
            [PSCustomObject]@{
                Path = $_.FullName.Substring($root.Length+1)
                Status = $auth.Status.ToString()
                Publisher = $auth.SignerCertificate.Subject
                SHA256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
            }
        })
    $rows | Export-Csv -NoTypeInformation -Encoding UTF8 -LiteralPath $Report
    $unverified = @($rows | Where-Object { $_.Status -ne 'Valid' })
    if ($unverified.Count) {
        Write-Warning "$($unverified.Count) binaries lack a valid signature. Review $Report before distribution."
    }
}
