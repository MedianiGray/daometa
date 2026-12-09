# enable_memsched_task.ps1 - run elevated: enable and kick the memsched scheduler
$log = 'I:\AI\logs\memsched_task_elev.txt'
function W($s) { Add-Content -Path $log -Value $s -Encoding UTF8 }
W ('start ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
W (& schtasks.exe /change /tn 'daometa memsched' /enable 2>&1 | Out-String)
W (& schtasks.exe /run /tn 'daometa memsched' 2>&1 | Out-String)
Start-Sleep -Seconds 20
W (& schtasks.exe /query /tn 'daometa memsched' /v /fo LIST 2>&1 | Select-String -Pattern 'Status|Last Run|Next Run|Run As' | Out-String)
W (& schtasks.exe /query /tn 'daometa memsched' 2>&1 | Out-String)
W 'done'
