# stop_cleaners.ps1 - run elevated: stop Mem Reduct and 360 (superseded by memsched + PC Manager)
$log = 'I:\AI\logs\stop_cleaners.txt'
function W($s) { Add-Content -Path $log -Value $s -Encoding UTF8 }
W ('start ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
foreach ($n in 'memreduct', '360tray', '360Safe') {
  $ps = Get-Process -Name $n -ErrorAction SilentlyContinue
  if (-not $ps) { W ($n + ': not running'); continue }
  foreach ($p in $ps) {
    try { Stop-Process -Id $p.Id -Force -ErrorAction Stop; W ($n + ' pid=' + $p.Id + ' stopped') }
    catch { W ($n + ' pid=' + $p.Id + ' FAIL: ' + $_.Exception.Message) }
  }
}
Start-Sleep -Seconds 4
W '--- alive after 4s ---'
foreach ($n in 'memreduct', '360tray', '360Safe') {
  $ps = Get-Process -Name $n -ErrorAction SilentlyContinue
  if ($ps) { foreach ($p in $ps) { W ('  respawned/alive: ' + $n + ' pid=' + $p.Id) } } else { W ('  gone: ' + $n) }
}
$os = Get-CimInstance Win32_OperatingSystem
W ('phys free=' + [int]($os.FreePhysicalMemory / 1KB) + ' MB / total=' + [int]($os.TotalVisibleMemorySize / 1KB) + ' MB')
W ('load=' + (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average + '%')
W 'done'
