# The control plane probes each registered CLI (`<cli> status` / `--version`) to
# refresh health. When a probe hangs (command-code does), every new poll spawns
# another orphan and the machine drowns in node children: 48 of them once held
# 6 GB of commit charge and pushed the 8470 API into timeout.
#
# This sweeper only touches probes: node processes whose command line points at
# .openagents\runtimes AND carries a status/--version argument AND is older than
# -MinAgeSec. npm install children live under runtimes too, but their command
# line is npm-cli.js / postinstall scripts, so the probe filter never hits them.
param(
  [int]$MinAgeSec = 60,
  [int]$IntervalSec = 20,
  [int]$LoopSec = 0,
  [string]$LogPath = 'I:\AI\logs\probe_sweep.log'
)

function SweepOnce {
  $now = Get-Date
  $targets = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object {
    ($_.CommandLine -match '\.openagents\\runtimes' -and
      ($_.CommandLine -match ' status' -or $_.CommandLine -match '--version')) -or
    # 2026-12-09: the batch health probe itself (`agent-connector.js runtimes --json --types ...`)
    # hangs when one CLI in the batch blocks; the old filter only caught per-CLI children, so four
    # batch probes piled up and pushed 8470 into timeout.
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
  $line = ('[{0}] probes={1} killed={2} commit={3}GB free={4}MB' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), @($targets).Count, $killed, $commit, $mem.AvailableMBytes)
  Add-Content -Path $LogPath -Value $line -Encoding UTF8
  if ($killed -gt 0) { Write-Output $line }
  return $commit
}

if ($LoopSec -le 0) {
  SweepOnce | Out-Null
  return
}

$deadline = (Get-Date).AddSeconds($LoopSec)
while ((Get-Date) -lt $deadline) {
  SweepOnce | Out-Null
  Start-Sleep -Seconds $IntervalSec
}
