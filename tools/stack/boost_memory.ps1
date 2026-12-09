# One-click boost, same recipe PC Manager's button runs: demote idle processes'
# memory priority, push their working sets out, then purge the standby list.
# No timer, no background loop -- run it when the machine feels heavy, then it
# exits. If purge reports no-privilege that is expected on a normal token; the
# real gain still comes from demote + trim.
$py = 'C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe'
$memsched = 'I:\AI\tokenhub\memsched.py'
$log = 'I:\AI\logs\mem_boost.log'
$stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
"[$stamp] boost" | Add-Content -Path $log -Encoding UTF8
& $py $memsched --boost 2>&1 | ForEach-Object { $_.ToString() } | Add-Content -Path $log -Encoding UTF8
# Second half: drive physical occupancy down to the comfort band the user asked
# for (<=60%), which is what actually keeps the UI responsive on 8 GB.
& $py $memsched --pageout --target 58 2>&1 | ForEach-Object { $_.ToString() } | Add-Content -Path $log -Encoding UTF8
& $py $memsched --status 2>&1 | ForEach-Object { $_.ToString() } | Add-Content -Path $log -Encoding UTF8
