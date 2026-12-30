# 180 页文件改口径（J 10 G + K 10 G，I 退出）与 Harness 小模型切换失败的真因

> **已被 `docs/205-盘面与页文件总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、页文件口径演进见 §三；本文保留全过程细节与原始证据，正文未改。

日期：2026-12-11

> **口径二次变更（2026-12-11 19:05 之后）**：用户再次改口——J 不要 4 G，要**铺满整盘**。
> 注册表现值已改为 `J:\pagefile.sys 10158 10158` + `K:\pagefile.sys 10158 10158`，
> 合计 **20 316 MB ≈ 19.8 GB**，I 仍不参与。本文下面凡是写"J 4096"的段落均为第一版口径，
> 以本节与结论表为准。取证：`reg query` 回读（`pf3`/`pf4` 两次提权，第二次修掉一次空值写入）。
> 顺带一条教训：`Set-ItemProperty` 写 `REG_MULTI_SZ` 在这一版 PowerShell 下会把值写成空，
> 改用 `New-ItemProperty -PropertyType MultiString -Force` 才稳。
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
| 页文件新口径（最终） | **`J:\pagefile.sys 10158` + `K:\pagefile.sys 10158`，I 移出列表**，合计 20 316 MB ≈ 19.8 G | 可核（注册表回读） |
| 与 179 的关系 | 179 定的 `I 10240 + K 10158`（20 G）作废；总量回到 20 G 量级，但落点换成 J+K | 可核 |
| 生效方式 | **须重启一次**；现在盘上仍是 J 8192 / I 9791 在跑 | 可核（`Win32_PageFileUsage`） |
| 切换报错真因 | 不是"模型跑不动"，是 **声明窗口 2048 装不下 Harness 自己 6.3 K token 的系统+工具前缀** | 可核（会话 `contextBreakdown`） |
| 修法（第一层已生效） | 声明窗口 2048 → 8192；证据是报错原文里的窗口数已由 2048 变为 8192 | 可核（界面报错原文） |
| 修法（第二层） | 只写 `modelPolicies` 没命中路由，headroom 仍是 65 536；改为**全局 `headroomTokens: 512`**，阈值 6 553，历史 6 332 < 6 553，切换不再拦 | 可核（插件源码匹配逻辑）+ 推论（阈值算式） |
| 兜底可用性 | 8192 窗口下 4819 token 真实请求**跑通**，回复 `Pong!`，耗时 152.6 s（CPU） | 可核（实测） |
| 兜底代价 | 常驻吃掉约 **1.5 GB** 物理内存，实测把整机推到 **94.8%** | 可核（实测） |
| 内存 60% | 连收三轮工作集后 **59.6%**（4 537 / 7 611 MB），达成；不回收时 65%，豆包一家 1.2~1.8 G，属结构性 | 可核 + 推论 |

---

## 二、页文件：为什么是 10 + 10 + 0（最终版）

三盘此刻的账（`state_180.txt`，2026-12-11 18:51；J/K 页文件值为 19:07 回读）：

| 盘 | 总 | 空闲 | 页文件（注册表） | 页文件（实际在跑） |
|---|---|---|---|---|
| J（ShareBuffer） | 10.0 GB | 2.1 GB | **10158 MB（铺满）** | 8192 MB（重启后扩到 10158） |
| K（新划 10 G） | 10.0 GB | 9.9 GB | **10158 MB** | 尚无（重启后创建） |
| I（数据盘） | 144.9 GB | 4.8 GB | **已移出** | 9791 MB（重启后消失） |

三条口径的来源：

1. **J 铺满 10158**（第一版曾定 4096，用户随后改口）：J 是 ShareBuffer 缓冲盘，用户判断
   把它当页文件盘用到底、不留 2 G 摆着没意义。代价是 J 盘上再没有缓冲余量，崩溃转储也写不下——
   这是已知取舍，不是配置错误。
2. **I 彻底不放**：I 是数据盘，空闲只剩 4.8 GB，且它的 pagefile 曾是 9791 MB 的常驻占用大头。
   数据盘放页文件的问题不是"占空间"，是**写入放大落在要长期保存的那块盘上**。
3. **K 用满 10158**：K 是从 I 尾部切出来的 10 GB，格式化后可用就是 10158 MB。
   写 10240 会被 Windows 判"值超出范围"——`176` 在 J 上试过五次全失败，同一个坑不再踩。

合计 10158 + 10158 = 20 316 MB ≈ 19.8 GB，与 179 最初的 20 G 总量一致，只是两个 10 G 都不在 I 上。

改法沿用已验证的提权路径：普通会话写 `PagingFiles` 会被"不允许所请求的注册表访问权"挡住，
必须 `Start-Process -Verb RunAs` 跑一个隐藏窗口的 .ps1。改后回读确认：

```
J:\pagefile.sys 10158 10158
K:\pagefile.sys 10158 10158
```

I 已从 `REG_MULTI_SZ` 列表消失。**剩下的唯一动作是重启**：只有重启，J 才会把 8192 的文件
扩到 10158、K 才会创建 10158 的文件、I 的 9791 才会被系统删除。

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

### 第二层补正：modelPolicies 为什么没生效（19:15 实测）

改完第一版后重启 Harness、在界面里再切一次，报错原文变成：

```
compaction-basic: hub8400/local/qwen2.5-1.5b-instruct-q4_k_m reserves 1024 completion
tokens and 65536 headroom tokens of its 8192-token context window, leaving no pressure
budget; ...
```

窗口数 **2048 → 8192** 变了，证明 `llm-pi-ai` 那层补丁确实加载；但 **headroom 还是 65 536**，
说明 `modelPolicies` 没命中。查插件源码（`dsh-compaction-basic/lib/index.js`）：
匹配条件是

```js
config.modelPolicies.find(p => p.provider === target.provider && p.model === target.model)
```

严格全等，`target` 是路由实际报出的 provider/model 串。写得再像、只要有一处不同就不生效，
而且**不报错、静默退回全局默认**。这就是"改了等于没改"的原因。

### 修法改口：不靠路由名，直接压全局

第二版把全局值本身降下来，不再依赖字符串匹配：

```yaml
- id: compaction-basic          # id 就是插件 id，dsh-base 的 cordis.patch.yml 里核对过
  config:
    thresholdRatio: 0.8
    headroomTokens: 512         # 关键：原来默认 65536
    retainRatio: 0.16
    maxTokens: 1024
    auto: true
    modelPolicies:              # 保留，命中时更精确
      - provider: hub8400
        model: local/qwen2.5-1.5b-instruct-q4_k_m
        headroomTokens: 512
        retainTokens: 512
        maxTokens: 512
