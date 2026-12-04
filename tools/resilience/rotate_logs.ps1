# rotate_logs.ps1
# Purpose: keep I:\AI\logs from growing without bound.
# A .log file that exceeds -MaxMB is renamed to .1 (old .1 -> .2, ... up to -Keep copies)
# and a fresh empty .log is created. Meant to be run from the same 5-minute task as the watchdog.
# English-only on purpose: PowerShell 5.1 reads UTF-8 without BOM as GBK.

param(
    [string]$Dir   = 'I:\AI\logs',
    [int]$MaxMB    = 20,
    [int]$Keep     = 3,
    [switch]$WhatIfOnly
)

$ErrorActionPreference = 'Continue'

if (-not (Test-Path $Dir)) {
    Write-Host "SKIP: $Dir does not exist"
    exit 0
}

$limit = $MaxMB * 1MB
$moved = 0

Get-ChildItem -Path $Dir -Filter '*.log' -File -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Length -le $limit) { return }

    $base = $_.FullName
    $sizeMB = [math]::Round($_.Length / 1MB, 1)
    Write-Host ("ROTATE {0} ({1} MB)" -f $_.Name, $sizeMB)

    if ($WhatIfOnly) { $moved++; return }

    # shift the chain: drop the oldest, slide the rest up one index
    $oldest = "$base.$Keep"
    if (Test-Path $oldest) { Remove-Item $oldest -Force -ErrorAction SilentlyContinue }

    for ($i = $Keep - 1; $i -ge 1; $i--) {
        $src = "$base.$i"
        $dst = "$base." + ($i + 1)
        if (Test-Path $src) { Move-Item $src $dst -Force -ErrorAction SilentlyContinue }
    }

    Move-Item $base "$base.1" -Force -ErrorAction SilentlyContinue
    New-Item -Path $base -ItemType File -Force | Out-Null
    $moved++
}

Write-Host "DONE: rotated $moved file(s) in $Dir (limit ${MaxMB} MB, keep $Keep)"
