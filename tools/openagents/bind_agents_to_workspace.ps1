# bind_agents_to_workspace.ps1
# Purpose: agents created through POST /agents/create are LOCAL-ONLY in daemon.yaml
# (no "network:" / "node_id:"), so the client workspace view counts only the ones
# that carry a network binding. This script backfills the binding for every agent
# block that is missing it.
#
# The daemon watches daemon.yaml and hot-reloads; no restart is needed.
#
# Usage:
#   .\bind_agents_to_workspace.ps1            # dry run, prints what would change
#   .\bind_agents_to_workspace.ps1 -Apply     # backup + rewrite + verify via HTTP

param(
  [string]$DaemonYaml = "$env:USERPROFILE\.openagents\daemon.yaml",
  [string]$Network = "",
  [string]$NodeId = "",
  [int]$ControlPort = 8470,
  [switch]$Apply
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $DaemonYaml)) {
  throw "daemon.yaml not found: $DaemonYaml"
}

$lines = Get-Content -LiteralPath $DaemonYaml -Encoding UTF8

# 1) discover binding values from an already-bound block
if (-not $Network) {
  $netLine = $lines | Where-Object { $_ -match '^  network:\s*\S+' } | Select-Object -First 1
  if ($netLine) { $Network = ($netLine -replace '^  network:\s*', '').Trim() }
}
if (-not $NodeId) {
  $nodeLine = $lines | Where-Object { $_ -match '^  node_id:\s*\S+' } | Select-Object -First 1
  if ($nodeLine) { $NodeId = ($nodeLine -replace '^  node_id:\s*', '').Trim() }
}
if (-not $Network) { throw "No network binding found and -Network not given" }
if (-not $NodeId)  { throw "No node_id found and -NodeId not given" }

Write-Host "network = $Network"
Write-Host "node_id = $NodeId"

# 2) scan the agents: section, patch each block on the way out
$out = New-Object System.Collections.Generic.List[string]
$patched = New-Object System.Collections.Generic.List[string]
$pending = $null          # current agent block lines
$inAgents = $false
$keep = $false

function Flush-Block {
  param($blk)
  if (-not $blk -or $blk.Count -eq 0) { return }
  $name = ($blk[0] -replace '^- name:\s*', '').Trim()
  $hasNet = $false
  foreach ($x in $blk) { if ($x -match '^  network:') { $hasNet = $true; break } }
  if (-not $hasNet) {
    $roleIdx = -1
    for ($k = 0; $k -lt $blk.Count; $k++) {
      if ($blk[$k] -match '^  role:') { $roleIdx = $k; break }
    }
    if ($roleIdx -lt 0) { $roleIdx = 0 }
    $blk = New-Object System.Collections.Generic.List[string]
    foreach ($y in $args0) { }
  }
}

# simpler: do it inline without a helper (helper scoping was the source of the bug)
$out.Clear()
$pending = New-Object System.Collections.Generic.List[string]

