# apply_tier_on_boot.ps1 - try to set the Doubao shell model tier at boot, then verify it survived.
#
# Why this exists:
#   The shell rewrites Preferences while it runs, so a tier write made during a session can be
#   lost. This script runs right after logon, writes the tier while no Doubao.exe exists, then
#   waits and reads back. The read-back is the actual experiment:
#     PERSISTED   -> file-side write works, the tier is set hands-free from now on
#     OVERWRITTEN -> the shell owns that field (server-authoritative), file edits can never win;
#                    the only path left is the in-app model menu
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\keys\apply_tier_on_boot.ps1
#   ... -Tier person-mimo-v2-6-flash -WaitShellSeconds 30 -VerifyAfterSeconds 150
# NOTE: keep this file pure ASCII (PS 5.1 + BOM-less UTF-8 = ANSI 936 breakage).

param(
    [string]$Tier = "person-mimo-v2-6-flash",
    [int]$WaitShellSeconds = 30,
    [int]$VerifyAfterSeconds = 150,
    [string]$LogDir = "I:\AI\logs"
)

$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tool = Join-Path $here "model_tier.ps1"
$log = Join-Path $LogDir "tier_apply.log"

if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null }

function Log($t) {
    $line = (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "  " + $t
    Add-Content -Path $log -Value $line -Encoding UTF8
}

Log ("=== start tier=" + $Tier)

if (-not (Test-Path $tool)) { Log ("FAIL model_tier.ps1 not found at " + $tool); exit 2 }

# Phase 1: find a window with no shell process
$deadline = (Get-Date).AddSeconds($WaitShellSeconds)
$free = $false
while ((Get-Date) -lt $deadline) {
    if (-not (Get-Process -Name "Doubao" -ErrorAction SilentlyContinue)) { $free = $true; break }
    Start-Sleep -Seconds 2
}

$wrote = $false
if ($free) {
    Log "window=shell_absent, writing"
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $tool -Set $Tier -Force 2>&1
    foreach ($l in $out) { Log ("  write| " + $l) }
    $wrote = $true
} else {
    Log "window=shell_running, skipped write"
}

# Phase 2: verify after the shell had time to start and rewrite
if ($VerifyAfterSeconds -gt 0) {
    Log ("verify in " + $VerifyAfterSeconds + "s")
    Start-Sleep -Seconds $VerifyAfterSeconds
    $check = & powershell -NoProfile -ExecutionPolicy Bypass -File $tool 2>&1
    $cur = @()
    foreach ($l in $check) {
        if ($l -match "^\s+(chat|office|creation)\s") { $cur += $l.Trim(); Log ("  read| " + $l.Trim()) }
    }
    $hit = $false
    foreach ($l in $cur) { if ($l -match [regex]::Escape($Tier)) { $hit = $true } }
    if ($hit) { Log ("RESULT=PERSISTED tier=" + $Tier) }
    elseif ($wrote) { Log ("RESULT=OVERWRITTEN wanted=" + $Tier) }
    else { Log ("RESULT=NOT_APPLIED (no write window)") }
}

Log "done"
exit 0
