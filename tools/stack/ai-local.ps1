param(
  [ValidateSet('up','down','status','test','tiers')]
  [string]$Action = 'status',
  [string]$Model = '1.5b',
  [ValidateSet('cpu','radeon')]
  [string]$Gpu = 'cpu',
  [switch]$Force
)

# ai-local: single entry for the local tier. One server, one weight, explicit switch.
# Deployed to I:\AI\bin\ai-local.ps1 (repo copy: tools/stack/ai-local.ps1).
#
# Measured on this box (2026-12-11, llama.cpp build 13025 / 7258196bf), 1.5B q4:
#   CPU  -t 6 -tb 6 -b 2048 -ub 1024 -c 8192 -fa auto -> pp 21.3  tg 11.9  output OK
#   Intel UHD 620 (Vulkan0, fp16:1) -> pp 33.0  tg 9.4  output OK
#   Radeon 530 (Vulkan1, fp16:0) KV@GPU -> fast but OUTPUT GARBAGE
#   Radeon 530 -nkvo -fa auto -> pp 39.5  tg 6.5  output OK (-Gpu radeon)
# Rule: correct output on fp16:0 hardware REQUIRES -nkvo + both GGML_VK_DISABLE_*,
# and in llama-server it also REQUIRES -fa auto. With -fa off the server silently
# stops after ~2 tokens although single-sequence llama-cli is fine.
#
# Tiers are declared in ONE place: tools/hub_router/hub.json -> routes[local].tiers.
# This script only owns the file names + memory gate. The gateway reads tiers from
# hub.json and from the state file this script writes on a successful start.
#
# State file: I:\AI\config\local_state.json
#   {"tier":"3b","id":"qwen2.5-3b-instruct-q4_k_m","weights":"...","gpu":"cpu","started":"..."}
#
# NOTE: keep this file pure ASCII (PS 5.1 + BOM-less UTF-8 = ANSI 936 breakage).

$bin      = 'I:\AI\bin'
$srv      = 'I:\AI\downloads\vkbin\llama-server.exe'
$port     = 11434
$stateDir = 'I:\AI\config'
$stateFile = Join-Path $stateDir 'local_state.json'
$logOut   = 'I:\AI\logs\srv_out.txt'
$logErr   = 'I:\AI\logs\srv_err.txt'

# key -> weights file + alias id + minimum free MB to even try
$tiers = [ordered]@{
  '1.5b'    = @{ file = 'qwen2.5-1.5b-instruct-q4_k_m.gguf';                 id = 'qwen2.5-1.5b-instruct-q4_k_m'; minMB = 2200 }
  '1.5b-q8' = @{ file = 'qwen2.5-1.5b-instruct-q8_0.gguf';                   id = 'qwen2.5-1.5b-instruct-q8_0';   minMB = 2900 }
  '3b'      = @{ file = 'qwen2.5-3b-instruct-q4_k_m.gguf';                   id = 'qwen2.5-3b-instruct-q4_k_m';   minMB = 3400 }
  '7b'      = @{ file = 'qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf';    id = 'qwen2.5-7b-instruct-q4_k_m';   minMB = 5400 }
  '35b'     = @{ file = '';                                                  id = 'qwen4-35b-a3b';                minMB = 22000 }
}

function Get-Tier([string]$key) {
  if ($tiers.Contains($key)) { return $tiers[$key] }
  return $null
}

function Get-Weight([string]$key) {
  $t = Get-Tier $key
  if (-not $t -or -not $t.file) { return $null }
  foreach ($d in 'C:\AI\models', 'I:\AI\models') {
    $p = Join-Path $d $t.file
    if (Test-Path -LiteralPath $p) { return $p }
  }
  return $null
}

function Write-State([string]$key, [string]$path, [string]$gpu) {
  if (-not (Test-Path -LiteralPath $stateDir)) { New-Item -ItemType Directory -Path $stateDir -Force | Out-Null }
  $t = Get-Tier $key
  $obj = [ordered]@{
    tier    = $key
    id      = if ($t) { $t.id } else { '' }
    weights = $path
    gpu     = $gpu
    started = (Get-Date).ToString('s')
  }
  $json = $obj | ConvertTo-Json -Compress
  [IO.File]::WriteAllText($stateFile, $json, (New-Object Text.UTF8Encoding($false)))
}

