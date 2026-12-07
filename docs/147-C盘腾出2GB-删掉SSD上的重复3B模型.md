# C 盘腾出 2 GB：删掉 SSD 上那份重复的 3B 模型（提权项仍未落地）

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

## 五、提权这条卡在哪，怎么补

两次都试了从本会话 `Start-Process -Verb RunAs` 拉提权：第一次 UAC 弹了约 2 分钟，`consent.exe` 在、随后消失，报 `The operation was canceled by the user`（实为**弹窗超时自动取消**，不是点了"否"）；第二次同样挂着等确认。本会话是 Medium 完整性（Administrators 组"仅用于拒绝"），绕不过这道。

所以把动作固化成一个**双击/右键即可**的入口：

```
I:\AI\tokenhub\elev_once.cmd
```

它做的事（脚本正文 `C:\Users\35342\AppData\Local\Temp\elev_a.ps1`）：

1. 把 `daometa-memsched` 的主体从 `35342`（Limited）改成 **S-1-5-18（SYSTEM）**：`LogonType` `InteractiveToken → ServiceAccount`，用 `schtasks /create /xml` 重注册（`Register-ScheduledTask -Force` 那条实测"报成功但查不到"，不落地）；
2. 立刻以 SYSTEM 跑一次 `memsched.py --purge`，把 `purge=-1` 验成真值；
3. `DISM /AnalyzeComponentStore` 报告可回收量 → `StartComponentCleanup` 清理 → 前后 `C:` 可用空间对比；
4. 全程写 `C:\Users\35342\AppData\Local\Temp\elev_a.log`，DISM 原文另存 `dism_out.txt`。

跑完把 `elev_a.log` 给我，我据此补一条 1.66.23（含 DISM 实际回收量、purge 是否真生效）。

---

## 附：本轮产物

- `I:\AI\tokenhub\memsched.py`：`MODELS["3b"]` → `I:\AI\models\...`（仓库镜像 `tools/resilience/memsched.py` 同步）。
- 删除 `C:\AI\models\qwen2.5-3b-instruct-q4_k_m.gguf`（2007 MB，SHA256 与 I 盘一致）。
- 新增 `I:\AI\tokenhub\elev_once.cmd`（自提权包装）。
