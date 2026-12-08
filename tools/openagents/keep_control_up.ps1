# keep_control_up.ps1
# Keeps the OpenAgents control plane on this port alive.
#
# Why: the portable stack has been observed to remove its own daemon ("removing
# stale daemon pid ...") and then drop the 8470 listener entirely (docs/164). A
# bench run then fails with "cannot connect" and looks like a broken script.
# This watchdog is the release path: if nothing listens and no OpenAgents
# process exists, relaunch the portable stack; otherwise leave it alone.
#
# Exit codes are not used -- this is a loop. Stop it with Ctrl-C or by killing
# this process. One pass is available with -Once for testing.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\openagents\keep_control_up.ps1
#   ... -Once          # single check, prints verdict, exits 0/6
#   ... -IntervalSec 30 -MaxRelaunch 6

param(
    [int]$Port = 8470,
    [string]$Portable = 'I:\AI\openagents\OpenAgents-1.1.19-win-x64-portable.exe',
    [string]$UserData = 'C:\Users\35342\AppData\Roaming\OpenAgents',
    [int]$IntervalSec = 30,
    [int]$MaxRelaunch = 6,
    [switch]$Once
)

function Test-Port([int]$p) {
    return @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue).Count -gt 0
}

function Get-StackCount {
    $a = @(Get-Process -Name 'OpenAgents' -ErrorAction SilentlyContinue).Count
    $b = @(Get-Process -Name 'OpenAgents-1.1.19-win-x64-portable' -ErrorAction SilentlyContinue).Count
    return @{ ui = $a; portable = $b }
}

function Relaunch {
    if (-not (Test-Path -LiteralPath $Portable)) {
        Write-Output ('[' + (Get-Date -Format 'HH:mm:ss') + '] portable missing: ' + $Portable)
        return $false
    }
    $argLine = "--control-port=" + $Port + " --user-data-dir=`"" + $UserData + "`""
    $p = Start-Process -FilePath $Portable -ArgumentList $argLine -PassThru
    Write-Output ('[' + (Get-Date -Format 'HH:mm:ss') + '] relaunched pid=' + $p.Id)
    return $true
}

$relaunches = 0
while ($true) {
    $listening = Test-Port $Port
    $stack = Get-StackCount
    $stamp = '[' + (Get-Date -Format 'HH:mm:ss') + ']'

    if ($listening) {
        Write-Output ($stamp + ' port ' + $Port + ' listening; stack ui=' + $stack.ui + ' portable=' + $stack.portable)
        if ($Once) { exit 0 }
    } else {
        if ($stack.ui -gt 0 -or $stack.portable -gt 0) {
            Write-Output ($stamp + ' port down but process alive (ui=' + $stack.ui + ' portable=' + $stack.portable + '); waiting, not stacking another launch')
        } else {
            Write-Output ($stamp + ' port down and no process; relaunch ' + ($relaunches + 1) + '/' + $MaxRelaunch)
            if ($relaunches -ge $MaxRelaunch) {
                Write-Output ($stamp + ' relaunch budget exhausted; stopping watchdog')
                exit 7
            }
            $null = Relaunch
            $relaunches = $relaunches + 1
        }
        if ($Once) { exit 6 }
    }

    Start-Sleep -Seconds $IntervalSec
}
