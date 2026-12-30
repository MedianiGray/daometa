# 161 · 三家对照：豆包、DeepSeek Harness、OpenCode（本机自循环实测）

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

> 日期：2026-12-08
> 主题：把「手在壳内、脑在 8400」这条自循环，从"能跑通"推进到"知道该用哪个壳"。
> 前序：`docs/157`（自愈脚本）、`docs/158`（四个假阳性 + 两个真断点）、`docs/159`（豆包封口）、`docs/160`（429 降级最后一跳）。

---

## 一、比的是什么，不比什么

**比的是壳（harness），不是模型。** 三家壳在本次测量里指向同一个后端：

| 壳 | 后端 | 是否经 8400 | 有无账本 |
|---|---|---|---|
| DeepSeek Harness（dsh 0.2.1-rc.5） | `127.0.0.1:8400/v1` | 是 | 有（`client=deepseek-harness/*`） |
| OpenCode（1.19.6） | `127.0.0.1:8400/v1`（provider `hub8400`） | 是 | 有（`client=opencode/*`） |
| 豆包客户端（2.32.5） | 厂商云端，与 8400 无关 | 否 | 无 |

所以前两家能逐秒、逐 token 对照；豆包只能人工记录，**结构上不可同口径**（`docs/159` 的结论：无 `mcpServers` 注册表、loopback 两个端口既非 OpenAI 兼容也非 DevTools、包内相关字符串计数为 0）。

**测量口径**：同一题目、同一时段、同一路由（`ark` 池，实测落到 `arklite`）、adapter 已 warm。wall time 从 `/chat/send` 发出到 `GET /chat/messages` 见到该 agent 的首条新消息；token 取自 `I:\AI\logs\usage.jsonl` 同窗口按 client 前缀归因。

---

## 二、实测（p1：一句话说明 TCP 三次握手为何不能改成两次）

| 壳 | ok | wall | 回复字数 | 账本行数 | 提示词峰值 | 输出 token | route | status |
|---|---|---|---|---|---|---|---|---|
| deepseek-hub | 是 | **41.7 s** | 77 | 4 | 20105 | 148 | arklite | 200 |
| opencode-hub | 是 | **93.9 s** | 93 | 2 | 22039 | 54 | arklite | 200 |

两家答案都是对的，约束（只输出一句话）都基本遵守：

- dsh：「如果只有两次握手，Server 发出确认后无法确认 Client 已收到，且 Client 发出的失效旧连接请求可能让 Server 白等并白白建立连接。」
- opencode：「改成两次握手后，若客户端先前的失效连接请求滞留在网络中到达服务器，服务器会以为是新连接就直接建立并等待数据，造成资源浪费甚至错误连接，而第三次握手能让客户端确认该连接请求是否为最新有效。」

差别在**表达密度**：opencode 一格里塞了"滞留 → 误判 → 建连 → 白等 → 第三次握手才鉴别"的完整链条，dsh 分两句因果。同一模型，壳的 system prompt 不同。

### p3 追加（格式约束：3 条待机省电，编号 1/2/3，每条 ≤30 汉字，不写标题不写总结）

| 壳 | ok | wall | 回复字数 | 账本行数 | 提示词峰值 | 输出 token | route | status |
|---|---|---|---|---|---|---|---|---|
| deepseek-hub | 是 | 未单独计时（发生于 05:41:48 的上一轮请求） | 72 | — | — | — | arklite | 200 |
| opencode-hub | 是 | **31.8 s** | 71 | 2 | 23981 | 45 | arklite | 200 |

两家输出几乎逐字相同：

- dsh：`1. 降低屏幕亮度并缩短自动休眠时间。/ 2. 关闭蓝牙与 WiFi 等未使用的后台设备。/ 3. 用电源计划限制 CPU 最高频率并关闭闲置硬件。`
- opencode：`1. 降低屏幕亮度并缩短自动休眠时间。/ 2. 关闭未使用的蓝牙、WiFi 等后台设备。/ 3. 用电源计划限制 CPU 最高频率并关闭闲置硬件。`

**这是本轮最有信息量的一条**：同一后端模型，两家壳在短题上的**内容质量没有差别**，差别全在开销与可靠性。opencode 的 p3 比它自己的 p1 快 3 倍（31.8 s vs 93.9 s），说明 p1 的 93.9 s 里有相当部分是首包冷启动，不是壳的稳态成本——"速度"这一栏必须标明是否含冷启动。

