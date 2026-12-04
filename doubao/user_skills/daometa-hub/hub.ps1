param(
  [Parameter(Position=0)][string]$Cmd = 'health',
  [Parameter(Position=1)][string]$Model = 'local',
  [Parameter(Position=2)][string]$Prompt = 'ping',
  [Parameter(Position=3)][int]$MaxTokens = 512
)

# daometa-hub : one entry for the local model hub on this machine.
# All output is ASCII-safe; callers read stdout.

$ErrorActionPreference = 'Stop'
$PY    = 'C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe'
$GATE  = 'http://127.0.0.1:8400/v1/chat/completions'
$HEALTH= 'http://127.0.0.1:8400/healthz'
$ROOT  = 'C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa'
$LOG   = 'I:\AI\logs\usage.jsonl'

function Get-Health {
  try {
    $h = Invoke-RestMethod -Uri $HEALTH -Method GET -TimeoutSec 6
    $names = @()
    if ($h.routes) { $names = $h.routes | ForEach-Object { $_.name } }
    Write-Output ('GATEWAY=up ROUTES=' + ($names -join ','))
  } catch {
    Write-Output ('GATEWAY=down ERR=' + $_.Exception.Message)
  }
  foreach ($p in 8420,11434) {
    $ok = Test-NetConnection -ComputerName 127.0.0.1 -Port $p -InformationLevel Quiet -WarningAction SilentlyContinue
    Write-Output ("PORT $p=" + $(if ($ok) { 'up' } else { 'down' }))
  }
}

function Invoke-Ask {
  $obj = @{
    model      = $Model
    messages   = @(@{ role = 'user'; content = $Prompt })
    max_tokens = $MaxTokens
    stream     = $false
  }
  $json  = $obj | ConvertTo-Json -Depth 8 -Compress
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
  $sw = [System.Diagnostics.Stopwatch]::StartNew()
  $r = Invoke-WebRequest -Uri $GATE -Method POST -Body $bytes -ContentType 'application/json; charset=utf-8' -TimeoutSec 300 -UseBasicParsing
  $sw.Stop()
  $o = $r.Content | ConvertFrom-Json
  Write-Output ('STATUS=' + $r.StatusCode + ' MS=' + $sw.ElapsedMilliseconds)
  Write-Output ('FALLBACK=' + [string]$r.Headers['x-hub-fallback'])
  Write-Output ('MODEL=' + [string]$o.model)
  Write-Output ('TEXT=' + [string]$o.choices[0].message.content)
}

function Register-Ctx {
  & $PY (Join-Path $ROOT 'tools\migrate\build_context.py') @args
  $f = Join-Path $ROOT 'PROJECT_CONTEXT.md'
  if (Test-Path -LiteralPath $f) {
    $n = (Get-Item -LiteralPath $f).Length
    Write-Output ("CONTEXT=" + $f + " BYTES=" + $n)
  }
}

switch ($Cmd.ToLower()) {
  'health' { Get-Health }
  'up'     { & $PY (Join-Path $ROOT 'tools\resilience\watchdog.py') '--once' }
  'ask'    { Invoke-Ask }
  'ctx'    { Register-Ctx }
  'log'    { if (Test-Path -LiteralPath $LOG) { Get-Content -LiteralPath $LOG -Tail 20 -Encoding UTF8 } else { Write-Output 'NO LOG' } }
  'routes' { try { (Invoke-RestMethod -Uri $HEALTH -TimeoutSec 6).routes | ConvertTo-Json -Depth 6 } catch { Write-Output ('ERR=' + $_.Exception.Message) } }
  default  { Write-Output 'usage: hub.ps1 health|up|ask <model> <prompt>|ctx|log|routes' }
}
