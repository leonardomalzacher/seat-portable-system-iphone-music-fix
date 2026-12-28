<#
SEAT Portable System - iPhone Bluetooth music fix

  .\fix.ps1 -Drive E: status     show whether the unit has the original or the patched file (writes nothing)
  .\fix.ps1 -Drive E: install    back up the original to .\backup, then patch it
  .\fix.ps1 -Drive E: revert     put the original back from .\backup

Changes exactly one file on the unit: BT\PhoneApplication.exe (101 bytes; version 7.16.8 build 314 only).
Any other version is refused. Read README.md first.

  -Port <folder>   for other versions, experts only: use the output folder of tools\build_patch.py instead of the
                   built-in patch. Needed for status, install and revert. Read docs\porting.md first.
#>
param(
    [Parameter(Position = 0)] [ValidateSet('status', 'install', 'revert')] [string]$Action = 'status',
    [Parameter(Mandatory = $true)] [string]$Drive,
    [string]$BackupDir,
    [string]$Port,
    [switch]$SkipLabelCheck   # only for testing against a copy in a normal folder
)
$ErrorActionPreference = 'Stop'
if (-not $BackupDir) { $BackupDir = Join-Path $PSScriptRoot 'backup' }
$BackupDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupDir)
$ORIG_SHA = '5BB92B9A303149B4EA2183CAAC761B6E92894F88A591528C4F07D2A830FBA5D0'
$NEW_SHA  = 'BF6AD983F346EFD50162E6369926F7618B7337DC18F2790F16A7A32F2D16371D'

# file offset, original bytes, new bytes
$CAVE = '38402DE91530DDE5000053E31000000A3C00A0E30131F8EB0040B0E10C00000A0010A0E3BE0BFCEB30309FE50120A0E3382084E5003084E5040084E2B997F8EB00408DE518309FE5000093E50D10A0E1D0ECFBEB3840BDE838309DE51EFF2FE12C00280018CC3100'
$PATCH = @(
    @(0x18BA98, '38309DE5', 'A03A03EB'),                  # OnServiceSearch: branch to the added code
    @(0x25A520, ('00' * 104), $CAVE),                     # added code (unused space at the end of .text)
    @(0x200,    '14A12500', '00A22500'),                  # .text VirtualSize
    @(0x278,    '58280100', '60280100'),                  # .pdata VirtualSize
    @(0x30EA58, '0000000000000000', '20B12600011A0040'),  # .pdata entry for the added code
    @(0x194,    '58280100', '60280100')                   # exception directory size
)

function Get-Sha([string]$p) { (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash }
function ConvertFrom-Hex([string]$h) {
    $b = New-Object byte[] ($h.Length / 2)
    for ($i = 0; $i -lt $b.Length; $i++) { $b[$i] = [Convert]::ToByte($h.Substring(2 * $i, 2), 16) }
    , $b
}
function Copy-Verified([string]$from, [string]$to, [string]$hash) {
    Copy-Item -LiteralPath $from -Destination $to -Force
    if ((Get-Sha $to) -ne $hash) { throw "read-back check failed for $to" }
}

function Restore-Original([string]$Prefix) {
    try { Copy-Verified $backup $target $ORIG_SHA; Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue }
    catch {
        throw "$Prefix Restoring the original FAILED: $($_.Exception.Message) DO NOT restart the unit. Close other programs and run revert again, or copy $backup to $target by hand."
    }
}

if ($Port) {
    $Port = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Port)
    $m = Get-Content -Raw -LiteralPath (Join-Path $Port 'manifest.json') | ConvertFrom-Json
    $portFile = Join-Path $Port 'PhoneApplication.patched.exe'
    if ("$($m.sha256_original)" -notmatch '^[0-9A-F]{64}$' -or (Get-Sha $portFile) -ne $m.sha256_patched) {
        throw "$Port is not a valid output folder of tools\build_patch.py"
    }
    $ORIG_SHA = $m.sha256_original; $NEW_SHA = $m.sha256_patched
    Write-Host "Using port '$($m.profile)' for version '$($m.file_version)', status: $($m.status)"
}

