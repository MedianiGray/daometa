# mon_openagents.ps1 - relaunch control plane and watch until coreReady, sweeping probes
param(
  [int]$Port = 8470,
  [int]$Minutes = 15,
  [string]$Portable = 'I:\AI\openagents\OpenAgents-1.1.19-win-x64-portable.exe',
  [string]$UserData = 'C:\Users\35342\AppData\Roaming\OpenAgents',
  [string]$Repo = 'C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa'
)

$ErrorActionPreference = 'Continue'
$tokenFile = Join-Path $HOME '.openagents\control.token'
$sweepLog = 'I:\AI\logs\probe_sweep2.log'

function SweepOnce([int]$MinAgeSec) {
  $now = Get-Date
  $targets = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object {
    ($_.CommandLine -match '\.openagents\\runtimes' -and
      ($_.CommandLine -match ' status' -or $_.CommandLine -match '--version')) -or
    $_.CommandLine -match 'agent-connector\.js\s+runtimes'
  }
  $killed = 0
  foreach ($p in $targets) {
    $age = ($now - $p.CreationDate).TotalSeconds
    if ($age -ge $MinAgeSec) {
      try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; $killed++ } catch {}
    }
  }
  $mem = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
  $commit = [math]::Round($mem.CommittedBytes / 1GB, 2)
  Add-Content -Path $sweepLog -Value ('[{0}] probes={1} killed={2} commit={3}GB free={4}MB' -f (Get-Date -Format 'HH:mm:ss'), @($targets).Count, $killed, $commit, $mem.AvailableMBytes) -Encoding UTF8
}

Get-Process -Name OpenAgents,'OpenAgents-1.1.19-win-x64-portable' -ErrorAction SilentlyContinue | ForEach-Object { try { $_.Kill() } catch {} }
Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object { $_.CommandLine -like '*agent-connector.js*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 5

$proc = Start-Process -FilePath $Portable -ArgumentList "--control-port=$Port --user-data-dir=`"$UserData`"" -PassThru
Write-Output ("launched pid={0}" -f $proc.Id)

$end = (Get-Date).AddMinutes($Minutes)
$lastSweep = Get-Date
$ready = $false
while ((Get-Date) -lt $end) {
  Start-Sleep -Seconds 12
  try {
    $tok = [IO.File]::ReadAllText($tokenFile).Trim()
    $st = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/status" -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 10
    Write-Output ("[{0:HH:mm:ss}] UP coreReady={1} daemon={2} uptime={3}" -f (Get-Date), $st.coreReady, $st.daemonPid, $st.uptimeSeconds)
    if ($st.coreReady) { $ready = $true; break }
  } catch {
    $alive = @(Get-Process -Name OpenAgents -ErrorAction SilentlyContinue).Count
    Write-Output ("[{0:HH:mm:ss}] wait alive={1}" -f (Get-Date), $alive)
  }
  if (((Get-Date) - $lastSweep).TotalSeconds -ge 45) {
    SweepOnce 25
    $lastSweep = Get-Date
  }
}

if (-not $ready) {
  Write-Output 'RESULT: not coreReady in window'
  exit 3
}
$tok = [IO.File]::ReadAllText($tokenFile).Trim()
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Repo 'tools\openagents\verify_all_agents.ps1') 2>&1 | Write-Output
Write-Output 'RESULT: coreReady'
