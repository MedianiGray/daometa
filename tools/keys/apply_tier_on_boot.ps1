# apply_tier_on_boot.ps1 - try to set the Doubao shell model tier at boot, then prove what survived.
#
# Why this exists:
#   The tier map does not live in one place. Measured 2026-12-07 on this machine:
#     Preferences                                      (316 KB, carries a mirror of the map)
#     IndexedDB\chrome_doubao-launcher_0\...\001857.log (3.9 MB, the launcher page store)
#     IndexedDB\chrome_doubao-chat_0\...\011967.log     (226 KB, the chat page store)
#   The shell holds those leveldb files open, so a write made during a session is either
#   refused (file locked) or lost (the shell flushes its in-memory copy on exit).
#   This script runs right after logon, writes while no Doubao.exe exists, then fingerprints
#   every store before and after the shell starts. That comparison is the experiment:
#     PREFS_INTACT    -> our bytes survived; whether the shell *uses* them is a UI question
#     PREFS_REWRITTEN -> the shell owns the field, file-side writes can never win; use the menu
#     NOT_APPLIED     -> no shell-free window was found (shell already up at logon)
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
$profileDir = "C:\Users\35342\AppData\Local\Doubao\User Data\Default"

if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null }

function Log($t) {
    $line = (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "  " + $t
    Add-Content -Path $log -Value $line -Encoding UTF8
}

function Sha12($path) {
    if (-not (Test-Path -LiteralPath $path)) { return "missing" }
    try {
        $h = Get-FileHash -LiteralPath $path -Algorithm SHA256
        return $h.Hash.Substring(0, 12)
    } catch { return "locked" }
}

function Newest($dir, $filter) {
    if (-not (Test-Path -LiteralPath $dir)) { return "missing" }
    $f = Get-ChildItem -LiteralPath $dir -File -ErrorAction SilentlyContinue |
         Where-Object { $_.Name -like $filter } |
         Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $f) { return "empty" }
    return ($f.Name + "@" + $f.LastWriteTime.ToString("HHmmss") + ":" + $f.Length)
}

function Fingerprint($tag) {
    $prefs = Join-Path $profileDir "Preferences"
    $launcher = Join-Path $profileDir "IndexedDB\chrome_doubao-launcher_0.indexeddb.leveldb"
    $chat = Join-Path $profileDir "IndexedDB\chrome_doubao-chat_0.indexeddb.leveldb"
    $pSize = 0
    if (Test-Path -LiteralPath $prefs) { $pSize = (Get-Item -LiteralPath $prefs).Length }
    Log ("  fp[" + $tag + "] prefs=" + $pSize + "B/" + (Sha12 $prefs) + " launcher=" + (Newest $launcher "*.log") + " chat=" + (Newest $chat "*.log"))
}

Log ("=== start tier=" + $Tier)

if (-not (Test-Path $tool)) { Log ("FAIL model_tier.ps1 not found at " + $tool); exit 2 }

Fingerprint "before"

# Phase 1: find a window with no shell process
$deadline = (Get-Date).AddSeconds($WaitShellSeconds)
$free = $false
while ((Get-Date) -lt $deadline) {
    if (-not (Get-Process -Name "Doubao" -ErrorAction SilentlyContinue)) { $free = $true; break }
    Start-Sleep -Seconds 2
}

$wrote = $false
$prefsAfterWrite = "n/a"
if ($free) {
    Log "window=shell_absent, writing"
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $tool -Set $Tier -Force 2>&1
    foreach ($l in $out) { Log ("  write| " + $l) }
    $wrote = $true
    $prefsAfterWrite = Sha12 (Join-Path $profileDir "Preferences")
    Log ("  wrote_prefs_hash=" + $prefsAfterWrite)
} else {
    Log "window=shell_running, skipped write"
}

# Phase 2: verify after the shell had time to start and rewrite
if ($VerifyAfterSeconds -gt 0) {
    Log ("verify in " + $VerifyAfterSeconds + "s")
    Start-Sleep -Seconds $VerifyAfterSeconds
    Fingerprint "after"
    $check = & powershell -NoProfile -ExecutionPolicy Bypass -File $tool 2>&1
    $cur = @()
    foreach ($l in $check) {
        if ($l -match "^\s+(chat|office|creation)\s") { $cur += $l.Trim(); Log ("  read| " + $l.Trim()) }
    }
    $now = Sha12 (Join-Path $profileDir "Preferences")
    $hit = $false
    foreach ($l in $cur) { if ($l -match [regex]::Escape($Tier)) { $hit = $true } }
    if (-not $wrote) { Log ("RESULT=NOT_APPLIED (no write window)") }
    elseif (-not $hit) { Log ("RESULT=PREFS_REWRITTEN wanted=" + $Tier) }
    elseif ($now -ne $prefsAfterWrite) { Log ("RESULT=PREFS_INTACT_BUT_CHANGED hash=" + $now + " (someone rewrote, value happened to match)") }
    else { Log ("RESULT=PREFS_INTACT tier=" + $Tier + " hash=" + $now + " -> check the in-app menu to see if it took effect") }
}

Log "done"
exit 0
