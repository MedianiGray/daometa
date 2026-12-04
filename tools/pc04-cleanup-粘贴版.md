# PC04 痕迹清理 · 直接粘贴版（不留文件）

PC04 是别人的机器（HP Pro Tower 288 G9 / i5-12500），本仓库的 `pc04-cleanup.ps1` 要先把脚本传上去才能跑——那就已经"留了文件"。所以这一页是**零落盘**版本：命令全部在内存里执行，用完机器上多不出一条文件。

> **只对 PC04 用。** 本机（联想 81AX）不要跑第二段：特征里有 `qwen|\.gguf$`，本机 `C:\AI\models` 下是真模型，跑下去就把 3B / 1.5B 删了。本机自己那份探针文件在 `I:\WindowsCache\Temp`，属缓存盘，不影响交付。

## 用法

1. 在 PC04 上按 `Win + X`，选 **Windows PowerShell**（不必管理员，只清自己账号目录；要清 `C:\Windows\Temp` 才需要管理员）。
2. 先粘 **第一段（只扫描）**，回车。它会列出近 14 天内、按文件名特征命中的东西，以及总量。
3. 看一眼列表：确认是自己留下的探针/基准/模型分块，不是别人的。**不确定的就别删**。
4. 再粘 **第二段（删除 + 复核）**。

## 第一段：只扫描，不删

```powershell
$days=(Get-Date).AddDays(-14); $pat='probe|bench|mtbw|chunkdl|netspeed|speedtest|qwen|ollama|\.chunk$|\.gguf$|\.part$'; $roots=@("$env:TEMP","C:\Temp","C:\Windows\Temp","$env:USERPROFILE\Downloads","$env:USERPROFILE\Desktop","$env:USERPROFILE\Documents","C:\AI"); $hit=@(); foreach($r in $roots){ if(Test-Path -LiteralPath $r){ $hit += Get-ChildItem -LiteralPath $r -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $days -and $_.Name -match $pat } } }; $hit | Sort-Object LastWriteTime -Descending | Select-Object LastWriteTime,@{n='MB';e={[math]::Round($_.Length/1MB,2)}},FullName | Format-Table -AutoSize; "命中 " + $hit.Count + " 个，合计 " + [math]::Round((($hit | Measure-Object Length -Sum).Sum)/1MB,1) + " MB"
```

## 第二段：删除并复核

```powershell
$days=(Get-Date).AddDays(-14); $pat='probe|bench|mtbw|chunkdl|netspeed|speedtest|qwen|ollama|\.chunk$|\.gguf$|\.part$'; $roots=@("$env:TEMP","C:\Temp","C:\Windows\Temp","$env:USERPROFILE\Downloads","$env:USERPROFILE\Desktop","$env:USERPROFILE\Documents","C:\AI"); $hit=@(); foreach($r in $roots){ if(Test-Path -LiteralPath $r){ $hit += Get-ChildItem -LiteralPath $r -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $days -and $_.Name -match $pat } } }; $hit | Remove-Item -Force -ErrorAction SilentlyContinue; $left=@(); foreach($r in $roots){ if(Test-Path -LiteralPath $r){ $left += Get-ChildItem -LiteralPath $r -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $days -and $_.Name -match $pat } } }; "已删除 " + ($hit.Count - $left.Count) + " 个；残留 " + $left.Count + " 个"; $left | Select-Object -ExpandProperty FullName
```

## 清完还要做的三件小事

| 项 | 命令 | 为什么 |
|---|---|---|
| 清 PowerShell 历史 | `Remove-Item "$env:APPDATA\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt" -Force -ErrorAction SilentlyContinue` | 里面存着敲过的每条命令，能反推出做过什么 |
| 清临时下载目录 | `Remove-Item "$env:USERPROFILE\Downloads\*.chunk","$env:USERPROFILE\Downloads\*.gguf" -Force -ErrorAction SilentlyContinue` | 第二段的特征匹配已覆盖，但显式再兜一次 |
| 确认没建服务/计划任务 | `Get-Service | Where-Object {$_.DisplayName -match 'ollama|infer'} ; Get-ScheduledTask | Where-Object {$_.TaskName -match 'probe|bench'}` | 当时只做过只读测量，正常应返回空 |

## 规则（写进纪律的部分）

- 非本人机器只做**只读测量**：`Get-CimInstance`、`Get-NetAdapter`、一次带宽基准跑完即删。
- 必须落盘的，先问机器主人；落盘位置要在他指定的目录，用完当场删。
- 不要在他人机器上装服务、注册计划任务、写开机自启、改环境变量。
- 走之前跑一遍第一段，命中数应为 0；不为 0 就跑第二段，再跑第一段确认。
