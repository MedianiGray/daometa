# register_memsched_task.ps1 - run elevated: (re)create the 5-minute memsched task properly
# schtasks /sc MINUTE without /st produced a task with no trigger, which reports
# "disabled" and refuses to run. Register-ScheduledTask with an explicit
# repetition trigger is the reliable form.
$log = 'I:\AI\logs\memsched_task_elev2.txt'
function W($s) { Add-Content -Path $log -Value $s -Encoding UTF8 }
W ('start ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
try { Unregister-ScheduledTask -TaskName 'daometa memsched' -Confirm:$false -ErrorAction Stop; W 'old task removed' }
catch { W ('remove: ' + $_.Exception.Message) }

$act = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument '//B "I:\AI\tokenhub\memsched_once.vbs"'
$trig = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
          -RepetitionInterval (New-TimeSpan -Minutes 5) `
          -RepetitionDuration ([TimeSpan]::MaxValue)
$set = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
          -StartWhenAvailable -MultipleInstances IgnoreNew `
          -ExecutionTimeLimit (New-TimeSpan -Minutes 4)
Register-ScheduledTask -TaskName 'daometa memsched' -Action $act -Trigger $trig -Settings $set -RunLevel Limited -Force | Out-Null
W 'registered'
W (& schtasks.exe /query /tn 'daometa memsched' /v /fo LIST 2>&1 | Select-String -Pattern 'Status|Last Run|Next Run|Run As|Task To Run' | Out-String)
W (& schtasks.exe /run /tn 'daometa memsched' 2>&1 | Out-String)
Start-Sleep -Seconds 20
W '--- after run ---'
W (& schtasks.exe /query /tn 'daometa memsched' /v /fo LIST 2>&1 | Select-String -Pattern 'Status|Last Run|Next Run' | Out-String)
W 'done'