function Clear-State {
  try {
    if (Test-Path -LiteralPath $stateFile) {
      [IO.File]::WriteAllText($stateFile, '{"tier":"","id":"","weights":"","gpu":"","started":""}', (New-Object Text.UTF8Encoding($false)))
    }
  } catch { }
}

function Stop-Srv {
  Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -like '*llama-server*' -or $_.CommandLine -like '*infer_server.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 3
  Clear-State
}

function Get-SrvProc {
  Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*llama-server*' }
}

function Show-Status {
  $p = Get-SrvProc
  if ($p) {
    $pidSrv = ($p | Select-Object -First 1).ProcessId
    $ws = [math]::Round([double](($p | Select-Object -First 1).WorkingSetSize) / 1MB, 0)
    Write-Output ("service : UP  pid=" + $pidSrv + "  wsMB=" + $ws)
    Write-Output ("command : " + (($p | Select-Object -First 1).CommandLine))
  } else {
    Write-Output "service : DOWN"
  }
  if (Test-Path -LiteralPath $stateFile) {
    Write-Output ("state   : " + (Get-Content -LiteralPath $stateFile -Raw -Encoding UTF8).Trim())
  }
  try {
    $h = (Invoke-WebRequest -Uri ("http://127.0.0.1:" + $port + "/health") -TimeoutSec 5 -UseBasicParsing).Content
    Write-Output ("health  : " + $h)
  } catch { Write-Output "health  : unreachable" }
  $os = Get-CimInstance Win32_OperatingSystem
  $pct = [math]::Round(100 - ($os.FreePhysicalMemory * 100 / $os.TotalVisibleMemorySize), 0)
  Write-Output ("memory  : used " + $pct + "%  free " + [math]::Round($os.FreePhysicalMemory / 1024, 0) + " MB")
  if (Test-Path -LiteralPath $logErr) {
    $tail = Get-Content -LiteralPath $logErr -Tail 3 -Encoding UTF8
    foreach ($l in $tail) { Write-Output ("log     : " + $l) }
  }
}

function Show-Tiers {
  $os = Get-CimInstance Win32_OperatingSystem
  $freeMB = [math]::Round($os.FreePhysicalMemory / 1024, 0)
  Write-Output ("freeMB  : " + $freeMB)
  foreach ($k in $tiers.Keys) {
    $t = $tiers[$k]
    $w = Get-Weight $k
    $state = if ($w) { 'weights OK' } else { 'NOT PROVISIONED' }
    $fit = if ($freeMB -ge $t.minMB) { 'fits' } else { 'needs ' + $t.minMB + 'MB' }
    Write-Output ("  " + $k.PadRight(8) + " id=" + $t.id.PadRight(32) + " " + $state.PadRight(17) + " " + $fit)
  }
}

