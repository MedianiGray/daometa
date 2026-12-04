# install_autostart.ps1
# Purpose: make the three local services come back by themselves after a crash or reboot.
#   - creates a wrapper .cmd (avoids nested-quote hell when passing args to schtasks)
#   - registers a scheduled task that runs the watchdog every 5 minutes
#   - drops a copy in the Startup folder so it also fires right after logon
# English-only on purpose: PowerShell 5.1 reads UTF-8 without BOM as GBK.

$ErrorActionPreference = 'Continue'

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$wd   = Join-Path $here 'watchdog.py'
$wrapper = Join-Path $here 'run_watchdog.cmd'

if (-not (Test-Path $wd)) {
    Write-Host "FAILED: watchdog.py not found next to this script: $wd"
    exit 1
}

# --- locate a python that can run the watchdog (stdlib only, so any 3.x works) ---
$py = $null
$candidates = @(
    'C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe',
    'C:\Users\35342\AppData\Local\Programs\Python\Python312\python.exe'
)
foreach ($c in $candidates) {
    if (Test-Path $c) { $py = $c; break }
}
if (-not $py) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $py = $cmd.Source }
}
if (-not $py) {
    Write-Host "FAILED: no python found. Install python 3 or edit the candidates list."
    exit 1
}
Write-Host "PYTHON  = $py"

# --- wrapper ---
$lines = @(
    '@echo off',
    ('"' + $py + '" "' + $wd + '" --once >> "' + (Join-Path $here 'task.log') + '" 2>&1')
)
Set-Content -Path $wrapper -Value $lines -Encoding ASCII
Write-Host "WRAPPER = $wrapper"

# --- scheduled task: every 5 minutes ---
$taskName = 'daometa-watchdog'
schtasks /Create /TN $taskName /TR "`"$wrapper`"" /SC MINUTE /MO 5 /RL LIMITED /F 2>&1 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -eq 0) {
    Write-Host "TASK    = $taskName (every 5 min) OK"
} else {
    Write-Host "TASK    = $taskName FAILED (code $LASTEXITCODE). Try running this script as Administrator."
}

# --- startup folder copy: fires once at logon without admin rights ---
$startup = [Environment]::GetFolderPath('Startup')
$shortcutTarget = Join-Path $startup 'daometa-watchdog-once.cmd'
Set-Content -Path $shortcutTarget -Value $lines -Encoding ASCII
Write-Host "STARTUP = $shortcutTarget OK"

Write-Host ""
Write-Host "Done. Verify with:"
Write-Host "  schtasks /Query /TN $taskName /V /FO LIST"
Write-Host "  python `"$wd`" --status"
