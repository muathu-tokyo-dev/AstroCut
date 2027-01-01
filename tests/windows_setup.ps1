# Run in Windows PowerShell 5.1 with an unused local test directory.
param([Parameter(Mandatory)][string]$Exe,[Parameter(Mandatory)][string]$Scratch)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms,System.Drawing,System.IO.Compression
$exePath = (Resolve-Path -LiteralPath $Exe).Path
$dir = (New-Item -ItemType Directory -Path $Scratch -ErrorAction Stop).FullName
$dest = [IO.Path]::Combine($dir, 'AstroCut Tiếng Việt')
$assembly = [Reflection.Assembly]::LoadFile($exePath)
$flags = [Reflection.BindingFlags]'Instance,NonPublic,Public'
$setup = $assembly.GetType("Setup")
$window = [Activator]::CreateInstance($setup,$true)
$path = $setup.GetField("path",$flags).GetValue($window)
$button = $setup.GetField("install",$flags).GetValue($window)
$package = $setup.GetField("package",$flags).GetValue($window)
$type = $package.GetType()
$required = $type.GetField('Required',$flags).GetValue($package)
$bytes = $type.GetField('Bytes',$flags).GetValue($package)
$path.Text = $dir
if ($button.Enabled) {throw 'Existing folder accepted'}
$path.Text = 'relative'
if ($button.Enabled) {throw 'Relative folder accepted'}
$path.Text = $dest
if (!$button.Enabled) {throw $setup.GetField("disk",$flags).GetValue($window).Text}
$window.Close()
if (Test-Path -LiteralPath $dest) {throw 'Cancel wrote files'}
$fits = $type.GetMethod('Fits',$flags)
if ($fits.Invoke($package,@([long]($required-1))) -or !$fits.Invoke($package,@([long]$required))) {throw 'Space threshold failed'}
$free = $type.GetMethod('Available',$flags).Invoke($package,@($dest))
"App $bytes bytes, required $required bytes, available $free bytes"
$method = $type.GetMethod("Install",$flags)
$failed = $false
try { $method.Invoke($package,@($dest,[Action[int]]{throw 'Test interruption'})) }
catch { $failed=$true }
if (!$failed -or (Get-ChildItem -Force -LiteralPath $dir)) {throw 'Rollback failed'}
$installed = $method.Invoke($package,@($dest,[Action[int]]{param($n)}))
if (!(Test-Path -LiteralPath $installed -PathType Leaf)) {throw 'No executable'}
$zip = [IO.Compression.ZipArchive]::new($assembly.GetManifestResourceStream("Portable.zip"))
$count = 0
try {
    foreach ($entry in $zip.Entries) {
        if (!$entry.Name) {continue}
        $target = Join-Path $dest ($entry.FullName -split '/',2)[1]
        $inputStream = $entry.Open()
        try { $expected=(Get-FileHash -InputStream $inputStream -Algorithm SHA256).Hash }
        finally { $inputStream.Dispose() }
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $expected) {throw "Mismatch $target"}
        $count++
    }
} finally { $zip.Dispose() }
$failed=$false
try { $method.Invoke($package,@($dest,[Action[int]]{param($n)})) }
catch { $failed=$true }
if (!$failed) {throw 'Existing install overwritten'}
"OK Cancel, invalid path, disk threshold, rollback, Unicode path, overwrite guard, $count files verified"
