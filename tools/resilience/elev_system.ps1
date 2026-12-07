$ErrorActionPreference = 'Continue'
# ASCII ONLY on purpose: PowerShell 5.1 reads a BOM-less file as ANSI(GBK) on this box,
# so any non-ASCII comment can corrupt the parse. Keep this script ASCII.
$log = 'C:\Users\35342\AppData\Local\Temp\elev_b.log'
function L([string]$m) { ('{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) | Out-File -FilePath $log -Append -Encoding UTF8 }
Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue

function FreeMB { [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1KB) }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
L ('STEP0 whoami=' + (whoami) + ' isAdmin=' + $isAdmin)
$priv = (whoami /priv 2>&1 | Out-String)
L ('STEP0 has_SeProfileSingleProcess=' + [bool]($priv -match 'SeProfileSingleProcessPrivilege'))
L ('STEP0 free_before_MB=' + (FreeMB))

# ---------- 1) daometa-memsched principal -> SYSTEM ----------
try {
    $t = Get-ScheduledTask -TaskName 'daometa-memsched'
    L ('STEP1 before=' + $t.Principal.UserId + '/' + $t.Principal.LogonType + '/' + $t.Principal.RunLevel)
    $p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Set-ScheduledTask -TaskName 'daometa-memsched' -Principal $p | Out-Null
    $t2 = Get-ScheduledTask -TaskName 'daometa-memsched'
    L ('STEP1 after=' + $t2.Principal.UserId + '/' + $t2.Principal.LogonType + '/' + $t2.Principal.RunLevel)
} catch {
    L ('STEP1 ERR ' + $_.Exception.Message)
}

# ---------- 2) one-shot SYSTEM purge task ----------
try {
    $act = New-ScheduledTaskAction -Execute 'I:\AI\tokenhub\run_purge.cmd'
    $pr = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName 'daometa-purge' -Action $act -Principal $pr -Settings $st -Description 'SYSTEM purge of standby list' -Force | Out-Null
    L 'STEP2 registered'
    Start-ScheduledTask -TaskName 'daometa-purge'
    $r = $null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 3
        $r = (Get-ScheduledTaskInfo -TaskName 'daometa-purge').LastTaskResult
        if ($r -ne 267009 -and $r -ne 267010) { break }
    }
    L ('STEP2 lastResult=' + $r + ' free_after_purge_MB=' + (FreeMB))
} catch {
    L ('STEP2 ERR ' + $_.Exception.Message)
}
if (Test-Path 'I:\AI\logs\purge.log') {
    L ('STEP2 purge_log=' + ((Get-Content 'I:\AI\logs\purge.log' -Tail 4 -Encoding UTF8) -join ' || '))
}

# ---------- 3) run memsched once under SYSTEM and check the purge verdict ----------
try {
    Start-ScheduledTask -TaskName 'daometa-memsched'
    $r2 = $null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 3
        $r2 = (Get-ScheduledTaskInfo -TaskName 'daometa-memsched').LastTaskResult
        if ($r2 -ne 267009 -and $r2 -ne 267010) { break }
    }
    L ('STEP3 lastResult=' + $r2)
} catch {
    L ('STEP3 ERR ' + $_.Exception.Message)
}
if (Test-Path 'I:\AI\logs\memsched.log') {
    L ('STEP3 memsched_log=' + ((Get-Content 'I:\AI\logs\memsched.log' -Tail 5 -Encoding UTF8) -join ' || '))
}

# ---------- 4) disk ----------
L ('STEP4 C_free_GB=' + [math]::Round((Get-PSDrive C).Free / 1GB, 2) + ' I_free_GB=' + [math]::Round((Get-PSDrive I).Free / 1GB, 2))
L 'DONE'
