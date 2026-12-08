# Repair the OpenAgents managed Node runtime.
#
# Symptom this fixes:
#   ~\.openagents\nodejs\node.exe disappears after the client's own smoke test
#   ("Bundled node.exe failed smoke test (--version did not exit cleanly)") and
#   the re-download then fails on a bad network. The client silently falls back
#   to process.execPath; if that is Node 22.12.0, DeepSeek Harness refuses to
#   start (needs 22.19+ on the 22.x line, or 24+) and the agent shows
#   version_incompatible instead of "running".
#
# What this does:
#   1. probe ~\.openagents\nodejs\node.exe  (exists + exits cleanly + version gate)
#   2. if bad/missing: reuse a cached zip when present, else download from
#      npmmirror -> tencent -> huawei mirrors
#   3. extract only node.exe + npm/npx entry points into the managed dir
#   4. smoke test again and print PASS/FAIL
#
# ASCII-only on purpose: PowerShell 5.1 reads .ps1 as ANSI.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\fix_managed_node.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\fix_managed_node.ps1 -Version 24.22.1 -Force

param(
    [string]$Version = '24.22.1',
    [string]$ManagedDir = (Join-Path $HOME '.openagents\nodejs'),
    [string]$CacheZip = '',
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

function Get-NodeVersionString([string]$exe) {
    # Do NOT use Start-Process here. In PS 5.1 Start-Process with redirected
    # stdio + -Wait reports a bogus ExitCode for fast-exiting console apps,
    # which produced a false "BADEXIT" on a perfectly good node.exe. The call
    # operator captures stdout directly and $LASTEXITCODE is reliable.
    if (-not (Test-Path -LiteralPath $exe)) { return $null }
    $Global:LASTEXITCODE = 0
    try {
        $out = (& $exe --version 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { return ('BADEXIT:' + $LASTEXITCODE) }
        $m = [regex]::Match($out, 'v(\d+\.\d+\.\d+)')
        if (-not $m.Success) { return 'BADOUT' }
        return $m.Value
    } catch { return ('ERROR:' + $_.Exception.Message) }
}

function Test-NodeUsable([string]$ver) {
    if ($null -eq $ver) { return $false }
    $m = [regex]::Match($ver, '^v(\d+)\.(\d+)')
    if (-not $m.Success) { return $false }
    $major = [int]$m.Groups[1].Value
    $minor = [int]$m.Groups[2].Value
    if ($major -ge 24) { return $true }
    if ($major -eq 22 -and $minor -ge 19) { return $true }
    return $false
}

$nodeExe = Join-Path $ManagedDir 'node.exe'
$current = Get-NodeVersionString $nodeExe
Write-Host "managed node: exists=$([bool](Test-Path -LiteralPath $nodeExe)) version=$current usable=$(Test-NodeUsable $current)"

if ((Test-NodeUsable $current) -and -not $Force) {
    Write-Host "PASS: managed node already satisfies the dsh floor (22.19+ / 24+). Nothing to do."
    exit 0
}

# ---- acquire a zip ----
$zip = $CacheZip
if (-not $zip -or -not (Test-Path -LiteralPath $zip)) {
    $candidates = @(
        (Join-Path $env:TEMP 'node24.zip'),
        'I:\WindowsCache\Temp\node24.zip',
        (Join-Path $env:TEMP ("node-$Version.zip"))
    )
    foreach ($c in $candidates) { if (Test-Path -LiteralPath $c) { $zip = $c; break } }
}

if (-not $zip -or -not (Test-Path -LiteralPath $zip)) {
    $zip = Join-Path $env:TEMP ("node-$Version.zip")
    $urls = @(
        "https://cdn.npmmirror.com/binaries/node/v$Version/node-v$Version-win-x64.zip",
        "https://mirrors.cloud.tencent.com/nodejs-release/v$Version/node-v$Version-win-x64.zip",
        "https://mirrors.huaweicloud.com/nodejs/v$Version/node-v$Version-win-x64.zip"
    )
    $ok = $false
    foreach ($u in $urls) {
        Write-Host "download: $u"
        $p = Start-Process -FilePath 'curl.exe' `
            -ArgumentList @('-L', '--max-time', '180', '-o', $zip, $u) -NoNewWindow -PassThru `
            -RedirectStandardError (Join-Path $env:TEMP 'ndcurl.err')
        if (-not $p.WaitForExit(200000)) { $p.Kill(); Write-Host '  timeout'; continue }
        if (Test-Path -LiteralPath $zip) {
            $size = (Get-Item -LiteralPath $zip).Length
            Write-Host "  size=$size"
            if ($size -gt 20MB) { $ok = $true; break }
        }
    }
    if (-not $ok) { Write-Host 'FAIL: no mirror delivered a usable zip'; exit 2 }
}
Write-Host "zip: $zip"

# ---- extract and install ----
$ext = Join-Path $env:TEMP ("nodeext-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $ext -Force | Out-Null
Expand-Archive -LiteralPath $zip -DestinationPath $ext -Force
$src = Get-ChildItem -LiteralPath $ext -Directory | Select-Object -First 1
if (-not $src) { Write-Host 'FAIL: zip layout unexpected'; exit 3 }

New-Item -ItemType Directory -Path $ManagedDir -Force | Out-Null
if (Test-Path -LiteralPath $nodeExe) {
    $bak = "$nodeExe.bak-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
    Copy-Item -LiteralPath $nodeExe -Destination $bak -Force
    Write-Host "backup: $bak"
}

Copy-Item -LiteralPath (Join-Path $src.FullName 'node.exe') -Destination $nodeExe -Force
foreach ($f in @('npm', 'npm.cmd', 'npm.ps1', 'npx', 'npx.cmd', 'npx.ps1', 'nodevars.bat')) {
    $s = Join-Path $src.FullName $f
    if (Test-Path -LiteralPath $s) { Copy-Item -LiteralPath $s -Destination (Join-Path $ManagedDir $f) -Force }
}
Remove-Item -LiteralPath $ext -Recurse -Force -ErrorAction SilentlyContinue

$after = Get-NodeVersionString $nodeExe
Write-Host "after install: version=$after"
if (-not (Test-NodeUsable $after)) {
    Write-Host 'FAIL: installed node still unusable (check antivirus quarantine / disk)'
    exit 4
}
Write-Host "PASS: managed node repaired at $nodeExe ($after)"
Write-Host 'Next: restart the client via start_openagents_control.ps1 -Restart'
exit 0
