# C 盘腾出 2 GB：删掉 SSD 上那份重复的 3B 模型（提权项仍未落地）

> **已被 `docs/205-盘面与页文件总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、页文件口径演进见 §三；本文保留全过程细节与原始证据，正文未改。

> 对象：`C:\AI\models`、`I:\AI\models`、`I:\AI\tokenhub\memsched.py`、`I:\AI\tokenhub\elev_once.cmd`（新）。
> 起点：1.66.21 收尾时把三件事分成"已解 / 待提权"两堆，用户说「先不急着充值又没用上，先做完这些」——即把非资金的都做完。
> 日期：2026-12-07｜版本：1.66.22

---

## 一、结论

| 项 | 结果 |
|---|---|
| C: 可用空间 | **10.16 GB → 12.12 GB**（+2007 MB，实测 `Get-PSDrive` 前后差） |
| 代价 | 零。删的是 SSD 上与 I 盘**逐字节相同**的冷备份，热模型没动 |
| 剩余待提权项 | memsched 改 SYSTEM（`--purge`）、DISM 组件清理 —— UAC 两次都超时未确认，脚本已备好 |

---

## 二、怎么找到这 2 GB 的

上一轮只扫了 Temp / 更新下载 / 回收站，都是 0，于是判成"C: 紧张是容量问题不是垃圾问题"。这句没错，但漏了一层：**容量里有一部分是重复的**。

按目录量 C: 顶层（排除 Windows / Users / Program Files）：

| 目录 | 体积 |
|---|---|
| `C:\AI` | **3 GB** |
| `C:\ProgramData` | 1.36 GB |

再拆 `C:\AI`：只有一个 `models`，两个文件——`qwen2.5-1.5b-instruct-q4_k_m.gguf`（1066 MB）、`qwen2.5-3b-instruct-q4_k_m.gguf`（2007 MB）。

对照 `I:\AI\models`：这两份**都有同尺寸副本**，另外还有 1.5B-q8（1807 MB）与 7B-q4 两段（3808 + 658 MB）。也就是说 SSD 上躺着的这 3 GB，是 HDD 已有内容的镜像。

SHA256 逐字节比对（3 GB 读了一轮，约 90 s）：

```
qwen2.5-1.5b-instruct-q4_k_m.gguf  equal=True
qwen2.5-3b-instruct-q4_k_m.gguf    equal=True
```

## 三、删哪份：只删冷的，热的不动

判断依据是"谁在跑、谁决定第一条回答的快慢"：

- **1.5B-q4 是常驻热模型**（11434 上就它），冷启动走 SSD 还是 HDD，直接体现在壳里第一句话的等待时间上 → **留在 C:**；
- **3B-q4 是冷备份**：`memsched` 的 `MODELS["3b"]` 预算 3300 MB，当前 free 常在 2–3 GB，本来起不来；它的作用是需要时手动 `--swap 3b` → **删 C 盘那份，指向 I 盘**。

改动：`memsched.py` 的 `MODELS["3b"]` 由 `C:\AI\models\...` 改为 `I:\AI\models\...`，并在代码里写了缘由（sha 相同、预算 3300 起不来、HDD 不影响现有行为）。自检：三个 tag 的路径 `os.path.exists` 全 `True`。

删完实测：

```
DELETED C:\AI\models\qwen2.5-3b-instruct-q4_k_m.gguf
C free: 10.16 GB -> 12.12 GB (delta 2007 MB)
C:\AI\models 现在只剩 qwen2.5-1.5b-instruct-q4_k_m.gguf  1066 MB
```

删完 free 内存一度掉到 1173 MB / 84% / L3（大文件删除把页缓存挤了），手动 `--ensure 2600` 三轮：1158 → 1514 → 1891 → 1958 MB，`RESULT SHORT`，落 **1982 MB / 73% / L2**。`local/` 腿复测 200，路由仍 15 条。

---

## 四、为什么没删成"更多"：SSD 上剩下的都不是垃圾

`C:\Windows\Installer` 999 MB、`C:\ProgramData\Package Cache` 603 MB——这两个看着大，但删了会让对应软件的修复/卸载失效，属于"省了空间、埋了雷"，不动。

真正能再挤的只有三处，全要管理员：

| 目标 | 手段 | 预期 | 风险 |
|---|---|---|---|
| WinSxS 里被取代的组件 | `DISM /Online /Cleanup-Image /StartComponentCleanup` | 通常 0.5–1.5 GB | 之后装更新会慢一点；不加 `/ResetBase` 就还能回退更新 |
| 待机列表（standby list） | `memsched.py --purge`（需 `SeProfileSingleProcessPrivilege`） | 视情况 200–800 MB | 仅清缓存，不杀进程 |
| 休眠文件 | `powercfg /h off` | 约 1.5–3 GB | 失去休眠/快速启动，**不建议** |

`ProgramData\Package Cache` 与 `Installer` 不在此列——理由同上。

---

## 五、提权这条：跑了、也拿到了权限，但结论和预想相反

| 尝试 | 结果 |
|---|---|
| 第 1 次 `Start-Process -Verb RunAs` | UAC 弹了约 2 分钟无人确认，`consent.exe` 消失，报 `The operation was canceled by the user`——**是超时自动取消**，不是点了"否" |
| 第 2 次 | 同样挂着等确认，超时 |
| 第 3 次（已确认生效） | `isAdmin=True`，脚本跑完，但 `--purge` 仍报 `no-privilege`；`schtasks /create /xml` 报**任务 XML 格式错误（一个根元素）**；DISM 清理无回收 |
| 第 4 次（改主体那套） | 被取消，任务主体保持原样（`Interactive only`，`Ready`，下一次 17:41） |

三个以前不知道的事实：

1. **管理员令牌里根本没有 `SeProfileSingleProcessPrivilege`**。`whoami /priv` 里没有这一项，所以 `enable_privilege()` 恒返回 False —— 不是"忘了提权"，是**提了也拿不到**。`memsched` 的注释早就写了"SYSTEM 才是 deep pass 该待的地方"，这次被实测证实：**必须把任务主体改成 S-1-5-18**，admin 不够。
2. **`Register-ScheduledTask -Force` 与 `schtasks /create /xml` 都有坑**。前者实测"报成功但查不到"（建 `daometa-dsleg` 时踩过，改用 `schtasks /create` 才落地）；后者在手工改过的 XML 上直接报"格式错误：一个根元素"（`Get-Content -Raw -Encoding Unicode` 读进来再带 BOM 写回，BOM 成了多余字符）。正确姿势是 **`Set-ScheduledTask -TaskName ... -Principal (New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount)`**，不碰 XML 文本。
3. **WinSxS 这条线可以结案了**。DISM 原文：

   ```
   组件存储的实际大小 : 5.52 GB
       已与 Windows 共享 : 3.50 GB
       备份和已禁用的功能 : 2.01 GB
       缓存和临时数据 : 0 bytes
   上次清理的日期 : 2026-11-30 15:10:26
   可回收的程序包数 : 0
   推荐使用组件存储清理 : 否
   ```

   `StartComponentCleanup` 跑完 `C:` 变动 **-3.3 MB**（噪声级）。之前记的"WinSxS 8.4 GB 有量"要修正为：**5.52 GB 里 3.50 GB 是硬链接共享、2.01 GB 是备份/禁用功能，可回收为 0**——这台机器 11-30 刚清理过，没有第二遍可吃的。

所以"待提权"清单实际砍到只剩一件：**把 `daometa-memsched` 主体换成 SYSTEM**（换完 `--purge` 才可能真生效，预期多清几百 MB 待机页）。已固化成右键即用的入口：

```
I:\AI\tokenhub\elev_once.cmd          （双击自带 UAC；内部调用 elev_system.ps1）
I:\AI\tokenhub\elev_system.ps1        （set 主体 -> 建 SYSTEM 的一次性 daometa-purge 任务并跑 -> 回读两次日志）
```

跑完把 `C:\Users\35342\AppData\Local\Temp\elev_b.log` 给我，我据此补 1.66.23（`purge=ok` 与否、实际多清多少 MB）。

---

## 附：本轮产物

- `I:\AI\tokenhub\memsched.py`：`MODELS["3b"]` → `I:\AI\models\...`（仓库镜像 `tools/resilience/memsched.py` 同步）。
- 删除 `C:\AI\models\qwen2.5-3b-instruct-q4_k_m.gguf`（2007 MB，SHA256 与 I 盘一致）。
- 新增 `I:\AI\tokenhub\elev_once.cmd`（自提权包装）。
