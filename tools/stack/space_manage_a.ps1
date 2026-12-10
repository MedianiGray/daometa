# space_manage_a.ps1 — 提权执行：删残骸 + C->I 链接搬家（agent 缓存 / AI模型）
# 全程写日志 I:\AI\logs\space_a.txt，每一步 try/catch 不中断
$ErrorActionPreference = 'Continue'
$log = 'I:\AI\logs\space_a.txt'
function W($m){ $m | Out-File $log -Append -Encoding utf8 }
W ('=== start ' + (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))
W ('free C before = {0:N2} GB / I = {1:N2} GB' -f ((Get-PSDrive C).Free/1GB), ((Get-PSDrive I).Free/1GB))

$del = @(
  'C:\Program Files (x86)\__old',
  'C:\ProgramData\__old',
  'C:\$WINDOWS.~BT'
)
foreach($p in $del){
  try{
    if(Test-Path -LiteralPath $p){
      Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction Stop
      W ("DEL ok  $p")
    } else { W ("SKIP    $p (not exist)") }
  }catch{ W ("DEL ERR $p : " + $_.Exception.Message) }
}

# C:\Temp 内容清空（保留目录）
try{
  Get-ChildItem 'C:\Temp' -Force -ErrorAction SilentlyContinue | ForEach-Object {
    try{ Remove-Item $_.FullName -Recurse -Force -ErrorAction Stop }catch{ W ('TEMP ERR ' + $_.Exception.Message) }
  }
  W 'TEMP ok C:\Temp'
}catch{ W ('TEMP ERR ' + $_.Exception.Message) }

$pairs = @(
  @{s='C:\Users\35342\AppData\Local\@deepseek-aidsh-desktop-updater'; d='I:\UserData\35342\AppData\Local\@deepseek-aidsh-desktop-updater'},
  @{s='C:\Users\35342\AppData\Local\agy';                             d='I:\UserData\35342\AppData\Local\agy'},
  @{s='C:\Users\35342\AppData\Local\copilot';                         d='I:\UserData\35342\AppData\Local\copilot'},
  @{s='C:\Users\35342\AppData\Local\copilot-sdk';                     d='I:\UserData\35342\AppData\Local\copilot-sdk'},
  @{s='C:\Users\35342\AppData\Local\cursor-agent';                    d='I:\UserData\35342\AppData\Local\cursor-agent'},
  @{s='C:\Users\35342\AppData\Local\Kiro-Cli';                        d='I:\UserData\35342\AppData\Local\Kiro-Cli'},
  @{s='C:\Users\35342\AppData\Local\github-copilot-sdk';              d='I:\UserData\35342\AppData\Local\github-copilot-sdk'},
  @{s='C:\Users\35342\AppData\Local\github-copilot-git';              d='I:\UserData\35342\AppData\Local\github-copilot-git'},
  @{s='C:\Users\35342\AI\models';                                     d='I:\AI\models'}
)
foreach($p in $pairs){
  $s=$p.s; $d=$p.d
  try{
    if(-not (Test-Path -LiteralPath $s)){ W ("MOVE skip  $s (not exist)"); continue }
    $it = Get-Item -LiteralPath $s -Force
    if($it.LinkType){ W ("MOVE skip  $s (already link -> " + $it.Target + ")"); continue }
    if(-not (Test-Path -LiteralPath (Split-Path $d -Parent))){ New-Item -ItemType Directory -Force -Path (Split-Path $d -Parent) | Out-Null }
    $r = robocopy $s $d /E /MOVE /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
    $code = $LASTEXITCODE
    if($code -lt 8){
      if(Test-Path -LiteralPath $s){ Remove-Item -LiteralPath $s -Recurse -Force -ErrorAction SilentlyContinue }
      New-Item -ItemType Junction -Path $s -Target $d -Force | Out-Null
      $chk = Get-Item -LiteralPath $s -Force
      W ("MOVE ok    $s -> $d  (robocode=$code, linktype=" + $chk.LinkType + ")")
    } else { W ("MOVE ERR   $s robocopy code=$code (保留原目录，未建链接)") }
  }catch{ W ("MOVE ERR   $s : " + $_.Exception.Message) }
}

W ('free C after  = {0:N2} GB / I = {1:N2} GB' -f ((Get-PSDrive C).Free/1GB), ((Get-PSDrive I).Free/1GB))
W ('=== end ' + (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))