foreach ($ln in $lines) {
  $isAgentStart = $ln -match '^- name:\s*(.+)$'
  $isSectionEnd = $ln -match '^[A-Za-z].*:\s*$' -and $ln -notmatch '^- '

  if ($isAgentStart) {
    if ($pending.Count -gt 0) {
      $blk = $pending
      $name = ($blk[0] -replace '^- name:\s*', '').Trim()
      $hasNet = $false
      foreach ($x in $blk) { if ($x -match '^  network:') { $hasNet = $true; break } }
      if (-not $hasNet) {
        $roleIdx = -1
        for ($k = 0; $k -lt $blk.Count; $k++) { if ($blk[$k] -match '^  role:') { $roleIdx = $k; break } }
        if ($roleIdx -lt 0) { $roleIdx = 0 }
        $newBlk = New-Object System.Collections.Generic.List[string]
        for ($k = 0; $k -lt $blk.Count; $k++) {
          $newBlk.Add($blk[$k])
          if ($k -eq $roleIdx) {
            $newBlk.Add("  network: $Network")
            $newBlk.Add("  node_id: $NodeId")
          }
        }
        if ($roleIdx -eq 0) { $newBlk.Insert(1, "  network: $Network"); $newBlk.Insert(2, "  node_id: $NodeId") }
        foreach ($y in $newBlk) { $out.Add($y) }
        $patched.Add($name)
      } else {
        foreach ($y in $blk) { $out.Add($y) }
      }
    }
    $pending = New-Object System.Collections.Generic.List[string]
    $pending.Add($ln)
    continue
  }

  if ($isSectionEnd -and $ln -notmatch '^  ' -and $pending.Count -gt 0) {
    # leaving the agents section: flush pending then emit the section header
    $blk = $pending
    $name = ($blk[0] -replace '^- name:\s*', '').Trim()
    $hasNet = $false
    foreach ($x in $blk) { if ($x -match '^  network:') { $hasNet = $true; break } }
    if (-not $hasNet) {
      $roleIdx = -1
      for ($k = 0; $k -lt $blk.Count; $k++) { if ($blk[$k] -match '^  role:') { $roleIdx = $k; break } }
      if ($roleIdx -lt 0) { $roleIdx = 0 }
      $newBlk = New-Object System.Collections.Generic.List[string]
      for ($k = 0; $k -lt $blk.Count; $k++) {
        $newBlk.Add($blk[$k])
        if ($k -eq $roleIdx) {
          $newBlk.Add("  network: $Network")
          $newBlk.Add("  node_id: $NodeId")
        }
      }
      if ($roleIdx -eq 0) { $newBlk.Insert(1, "  network: $Network"); $newBlk.Insert(2, "  node_id: $NodeId") }
      foreach ($y in $newBlk) { $out.Add($y) }
      $patched.Add($name)
    } else {
      foreach ($y in $blk) { $out.Add($y) }
    }
    $pending = New-Object System.Collections.Generic.List[string]
    $out.Add($ln)
    continue
  }

  if ($pending.Count -gt 0) { $pending.Add($ln) } else { $out.Add($ln) }
}

if ($pending.Count -gt 0) {
  $blk = $pending
  $name = ($blk[0] -replace '^- name:\s*', '').Trim()
  $hasNet = $false
  foreach ($x in $blk) { if ($x -match '^  network:') { $hasNet = $true; break } }
  if (-not $hasNet) {
    $roleIdx = -1
    for ($k = 0; $k -lt $blk.Count; $k++) { if ($blk[$k] -match '^  role:') { $roleIdx = $k; break } }
    if ($roleIdx -lt 0) { $roleIdx = 0 }
    $newBlk = New-Object System.Collections.Generic.List[string]
    for ($k = 0; $k -lt $blk.Count; $k++) {
      $newBlk.Add($blk[$k])
      if ($k -eq $roleIdx) {
        $newBlk.Add("  network: $Network")
        $newBlk.Add("  node_id: $NodeId")
      }
    }
    if ($roleIdx -eq 0) { $newBlk.Insert(1, "  network: $Network"); $newBlk.Insert(2, "  node_id: $NodeId") }
    foreach ($y in $newBlk) { $out.Add($y) }
    $patched.Add($name)
  } else {
    foreach ($y in $blk) { $out.Add($y) }
  }
}

Write-Host ("would patch {0} agent(s): {1}" -f $patched.Count, ($patched -join ', '))

if (-not $Apply) {
  Write-Host "dry run only; pass -Apply to write"
  return
}
if ($patched.Count -eq 0) {
  Write-Host "nothing to do"
  return
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$bak = "$DaemonYaml.bak-$stamp"
Copy-Item -LiteralPath $DaemonYaml -Destination $bak -Force
Write-Host "backup: $bak"

Set-Content -LiteralPath $DaemonYaml -Value $out -Encoding UTF8
Write-Host "written: $DaemonYaml"

# 3) verify through the daemon (daemon.yaml is hot-reloaded)
Start-Sleep -Seconds 5
try {
  $tok = (Get-Content -LiteralPath "$env:USERPROFILE\.openagents\control.token" -Raw).Trim()
  $h = @{ Authorization = "Bearer $tok" }
  $agents = (Invoke-RestMethod "http://127.0.0.1:$ControlPort/agents" -Headers $h -TimeoutSec 25).agents
  Write-Host ("daemon: agents={0}" -f $agents.Count)
  $agents | Group-Object network | ForEach-Object {
    $label = if ($_.Name) { $_.Name } else { '(local)' }
    Write-Host ("  network {0} = {1}" -f $label, $_.Count)
  }
}
catch {
  Write-Host ("verify failed: {0}" -f $_.Exception.Message)
}
