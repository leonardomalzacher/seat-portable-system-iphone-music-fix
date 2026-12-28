# Tests fix.ps1 on a pretend drive in the temp folder. Never touches a real unit.
#   powershell -ExecutionPolicy Bypass -File tests\test_fix.ps1 [-Original <your original PhoneApplication.exe>]
# Without -Original only the -Port path is tested (with the made-up file from fake_exe.py). Needs Python.
param([string]$Original)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$fix = Join-Path $repo 'fix.ps1'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('fixtest_' + [guid]::NewGuid().ToString('N'))
$ps = (Get-Process -Id $PID).Path
$script:failed = 0

function Invoke-Fix([string[]]$Extra) {
    $ErrorActionPreference = 'Continue'
    $script:out = & $ps -NoProfile -ExecutionPolicy Bypass -File $fix @Extra 2>&1 | Out-String
    $script:rc = $LASTEXITCODE
}
# Runs fix.ps1 while its n-th file copies break off after 1000 bytes (like a pulled cable)
function Invoke-FixBroken([int[]]$BreakAt, [string[]]$Extra) {
    $ErrorActionPreference = 'Continue'
    $cmd = '$global:n = 0; function global:Copy-Item($LiteralPath, $Destination, [switch]$Force) { $global:n++; ' +
        'if (@(' + ($BreakAt -join ',') + ') -contains $global:n) { [IO.File]::WriteAllBytes($Destination, [IO.File]::ReadAllBytes($LiteralPath)[0..999]); throw "disk error" } ' +
        '[IO.File]::WriteAllBytes($Destination, [IO.File]::ReadAllBytes($LiteralPath)) }; & ''' + $fix + ''' ' +
        (($Extra | ForEach-Object { if ($_ -like '-*' -or $_ -in 'install', 'revert', 'status') { $_ } else { "'$_'" } }) -join ' ')
    $script:out = & $ps -NoProfile -ExecutionPolicy Bypass -Command $cmd 2>&1 | Out-String
    $script:rc = $LASTEXITCODE
}
function Assert-That([string]$What, [bool]$Ok) {
    if ($Ok) { Write-Host "PASS  $What" } else { Write-Host "FAIL  $What`n$script:out"; $script:failed++ }
}
function Get-Sha([string]$p) { (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash }

function Test-Cycle([string]$Name, [string]$Source, [string[]]$PortArgs) {
    $drive = Join-Path $tmp "$Name-drive"; $bk = Join-Path $tmp "$Name-backup"
    New-Item -ItemType Directory -Force (Join-Path $drive 'BT') | Out-Null
    $t = Join-Path $drive 'BT\PhoneApplication.exe'
    Copy-Item $Source $t
    $orig = Get-Sha $t
    $common = @('-Drive', $drive, '-BackupDir', $bk) + $PortArgs
    $skip = $common + '-SkipLabelCheck'

    Invoke-Fix ($common + 'install'); Assert-That "$Name wrong drive label refused" ($rc -ne 0 -and (Get-Sha $t) -eq $orig)
    Invoke-Fix ($skip + 'status');    Assert-That "$Name status: original, writes nothing" ($rc -eq 0 -and $out -match 'is ORIGINAL' -and -not (Test-Path $bk))
    Invoke-Fix ($skip + 'revert');    Assert-That "$Name revert on original does nothing" ($rc -eq 0 -and (Get-Sha $t) -eq $orig)
    Invoke-Fix ($skip + 'install');   $new = Get-Sha $t
    Assert-That "$Name install" ($rc -eq 0 -and $new -ne $orig -and $out -match 'PATCHED\.')
    Invoke-Fix ($skip + 'install');   Assert-That "$Name second install does nothing" ($rc -eq 0 -and (Get-Sha $t) -eq $new)
    Invoke-Fix ($skip + 'revert');    Assert-That "$Name revert" ($rc -eq 0 -and (Get-Sha $t) -eq $orig)

    $lock = [IO.File]::Open($t, 'Open', 'Read', 'Read')
    try { Invoke-Fix ($skip + 'install') } finally { $lock.Close() }
    Assert-That "$Name write error is reported, original intact" ($rc -ne 0 -and (Get-Sha $t) -eq $orig)

    [IO.File]::WriteAllBytes($t, [IO.File]::ReadAllBytes($Source)[0..999])
    $cut = Get-Sha $t
    Invoke-Fix ($skip + 'install');   Assert-That "$Name unknown file: install refused" ($rc -ne 0 -and (Get-Sha $t) -eq $cut)
    Invoke-Fix ($skip + 'revert');    Assert-That "$Name unknown file: revert refused" ($rc -ne 0 -and (Get-Sha $t) -eq $cut)
    Copy-Item $Source $t -Force

    # the backup exists already, so copy 1 = patched file to the unit, copy 2 = restore
    Invoke-FixBroken @(1) ($skip + 'install')
    Assert-That "$Name install breaks off: original restored" ($rc -ne 0 -and $out -match 'original file was restored' -and (Get-Sha $t) -eq $orig)
    Invoke-FixBroken @(1, 2) ($skip + 'install')
    Assert-That "$Name install and restore break off: clear warning" ($rc -ne 0 -and $out -match 'DO NOT restart' -and (Get-Sha $t) -eq $cut)
    Invoke-Fix ($skip + 'status');  Assert-That "$Name interrupted write is recognised" ($rc -eq 0 -and $out -match 'INTERRUPTED')
    Invoke-Fix ($skip + 'install'); Assert-That "$Name install after interruption refused" ($rc -ne 0 -and (Get-Sha $t) -eq $cut)
    Invoke-FixBroken @(1) ($skip + 'revert')
    Assert-That "$Name revert breaks off: clear warning" ($rc -ne 0 -and $out -match 'DO NOT restart')
    Invoke-Fix ($skip + 'revert');  Assert-That "$Name revert after interruption" ($rc -eq 0 -and (Get-Sha $t) -eq $orig)
    [IO.File]::WriteAllBytes($t, [byte[]](1..100)); $other = Get-Sha $t
    Invoke-Fix ($skip + 'revert');  Assert-That "$Name later unknown file is not overwritten" ($rc -ne 0 -and (Get-Sha $t) -eq $other)
    Copy-Item $Source $t -Force

    # a damaged backup is replaced by install and refused by revert
    $b = (Get-ChildItem $bk -Filter '*.original.*').FullName
    [IO.File]::WriteAllBytes($b, [byte[]](1..100))
    Invoke-Fix ($skip + 'install'); Assert-That "$Name damaged backup is renewed" ($rc -eq 0 -and (Get-Sha $b) -eq $orig)
    [IO.File]::WriteAllBytes($b, [byte[]](1..100))
    Invoke-Fix ($skip + 'revert');  Assert-That "$Name damaged backup is not used" ($rc -ne 0 -and (Get-Sha $t) -eq $new)
    Remove-Item $b
    Invoke-Fix ($skip + 'revert');  Assert-That "$Name revert without backup refused" ($rc -ne 0 -and (Get-Sha $t) -eq $new)
}

try {
    New-Item -ItemType Directory $tmp | Out-Null
    $fake = Join-Path $tmp 'fake.exe'; $prof = Join-Path $tmp 'fake.json'; $port = Join-Path $tmp 'port'
    python (Join-Path $PSScriptRoot 'fake_exe.py') $fake
    python (Join-Path $repo 'tools\find_sites.py') $fake --json --write-profile $prof | Out-Null
    python (Join-Path $repo 'tools\build_patch.py') $fake --out $port --profile $prof --allow-untested | Out-Null
    if ($LASTEXITCODE) { throw 'could not build the test port' }
    Test-Cycle 'port' $fake @('-Port', $port)
    [IO.File]::AppendAllText((Join-Path $port 'PhoneApplication.patched.exe'), 'x')
    Invoke-Fix @('-Drive', (Join-Path $tmp 'port-drive'), '-SkipLabelCheck', '-Port', $port, 'install')
    Assert-That 'port with a changed file refused' ($rc -ne 0 -and $out -match 'not a valid output folder')
    # a manifest with matching checksums is not enough
    $junk = Join-Path $tmp 'junk'; New-Item -ItemType Directory $junk | Out-Null
    [IO.File]::WriteAllBytes((Join-Path $junk 'PhoneApplication.patched.exe'), [byte[]](1..100))
    Copy-Item $fake (Join-Path $tmp 'port-drive\BT\PhoneApplication.exe') -Force
    @{ profile = 'x'; sha256_original = (Get-Sha $fake); sha256_patched = (Get-Sha (Join-Path $junk 'PhoneApplication.patched.exe')) } |
        ConvertTo-Json | Set-Content (Join-Path $junk 'manifest.json')
    Invoke-Fix @('-Drive', (Join-Path $tmp 'port-drive'), '-SkipLabelCheck', '-BackupDir', (Join-Path $tmp 'junk-backup'), '-Port', $junk, 'install')
    Assert-That 'port with an unrelated file refused' ($rc -ne 0 -and $out -match 'not a small change')
    if ($Original) { Test-Cycle 'real' $Original @() } else { Write-Host 'SKIP  built-in patch (no -Original given)' }
}
finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
if ($script:failed) { Write-Host "$script:failed FAILED"; exit 1 }
Write-Host 'ALL PASS'
exit 0
