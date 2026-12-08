# 162 · dsh 派发即挂：私有 DSH_HOME 会话状态损坏，与网关无关

> 日期：2026-12-08
> 现象首发：14:05 与 14:12 两次基准，均 `ok=False`、wall 200~244 s、**账本零行**
> 前序：`docs/161`（三家对照，正是在这里撞上的）、`docs/160`（429 降级）

---

## 一、症状，先把"不是谁的问题"定死

基准两连败，但失败形状很特别：

| 观察点 | 值 |
|---|---|
| `/chat/send` | 成功（控制面收下） |
| daemon.log | 有 `Processing message from user`，有 `Running DeepSeek Harness: --profile headless --patch <private> dsh-task-27784-N.md (40xxx bytes, mode=workspace-write)` |
| 子进程 | `node.exe` 还在，CPU 6~7 s、内存 32 MB → 176 MB |
| **到 8400 的连接** | **0 条**（`Get-NetTCPConnection -OwningProcess <pid>` 空） |
| **账本行** | **0 行** |

三条合起来的含义很硬：**这一轮从未把请求发出去**。所以既不是 429，也不是网关超时，更不是"模型慢"。它挂在本地。

`docs/161` 里那 41.7 s 的 warm 数据此时已经不可复现——不是数据错了，是环境坏了。

---

## 二、隔离，四步把范围逼到一处

手工复刻适配器的每一个变量，逐个排除（全部用真 dsh 二进制 + 同一个 patch）：

| # | 变量 | 结果 |
|---|---|---|
| 1 | `dsh --help` / `--version` | 秒回，`exit=0`、`0.2.1-rc.5` |
| 2 | `--profile headless --help` | 秒回，profile 能加载 |
| 3 | `--profile headless --patch <private> "say hi"` | 20 s 内返回 `Hi! …` |
| 4 | 同上 + `DSH_PERMISSION_MODE=workspace-write` | 25 s 内返回，权限模式不是原因 |
| 5 | 同上 + `DSH_HOME` 指向旧私有 home | 挂住 30 s 无输出 |
| 6 | 同上 + cwd = workspace 目录 | 25 s 内返回，cwd 不是原因 |
| 7 | "读一个文件再回答"这类**需要工具**的题 + 旧 home | **挂住 30 s，无输出** |
| 8 | 同样的工具题 + **全新 DSH_HOME**（只 copy `openagents.patch.yml` 与 `cordis.yml`） | **30 s 内完整答完**，还列出了目录里 4 个文件 |

第 8 步是决定性的：**同一个二进制、同一个 patch、同一个 workspace，只换 home，就从挂死变成 30 秒完成。**所以坏的是 home，不是壳、不是网关、不是适配器代码。

再补一条旁证：`--json` 事件流在"无 patch"的手工跑里直接给过 `HTTP_404 · DeepSeek Messages request failed`——说明 dsh 真发请求时是**有反应**的；挂死时它连这条错误都吐不出来。

---

## 三、根因与修法

根因：私有 `DSH_HOME`（`…\dsh-homes\8166d7e0-…_deepseek-hub-df810b06`）里的**持久化会话状态**（`sessions\` 的 zstd 会话、`storages\session_projcache\`）已经坏了。dsh 每次 run 都从这份状态恢复，恢复失败就静默卡住——dsh 设计上"运行中不上报进度"，所以外部看到的就是"派发了、没回音"。

修法不动配置，只搬状态：

```
sessions  → sessions.bak-<时间戳>
storages  → storages.bak-<时间戳>
tasks     → tasks.bak-<时间戳>
```

保留 `profiles\`、`openagents.patch.yml`、`.anonymous-user-id`——这些是配置，重建它们才是那 5 分钟的重装税。

落成脚本 `tools/openagents/reset_dsh_state.ps1`，一次跑完"停 adaptor → 清残留 dsh 子进程 → 搬状态 → 起 → 等到 ready"，实测 **24 秒**完成、`exit=0`。

修后回归：

| 题 | wall | 字数 | 账本行 | route/status |
|---|---|---|---|---|
| p1（一句话 TCP） | **24.5 s** | 77 | 4 | arklite/200 |
| p3（格式约束） | **28.7 s** | 71 | 5 | arklite/200 |

对照修前：200 s 超时、0 行。修后比 `docs/161` 记的 41.7 s 还快——因为那 41.7 s 里已经掺了坏状态的开销。

---

## 四、四条判据

- **判据一：派发日志有、连接没有、账本没有 = 本地状态坏。** 三者同时成立时，不要去查网关、不要怀疑 429、不要重新充值。
- **判据二：先换 home，再改代码。** 手工复刻逐变量排除的成本是十几分钟，改适配器代码的成本是几小时且不可回滚。能用"换一个空目录"证伪的，就不要动代码。
- **判据三：状态与配置要分开搬。** 坏了的是 `sessions/storages/tasks`，不是 `profiles/patch`；前者搬走可以重来，后者搬走就是重装。
- **判据四：每个 agent 的壳都要有"一键复位"。** 这次是一次性诊断，但同类损坏会复发（会话文件是由运行时写的，写一半被杀就会坏）。`reset_dsh_state.ps1` 的存在意义是让第二次变成一条命令，而不是重走一遍上面那张表。

---

## 五、与 `docs/161` 的关系

`docs/161` 里"dsh 有启动税、有槽位卡死"这条没有错，但要补一句**归纳错了**：当时把"5 分钟重装"和"200 秒超时"都算在"壳的重量"上，其实它们是两件不同的事——

- 5 分钟重装 = install 与版本读取的**自激**（`docs/161` 已定案）；
- 200 秒超时 = **会话状态损坏**（本篇定案）。

两家壳的稳态对比如下（都用修后数据）：

| 壳 | p1 | p3 | 提示词峰值 |
|---|---|---|---|
| deepseek-hub | 24.5 s | 28.7 s | 20330 / 20280 |
| opencode-hub | 93.9 s（含冷启）→ p2 48.0 s、p3 31.8 s | 31.8 s | 22039 / 23981 / 25990 |

稳态上 dsh 反而更快、更省；之前"opencode 更稳"的印象，一半来自 dsh 的坏状态，一半来自 dsh 的 install 自激。**主用腿定为 deepseek-hub，判据从"谁没卡过"改为"谁能一键复位"。**