function Start-Srv([string]$key, [string]$g) {
  $t = Get-Tier $key
  if (-not $t) { Write-Host ("UNKNOWN tier " + $key + "  (known: " + (($tiers.Keys) -join ',') + ")"); return $false }
  $w = Get-Weight $key
  if (-not $w) {
    Write-Host ("MISSING weights for tier " + $key + "  (minMB=" + $t.minMB + "). Declared in hub.json as not provisioned.")
    return $false
  }
  $os = Get-CimInstance Win32_OperatingSystem
  $freeMB = [math]::Round($os.FreePhysicalMemory / 1024, 0)
  # The tier we are leaving still holds its RAM. Gate on what we would actually have
  # AFTER stopping it -- otherwise 3B gets refused on an 8 GB box purely because the
  # 1.5B currently loaded is still occupying memory (2026-12-12 measured: free 2587 MB,
  # 3B needs 3400 MB, switch refused for no real reason).
  $reclaimMB = 0
  foreach ($p in @(Get-SrvProc)) {
    # Neither Get-Process nor CIM WorkingSetSize is trustworthy here: the server runs
    # from another session and both report 2 MB. Use the weight file size named on its
    # command line instead -- a deterministic floor for what stopping it will free.
    if ($p.CommandLine -match '-m\s+"?([^"]+\.gguf)') {
      try { $reclaimMB += [math]::Round((Get-Item -LiteralPath $Matches[1]).Length / 1MB, 0) } catch { }
    }
  }
  $effMB = $freeMB + $reclaimMB
  # Gate first, ask questions later: an 8 GB box that starts a 5.4 GB tier will page,
  # and a paging local model is worse than no local model (docs/104 measured 310 s load,
  # 60 MB free). -Force is for deliberate experiments only.
  if ((-not $Force) -and ($effMB -lt $t.minMB)) {
    Write-Host ("REFUSED=low_memory tier=" + $key + " needMB=" + $t.minMB + " freeMB=" + $freeMB + " reclaimMB=" + $reclaimMB + "  (pass -Force to try anyway)")
    return $false
  }
  Write-Host ("memory  : freeMB=" + $freeMB + " reclaimMB=" + $reclaimMB + " effectiveMB=" + $effMB + " needMB=" + $t.minMB)
  Stop-Srv

  if ($g -eq 'radeon') {
    $env:GGML_VK_DISABLE_COOPMAT = '1'
    $env:GGML_VK_DISABLE_MMQ = '1'
    $extra = @('-c', '4096', '-ngl', '99', '-fa', 'auto', '-nkvo', '--device', 'Vulkan1',
               '-t', '4', '-b', '2048', '-ub', '1024')
  } else {
    $env:GGML_VK_DISABLE_COOPMAT = '0'
    $env:GGML_VK_DISABLE_MMQ = '0'
    $extra = @('-c', '8192', '-ngl', '0', '-t', '6', '-tb', '6', '-b', '2048', '-ub', '1024', '-fa', 'auto')
  }

  $argList = @('-m', $w, '--host', '127.0.0.1', '--port', [string]$port, '--alias', $t.id, '-np', '1') + $extra
  Start-Process -FilePath $srv -ArgumentList $argList -WindowStyle Hidden `
    -RedirectStandardOutput $logOut -RedirectStandardError $logErr | Out-Null

  $deadline = (Get-Date).AddSeconds(300)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest -Uri ("http://127.0.0.1:" + $port + "/health") -TimeoutSec 4 -UseBasicParsing
      if ($r.StatusCode -eq 200) {
        Write-State $key $w $g
        Write-Host ("service : UP  gpu=" + $g + "  tier=" + $key + "  id=" + $t.id + "  weights=" + $w)
        return $true
      }
    } catch { }
    Start-Sleep -Seconds 3
  }
  Write-Host "service : FAILED to come up"
  return $false
}

function Invoke-Test([string]$key) {
  $t = Get-Tier $key
  $alias = if ($t) { $t.id } else { $key }
  $body = @{
    model = $alias
    messages = @(@{ role = 'user'; content = '只回两个字：在的' })
    max_tokens = 32
    stream = $false
    temperature = 0.7
  } | ConvertTo-Json -Depth 6 -Compress
  $sw = [Diagnostics.Stopwatch]::StartNew()
  try {
    $r = Invoke-RestMethod -Uri ("http://127.0.0.1:" + $port + "/v1/chat/completions") -Method Post `
      -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 600
    $sw.Stop()
    $tm = $r.timings
    $dec = if ($tm -and $tm.predicted_ms -gt 0) { [math]::Round($tm.predicted_n / ($tm.predicted_ms / 1000), 1) } else { 0 }
    $pp = if ($tm -and $tm.prompt_ms -gt 0) { [math]::Round($tm.prompt_n / ($tm.prompt_ms / 1000), 1) } else { 0 }
    Write-Output ("test    : " + [math]::Round($sw.Elapsed.TotalSeconds, 1) + "s  pp " + $pp + "  decode " + $dec + " tok/s  alias=" + $alias)
    Write-Output ("reply   : " + $r.choices[0].message.content.Trim())
  } catch {
    $sw.Stop()
    Write-Output ("test    : FAILED " + $_.Exception.Message)
  }
}

switch ($Action) {
  # Keep Start-Srv's output visible. It was piped to Out-Null once and that turned a
  # memory refusal into a silent no-op -- the switch "succeeded" with nothing switched.
  'up'     { $ok = Start-Srv $Model $Gpu; Show-Status; if (-not $ok) { exit 1 } }
  'down'   { Stop-Srv; powershell -NoProfile -ExecutionPolicy Bypass -File 'I:\AI\logs\memtrim.ps1' | Out-Null; Show-Status }
  'status' { Show-Status }
  'test'   { Invoke-Test $Model }
  'tiers'  { Show-Tiers }
}
