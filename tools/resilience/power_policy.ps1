# power_policy.ps1
# Purpose: let the laptop keep serving with the lid closed, but only on AC power.
# On battery the old behaviour (sleep) is kept, so you do not drain the pack on a desk.
# English-only on purpose: PowerShell 5.1 reads UTF-8 without BOM as GBK.

$ErrorActionPreference = 'Continue'

$SUB_BUTTONS = '4f971e89-eebd-4455-a8de-9e59040e7347'
$LIDACTION   = '5ca83367-6e45-459f-a27b-476b1d01c936'
$SUB_DISK    = '0012ee47-9041-4b5d-9b77-535fba8b1442'
$DISKIDLE    = '6738e2c4-e8a5-4a42-b16a-e040e769756e'
$SUB_SLEEP   = '238c9fa8-0aad-41ed-83f4-97be242c8f20'
$STANDBYIDLE = '29f6c1db-86da-48c5-9fdb-f2b67b1f44da'

function Step($desc, $args) {
    Write-Host ("  {0}" -f $desc)
    & powercfg @args 2>&1 | ForEach-Object { if ($_ -notmatch '^\s*$') { Write-Host "    $_" } }
}

Write-Host "Applying power policy (current scheme)..."

# Lid close on AC -> do nothing (0). On battery -> sleep (1).
Step 'lid close (AC)   -> do nothing' @('/SETACVALUEINDEX', 'SCHEME_CURRENT', $SUB_BUTTONS, $LIDACTION, '0')
Step 'lid close (DC)   -> sleep'      @('/SETDCVALUEINDEX', 'SCHEME_CURRENT', $SUB_BUTTONS, $LIDACTION, '1')

# Disk idle timeout on AC -> never (0 seconds).
Step 'disk idle (AC)  -> never'       @('/SETACVALUEINDEX', 'SCHEME_CURRENT', $SUB_DISK, $DISKIDLE, '0')

# System standby on AC -> never (0 seconds). Screen may still turn off.
Step 'standby (AC)    -> never'       @('/SETACVALUEINDEX', 'SCHEME_CURRENT', $SUB_SLEEP, $STANDBYIDLE, '0')

Step 'activate scheme'                @('/SETACTIVE', 'SCHEME_CURRENT')

Write-Host ""
Write-Host "Current lid / sleep settings:"
powercfg /QUERY SCHEME_CURRENT SUB_BUTTONS 2>&1 | Select-String -Pattern 'GUID|Index' | ForEach-Object { Write-Host "  $_" }

Write-Host ""
Write-Host "Note: this does not stop Windows Update from rebooting overnight."
Write-Host "Set active hours manually: Settings > Windows Update > Advanced options > Active hours."
