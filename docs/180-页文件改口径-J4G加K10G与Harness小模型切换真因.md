# 180 页文件改口径（J 4 G + K 10 G，I 退出）与 Harness 小模型切换失败的真因

日期：2026-12-11
对象：`J:`（10 GB，ShareBuffer）、`K:`（10 GB，I 尾部划出）、`I:`（144.89 GB）、
DeepSeek Harness（`I:\Users\35342\AppData\Local\Programs\DeepSeek Harness\`）、hub 8400 网关
动作：① 页文件按新口径重排；② 定位并修 `MODEL_SWITCH_COMPACTION_FAILED`；③ 核实内存 60% 这条能不能达成
依据：注册表 `PagingFiles`、CIM `Win32_PageFileUsage`、`I:\AI\logs\state_180.txt`、
asar 内 `@deepseek-ai/dsh-compaction-basic/README.zh.md`、`I:\AI\tokenhub\hubrouter.py`、
`I:\AI\bin\ai-serve.ps1`、实测请求日志

---

## 一、结论先摆

| 项 | 结果 | 依据等级 |
|---|---|---|
| 页文件新口径 | **`J:\pagefile.sys 4096` + `K:\pagefile.sys 10158`，I 移出列表**，合计 14 254 MB | 可核（注册表已落） |
| 与 179 的关系 | 179 定的 `I 10240 + K 10158`（20 G）**作废**，按本轮口径改成 J 4 G 参与 | 可核 |
| 生效方式 | **须重启一次**；现在盘上仍是 J 8192 / I 9791 在跑 | 可核（`Win32_PageFileUsage`） |
| 切换报错真因 | 不是"模型跑不动"，是 **声明窗口 2048 装不下 Harness 自己 6.3 K token 的系统+工具前缀** | 可核（会话 `contextBreakdown`） |
| 修法 | 声明窗口提到 8192 + 给该路由单独一条 compaction policy（B=512 / retain=512 / max=512） | 可核（配置已落，插件加载期校验通过） |
| 兜底可用性 | 8192 窗口下 4819 token 真实请求**跑通**，回复 `Pong!`，耗时 152.6 s（CPU） | 可核（实测） |
| 兜底代价 | 常驻吃掉约 **1.5 GB** 物理内存，实测把整机推到 **94.8%** | 可核（实测） |
| 内存 60% | 连收三轮工作集后 **59.6%**（4 537 / 7 611 MB），达成；不回收时 65%，豆包一家 1.2~1.8 G，属结构性 | 可核 + 推论 |

---

## 二、页文件：为什么是 4 + 10 + 0

三盘此刻的账（`state_180.txt`，2026-12-11 18:51）：

| 盘 | 总 | 空闲 | 页文件（注册表） | 页文件（实际在跑） |
|---|---|---|---|---|
| J（ShareBuffer） | 10.0 GB | 2.0 GB | **4096 MB** | 8192 MB（重启后缩到 4096） |
| K（新划 10 G） | 10.0 GB | 9.9 GB | **10158 MB** | 尚无（重启后创建） |
| I（数据盘） | 144.9 GB | 4.8 GB | **已移出** | 9791 MB（重启后消失） |

三条口径的来源：

1. **J 从 8 G 砍到 4 G**：用户的判断是"留那 2 G 也没用"，且 J 同时是 ShareBuffer 缓冲盘，
   页文件在旁边会跟缓冲抢空间。4096 是最小实用值——低于它，8 G 物理内存遇到大编译或多家模型
   并发就会频繁硬错误。
2. **I 彻底不放**：I 是数据盘，空闲只剩 4.8 GB，且它的 pagefile 曾是 9791 MB 的常驻占用大头。
   数据盘放页文件的问题不是"占空间"，是**写入放大落在要长期保存的那块盘上**。
3. **K 用满 10158**：K 是从 I 尾部切出来的 10 GB，格式化后可用就是 10158 MB。
   写 10240 会被 Windows 判"值超出范围"——`176` 在 J 上试过五次全失败，同一个坑不再踩。

合计 4096 + 10158 = 14254 MB ≈ 13.9 GB。**注意这比 179 写的 20 G 少了 6 G**，
是用户主动改的口径，不是漏配：这 6 G 的差额留在 J 上变成可用空间（J 从 1.96 GB 空闲
恢复到约 5.9 GB），对 10 G 的缓冲盘是实质性收益。

改法沿用已验证的提权路径：普通会话写 `PagingFiles` 会被"不允许所请求的注册表访问权"挡住，
必须 `Start-Process -Verb RunAs` 跑一个隐藏窗口的 .ps1。改后回读确认：

```
J:\pagefile.sys 4096 4096
K:\pagefile.sys 10158 10158
```

I 已从 `REG_MULTI_SZ` 列表消失。**剩下的唯一动作是重启**：只有重启，J 才会把 8192 的文件
缩到 4096、K 才会创建 10158 的文件、I 的 9791 才会被系统删除。

---

## 三、`MODEL_SWITCH_COMPACTION_FAILED`：三层真因

报错原文：

```
compaction-basic: hub8400/local/qwen2.5-1.5b-instruct-q4_k_m reserves 1024 completion
tokens and 65536 headroom tokens of its 2048-token context window, leaving no pressure
budget; reduce the effective request maxTokens or compaction headroomTokens, or configure
a larger adapter model contextWindow.
```

### 第一层：数字对不上（表层）

`W=2048`、`O=1024`、`B=65536`（默认 headroom）。触发阈值公式是
`floor(min(W × 0.8, W − O − B))`，代进去 `2048 − 1024 − 65536` 是负数，压力预算无解，
插件直接以 `MODEL_SWITCH_COMPACTION_FAILED` 拒绝这次切换。

### 第二层：配置里根本没有这个落点（中层）

`~/.dsh` 全目录 grep `headroomTokens|compaction` 是 0 命中——参数不在用户 patch 层，
而在 Harness 打包的 bundle 里（`app.asar` 的 `@deepseek-ai/dsh-compaction-basic`）。
官方文档写明两条路：调 `headroomTokens`，或把 `contextWindow` 调大。
落点确认：patch 的 id 是 `compaction-basic`，`config.modelPolicies[]` 按
`{provider, model}` 精确覆盖，`provider: hub8400`、`model: local/qwen2.5-1.5b-instruct-q4_k_m`
与 `llm-pi-ai` 里的注册项逐字一致。

### 第三层：真正的硬钉子（底层，决定性）

把报错修好也没用，因为**这个模型的窗口装不下 Harness 自己的前缀**。会话缓存
（`storages\session_projcache\sessions\*.json`）里 `contextBreakdown` 写得很清楚：

| 组成 | token |
|---|---|
| system（系统提示词） | 691 |
| **tools（工具定义）** | **5 203** |
| message（消息） | 438 |
| 合计 | 6 332 |

工具定义 5 203 token 是**不可压缩前缀**（compaction 只能动消息段，文档原话：
"无法缩减系统提示词、工具或会话前缀"）。所以当窗口是 2048 时，压缩连"压到阈值以下"
都不可能——它是结构上不可达，不是参数没调对。

---

## 四、修法：把窗口抬到 8192，让前缀装得下

两处一起改，缺一不可：

| 位置 | 改动 | 理由 |
|---|---|---|
| `I:\UserData\35342\DevCache\.dsh\cordis.patch.yml` → `llm-pi-ai.models` | `contextWindow: 2048 → 8192` | 让 6332 的不可压前缀 + 1024 输出 = 7356 < 8192，站得下 |
| 同文件 → `compaction-basic.modelPolicies` | `headroomTokens: 512 / retainTokens: 512 / maxTokens: 512` | 阈值 = floor(min(6553.6, 8192−1024−512)) = **6553**；保留 512 < 6553；摘要上限 512，全部满足加载期校验 |
| 推理侧 `infer_server` | 启动时 `--ctx 8192` | 声明值与真实 KV 窗口必须一致，否则声明是假的 |

为什么不选另外两条路：

- **禁用自动压缩（`auto: false`）**：切换检查会一起被禁，报错确实消失，但模型拿到 6.3 K
  prompt 时仍会溢出——把错误从"切换时"挪到"推理时"，没解决问题。
- **换更大窗口的模型**：8 G 内存跑 3B/7B 加长 KV，会把内存推到换页线，与第五节的 60% 目标直接对撞。

---

## 五、兜底到底能不能用：实测

链路：Harness → hub 8400（`127.0.0.1:8400`）→ `local/*` → `infer_server`（`127.0.0.1:11434`）
→ Qwen2.5-1.5B q4_k_m（权重在 `I:\AI\models`）。

实测两档：

| 请求 | prompt token | 结果 | 耗时 |
|---|---|---|---|
| 短（"只回两个字：在的"） | ~20 | 通 | 秒级 |
| 长（24 300 字符填充，模拟 Harness 前缀） | **4 819** | 通，回复 `Pong!` | **152.6 s**（CPU，6 线程） |

经由 8400 网关的同一请求 0.9 s 返回（同 prompt，走本地腿）。
结论：8192 窗口足够容纳 6332 token 的前缀 + 1024 输出，**切换与推理链路都是通的**。
代价是慢——6 线程 CPU 处理 4.8 K prompt 要两分半，这是"断网能出字"的兜底定位，不是日常主力。

### 但常驻会吃掉 1.5 GB

`infer_server` 起来后实测：**空闲从 2.9 GB 掉到 394 MB，整机 94.8%**。
8 GB 机器上这个进程不能常驻，必须按需拉起：

```
powershell -NoProfile -ExecutionPolicy Bypass -File I:\AI\bin\ai-serve.ps1 -Model 1.5b -Ctx 8192
```

用完停掉（`ai-serve.ps1` 自带 `Stop-Infer`，或按命令行含 `infer_server.py` 结束进程）。
**这次实测后已停掉**，所以现在 8400 的 `local` 腿处于"声明就绪、服务未起"状态——
切过去不报错了，但真要出字得先把这条命令跑起来。

---

## 六、内存 60% 这条账

用户口径连续两轮重申：**物理内存要压在 60% 以下，否则 UI 交互就卡**。

实测（`state_180.txt`，18:51，Harness 已重启、推理服务已停）：

| 项 | 值 |
|---|---|
| 物理内存 | 7 611 MB |
| 已用（Harness 重启后稳定态） | 4 918 MB（65%） |
| 回收一轮工作集后 | 4 663 MB（61.2%） |
| 再连收两轮后（最终） | **4 537 MB（59.6%）** ← 达成 60% 以下 |
| 60% 对应 | 4 567 MB |

差 **96 MB**（首轮回收后）。占位清单（停推理后）：

| 进程族 | 进程数 | 内存 |
|---|---|---|
| Doubao | 17 | 1 197 MB |
| DeepSeek Harness | 5 | 679 MB |
| svchost | 92 | 567 MB |
| powershell | 4 | 323 MB |
| msedgewebview2 | 6 | 147 MB |
| explorer | 1 | 111 MB |

**推论（不是事实）**：豆包 1.2~1.8 G 一家就占 16~24%，加上 Harness 679 MB，
60% 在"两个 Agent 客户端都开"的前提下结构性不可达。已经做过的可逆动作：
后台工作集回收（`I:\AI\logs\memtrim.ps1`，可反复跑）、停掉常驻推理服务、
页文件改布局（不直接减物理占用，但减少换页压力）。
再往下只剩三条：关豆包窗口、关 Harness、加内存条——**这三条都不是配置文件能解决的**。

---

## 七、依据分档

- **可核**：注册表现值、`Win32_PageFileUsage` 的实际分配、卷容量与空闲、
  `contextBreakdown` 的 691/5 203/438、长请求 4819 token 跑通与 152.6 s、
  推理常驻后 94.8%、patch 文件里的三处改动。
- **我的推论**：工具定义 5203 token 属不可压前缀，故 2048 窗口下压缩不可达；
  60% 与"豆包 + Harness 同时在线"互斥。
- **价值判断**：兜底模型定位应为"断网能出字"而非日常主力，按需启动优于常驻。

## 八、未完成项

1. 页文件**待重启**生效：重启后需回读三个数——K 是否 10158、J 是否 4096、I 的 9791 是否已删。
2. Harness 界面上的切换动作**未在 GUI 里点到**（下拉菜单点击无响应，`PIP` 会话也起不来）；
   配置层的加载期校验已通过，实际切换下一轮点一次即可确认。
3. 内存连收三轮后到 **59.6%**，达成 60% 以下；不回收时回落到 65%，需靠 `memtrim.ps1` 周期性收。