```

对本地模型的账：`W=8192, O=1024, B=512` → 阈值 `floor(min(6553.6, 6656)) = 6553`；
保留预算 `(8192−1024)×0.16 = 1090 < 6553`；当前历史 6332 < 6553 → **切换不再被拦**。
对云端大模型（`W=262144, O=32768`）：阈值 `min(209715, 228864) = 209715`，
比默认的 163840 更晚触发压缩，仍合法，只是压缩会晚一点。

---

## 四、修法：把窗口抬到 8192，让前缀装得下

两处一起改，缺一不可：

| 位置 | 改动 | 理由 |
|---|---|---|
| `I:\UserData\35342\DevCache\.dsh\cordis.patch.yml` → `llm-pi-ai.models` | `contextWindow: 2048 → 8192` | 让 6332 的不可压前缀 + 1024 输出 = 7356 < 8192，站得下 |
| 同文件 → `compaction-basic` | 全局 `headroomTokens: 512 / maxTokens: 1024`，另留路由级 `modelPolicies` | 阈值 6553；全局值不依赖路由串匹配，命中失败也有兜底 |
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

1. 页文件**待重启**生效：重启后需回读三个数——J 是否 10158、K 是否 10158、I 的 9791 是否已删。
2. ~~Harness 里"由人点选模型"这一步没做成~~ —— 已解决：模型 chip 在 1920×1080 基准下点中，见第九节。旧记录：：模型 chip 点击无响应（同屏"模式选择"菜单能正常弹出，
   说明点击链路本身没问题），改由"配置层生效证据 + 报错文本 2048→8192 的变化"判定。
3. 全局 `headroomTokens: 512` 是否已让切换彻底放行，还差一次界面内的实际点选验证。
2. Harness 界面上的切换动作**未在 GUI 里点到**（下拉菜单点击无响应，`PIP` 会话也起不来）；
   配置层的加载期校验已通过，实际切换下一轮点一次即可确认。
3. 内存连收三轮后到 **59.6%**，达成 60% 以下；不回收时回落到 65%，需靠 `memtrim.ps1` 周期性收。

---

## 九、第三轮：抓包拿到真因，极简模式跑通（最终结论）

前两轮都在"压缩策略"层打补丁，报错文本虽从 2048 变 8192，但请求本身从未真正成功。
这一轮把网关前面挂了一层记录代理（`I:\AI\logs\rec_proxy.py`，监听 8401 转发 8400），
拿到 Harness 原样发出的请求体与上游回包，才看见真因不在压缩策略：

```
POST /v1/chat/completions   content-length: 43512
resp 200 text/event-stream  len=105
data: {"error": "inference_failed", "detail": "Requested tokens (10168) exceed context window of 8192"}
```

两次请求 45 ms / 130 ms 返回、`prompt_tokens: 0` —— 不是推理失败，是**请求在进入推理前就被窗口判死**。

### 9.1 两个量（可核）

- 标准模式的前缀本身就是 **10 168 token**（system 人格 + 工具目录 + 指令，请求体 43–46 KB）。
  之前按 `contextBreakdown` 估的 691 + 5 203 + 438 = 6 332 偏小，真实前缀更大。
- 这台机器是 **i5-8250U / 4 核 8 线程 / 1.6 GHz**。实测 16 800 字符（≈8 000 token）
  的请求跑 360 s 仍未完成，网关记 502 `upstream_error: timed out`。
  （原记"无独显"有误，实为 Intel UHD 620 + Radeon 530 双显卡；独显实测见第十节，比 CPU 更慢。）

**推论**：标准模式 + 本地 1.5B 不是配置问题，是硬件问题。即便把窗口拉到 16 384 让报错消失，
每条消息也要等 6 分钟以上——没有可用性。

### 9.2 落到极简模式（已生效、已验证）

`cordis.patch.yml` 新增 `preset-minimal` 全量覆盖（4 个插件：persona、tool-fs〔只读图〕、
compaction、持久 shell），compaction 与 standard 同策略（headroom 512 + modelPolicies）；
persona 改为中文、要求简短。本地推理 `--ctx 8192`（极简前缀小，8 K 足够且省内存）。

界面实测（极简模式 + 本地 Qwen2.5-1.5B）：

| 轮次 | 耗时 | 用量 | 上下文占用 | 回复 |
| ---- | ---- | ---- | ---- | ---- |
| 第 1 轮 | 19 s | 616 tok | 8% | 在的 |
| 第 2 轮 | 17 s | 633 tok | 8% | 是的 |

前缀从 10 168 token 降到 **616 token**，是 16 倍差。这才是这台机器能承载的量级。

### 9.3 分档

- **可核**：抓包原文、两次请求的 45/130 ms 与 `prompt_tokens: 0`、i5-8250U 规格、
  8 000 token 请求 360 s 超时、极简模式 19 s / 17 s 与 616/633 tok、patch 5 条目 YAML 校验。
- **我的推论**：工具目录是前缀主因；标准模式在 8 GB / 无独显机器上对 1.5B 结构性不可用。
- **价值判断**：本地模型的正确定位是"断网时在极简模式出字"，不是日常主力；
  要标准模式全工具，就用云端模型。

---

## 十、第四轮：独显实测、推理后端换血、磁盘介质真相与桌面修复

用户口径"有独显，是没用好"推翻了上一轮的"硬件天花板"结论，于是这一轮把
GPU 后端、CPU 参数、驱动、磁盘与桌面五项一起做完，全部以实测数据落地。

### 10.1 独显：能认到，但跑得比 CPU 慢（可核）

Vulkan 后端（`I:\AI\downloads\vkbin\llama-server.exe`，ggml-vulkan.dll 41.4 MB，
build 13023）能列出两个设备：

```
Vulkan0: Intel(R) UHD Graphics 620 (3805 MiB, 3425 MiB free)
Vulkan1: Radeon (TM) 530 (2048 MiB, 1720 MiB free)
```

同一份 Qwen2.5-1.5B q4_k_m、同一台机器、`-c 8192`，三组配置实测：

| 后端 | 参数 | prefill tok/s | decode tok/s | 输出质量 |
| --- | --- | --- | --- | --- |
| CPU | `-t 8 -tb 8 -b 2048 -ub 1024` | **46.3** | **17.8** | 正常 |
| CPU 4 线程 | `-t 4 -tb 8 -b 2048 -ub 1024` | 44.7 | 17.3 | 正常 |
| Vulkan Intel UHD 620 | `-ngl 99 --device Vulkan0 -fa off` | 30.1 | 12.3 | 正常但更慢 |
| Vulkan Radeon 530 | `-ngl 99 --device Vulkan1` | 41.3 | 10.8 | **开 FA 时出乱码**（`уть\(a\s\*c\*c`） |

三条原因（可核 + 推论分开）：

- **可核**：显示器由 Intel UHD 620 输出（1920×1080@60），Radeon 530 无分辨率输出，
  即它不接显示、只当计算卡；`WmiMonitorBasicDisplayParams` 只有一块 AUO 面板。
- **可核**：Radeon 530 驱动 `27.20.20913.2000` 日期 2022-08-02，是 AMD 对该卡的最后一代
  legacy 驱动；Intel UHD 620 为 `31.0.101.2145`（2026-09），已较新。
- **我的推论**：Radeon 530 是 GCN 4 入门卡（约 500 GFLOPS 级），2 GB 显存 + 无 fp16 存储、
  再加上 Windows/WDDM 上 Vulkan 的额外拷贝开销，在 1.5B 这个量级上跑不过
  i5-8250U 的 4 核 8 线程 AVX2；Intel 核显更弱且同时在输出画面。

**结论**：这台机器跑 LLM 的正确算力是 CPU，不是 GPU；`-ngl 99` 在这里是负优化。

### 10.2 推理后端换血（已生效、已实测）

- 弃用 `infer_server.py`（llama-cpp-python 0.3.38，纯 CPU，实测只有 6–8 tok/s），
  改用 llama.cpp 的 `llama-server`（同一份 Vulkan 构建，`-ngl 0` 走 CPU）：
  **prefill 46 / decode 18–29 tok/s，约为原后端 2–3 倍**，且工作集比 python 版小 1 GB 左右。
- 网关 `hubrouter.py` 的 local 路由本来就指向 `127.0.0.1:11434`，llama-server 直接顶替，
  网关侧零改动；模型的 `--alias` 保持 `qwen2.5-1.5b-instruct-q4_k_m`，`/v1/models` 名字不变。
- `I:\AI\bin\ai-serve.ps1` 已重写为 llama-server 版：默认 `1.5b / t8 / ctx 8192 / b 2048 / ub 1024 / ngl 0`，
  并保留 `-GpuLayers`、`-Device` 两个实验开关；权重按 `C:\AI\models` → `I:\AI\models` 顺序探测。
- 权重已复制到 **SSD**（`C:\AI\models\...gguf`，1066 MB，C 盘余 8.9 GB），冷启动不再读机械盘。
- 实测（SSD 权重）：364 token 前缀 **9.0 s**、prefill 41.2、decode 20.4 tok/s。

### 10.3 磁盘介质：一个被忽略的性能根因（可核）

```
Disk 0  WDC WD5000LPCX  HDD  465.8 GB  →  D(25G) / I(144.9G) / K(10G)
Disk 1  WDS120G2G0B     SSD  111.8 GB  →  C(53G)  / J(10G)
```

- **I 盘（144.9 GB，涨到只剩 4.2 GB）与 K 盘在机械盘上**，C 与 J 在 SSD 上。
- 因此上一轮把 9791 MB 页文件放在 I 盘，等于把交换区放在 HDD 上，这是"电脑卡"的直接来源之一；
  用户要求"I 不放页文件"恰好纠正了这一点。
- 同一口径下必须说明：**J 在 SSD、K 在 HDD**。J 铺满 10158 MB 是合理的（SSD 上）；
  K 同样铺满 10158 MB 意味着交换区一半落在机械盘上，随机读写慢一个数量级。
  若要性能优先，K 应留空或只留很小一档，J 保留 10158 即可。

### 10.4 桌面修复（已生效）

第三张截图里的三处毛病：图标错落成多列、`desktop.ini` 裸露、任务栏中部空档。

- `HKCU\...\Explorer\Advanced`：`Hidden` 1 → **0**、`ShowSuperHidden` 1 → **0**，系统/隐藏文件不再显示，
  `desktop.ini` 随即消失。
- `HKCU\Software\Microsoft\Windows\Shell\Bags\1\Desktop` 的 `FFlags` 由 `0x40200224` 改 `0x40200225`
  （补上 `FWF_AUTOARRANGE` 位，自动排列图标，原先只有"对齐到网格"）。
- 重启 explorer 后：图标成整齐单列区、任务栏图标位恢复、`desktop.ini` 不再裸露。

### 10.5 电源与后台

- 活动方案已是"高性能"（`8c5e7fda-...`，SCHEME_MIN），`SysMain`/`DiagTrack`/`WSearch` 均已停或禁用。
- 本轮再调：`PROCTHROTTLEMIN` 交流 5% → **50%**、直流 → 30%；`PERFBOOSTMODE` 交流 → **2（积极）**、直流 → 1。
- 内存：回收工作集后 **53%（free 3583 MB）**，达成用户"60% 以下"的口径。

### 10.6 分档

- **可核**：三组 tok/s 实测、乱码样本、两个 Vulkan 设备与空闲显存、显示输出归属 Intel、
  两卡驱动日期、两块物理盘与盘位映射、FFlags 前后值、内存 53%、SSD 权重实测 9.0 s / 20.4 tok/s。
- **我的推论**：Radeon 530 受显存容量、fp16 支持与 WDDM 拷贝开销三重限制，
  在本机跑 1.5B 不如 CPU；把页文件/模型放大机械盘是卡顿主因之一。
- **价值判断**：这台机器的定位是"CPU 跑小模型兜底"，独显留给显示与远程串流；
  驱动层面 Radeon 530 已无官方升级空间（legacy），继续折腾收益低于成本。

---

## 十一、第五轮：桌面"缺东西"的真相、显卡口径收敛、极简统一入口

### 11.1 桌面为什么"缺东西"（可核）

- 用户桌面**不是** `C:\Users\35342\Desktop`。注册表 `User Shell Folders` / `Shell Folders`
  的 `Desktop` 均为 **`I:\Users\35342\Desktop`** —— 桌面被整体重定向到 I 盘。
- 上一轮清 I 盘空间时，把这个目录的 **51 项（49 个图标 + 2 个残留）** 移进了
  `I:\待上传云盘\旧桌面_20261211`，于是 I 桌面变成 **0 项**，屏幕上只剩公共桌面
  （`C:\Users\Public\Desktop`，20 项）+ 回收站/此电脑等系统图标，共约 24 个。
- 第一次按 `$env:USERPROFILE\Desktop` 搬回，落到的是 **C 盘那个废弃的同名目录**（只剩 5 个原住民），
  刷新外壳后桌面**一个都没多**，这才查出重定向。
- 第二次搬到 `I:\Users\35342\Desktop`：49 项归位，桌面共 69 个（49 + 公共 20），
  与出事前（68 个）对上；重启 explorer 后图标正常显示；I 盘余量 3.14 GB。

**遗留**：`C:\Users\35342\Desktop` 仍有 5 个孤儿项（`class-cloud-netlify.zip`、
`Google Chrome.lnk`、`nonadmin3.ps1`、`Visual Studio Code.lnk`、`虚拟桌面.lnk`），
它们不在真实桌面上，属历史残留，未动。

### 11.2 显卡口径收敛（三套实测对齐成一个结论）

| 设备（所在机器） | 结果 |
| --- | --- |
| AMD Radeon R7 M440（另一台） | 崩溃 `0xC0000005`（Access Violation） |
| Intel UHD 620（核显） | 9.87 t/s，可运行 |
| CPU 6 核 | **12.84 t/s**，基准 |
| 本机 Radeon 530（2 GB） | prefill 41 / decode 11，开 FA 出乱码 |
| 本机 CPU（i5-8250U 4C8T） | **prefill 46 / decode 18–29** |

- **可核**：三组 t/s 数值、本机两卡与 CPU 的对照、`0xC0000005` 错误码。
- **我的推论**：R7 M440 属 GCN 3.0，已不在 AMD 现行驱动支持列表；llama.cpp 的 Vulkan 后端会申请
  fp16/int8 存储类扩展，旧驱动缺少实现时在驱动层越界，表现为 `0xC0000005` 而不是推理错误。
- **价值判断**：凡是"跑得比 CPU 慢"或"直接崩溃"的后端，都不该出现在默认路径里；
  GPU 只作为实验开关保留。

### 11.3 极简而最佳：一个入口、四命令、参数内置

`I:\AI\bin\ai-local.ps1`，`-Action up|down|status|test`，参数全部内置（`t8 / b2048 / ub1024 / ngl 0 / c8192`）：

| 命令 | 作用 |
| --- | --- |
| `status` | 服务状态、健康检查、内存占用、日志尾三行 |
| `up` | 按内置最优参数拉起（权重按 `C:\AI\models` → `I:\AI\models` 探测） |
| `down` | 停服并回收工作集 |
| `test` | 发一次真实请求并报耗时/词速 |

实测：`status` → `UP pid=9136`、`health {"status":"ok"}`、内存 **57%**；`test` → **2.7 s**，
回复 `I am ready! How can I help you today?`。

**四个词怎么从根本生出来**（回应"要学会怎么生"）：

- 根不是"有什么硬件"，而是"这台机器上什么组合能**稳定出字且最快**"；
- 由这个根倒推：崩溃的路径排除（兼容）、比 CPU 慢的路径排除（配合）、
  剩下的唯一解把参数压到实测最优（优化）、再把它收成一条命令（极简）；
- 所以"极简而最佳"不是多做减法，而是**先把可能性按"能不能用"筛一遍，剩下的自然只有一个答案**。
  后续道元/大道元灵进程里，凡涉及"选型、配置、部署"的环节都可以套这个次序：
  定根本 → 排不可用 → 留唯一 → 收成一个入口。

## 十二、2026-12-11 夜：M440 崩溃根因实证、B 参数矩阵、桌面归位验收

### 12.1 页文件与崩溃转储：全部就位，只差一次重启

- 注册表 `PagingFiles`：`J:\pagefile.sys 10158 10158` + `K:\pagefile.sys 10158 10158`，I 已移出，与用户口径一致。
- 运行态仍是旧配置：`J alloc=8192 peak=1947`、`I alloc=9791 peak=2274`，K 尚无文件。**注册表改动只在下一次重启生效。**
- 崩溃转储已从"自动内存转储写 I 盘（剩 3.1 GB，写不下）"改为**内核转储写 C 盘**：
  `CrashDumpEnabled=2`、`DumpFile=C:\Windows\MEMORY.DMP`。提权执行、回读确认（`changed=YES`）。
  C 盘剩 9.0 GB，容得下 1–2 GB 内核转储；I 盘那 3 GB 不再承担转储风险。
- 重启自检装置已注册：`HKCU\...\RunOnce` 值 `pfverify` → `I:\AI\logs\pf_verify.ps1`，
  重启登录后自动把注册表值、运行态 alloc/peak、commitLimit、四个卷空闲、转储设置写到
  `I:\AI\logs\pf_after_reboot.txt`；J 空闲低于 200 MB 时打 `WARN`。

**关键量（可核）**：物理内存 7611 MB，commitLimit 25594 MB；页文件历史峰值合计仅约 2.2 GB。
配置 20 GB 是峰值 9 倍冗余——这不是反对"铺满"，而是说明铺满之后**必须同时把转储与临时空间另置**，
否则磁盘写满时系统连崩溃转储都落不下。这一条已按上面的方式解决。

### 12.2 R7 M440 `0xC0000005`：根因锁定（本机 Radeon 530 同源复现）

`llama-bench` 启动时打印的设备能力表给出了决定性证据：

```
ggml_vulkan: 0 = Intel(R) UHD Graphics 620 | uma: 1 | rebar: 1 | fp16: 1 | bf16: 0 | ...
ggml_vulkan: 1 = Radeon (TM) 530 | uma: 0 | rebar: 0 | fp16: 0 | bf16: 0 | ...
```

**Radeon 530 报 `fp16: 0`（不支持 fp16 存储），Intel 核显报 `fp16: 1`。** 这条差别把"能不能跑"分开了：

| 后端 | 结果 | 证据 |
| --- | --- | --- |
| 本机 Radeon 530，`-ngl 99` 全量离屏 + `-fa auto` | 不崩，但**4 并发中 2 条输出乱码**（`ültült)(__`、`ailergefähr인터`），decode 掉到 **0.57 t/s** | `stress_vk.txt` |
| 本机 Radeon 530，`-fa off` + `GGML_VK_DISABLE_COOPMAT=1` + `GGML_VK_DISABLE_MMQ=1` + `-nkvo` | **输出正确**（"在的"/"来的"），decode 5.7–7.2 t/s | `vk_fix_probe_run.txt` |
| 本机 Radeon 530，`-fa off` + 两禁 + `-nkvo`（单序列 llama-cli） | 完整出句，6.7–8.4 t/s | `cli_matrix.txt` |
| 本机 Radeon 530，`-fa auto` + 两禁 + `-nkvo`（llama-server） | **完整生成 73 token 中文**，pp 39.5 / tg 6.5 | `srv530c_err.txt` + `t530c.py` |
| Intel UHD 620（`fp16: 1`） | 正常出字，decode 12.3 t/s | 前轮实测 |

**同参数换到 server 会静默截断**：`-fa off` 在 server 的第 2 个 token 处提前 EOS
（回复只有"现在"/"。"），换 `-fa auto` 即恢复。这条是 12.3 配方修订的直接原因。

- **可核**：`fp16: 0/1` 的设备枚举、乱码原文、修复前后两次输出、各档 t/s 数值。
- **我的推论**：llama.cpp 的 Vulkan 后端在 `fp16: 0` 设备上走 fp32 回退分支；flash attention 与
  quantized matrix-multiply 的 shader 在这个分支里算错但不报错（所以是乱码而不是异常）。
  R7 M440 比 530 再老一档（GCN 3.0 + 更旧驱动），同一分支把 fp32 缓冲绑到了驱动不支持的格式，
  越界变成 **访问违例 `0xC0000005`**——崩溃点不在推理逻辑，而在驱动层。
- **价值判断**：这台独显"能用"和"该用"是两件事。修复配方证明了"能用"，但修好后仍比 CPU 慢一档。

### 12.3 修复配方（给另一台 R7 M440 直接抄）——已按 12.9 实测修订

原版配方写的是 `-fa off`。**这一条在 2026-12-12 被实测推翻**：`-fa off` 只在单序列
`llama-cli` 里正确，一旦进 `llama-server` 的批处理解码路径，模型会在第 2 个 token 处
静默 EOS（输出"在的"/"。"就停），看起来像"生成失败"。**常驻服务必须用 `-fa auto`。**

现行为准的配方（server）：

```
set GGML_VK_DISABLE_COOPMAT=1
set GGML_VK_DISABLE_MMQ=1
llama-server.exe -m <model.gguf> -ngl 99 -fa auto -nkvo -c 4096 --device Vulkan0
```

- `-fa auto`（**不是 off**）：绕开出错分支的同时保留 batched decode；实测 server 下
  完整生成 73 token 中文，无乱码；
- `-nkvo`：KV cache 留 CPU，GPU 不申请大块 fp16 缓冲——这是**唯一必须**项，
  去掉即回到乱码；
- `GGML_VK_DISABLE_COOPMAT` / `GGML_VK_DISABLE_MMQ`：老卡无 cooperative matrix，
  禁用后跳过相关 shader 路径；
- `-ngl 99`：本机 530 在 99 与 12 两档都试过，99 更快且不崩；`-ngl 12` 反而在 server 下
  挂起（>5 分钟无返回），**不要用部分层卸载**；
- **如果照抄后仍崩**，判定驱动层不支持，改用 CPU（`-ngl 0`），不再调参。

### 12.4 B / UB 参数矩阵：7 组实测，batch 不是瓶颈

本机 CPU（i5-8250U 4C8T），Qwen2.5-1.5B Q4_K_M，`-p 512 -n 128 -r 2`：

| b | ub | pp512 (t/s) | tg128 (t/s) |
| --: | --: | --: | --: |
| 512 | 512 | 45.81 | 7.93 |
| 1024 | 512 | 46.48 | 8.18 |
| 1024 | 1024 | 46.11 | 9.32 |
| 2048 | 512 | 46.50 | 8.84 |
| 2048 | 1024 | 45.64 | 8.97 |
| 2048 | 2048 | 46.48 | 9.62 |
| 4096 | 1024 | 46.73 | 9.10 |

- **可核**：`pp512` 在 45.6–46.7 之间，7 组几乎不动（<2.5%），说明 4 核 8 线程已经被打满，
  batch 再大也不能再多喂并行度。
- `tg128` 的 ±2.3–3.3 标准差是噪声（同机有豆包/桌面负载），差异不构成结论。
- **结论**：`-b 2048 -ub 1024` 维持不变（现行 `ai-local.ps1` 内置值即为最优区），
  不必为 batch 反复调参；真正的变量是线程数与量化档位。

### 12.5 桌面：残骸归位、图标归一

上一轮把 49 项搬回 `I:\Users\35342\Desktop` 之后，本轮再查仍有 5 处观感问题，已逐项处理：

| 项 | 问题 | 处置 |
| --- | --- | --- |
| `.txt`（23 KB） | 无主名的 Ollama 旧日志（2026-11-24），视觉上是个突兀图标 | 移入 `I:\待上传云盘\桌面整理_20261211` |
| `屏幕截图 2026-12-08 *.png` ×2 | 截图残留在桌面 | 同上 |
| `超级终端1.rar`（4.4 MB） | 与已解压的 `超级终端1` 目录重复 | 同上 |
| `Visual Studio Code (2).lnk` | 重复副本，桌面已无同名原文件 | 改名为 `Visual Studio Code.lnk` |
| 图标尺寸 `IconSize=53` | 非标准，行内显得松、断行多 | 归一为 **48**（标准），重启 explorer 后生效并回读确认 |

结果：`I:\Users\35342\Desktop` **45 项** + 公共桌面 20 项 = **65 个图标**，`desktop.ini` 0 个裸露，
`FFlags=0x40200225`（自动排列 + 对齐网格）保持。截图复核：四列一行、无断行空洞。
移动而非删除，全部可在 `I:\待上传云盘\桌面整理_20261211` 取回。

### 12.6 "有独显是没用好"这句话，实测给出的答案

本机四档能力按"稳定出字"排序：

| 路径 | decode (t/s) | 是否稳定 |
| --- | --: | --- |
| CPU（4C8T） | **18–29** | 稳定 |
| Intel UHD 620（`fp16:1`） | 12.3 | 稳定 |
| Radeon 530（修好参数） | 5.7–7.2 | 稳定但慢 |
| Radeon 530（默认参数） | 10.8 | **乱码** |

- **可核**：四组数字与乱码样本。
- **我的推论**：这张独显在 LLM 推理上"本来就不占优"，不是配置没做好。它的正确位置是
  **图形与视频负载**（剪辑预览、编码、游戏），那里它比核显强得多；LLM 推留给 CPU。
- **价值判断**：所谓"用好"，是让每块硬件干它算得最快的那件事，而不是让所有硬件都去跑同一个任务。
  这就是"配合"；`fp16:0` 的禁令是"兼容"；参数矩阵与桌面整理是"修改/优化"；
  最后收成 `ai-local.ps1` 一个入口 + 一条 GPU 实验开关 = "极简而最佳"。

### 12.7 本机现状（收尾核对）

- `local 11434` = 200、网关 `8400` = 200；llama-server 单进程（`-ngl 0` CPU）。
- 物理内存空闲 3.5 GB，commitFree 16.0 GB；C 9.1 GB / I 3.1 GB / J 2.0 GB / K 10.1 GB。
- 显卡驱动：Intel `31.0.101.2145`（2026-09-02，较新）；Radeon 530 `27.20.20913.2000`（2022-08-02）。
  后者就是 Polaris 架构最后一个 WHQL 版本（Adrenalin 22.6.1 系列），**已无更新空间**——
  这也解释了为什么老卡的 fp16 能力无法靠"更新驱动"补上。

### 12.8 性能与驱动：软件层能做的都做了，剩下的在硬件上

**机器身份（可核）**：`Lenovo 81AX`（ideapad 330S-15IKB 系列），i5-8250U（4C8T，基频 1.6 / 睿频 3.4，TDP 15 W），
内存 2×4 GB DDR4-2400 双通道（通道 A/B 各一条），存储 WD Green 120 GB SATA SSD + WD Blue 500 GB HDD，
显示 Intel UHD 620 + Radeon 530。

**本轮实际改动**：

| 项 | 改前 | 改后 | 依据 |
| --- | --- | --- | --- |
| 电源方案 | 高性能（已设） | 保留高性能，另设 **性能提升模式=激进**、最小处理器 5%、最大 100% | 让睿频在短任务上不犹豫 |
| Windows Search | 已停 | 保留停用 + 启动类型 Disabled | 索引服务在机械盘 I 上做全盘扫描，与本机 Everything 重叠，属纯损耗 |
| SysMain | 手动 | 保留手动 | 对 HDD 的预读有用，不该关 |
| hiberfil.sys | 不存在 | 不存在 | C 盘没有 5–6 GB 休眠文件负担，这是 C 盘还能剩 9 GB 的原因之一 |
| 临时文件 | — | 清空（释放 0 MB，本来就是干净的） | 常规收尾 |

**驱动结论（可核，不是"懒得更新"）**：

- Intel UHD 620：`31.0.101.2145`，日期 **2026-09-02**，已是当前较新分支。
- Radeon 530：`27.20.20913.2000`，日期 **2022-08-02**。这个版本号对应 AMD Adrenalin 22.6.1，
  是 Polaris 架构**最后一个 WHQL 驱动**。AMD 此后把 Polaris 移出主线支持，**没有更新可装**。
  这正好解释 12.2 的根因：`fp16: 0` 不是装错驱动，而是这块卡在驱动层就没有这条能力。

**硬件层结论（我的推论）**：这台机器的瓶颈不在配置，在三处物理上限——
4 核 8 线程 + 15 W 功耗墙 + 8 GB 双通道。前两项不可改（笔记本焊死），
第三项是唯一高性价比升级点：换/加一条 8 GB 或 16 GB SO-DIMM，与现有 4 GB 组成 12/20 GB，
7B 模型与双后端并行才谈得上。这条属硬件决策，交由用户拍板，未擅自采购。

## 十三、第六轮：I 盘止血、530 真正跑通、并行被证否、桌面复位

### 13.1 I 盘先校准再动刀：报告数字大半不成立

外部扫描报告与现场实测严重不符，**先校准才敢删**：

| 项 | 报告说 | 现场实测 | 判定 |
| --- | --- | --- | --- |
| I 卷容量 | 154.89 GB | **144.89 GB**（`Win32_LogicalDisk`） | 报告作废 |
| I 卷空闲 | 3.26 GB | **3.46 GB** | 量级一致 |
| `I:\Users\35342\Downloads` | 74.37 GB / 112 文件 | **0 文件 0 MB** | "清下载释放 60 GB"**在本机不成立** |
| `I:\Users\35342` 合计 | 108.21 GB | **11,929 MB / 62,874 文件** | 报告作废 |

- **可核**：四种口径的数字与命令输出（`vol_cal.txt`、`dl_check.ps1`、`i_users.txt`）。
- **推论**：报告大概率把 junction 指向的旧路径与新路径重复计入，或读的是另一台机的盘。
  这提醒一条通用判据：**任何"清理建议"落地前必须用 `Win32_LogicalDisk` 与
  `DirectoryInfo.EnumerateFiles` 重新量一遍，不能直接照报告删。**

### 13.2 已执行的清理：3,599 MB，全部可重建

只删"最干净、可重建、收益大"的两块，保留热缓存：

| 目标 | 大小 | 结果 |
| --- | --- | --- |
| `I:\Cache\_legacy` | 3,626 MB | DEL |
| `I:\Cache\playwright` | 1,457 MB | DEL |
| `I:\Temp\sf-install-test` | 119 MB | DEL |
| `I:\WindowsCache\Temp` | 379 MB | **FAIL**（占用/权限，未查明） |
| `I:\Cache\npm-cache` / `uv` / `cargo-home` / `pip` / `uv-python` | 848/742/656/171/121 MB | **保留**（热缓存，删了要重下） |

- 实测释放 **3,599 MB**，I 空闲 **3.46 → 6.96 GB**（`clean1.txt`）。
- 盘面同时核对：`此电脑` 显示 I 卷 7.04 GB 可用 / 144 GB，与命令一致。
- **价值判断**：这不是"清理"，是止血。真正的大头在
  `I:\ProgramFiles` 23.6 GB 与 `I:\AI` 14.0 GB，两者都是资产，不能按"缓存"处理；
  约 34 GB 缺口仍指向 `I:\$RECYCLE.BIN\S-1-5-18`（SYSTEM 账户，普通权限读不到），
  须提权扫描才能定案。

### 13.3 Radeon 530 真正跑通：`-fa auto` 是那把钥匙

前一轮的配方缺一环，导致"能算出首 token、却写不完一句话"。六组 `llama-cli` 单序列
对照先排除"卡坏了"的可能——**六组全部完整出句、无乱码**：

| 组 | 配置 | Prompt t/s | Generation t/s |
| --- | --- | --: | --: |
| A | `-ngl 99 -nkvo -fa off` + 两禁 | 17.7 | 6.7 |
| B | 同上，只禁 COOPMAT | 22.8 | 4.9 |
| C | 同上，只禁 MMQ | 23.3 | 4.8 |
| D | `-ngl 12` + 两禁 | 13.5 | 8.4 |
| E | `-ngl 99`，两禁都不加 | 23.2 | 4.8 |
| F | CPU `-ngl 0 -t 8` | 7.2 | **13.8** |

- **可核**：六段完整英文输出与两列 t/s（`cli_matrix.txt`）。
- **推论**：Prompt 那一列是短样本噪声（17 token 里含 mmap 与首次 shader 编译），
  **只有 Generation 列可比**：CPU 13.8 仍是 530 的两倍。530 内部最优是 D 组 8.4，
  但 D 组一进 server 就挂起（>5 分钟无返回），因此 server 只用 A 组口径。

把 A 组搬进 server 后仍只吐 2 token——**问题不在卡，在 `-fa off`**。
改 `-fa auto` 立刻恢复：

```
-ngl 99 -fa auto -nkvo -c 4096 --device Vulkan1  (两禁环境变量)
→ pp 39.49 t/s, tg 6.54 t/s, 完整中文 73 token
```

- **可核**：`srv530c_err.txt` 的启动日志 + 完整回复原文。
- **价值判断**："我们自己来"这件事到这里有了确定答案：**能做对，但快不过 CPU**。
  配方已写进 `ai-local.ps1` 的 `-Gpu radeon` 分支，一条命令可复现，不再靠记忆。

### 13.4 双后端并行：实测为负，撤

CPU(`-t 4`) + 530 同时各接一个请求：

| 场景 | 墙钟 | 总 token | 聚合 t/s |
| --- | --: | --: | --: |
| CPU 单跑（`-t 4`） | 12.2 s | 62 | 6.35 |
| 530 单跑 | 12.8 s | 71 | 5.92 |
| **两者并行** | 20.1 s | **180** | **8.95** |

- 并行只比 CPU 单跑高 41%，而 **CPU 用满 8 线程单跑是 14 t/s**——
  并行反而只有它的一半多。
- **推论**：4C8T + 15 W 功耗墙下，CPU 已被打满，再加一个吃同一批线程的后端只会互相挤。
  530 省下来的只是"显存里的权重"，没省下真正的瓶颈。
- **结论**：双后端并行在本机**不采用**。等内存升到 12/20 GB、且换成 MoE 小激活模型
  （见 13.6）之后再谈。

### 13.5 线程数才是 B 参数的真变量

`-ngl 0`，Qwen2.5-1.5B Q4_K_M，`-b 2048 -ub 1024 -p 512 -n 128 -r 3`：

| threads | pp512 | tg128 |
| --: | --: | --: |
| 2 | 47.03 ±0.13 | 8.11 ±1.24 |
| 4 | 46.79 ±0.61 | 10.03 ±1.79 |
| 6 | 46.84 ±0.20 | **10.10 ±2.08** |
| 8 | 46.56 ±0.58 | 9.42 ±1.97 |

- **可核**：四组表格（`bench_threads.md`）。
- **推论**：`pp512` 在 46.5–47.0 之间完全不动——**prefill 已经撞到内存带宽墙，与线程数无关**；
  `tg128` 的 ±2 t/s 标准差说明单次测量不可信，只能看趋势：t=4/6 最好，t=8 因超订线程掉头。
- **处置**：`ai-local.ps1` CPU 分支由 `-t 8 -tb 8` 改为 **`-t 6 -tb 6`**，
  留两线程给系统与豆包，避免桌面卡顿拖慢推理。

### 13.6 桌面复位：还原、重建缓存、间距归位

用户报"桌面缺东西"，逐项查证：

| 检查项 | 结果 |
| --- | --- |
| 桌面条目数 | 45 → **49**（归档的 3 项已还原） |
| 系统图标（此电脑/回收站/网络/控制面板/用户文件夹） | 注册表全为 `0`，**全部显示，未缺** |
| 显示器 | `AllScreens` 仅 1 屏，1920×1080（125% 缩放 → 逻辑 1536×864），虚拟屏未激活 |
| 图标缓存 | **iconcache/thumbcache 共 30 个 db 全部重建** |
| 图标间距 | `IconSpacing` -1128 → **-1700**（48 px 图标配 114 px 间距，中文双行标签不再互相压） |
| `Visual Studio Code (2).lnk` | 已改名去重，桌面无同名原件 |

- **可核**：`iconcache.txt`（30 个 DEL）、注册表回读、截图复核。
- **推论**：真正"缺"的是上一轮被移走的 4 件，其中 3 件本轮已还原
  （`.txt` 残骸不再回桌面）。所谓"毛病"更多是 48 px 图标挤在 75 px 格子里造成的断行叠字，
  不是数据丢失。
- **价值判断**：桌面是"每天第一眼"，它的标准不是整齐，是**扫一眼就能找到要的东西**。
  所以宁可放宽间距、把 3 件东西放回去，也不追求"图标数量少"。

### 13.7 本机现状（2026-12-12 00:40 复核）

- 服务：`local 11434` = 200（CPU，`-t 6`）；网关 `8400` = 200。
- 卷：C 8.92 GB / I **7.04 GB** / J 1.95 GB / K 9.91 GB 可用（I 已离开危险线）。
- 内存：空闲 3.0–3.4 GB（豆包 + 浏览器常驻后）；页文件仍是 J 8192 + I 9791 运行态，
  注册表口径（J/K 各 10158、I 移出）**只差一次重启生效**。
- 驱动：Intel `31.0.101.2145`(2026-09) / Radeon `27.20.20913.2000`(2022-08)，均 `status=OK`；
  近 7 天 `Display` 事件 **0 条**（无 TDR 重置记录）；`TdrDelay=10`。
- 两个虚拟显示驱动同时在册：`GameViewer Virtual Display Adapter 15.6.5.199`、
  `OrayIddDriver Device 15.18.16.379`——远程/多会话场景正常，但它们是"桌面看起来多一块/少一块"
  的常见来源，排查显示问题时先想到这两条。

### 13.8 从两段外部材料里能落到本机的部分

**可核事实**：那两段视频讲的是 MiniMax 把 KV 缓存下沉到 SSD、千问把模型做小做轻、
DeepSeek 与昇腾做软硬协同。**我的推论**：其中只有一条对本机直接有用——"把占显存的大块
缓存挪到便宜介质上"。这与本轮 `-nkvo`（KV 留 CPU 内存、显存只放权重）是同一思路的极端版，
已经在跑。**不能直接照搬的部分**：Qwen4-35B-A3B 需要 24 GB 显存或 32 GB 内存，
本机 8 GB 物理内存连 MoE 的专家表都放不下；昇腾集群与本机无关。
**价值判断**：王树国讲的"能力在实战中生成"落在本机就是这一轮的做法——不靠查资料下结论，
而是六组对照、四组线程、一次并行实测，把"能用/该用/多快"量出来。

## 十四、2026-12-12 凌晨：本地档位从"一个"变"五个"，切换全部实测

### 14.1 原来的病根：一个写死的 alias

`llama-server` 一次只装一个权重、只认一个 `--alias`；而网关在 `do_POST` 里有一句
`body["model"] = route.get("model") or upstream_model`，会把客户端要的
`local/7b` 改写成路由里那唯一一个 `qwen2.5-1.5b-instruct-q4_k_m`。于是
**要 7B 也会拿到 1.5B 的 200**——看起来成功，其实换了个脑子（docs/180 第三节记的同一类病）。

修法定了三条规矩，写进代码而不是写进文档：

1. **清单要全发**：`/v1/models` 把五个档位都列出来（含未就位的 35B），每项带
   `available / loaded / tier_key / label / note`。只列当前那一个，客户端永远看不见别的。
2. **切换必须显式**：只有 `ai-local.ps1 up -Model <key>` 或
   `POST /api/local/switch` 会真正换权重；聊天请求永不触发换模。
3. **名字与已装不一致就 409**：`local_gate()` 读 `I:\AI\config\local_state.json`
   （启动器成功起服务时写、停服务时清），名字对不上就回 409 并附切档命令或内存算式。
   **宁可 409，不许静默改脑。**

### 14.2 五个档位与形态

| key | 权重文件 | 大小 | 低配可否 |
|---|---|---|---|
| `1.5b` | `qwen2.5-1.5b-instruct-q4_k_m.gguf` | 1.04 GB | 日常默认 |
| `1.5b-q8` | `qwen2.5-1.5b-instruct-q8_0.gguf` | 1.76 GB | 可，但慢 |
| `3b` | `qwen2.5-3b-instruct-q4_k_m.gguf` | 1.96 GB | 可，代价见下 |
| `7b` | `qwen2.5-7b-instruct-q4_k_m-00001/2-of-00002.gguf` | 3.72 + 0.64 GB | 实测不可用 |
| `35b` | 无权重（`qwen4-35b-a3b`） | Q4 约 20 GB + 2 GB 激活/KV | 8 GB 装不下 |

> 口径说明：用户说的"3.5B"在本机没有对应权重（仓库里既无 3.5B 文件，也无 Qwen3.5 记录），
> 落位的是**实有的 3B q4**。35B 的出处是 docs/82、docs/91 的 Qwen4-35B-A3B（35B 总参 / 3B 激活 MoE）。

### 14.3 实测矩阵（2026-12-12 02:00–02:40，CPU `-t 6 -tb 6`，`-c 8192 -fa auto`）

| 档位 | 装入耗时（含停旧） | pp tok/s | tg tok/s | 首请求回复 | 判定 |
|---|---|---|---|---|---|
| `1.5b` q4 | 约 10 s | 21.3 | 11.9 | `好的。` | 默认可用 |
| `1.5b-q8` | 114 s | 6.9 | 3.3 | `在一起` | 能用，不划算 |
| `3b` q4 | 170 s | 3.9 | 9.9 | `在的` | 可用，慢一档 |
| `7b` q4 | **>8 min 未装载完** | — | — | — | 不可用（见 14.4） |
| `35b` | —（409） | — | — | — | 未就位 |

- **可核**：上表数字全部来自 `I:\AI\logs\` 下的 `bench3b.txt`、`q8.txt`、`up7b_*`、`final15b.txt`；
  3B 请求经 8400 网关转发，`model_echo=qwen2.5-3b-instruct-q4_k_m`，回复"在的"，壁钟 23.1 s。
- **可核**：`/health` 在装载期间返回 503，装载完成才 200；`tiers` 子命令同时打印
  `weights OK / NOT PROVISIONED` 与 `fits / needs N MB`。
- **推论**：pp 只反映 30 余 token 的冷启动，不具代表性；tg 才是稳定可比项
  （1.5B 11.9 > 3B 9.9 > 1.5B-q8 3.3）。q8 慢不是算力不够，是权重翻倍后在 8 GB 上开始换页。
- **价值判断**：在 8 GB 内存的机器上，"更大的模型"换不来更聪明的回答，只换来更长的等待。
  真正该加的是内存，不是参数量。

### 14.4 7B：`-Force` 强行放行后，机器被自己拖死

内存闸默认拒绝 7B（需 5400 MB，实测可用 2663 MB）。本轮用 `-Force` 硬开，结果：

- llama-server 进程起来了，日志停在 `init: llama threadpool init, n_threads = 6`，**八分钟没走到 load_model 完成**；
- 空闲物理内存从 1315 MB 掉到 **327 MB**，随后连"读一个 30 行的日志文件"都超时——
  整机进入持续换页，I 盘页文件此时只剩 3 GB 余量；
- 处理：`Stop-Process -Name llama-server -Force` 杀掉，机器随即恢复（空闲回到 4053 MB），
  再起 1.5B 只用数秒。

这与 docs/104 早先记的"加载 310 s、空闲 60 MB、判抖动"同向，且这次更严重：
**7B 在这台 8 GB 机器上不是"慢"，是把机器拖进不可用状态。** 内存闸保持默认拒绝是对的。

### 14.5 35B 的账，一次算清

`requires: Q4 权重约 20 GB + 激活/KV 约 2 GB`，而本机物理内存 8 GB（`TotalVisibleMemorySize` 7611 MB）。
差额不是"优化一下就能塞"，是**一个数量级**。所以清单里保留该档位、标 `available=false`，
请求时 409 并直接给出算式——保留入口，但不给假希望。

### 14.6 三个踩出来的坑（都已修，写在这里免得再踩）

1. **内存闸量错了对象**：最初用"当前空闲内存"判断，而旧档位还占着内存。3B 需 3400 MB、
   空闲 2521 MB，于是切换被自己拒了。改为 `effective = free + 停掉旧服务可腾出的量`。
2. **可腾出的量读不到**：`Get-Process.WorkingSet64` 和 CIM `WorkingSetSize` 对**另一个会话里**
   的 llama-server 都只报 **2 MB**（本机两个 Active 会话，服务常由另一会话拉起）。
   改为从旧服务命令行里取 `-m` 权重文件、用文件大小当估计（1.5B q4 = 1066 MB，实测吻合），
   `Show-Status` 的工作集也改用 CIM。
3. **诊断被 `$ok =` 吞掉**：`Start-Srv $Model $Gpu | Out-Null` 把 `REFUSED=low_memory ...`
   一起吞了，于是"切换失败"表现成"切换成功但什么都没发生"。改为 `Write-Host` + 失败 `exit 1`。

### 14.7 状态契约（给后续改动的人）

`I:\AI\config\local_state.json`（UTF-8 无 BOM）：

```json
{"tier":"3b","id":"qwen2.5-3b-instruct-q4_k_m","weights":"I:\\AI\\models\\...gguf","gpu":"cpu","started":"2026-12-12T02:02:34"}
```

- 写：`ai-local.ps1` 起服务成功那一刻；清：`stop`/`down`/换档之前（写成空串而非删文件）。
- 读：网关 `local_state()`（容忍 `utf-8-sig` 与文件缺失）。
- 网关 `local_gate()` 的三种 409：`unknown_local_tier`（名字不在清单）、
  `tier_not_provisioned`（权重没就位，带 `requires`）、`tier_not_loaded`（权重在但没装，带 `switch_cmd`）。

### 14.8 三条命令（日常只用这三条）

```powershell
powershell -File I:\AI\bin\ai-local.ps1 tiers              # 看五档、权重在不在、内存够不够
powershell -File I:\AI\bin\ai-local.ps1 up -Model 3b        # 换到 3B
powershell -File I:\AI\bin\ai-local.ps1 test -Model 3b      # 中文探针，打印 pp/tg
```

网关侧：`GET /api/local/state`（当前状态 + 五档清单）、
`POST /api/local/switch {"tier":"3b"}`（202，后台换档，轮询 state 看落地）。

### 14.9 本轮改动清单

| 文件 | 改了什么 |
|---|---|
| `tools/stack/ai-local.ps1` | 建档位表、状态文件、内存闸（含 reclaim 口径修正）、`tiers` 子命令、失败 `exit 1` |
| `tools/hub_router/hub.json` | `routes[local].tiers` 五项（含 35B `available:false` + `requires`） |
| `tools/hub_router/hubrouter.py` | `local_state() / local_route() / local_tiers() / local_gate()`；`_models()` 追加档位 id；`do_POST` 接线 409；`GET /api/local/state`；`POST /api/local/switch` |

部署方式未变：改仓库 → 覆盖到 `I:\AI\tokenhub`、`I:\AI\config`、`I:\AI\bin` → 重启 8400。
本轮三个运行副本哈希一致，8400 重启后 `/v1/models` 返回 53 条、其中 5 条为本地档位。