if ($Drive -match '^[A-Za-z]:?$') { $Drive = $Drive.Substring(0, 1) + ':\' }
if (-not $SkipLabelCheck) {
    if ($Drive -notmatch '^[A-Za-z]:\\$') { throw "-Drive must be a drive letter such as E:" }
    if (-not (Test-Path -LiteralPath $Drive)) { throw "Drive $Drive not found. Is the unit switched on, connected and in USB mode?" }
    $label = ([IO.DriveInfo]$Drive).VolumeLabel
    if ($label -cne 'NAVIGON') { throw "$Drive has the label '$label', expected 'NAVIGON'. Wrong drive?" }
}
$target = Join-Path (Join-Path $Drive 'BT') 'PhoneApplication.exe'
$backup = Join-Path $BackupDir ('PhoneApplication.original.' + $ORIG_SHA.Substring(0, 8) + '.exe')
# exists only while a write is running, so a leftover one means that the write was interrupted
$marker = Join-Path $BackupDir ('write-in-progress.' + $ORIG_SHA.Substring(0, 8) + '.txt')
if (-not (Test-Path -LiteralPath $target)) { throw "$target not found" }
$hash = Get-Sha $target
$state = if ($hash -eq $ORIG_SHA) { 'ORIGINAL' } elseif ($hash -eq $NEW_SHA) { 'PATCHED' } else { 'UNKNOWN' }
Write-Host "$target is $state ($hash)"

$interrupted = $state -eq 'UNKNOWN' -and (Test-Path -LiteralPath $marker)
if ($interrupted) { Write-Host 'The last write was INTERRUPTED. Do not restart the unit. Run revert.' }

if ($Action -eq 'status') { return }

if ($Action -eq 'install') {
    if ($state -eq 'PATCHED') { Write-Host 'Nothing to do.'; return }
    if ($interrupted) { throw 'Run revert first. Nothing was changed.' }
    if ($state -ne 'ORIGINAL') { throw 'This is not the supported version. Nothing was changed. Run tools\check_unit.py or see docs\porting.md.' }

    New-Item -ItemType Directory -Force $BackupDir | Out-Null
    if (-not (Test-Path -LiteralPath $backup) -or (Get-Sha $backup) -ne $ORIG_SHA) { Copy-Verified $target $backup $ORIG_SHA }
    Write-Host "Backup: $backup"

    if ($Port) {
        $patched = $portFile
        $a = [IO.File]::ReadAllBytes($backup); $b = [IO.File]::ReadAllBytes($patched)
        $n = 0
        if ($a.Length -eq $b.Length) { for ($i = 0; $i -lt $a.Length -and $n -le 200; $i++) { if ($a[$i] -ne $b[$i]) { $n++ } } }
        if ($n -lt 1 -or $n -gt 200) { throw 'The port is not a small change of the original file. Nothing was changed.' }
    }
    else {
        $data = [IO.File]::ReadAllBytes($backup)
        foreach ($p in $PATCH) {
            $old = ConvertFrom-Hex $p[1]; $new = ConvertFrom-Hex $p[2]
            for ($i = 0; $i -lt $old.Length; $i++) {
                if ($data[$p[0] + $i] -ne $old[$i]) { throw ('unexpected byte at 0x{0:X}. Nothing was changed.' -f ($p[0] + $i)) }
                $data[$p[0] + $i] = $new[$i]
            }
        }
        $patched = Join-Path $BackupDir 'PhoneApplication.patched.exe'
        [IO.File]::WriteAllBytes($patched, $data)
        if ((Get-Sha $patched) -ne $NEW_SHA) { throw 'patched file has the wrong checksum. Nothing was changed.' }
    }

    Set-Content -LiteralPath $marker 'fix.ps1 is writing to the unit'
    try { Copy-Verified $patched $target $NEW_SHA; Remove-Item -LiteralPath $marker }
    catch {
        Write-Host "Writing failed: $($_.Exception.Message)"
        if ((Get-Sha $target) -eq $ORIG_SHA) {
            Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue
            throw 'Install failed; the original file is unchanged.'
        }
        Write-Host 'Restoring the original...'
        Restore-Original 'Install failed.'
        throw 'Install failed; the original file was restored.'
    }
    Write-Host 'PATCHED.'
}

if ($Action -eq 'revert') {
    if ($state -eq 'ORIGINAL') { Write-Host 'Nothing to do.'; return }
    if (-not (Test-Path -LiteralPath $backup) -or (Get-Sha $backup) -ne $ORIG_SHA) {
        throw "No valid backup at $backup. Nothing was changed. Use the folder you installed from, or copy BT\PhoneApplication.exe from your full backup to the unit."
    }
    if ($state -eq 'UNKNOWN' -and -not $interrupted) {
        throw 'The file on the unit is neither the original nor the patched one, so this is another version. Nothing was changed. (Installed with -Port? Then use -Port here too.)'
    }
    Set-Content -LiteralPath $marker 'fix.ps1 is writing to the unit'
    Restore-Original ''
    Write-Host 'RESTORED.'
}
Write-Host 'Now: 1) safely eject the drive  2) restart the unit  3) then turn iPhone Bluetooth back on.'