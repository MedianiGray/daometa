# Install the CLI binaries for agent types whose catalog spec is a plain npm
# global package. Sequential on purpose: 11 parallel npm installs saturate the
# 120 GB system SSD and starve the local model.
param(
  [string]$Control = 'http://127.0.0.1:8470',
  [string[]]$Types,
  [int]$PollSec = 15,
  [int]$MaxWaitSec = 600
)

$logPath = 'I:\AI\logs\install_agents.log'
function Log($m) {
  $line = ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m)
  Add-Content -Path $logPath -Value $line -Encoding UTF8
  Write-Output $line
}

$token = (Get-Content "$env:USERPROFILE\.openagents\control.token" -Raw).Trim()
$hdr = @{ Authorization = "Bearer $token" }

if (-not $Types -or $Types.Count -eq 0) {
  $Types = @('claude', 'openclaw', 'codex', 'kimi', 'cline', 'commandcode', 'copilot', 'gemini', 'pi', 'qwen-code', 'codebuddy')
}

$results = @()
foreach ($t in $Types) {
  $cat = Invoke-RestMethod "$Control/catalog" -Headers $hdr -TimeoutSec 40
  $done = $false
  foreach ($i in $cat.installed) { if ($i.name -eq $t) { $done = $true } }
  if ($done) { Log ("skip  " + $t + " already installed"); $results += ('{0,-12} already' -f $t); continue }

  try {
    Invoke-RestMethod "$Control/install" -Method Post -Headers $hdr -ContentType 'application/json' -Body (@{ type = $t } | ConvertTo-Json -Compress) -TimeoutSec 40 | Out-Null
    Log ("start " + $t)
  } catch {
    Log ("fail  " + $t + " request: " + $_.Exception.Message)
    $results += ('{0,-12} request-fail' -f $t)
    continue
  }

  $elapsed = 0
  $ok = $false
  while ($elapsed -lt $MaxWaitSec) {
    Start-Sleep -Seconds $PollSec
    $elapsed += $PollSec
    $cat = Invoke-RestMethod "$Control/catalog" -Headers $hdr -TimeoutSec 40
    foreach ($i in $cat.installed) {
      if ($i.name -eq $t) { $ok = $true; $ver = $i.version }
    }
    if ($ok) { break }
  }
  if ($ok) {
    Log ("ok    " + $t + " version=" + $ver + " in " + $elapsed + "s")
    $results += ('{0,-12} installed {1}' -f $t, $ver)
  } else {
    Log ("time  " + $t + " not installed within " + $MaxWaitSec + "s")
    $results += ('{0,-12} timeout' -f $t)
  }
}

$results -join "`r`n" | Set-Content 'I:\AI\logs\install_agents_summary.txt' -Encoding UTF8
Log 'done'