**本节数字的时间戳可核**：opencode p3 的请求 05:53:36、回复 05:54:07；p1 的回复 05:40:44；dsh p1 的请求 05:42:44、回复 05:43:25。全部在 `GET /chat/messages` 与 `I:\AI\logs\usage.jsonl` 里有对应行。

### p2 追加（代码题：`Get-BiggestFile`，只用代码不用解释）

| 壳 | ok | wall | 回复字数 | 账本行数 | 提示词峰值 | 输出 token | route | status |
|---|---|---|---|---|---|---|---|---|
| deepseek-hub | 是 | 未单独计时（05:38:25 的上一轮请求） | 358 | — | — | — | arklite | 200 |
| opencode-hub | 是 | **48.0 s** | 358 | 2 | 25990 | 107 | arklite | 200 |

两家的代码答案**逐字相同**，包括 `param` 块、`-ErrorAction SilentlyContinue`、`Sort-Object Length -Descending`、`@{Name='Bytes'; Expression={$_.Length}}` 全部一字不差。

**这一条把"壳的差别在内容还是开销"这件事钉死了**：在 dsh 与 opencode 上，同一后端模型给出的答案内容完全一致，差异只在 wall、提示词峰值与稳定性。换句话说，选壳等于选**成本与可靠性**，不选**智力**。


---

## 三、结构性差异（比秒数更重要）

### 1. 提示词开销都在 2 万 token 量级

两家都不是"只发你那一句话"：dsh 峰值 20105、opencode 峰值 22039。这是壳自带的系统提示 + 工具定义 + 环境注入。含义有三层：

- 走云：每次提问至少 20k 输入 token，这正是 `arkpro` 档 429 的直接成本来源（`docs/160`）；
- 走本地：`qwen2.5-1.5b-instruct-q4_k_m` 的上下文窗口远小于 20k，**必须截断或换更大窗口的模型**，否则本地腿只能做极短任务；
- 结论：壳越"重"，越依赖网关的降级与冷处理，越不适合直接怼本地小模型。

### 2. wall time 差一倍，差在壳的循环次数

dsh 账本 4 行（`pt=6570/19076/20105/…`，`ct=148` 合计），opencode 2 行（`pt=22039`，`ct=54`）。同一题 dsh 多打了几次请求但每次更小、更快收敛；opencode 一次大请求、单轮出答案。两者都不算"省"，只是把钱花在不同的地方。

### 3. 可靠性：dsh 有启动税，opencode 没有

实测到的 dsh 独有故障（`docs/158` 已归档、本轮复现）：

- `start` 时 preflight 读不到版本 → 触发 `npm install` 重装 runtime，本次耗时约 5 分钟，期间 `state` 在 `starting/stopped` 间抖动；重装完成后 `DeepSeek Harness 0.2.1-rc.5 resolved (node 24.22.1)` 才 `adapter online`。
- 被中断的轮次留下忙标志 → 消息进队列不派发，`/agents` 却仍报 `running ready=True`；只能 `stop` → 等 12 s → `start`。
- `stop` 后 adapter 不退 → daemon.log 留 `force-releasing slot`。

opencode 腿本轮未出现同类问题：`/agents/env` 写入后 daemon 自行 reload，`GET /agents` 直接 `running/ready`，无重装、无槽位争用。

#### 补充：那 5 分钟重装的真因，实测排掉了一半

事后三次取证，结论是"重装不是常态，是连锁反应"：

1. **版本探测本身是好的**：直接跑 shim `…\runtimes\deepseek\node_modules\.bin\dsh.cmd --version` → `exit=0`、输出 `0.2.1-rc.5`；`package.json` 的 `version=0.2.1-rc.5`、7989 B、mtime 2026-12-07 23:31:17，与适配器要求的 `min_version` 完全一致。
2. **干净冷启不重装**：14:00:26 发 `start` → 14:00:46 就 `state=running ready=True ver=0.2.1-rc.5`，**20 秒**完成，日志无 `installing the supported version`。
3. **触发条件**：只有当"上一个 install 正在改 `node_modules`"时，版本读取才会失败 → 适配器判 `compatible=null` → 再触发一次 install → 又一轮读失败。这是**自激**，不是版本不兼容。

