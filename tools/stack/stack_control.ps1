# One entry point for the local AI stack, on demand only.
#
# Why: the machine reprovisioned itself at boot for a while (gateway, local model,
# task queue, OpenAgents control, watchdog, memsched, a startup .cmd) and the user
# asked for the opposite - boot as small as possible, no model resident, nothing
# that flashes a console window. Everything the stack needs is started here, from
# a desktop shortcut, and stopped here when done.
#
#   powershell -File stack_control.ps1 -Start    (all children hidden, idempotent)
#   powershell -File stack_control.ps1 -Stop
#   powershell -File stack_control.ps1 -Status
#
# Judgement: a component is "up" when its port listens, not when a process with
# a matching name exists. Ports: 8400 gateway, 8420 queue, 11434 local model,
# 8470 OpenAgents control.
param(
  [switch]$Start,
  [switch]$Stop,
  [switch]$Status,
  [int]$LoopHours = 8
)

$py = 'C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe'
$hubDir = 'I:\AI\tokenhub'
$openAgentsStarter = Join-Path $PSScriptRoot '..\openagents\start_openagents_control.ps1'
$sweeper = Join-Path $PSScriptRoot '..\openagents\sweep_stale_probes.ps1'
$sweepLog = 'I:\AI\logs\sweeper_loop.log'

function Test-Port([int]$p) {
  $c = New-Object Net.Sockets.TcpClient
  try { $c.Connect('127.0.0.1', $p); $c.Close(); return $true } catch { return $false }
}

function Launch-Hidden([string]$exe, [string[]]$argv, [string]$workDir) {
  $p = @{ FilePath = $exe; WindowStyle = 'Hidden'; PassThru = $true }
  if ($argv) { $p.ArgumentList = $argv }
  if ($workDir) { $p.WorkingDirectory = $workDir }
  Start-Process @p
}

function Show-Status {
  foreach ($x in @(
      @{ n = 'gateway 8400'; p = 8400 },
      @{ n = 'queue 8420'; p = 8420 },
      @{ n = 'local model 11434'; p = 11434 },
      @{ n = 'openagents 8470'; p = 8470 })) {
    $up = Test-Port $x.p
    Write-Output ('{0,-18} {1}' -f $x.n, $(if ($up) { 'up' } else { 'down' }))
  }
  $mem = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
  Write-Output ('commit={0}/{1} GB  free={2} MB' -f [math]::Round($mem.CommittedBytes / 1GB, 2), [math]::Round($mem.CommitLimit / 1GB, 2), $mem.AvailableMBytes)
  $probe = @(Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object { $_.CommandLine -match '\.openagents\\runtimes' })
  Write-Output ('probe node children=' + $probe.Count)
  # The two helper loops are what brings the stack back after a -Stop, so they
  # are part of the "is it really down" answer, not an implementation detail.
  $loops = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'memsched_loop|sweep_stale_probes' })
  Write-Output ('helper loops=' + $loops.Count)
}

if ($Stop) {
  # Only these command lines. Never a blanket "kill all python/node" - the Doubao
  # client, the editor and the user's own sessions live in the same process space.
  # memsched_loop / sweeper_loop must be in this list: they are the parents that
  # respawn memsched.py and the sweeper every few minutes, so killing only the
  # python child used to leave the stack quietly coming back after "stop".
  $patterns = @('hubrouter\.py', 'infer_server\.py', 'tokenhub_queue\.py', 'memsched_loop', 'memsched\.py', 'sweep_stale_probes', 'agent-launcher', 'OpenAgents')
  $killed = 0
  foreach ($p in (Get-CimInstance Win32_Process)) {
    if (-not $p.CommandLine) { continue }
    foreach ($pat in $patterns) {
      if ($p.CommandLine -match $pat) {
        try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; $killed++ } catch {}
        break
      }
    }
  }
  Write-Output ('stopped processes=' + $killed)
  Show-Status
  return
}

if ($Status -or (-not $Start)) {
  Show-Status
  return
}

# --- Start (idempotent: each step checks the port first) ---
if (-not (Test-Port 8400)) {
  Launch-Hidden $py @('hubrouter.py') $hubDir | Out-Null
  Write-Output 'gateway: starting'
} else { Write-Output 'gateway: already up' }

if (-not (Test-Port 8420)) {
  Launch-Hidden $py @('tokenhub_queue.py', '--port', '8420', '--upstream-port', '11434', '--capacity', '8', '--job-timeout', '180', '--log', 'I:\AI\logs\usage_queue.jsonl') $hubDir | Out-Null
  Write-Output 'queue: starting'
} else { Write-Output 'queue: already up' }

if (-not (Test-Port 11434)) {
  Launch-Hidden $py @('infer_server.py', '--model', 'C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf', '--port', '11434', '--threads', '8', '--ctx', '2048') $hubDir | Out-Null
  Write-Output 'local model: starting'
} else { Write-Output 'local model: already up' }

if (-not (Test-Port 8470)) {
  # start_openagents_control.ps1 unpacks the portable build and waits for the inner
  # UI process (226 s cold, 135 s warm). Run it hidden so no console appears.
  if (Test-Path $openAgentsStarter) {
    Launch-Hidden 'powershell.exe' @('-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $openAgentsStarter) $null | Out-Null
    Write-Output 'openagents: starting (cold start takes ~226 s)'
  } else {
    Write-Output 'openagents: starter script missing'
  }
} else { Write-Output 'openagents: already up' }

# Background helpers that only make sense while the stack runs.
# They loop for $LoopHours then exit on their own, so a closed session leaves nothing behind.
if (-not (Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'sweep_stale_probes' })) {
  Launch-Hidden 'powershell.exe' @('-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $sweeper, '-MinAgeSec', '45', '-IntervalSec', '20', '-LoopSec', ($LoopHours * 3600)) $null | Out-Null
  Write-Output ('probe sweeper: looping for {0} h' -f $LoopHours)
}

$memLoop = @"
`$end = (Get-Date).AddHours($LoopHours)
while ((Get-Date) -lt `$end) {
  # phys 65 is the real闸 on 8 GB: above it the UI drops frames even though
  # commit is fine. The action is page-out, not "free memory".
  & '$py' 'I:\AI\tokenhub\memsched.py' --smart --on 90 --low 300 --interval 180 --phys 65 2>&1 |
    Out-File -FilePath 'I:\AI\logs\memsched.log' -Append -Encoding utf8
  Start-Sleep -Seconds 190
}
"@
$memScript = 'I:\AI\logs\memsched_loop.ps1'
Set-Content -Path $memScript -Value $memLoop -Encoding UTF8
if (-not (Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'memsched_loop' })) {
  Launch-Hidden 'powershell.exe' @('-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $memScript) $null | Out-Null
  Write-Output ('mem scheduler: looping for {0} h' -f $LoopHours)
}

Start-Sleep -Seconds 3
Show-Status
