$ErrorActionPreference = 'Continue'
$log = 'C:\Users\35342\AppData\Local\Temp\elev_b.log'
function L([string]$m) { ('{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) | Out-File -FilePath $log -Append -Encoding UTF8 }
Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
L ('whoami=' + (whoami) + ' isAdmin=' + $isAdmin)

# whoami /priv 里有没有 SeProfileSingleProcessPrivilege（判断这条为什么非得 SYSTEM）
$priv = (whoami /priv 2>&1 | Out-String)
L ('has_SeProfileSingleProcess=' + [bool]($priv -match 'SeProfileSingleProcessPrivilege'))

# ---------- 1) 把 daometa-memsched 的主体改成 SYSTEM ----------
try {
    $t = Get-ScheduledTask -TaskName 'daometa-memsched'
    L ('before_principal=' + ($t.Principal.UserId) + '/' + ($t.Principal.LogonType))
} catch {
    L ('GET_TASK_ERR ' + $_.Exception.Message)
}
try {
    $p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Set-ScheduledTask -TaskName 'daometa-memsched' -Principal $p | Out-Null
    $t2 = Get-ScheduledTask -TaskName 'daometa-memsched'
    L ('after_principal=' + ($t2.Principal.UserId) + '/' + ($t2.Principal.LogonType) + '/' + ($t2.Principal.RunLevel))
} catch {
    L ('SET_TASK_ERR ' + $_.Exception.Message)
}

# ---------- 2) 建一个 SYSTEM 的一次性 purge 任务并立刻跑 ----------
try {
    $act = New-ScheduledTaskAction -Execute 'I:\AI\tokenhub\run_purge.cmd'
    $pr = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName 'daometa-purge' -Action $act -Principal $pr -Settings $st -Description 'SYSTEM 身份清待机列表（memsched --purge）' -Force | Out-Null
    L 'purge_task_registered'
    Start-ScheduledTask -TaskName 'daometa-purge'
    Start-Sleep -Seconds 10
    $info = Get-ScheduledTaskInfo -TaskName 'daometa-purge'
    L ('purge_task_lastResult=' + $info.LastTaskResult)
    if (Test-Path 'I:\AI\logs\purge.log') { L ('purge_log_tail=' + ((Get-Content 'I:\AI\logs\purge.log' -Tail 3 -Encoding UTF8) -join ' || ')) }
} catch {
    L ('PURGE_TASK_ERR ' + $_.Exception.Message)
}

# ---------- 3) 顺手把 memsched 也跑一次，看 SYSTEM 身份下 deep 里的 purge 状态 ----------
try {
    Start-ScheduledTask -TaskName 'daometa-memsched'
    Start-Sleep -Seconds 12
    $i2 = Get-ScheduledTaskInfo -TaskName 'daometa-memsched'
    L ('memsched_lastResult=' + $i2.LastTaskResult + ' lastRun=' + $i2.LastRunTime)
    if (Test-Path 'I:\AI\logs\memsched.log') { L ('memsched_log_tail=' + ((Get-Content 'I:\AI\logs\memsched.log' -Tail 4 -Encoding UTF8) -join ' || ')) }
} catch {
    L ('MEMSCHED_RUN_ERR ' + $_.Exception.Message)
}

# ---------- 4) 空间现状 ----------
L ('C_free_GB=' + [math]::Round((Get-PSDrive C).Free / 1GB, 2) + ' I_free_GB=' + [math]::Round((Get-PSDrive I).Free / 1GB, 2))
L 'DONE'
