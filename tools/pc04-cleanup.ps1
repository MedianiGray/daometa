# =====================================================================
# PC04 痕迹清理（只删我留下的探针文件，不碰任何系统/用户数据）
# 背景：PC04 不是本人机器，按纪律"别人的机器不留文件"。
# 默认 dry-run：只列出将要删除的文件。加 -Apply 才真删。
#   用法（在 PC04 上，管理员或普通用户均可）：
#     powershell -NoProfile -ExecutionPolicy Bypass -File pc04-cleanup.ps1
#     powershell -NoProfile -ExecutionPolicy Bypass -File pc04-cleanup.ps1 -Apply
# =====================================================================
param(
  [switch]$Apply,
  [string[]]$Roots = @($env:TEMP, "$env:LOCALAPPDATA\Temp", 'C:\Temp', 'C:\Windows\Temp', "$env:USERPROFILE\Downloads", "$env:USERPROFILE\Desktop", "$env:USERPROFILE\Documents"),
  [datetime]$Since = (Get-Date).AddDays(-14)
)

# 我在 PC04 上可能留下的文件名特征（只认这些，别的一概不动）
$patterns = @(
  'probe*.ps1', 'probe*.txt', 'bench*.ps1', 'bench*.py', 'bench*.txt',
  'membw*', 'bwtest*', 'speedtest*', 'mem_probe*', 'diskprobe*',
  'mtbw*', 'chunkdl*', 'llm_budget*', 'daometa*', 'qwen*.gguf', '*.chunk'
)

$hits = @()
foreach ($root in ($Roots | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) } | Select-Object -Unique)) {
  foreach ($p in $patterns) {
    try {
      Get-ChildItem -LiteralPath $root -Filter $p -File -Force -ErrorAction Stop |
        Where-Object { $_.LastWriteTime -ge $Since } |
        ForEach-Object { $hits += $_ }
    } catch { }
  }
}

$hits = $hits | Sort-Object FullName -Unique

"扫描根目录："
$Roots | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) } | Select-Object -Unique | ForEach-Object { "  $_" }
""
"命中文件：$($hits.Count) 个（时间范围：$($Since.ToString('yyyy-MM-dd')) 之后）"
if ($hits.Count -eq 0) { "没有命中，PC04 上没有我留下的探针文件。"; exit 0 }

$hits | ForEach-Object { "  {0}  {1,10:N0} B  {2}" -f $_.FullName, $_.Length, $_.LastWriteTime.ToString('yyyy-MM-dd HH:mm') }

if (-not $Apply) {
  ""
  "当前为 dry-run，未删除任何文件。确认无误后加 -Apply 再跑一次。"
  exit 0
}

""
"开始删除……"
$ok = 0; $fail = 0
foreach ($f in $hits) {
  try { Remove-Item -LiteralPath $f.FullName -Force -ErrorAction Stop; $ok++ }
  catch { $fail++; "  失败：$($f.FullName) —— $($_.Exception.Message)" }
}
""
"完成：删除 $ok 个，失败 $fail 个。"

# 复核：把同一批规则再跑一遍，确认已清空
$left = 0
foreach ($root in ($Roots | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) } | Select-Object -Unique)) {
  foreach ($p in $patterns) {
    try { $left += (Get-ChildItem -LiteralPath $root -Filter $p -File -Force -ErrorAction SilentlyContinue |
      Where-Object { $_.LastWriteTime -ge $Since }).Count } catch { }
  }
}
"复核：仍有 $left 个同规则文件残留。"
