# install_boot_tier_task.ps1 - register the logon task that applies + verifies the model tier.
# Trigger: at logon, delay 3s. Result goes to I:\AI\logs\tier_apply.log
# NOTE: keep this file pure ASCII.

param(
    [string]$TaskName = "daometa-tier-onboot",
    [string]$Tier = "person-mimo-v2-6-flash",
    [string]$ScriptPath = ""
)

$ErrorActionPreference = "Stop"

if ($ScriptPath -eq "") {
    $ScriptPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "apply_tier_on_boot.ps1"
}
if (-not (Test-Path $ScriptPath)) { Write-Host ("script not found: " + $ScriptPath); exit 2 }

$arg = '/c powershell -NoProfile -ExecutionPolicy Bypass -File "' + $ScriptPath + '" -Tier ' + $Tier + ' > "I:\AI\logs\tier_task_out.txt" 2>&1'
$act = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $arg
$trg = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trg.Delay = "PT3S"
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

Register-ScheduledTask -TaskName $TaskName -Action $act -Trigger $trg -Settings $set -Description ("apply model tier at logon: " + $Tier) -Force | Out-Null
$t = Get-ScheduledTask -TaskName $TaskName
Write-Host ("registered name=" + $TaskName + " state=" + $t.State + " trigger=" + $t.Triggers[0].CimClass.CimClassName + " delay=" + $t.Triggers[0].Delay + " tier=" + $Tier)
