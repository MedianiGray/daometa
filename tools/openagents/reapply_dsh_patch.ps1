# reapply_dsh_patch.ps1
# Restores the DeepSeek adapter patch from the repo overlay (dsh_overlay\openagents.patch.yml).
# The adapter rewrites the live patch on every run; this script makes our version repeatable.
# Exit: 0 ok (already correct or rewritten), 2 no private home found, 3 error.

param(
    [string]$HomePath,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$expectedPath = Join-Path $here 'dsh_overlay\openagents.patch.yml'

if (-not (Test-Path -LiteralPath $expectedPath -PathType Leaf)) {
    Write-Output "MISSING overlay: $expectedPath"
    exit 3
}

function Normalize([string]$text) {
    $lines = $text -split "`r?`n"
    $kept = @()
    foreach ($l in $lines) {
        $t = $l.TrimEnd()
        if ($t.TrimStart().StartsWith('#')) { continue }
        if ($t.Trim().Length -eq 0) { continue }
        $kept += $t
    }
    return ($kept -join "`n")
}

if (-not $HomePath) {
    $root = Join-Path $env:USERPROFILE '.openagents\dsh-homes'
    if (-not (Test-Path -LiteralPath $root -PathType Container)) {
        Write-Output "NO dsh-homes at $root"
        exit 2
    }
    $homes = Get-ChildItem -LiteralPath $root -Directory |
        Where-Object { $_.Name -like '*_deepseek*' } |
        Sort-Object LastWriteTime -Descending
    if (-not $homes) {
        Write-Output "NO deepseek home under $root"
        exit 2
    }
    $HomePath = $homes[0].FullName
}

$target = Join-Path $HomePath 'openagents.patch.yml'
Write-Output "home   : $HomePath"

$expected = [IO.File]::ReadAllText($expectedPath)
$expNorm = Normalize $expected

if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
    if ($DryRun) { Write-Output 'patch  : absent (would write)'; exit 0 }
    [IO.File]::WriteAllText($target, $expected, (New-Object Text.UTF8Encoding $false))
    Write-Output 'patch  : absent -> written from overlay'
    exit 0
}

$live = [IO.File]::ReadAllText($target)
$liveNorm = Normalize $live

if ($liveNorm -eq $expNorm) {
    Write-Output 'patch  : matches overlay'
    exit 0
}

Write-Output 'patch  : DIFFERS from overlay'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if ($DryRun) {
    Write-Output "patch  : dry-run, would back up to $target.bak-$stamp and rewrite"
    exit 0
}

Copy-Item -LiteralPath $target -Destination "$target.bak-$stamp" -Force
[IO.File]::WriteAllText($target, $expected, (New-Object Text.UTF8Encoding $false))
Write-Output "patch  : rewritten from overlay (backup .bak-$stamp)"
Write-Output 'note   : takes effect on the next run; stop/start the agent if a run is in flight'
exit 0