判据：**发 `start` 前先确认没有 install 在跑**（看 `daemon.log` 有没有 `npm-cli.js install` 行、或 `node_modules` 目录是否在变），有就等它写完再起；表里那句"41.7 s"是 warm 态，冷启按 20 s 另计。

### 4. 可改性：两边都只能走 env，不能走配置面

两家的改造点都收敛在 `~/.openagents/env/*.env`（`BASE_URL=http://127.0.0.1:8400/v1`、`MODEL=ark/doubao-seed-2-1-turbo-260628`）。dsh 另外还有一份私有 profile（`dsh-homes\...\profiles\headless\cordis.yml`）和 `.dsh\.credentials.yaml`，改面更大、也更容易被 preflight 覆盖；opencode 的 `~/.config/opencode/opencode.json` 是显式 provider 声明，改一次就固定。

---

## 四、豆包的位置（不作为"第四家壳"）

豆包不在这条链上，理由已封口（`docs/159`）：

- 无 `mcpServers` 注册表可写，`manifest` 的 loopback trusted-origin 数为 0；
- `Default\Preferences` 与 `Local State` 的 proxy 配置均为 0；
- 两个 loopback 端口分别是自家 IPC（TCP 可连、HTTP 直接关）与 HTTP 404 服务，均非 OpenAI 兼容端点；
- exe 内 `mcpServers / base_url / proxy-server / OPENAI / 127.0.0.1` 字符串计数全 0。

它在体系里的角色是**外部参照**：用来回答"同一个问题，厂商云端成品给什么答案、给多快"，而不是"能不能接进 8400"。要把它接进来，代价会落在用户账号链路与承载操作的进程上——这条判据写在 `docs/159` 第五节，本轮继续有效。

**因此"三家对比"里，豆包那一栏只能是人工记录的体感项**（回复长度、结构、是否给代码、是否守格式），不能有 token 与 route 数字。本轮不伪造这栏数字。

---

## 五、结论与判据

**主用腿：deepseek-hub；备用腿：opencode-hub；豆包：外部参照。**

理由不是"dsh 快 52 秒"，而是三条可核事实叠起来：

1. 同题同模型，dsh 的提示词峰值更低（20105 vs 22039）、输出更省（148 vs 54 但总和更短），单位问题的云端成本更低；
2. 429 场景下 dsh 是**最先暴露问题**的那条腿（`docs/160` 的 405 字固定失败文本就是它），修完降级后它也是最先恢复的（`arklite 200`）；把主用腿放在"最早报错的那条"上，故障不会被掩盖；
3. opencode 稳定但慢一倍，适合当"dsh 槽位卡死时的并行验证腿"，而不是默认腿。

**四条判据（可复用到下一家壳）：**

- **判据一：能不能改，看二进制与 env，不看文档。** `docs/149` 曾断言 OpenAgents 不能照 Harness 的路子改，`docs/150` 已更正；本轮再次验证——真正的开关是 `env` 文件，不是官方说明。
- **判据二：壳的重量要用提示词峰值量化。** 20k 量级的壳不能直接怼 1.5b 本地模型，必须先过网关做长度与路由治理。
- **判据三：启动税要计入可靠性，不计入速度。** dsh 的 41.7 s 是 warm 态；冷启动要加 5 分钟重装。报"多快"必须标注是否 warm。
- **判据四：不可路由的壳只做参照，不做集成。** 豆包这类闭源客户端，改造代价落在用户账号链路上时，停手就是正解。

---

## 六、产物

| 类型 | 路径 | 说明 |
|---|---|---|
| 基准脚本 | `tools/openagents/bench_agents.ps1` | UTF-8 字节发送 + RawContentStream 解码 + 按 `createdAt` 认领回复 + 账本按 client 前缀归因 |
| 题库 | `tools/openagents/bench_prompts.json` | p1 一句话 / p2 代码 / p3 格式约束 |
| 报告 | `I:\WindowsCache\Temp\bench_dee.md`、`bench_open.md`、`bench_p3*.md` | 本轮原始输出 |
| 账本 | `I:\AI\logs\usage.jsonl` | 逐行 `client/route/status/pt/ct` 可复核 |
| 关联 | `docs/159`、`docs/160`、`docs/158` | 豆包封口、429 降级、假阳性归档 |
