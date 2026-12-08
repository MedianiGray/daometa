# Provision every agent type the local OpenAgents control plane advertises.
# For each type we write the default env file (<type>.env) and then create one
# instance named "<type>-hub". Agents whose catalog entry exposes a base URL
# field get that field pointed at the local hub (127.0.0.1:8400); the rest are
# created without fake credentials because they only accept their vendor login.
# We never call /agents/start here: 8 GB RAM cannot host 27 processes.
param(
  [switch]$Apply,
  [string]$Control = 'http://127.0.0.1:8470',
  [string]$Model = 'arkany/doubao-seed-2-0-lite-260428',
  [string]$Key = 'hub-local-8400',
  [string]$Base = 'http://127.0.0.1:8400/v1',
  [int]$DelaySec = 3
)

$ErrorActionPreference = 'Continue'
$logPath = 'I:\AI\logs\provision_agents.log'
function Log($m) {
  $line = ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m)
  if ($Apply) { Add-Content -Path $logPath -Value $line -Encoding UTF8 }
  Write-Output $line
}

$token = (Get-Content "$env:USERPROFILE\.openagents\control.token" -Raw).Trim()
$hdr = @{ Authorization = "Bearer $token" }

$catalog = Invoke-RestMethod "$Control/catalog" -Headers $hdr -TimeoutSec 40
$agents = (Invoke-RestMethod "$Control/agents" -Headers $hdr -TimeoutSec 20).agents
$existing = @{}
foreach ($a in $agents) { $existing[$a.type] = $a.name }

Log ("catalog types=" + $catalog.catalog.Count + " existing=" + $agents.Count)

$summary = @()
foreach ($e in $catalog.catalog) {
  $type = $e.name
  if ($existing.ContainsKey($type)) {
    Log ("skip  " + $type + " already has " + $existing[$type])
    $summary += ('{0,-14} existed  {1}' -f $type, $existing[$type])
    continue
  }

  $fields = @()
  if ($e.env_config) {
    foreach ($f in $e.env_config) { if ($f.name) { $fields += $f.name } }
  }
  # Prefer the OpenAI-compatible knob: the hub only speaks OpenAI wire format.
  # OPENAI_BASE_URL beats LLM_BASE_URL beats anything else that looks like it.
  $baseCandidates = $fields | Where-Object { $_ -match '(BASE_URL|API_BASE|__HOST)$' }
  $baseField = $baseCandidates | Where-Object { $_ -eq 'OPENAI_BASE_URL' } | Select-Object -First 1
  if (-not $baseField) { $baseField = $baseCandidates | Where-Object { $_ -eq 'LLM_BASE_URL' } | Select-Object -First 1 }
  if (-not $baseField) { $baseField = $baseCandidates | Where-Object { $_ -notmatch 'ANTHROPIC' } | Select-Object -First 1 }
  if (-not $baseField) { $baseField = $baseCandidates | Select-Object -First 1 }

  $keyField = $null
  if ($baseField -and $baseField -match 'BASE_URL') { $keyField = ($baseField -replace 'BASE_URL', 'API_KEY') }
  if (-not $keyField) { $keyField = $fields | Where-Object { $_ -match 'API_KEY$' } | Select-Object -First 1 }
  $modelField = $fields | Where-Object { $_ -match 'MODEL$' } | Select-Object -First 1

  $envMap = @{ LLM_API_KEY = $Key; LLM_BASE_URL = $Base; LLM_MODEL = $Model }
  if ($baseField) { $envMap[$baseField] = $Base }
  if ($keyField) { $envMap[$keyField] = $Key }
  if ($modelField) { $envMap[$modelField] = $Model }
  if ($type -eq 'aider') { $envMap['AIDER_PROVIDER'] = 'openai' }
  if ($type -eq 'pi') { $envMap['PI_API_FORMAT'] = 'openai' }

  $wired = [bool]$baseField
  $body = @{ type = $type; env = $envMap } | ConvertTo-Json -Depth 4 -Compress
  $name = $type + '-hub'

  if ($Apply) {
    try {
      Invoke-RestMethod "$Control/agents/env" -Method Post -Headers $hdr -ContentType 'application/json' -Body $body -TimeoutSec 30 | Out-Null
    } catch {
      Log ("fail  " + $type + " env: " + $_.Exception.Message)
      $summary += ('{0,-14} env-fail  {1}' -f $type, $_.Exception.Message)
      continue
    }
    try {
      $r = Invoke-RestMethod "$Control/agents/create" -Method Post -Headers $hdr -ContentType 'application/json' -Body (@{ name = $name; type = $type } | ConvertTo-Json -Compress) -TimeoutSec 30
      $ok = $r.result.success
    } catch {
      Log ("fail  " + $type + " create: " + $_.Exception.Message)
      $summary += ('{0,-14} create-fail  {1}' -f $type, $_.Exception.Message)
      continue
    }
    Log ("made  " + $name + " wired=" + $wired + " ok=" + $ok)
    $summary += ('{0,-14} created  wired={1}' -f $type, $wired)
    Start-Sleep -Seconds $DelaySec
  } else {
    Log ("plan  " + $name + " wired=" + $wired + " base=" + $baseField + " key=" + $keyField + " model=" + $modelField)
    $summary += ('{0,-14} plan     wired={1} base={2}' -f $type, $wired, $baseField)
  }
}

$summary -join "`r`n" | Set-Content 'I:\AI\logs\provision_agents_summary.txt' -Encoding UTF8
Log 'done'
