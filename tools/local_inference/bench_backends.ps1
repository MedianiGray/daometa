# bench-backends.ps1 — CPU(11434, llama-cpp-python) vs Vulkan(临时 8081, b12986) 同条件对比
#
# 为什么要有这个脚本：
#   有人报「Intel UHD 620 Vulkan 生成 11.18 t/s」，而本机 CPU 路径历史上约 15 t/s。
#   两个数字来自不同工具（llama-bench vs 实际服务）、不同上下文、不同负载，不能直接比。
#   这里用同一个 prompt、同一次开机、同一块盘，量「端到端 t/s」，给一个能拍板的数。
#
# 用法（重启后、内存空出来再跑）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File bench_backends.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File bench_backends.ps1 -Rounds 5
#
# 它只读 CPU 侧（11434 已在跑），临时起一个 Vulkan 服务在 8081，跑完自动关掉。

param(
  [string]$Model = 'I:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf',
  [string]$VkBin = 'I:\AI\downloads\vkbin',
  [int]$VkPort = 8081,
  [int]$CpuPort = 11434,
  [int]$VkCtx = 1024,
  [int]$Rounds = 3,
  [int]$MaxTokens = 32
)

$ErrorActionPreference = 'Stop'
$Prompt = '用三句话说明机械硬盘碎片整理对目录遍历速度的影响，不要用列表。'

function Wait-Health([int]$port, [int]$sec = 150) {
  for ($i = 0; $i -lt $sec; $i++) {
    Start-Sleep -Seconds 1
    try {
      $null = Invoke-RestMethod "http://127.0.0.1:$port/health" -TimeoutSec 2
      return $true
    } catch {}
  }
  return $false
}

function Measure-Backend([string]$name, [int]$port) {
  $rows = @()
  # 预热：让进程把权重读进内存/显存，第一次不计
  try {
    $w = @{ model = 'x'; messages = @(@{ role = 'user'; content = 'hi' }); max_tokens = 4; stream = $false } |
         ConvertTo-Json -Depth 6 -Compress
    $null = Invoke-WebRequest "http://127.0.0.1:$port/v1/chat/completions" -Method POST `
            -Body ([Text.Encoding]::UTF8.GetBytes($w)) -ContentType 'application/json; charset=utf-8' `
            -TimeoutSec 300 -UseBasicParsing
  } catch { $rows += [pscustomobject]@{ Backend = $name; Round = 0; Note = ('warmup fail: ' + $_.Exception.Message) }; return $rows }

  for ($r = 1; $r -le $Rounds; $r++) {
    $body = @{ model = 'x'; messages = @(@{ role = 'user'; content = $Prompt }); max_tokens = $MaxTokens; stream = $false } |
            ConvertTo-Json -Depth 6 -Compress
    $t0 = Get-Date
    try {
      $resp = Invoke-WebRequest "http://127.0.0.1:$port/v1/chat/completions" -Method POST `
              -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' `
              -TimeoutSec 600 -UseBasicParsing
      $el = ((Get-Date) - $t0).TotalSeconds
      $j = $resp.Content | ConvertFrom-Json
      $ct = [int]$j.usage.completion_tokens
      $pt = [int]$j.usage.prompt_tokens
      $rows += [pscustomobject]@{
        Backend = $name; Round = $r; Seconds = [math]::Round($el, 2)
        PromptTok = $pt; OutTok = $ct
        End2End_tps = [math]::Round($ct / [math]::Max($el, 0.01), 2)
        Note = ''
      }
    } catch {
      $rows += [pscustomobject]@{ Backend = $name; Round = $r; Seconds = $null; PromptTok = $null; OutTok = $null; End2End_tps = $null; Note = $_.Exception.Message }
    }
  }
  return $rows
}

$os0 = Get-CimInstance Win32_OperatingSystem
Write-Host ('开始：可用内存 {0:N0} MB' -f ($os0.FreePhysicalMemory / 1KB))

if (-not (Wait-Health $CpuPort 3)) { throw "CPU 侧 $CpuPort 没在跑，先 hub.ps1 up 或 serve.ps1" }
$rows = @()
$rows += Measure-Backend 'CPU(11434)' $CpuPort

# 起 Vulkan，跑完必关
$srv = Join-Path $VkBin 'llama-server.exe'
if (-not (Test-Path -LiteralPath $srv)) { throw "找不到 $srv" }
$log = 'I:\AI\logs\bench-vk.log'
Write-Host '启动 Vulkan 服务（8081, ctx 1024, -ngl 99, -dev Vulkan0）…'
$p = Start-Process -FilePath $srv -ArgumentList @('-m', "`"$Model`"", '-ngl', '99', '-dev', 'Vulkan0',
      '-c', [string]$VkCtx, '--host', '127.0.0.1', '--port', [string]$VkPort) `
      -RedirectStandardOutput $log -RedirectStandardError ($log + '.err') -PassThru -WindowStyle Hidden
try {
  if (Wait-Health $VkPort 180) {
    $rows += Measure-Backend 'Vulkan(8081)' $VkPort
  } else {
    $rows += [pscustomobject]@{ Backend = 'Vulkan(8081)'; Round = 0; Note = '180s 未就绪，看 ' + $log + '.err' }
  }
} finally {
  try { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } catch {}
  Start-Sleep -Seconds 1
  Get-NetTCPConnection -LocalPort $VkPort -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

$os1 = Get-CimInstance Win32_OperatingSystem
Write-Host ''
$rows | Format-Table Backend, Round, Seconds, PromptTok, OutTok, End2End_tps, Note -AutoSize | Out-String -Width 120 | Write-Host
$avg = $rows | Where-Object { $_.End2End_tps } | Group-Object Backend | ForEach-Object {
  [pscustomobject]@{
    Backend = $_.Name
    Avg_tps = [math]::Round((($_.Group | Measure-Object End2End_tps -Average).Average), 2)
    Runs = $_.Count
  }
}
$avg | Format-Table -AutoSize | Out-String -Width 60 | Write-Host
Write-Host ('结束：可用内存 {0:N0} MB' -f ($os1.FreePhysicalMemory / 1KB))
Write-Host '判据：Avg_tps 高的那条用于日常；若 Vulkan 低于 5% 以上，没有切换价值。'
