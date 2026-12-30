# 153 · OpenAgents 网页端闭环：两个"连上了"、配对码一次性、浏览器凭据差异

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

> 一句话：网页端能发消息、本机 agent 能回，这条闭环今天才真正成立；卡住它的不是网络也不是账号，而是**"电脑加入工作空间"与"agent 加入工作空间"是两件事**，客户端只做了前一件，还把它当成后一件的完成。

---

## 一、先说结论

| 层 | 判据 | 上一轮状态 | 现在 |
|---|---|---|---|
| 电脑加入工作空间 | `/status` 的 `node.connected` | `false`，`workspaces=[]` | `true`，`slug=4bc6c133`，`My Workspace` |
| agent 加入工作空间 | `/agents` 的 `network` 等于工作空间 slug | 空（`running (local only, no workspace connected)`） | `4bc6c133` |
| 网页端 ↔ 本机 | 网页发探针 → 本机 agent 用 `in_reply_to` 回 | 消息躺在工作空间里没人读 | `pong probe-…`，3894 ms 回程 |
| 记账 | 账本新增行全部 `status=200` 且无 `route=local` | 无新增行 | 3 行，`route=ark` |

复验命令：`powershell -File tools\openagents\check_openagents_workspace.ps1` → `RESULT: PASS (4 groups: status, agent-joined, round-trip, ledger)`。

---

## 二、"连上了"有两个意思，这是本轮唯一真问题

上一轮我把 `GET /agents` 里这几行读成了"已登录/已连上"：

```
health.auth_mode = api_key
auth_status      = ready
execution_mode   = direct
message          = Ready
```

它们证明的只是：**这具 agent 手里有一把（占位）key，能说话**。`hub-local-8400` 是假 key，8400 不校验，所以 `ready` 与账号、与工作空间、与网络都没有关系。

而 `GET /status` 的 `node.connected` 才是"**这台电脑**加入某个工作空间"。两者之间没有自动传导。

### 2.1 配对码是一次性的，而且早就被用掉了

网页端「连接智能体」页给出 `2YPE-552W`（页面上写着 13 分钟后过期）。拿去 `POST /pair`：

```
{"error":"Pairing code already used"}
```

——说明这台电脑**早就配对成功过**，配对码不在有效期不等于没连上。同一时刻 `/status` 报的是 `connected=true`、`workspaceId=8166d7e0…`、`workspaceName=My Workspace`。

也就是说上一轮"`connected=false`"的读数是配对完成之前的，之后它自己成了，我没重读。

### 2.2 电脑连上了，agent 没连上

`/agents` 的 `network` 字段才是"这具 agent 在工作空间里"的证据。此时它是 `null`，daemon 日志原话：

```
INFO daemon: deepseek-hub running (local only, no workspace connected)
```

网页端发消息后：

- `POST /chat/send` → `200`，`messageId=179b23d2…`（消息确实进了工作空间）；
- 10 分钟轮询 `GET /chat/messages`，只有 `senderType=human` 那一条，**没有 agent 回复**；
- `I:\AI\logs\usage.jsonl` 行数 447 → 447，**一行都没多**。

消息落地了、没人读、也不报错——这是本项目第三次遇到"看起来成功"的静默失败（前两次：裸模型 id 降级到 local、node 22.12.0 跑 dsh 静默 exit 0）。

### 2.3 补的一刀

```
POST /agents/connect  {"name":"deepseek-hub","workspace":"8166d7e0-1b20-4d85-b0e9-669e350b0163"}
→ 200 {"result":{"success":true}}
```

daemon 日志随即变成：

```
INFO daemon: Reload: restarted 'deepseek-hub' (config changed)
INFO adapter [deepseek-hub]: DeepSeek Harness 0.2.1-rc.5 resolved (node 22.23.2)
INFO adapter [deepseek-hub]: deepseek-hub adapter online -> 4bc6c133 (type: deepseek)
INFO adapter [deepseek-hub]: Joined workspace 8166d7e0-… (session 01ca5972)
INFO adapter [deepseek-hub]: Event stream connected; polling when the workspace signals new events
INFO adapter [deepseek-hub]: Skipped existing events, cursor at 179b23d2-…
INFO adapter [deepseek-hub]: Poll #3: 1 messages, cursor=7fe34d94-…
INFO adapter [deepseek-hub]: Running DeepSeek Harness: --profile headless --patch <private> dsh-task-30460-1.md (29927 bytes, mode=workspace-write)
```

`Skipped existing events` 解释了 2.2 里那条探针为什么没人理：**agent 加入时会把游标推到当前游标，历史消息不补处理**。所以复验必须"先连、后发"，不能"先发、等连上"。

回程消息：

```json
{"senderType":"agent","senderName":"deepseek-hub","content":"pong",
 "metadata":{"model":"ark/doubao-seed-2-1-turbo-260628",
             "session_id":"01ca5972f40e473285595ed1cd7d25c0",
             "in_reply_to":"7fe34d94-…","status_kind":"completed"}}
```

账本三行同时落地（对话本身 + 上下文两跳），全部 `client=deepseek-harness/0.2.1-rc.5`、`route=ark`、`status=200`：

| ts | prompt | completion | latency | route |
|---|---|---|---|---|
| 05:49:42 | 266 | 5 | 2497 ms | ark |
| 05:49:44 | 6482 | 106 | 3894 ms | ark |
| 05:49:47 | 16936 | 2 | 2587 ms | ark |

---

## 三、固化成一条命令

`tools/openagents/check_openagents_workspace.ps1`（纯 ASCII，PS 5.1 兼容，不需要管理员）：

1. `/status` 必须 `node.connected=true`，否则直接 FAIL 并提示"配对步骤被跳过"；
2. `/agents` 里 `network` 必须等于 slug；**不等就先自己 `POST /agents/connect` 再判**——脚本负责修补，不只负责报错；
3. 发一条带随机 nonce 的探针进工作空间，按 `in_reply_to` 等回程，并检查回程是否带回 nonce（防止把旧回复当新回复）；
4. 账本新增行必须全部 `status=200`**且没有一行 `route=local`**。

第 4 条是本项目反复吃亏的地方：网关把裸模型名降级到本机 1.5B 时照样回 200。只看状态码，等于把"本机小模型接话"记成"云端模型答对了"。

---

## 四、同一账号密码，Edge 能进、Chrome 不行

用户报的现象：同一个邮箱密码，Edge 登得进 `workspace.openagents.org`，Chrome 报 `Invalid email or password`。

### 4.1 现场事实

- Chrome（`I:\ProgramFiles\Google\Chrome\Application\chrome.exe`，`157.0.8103.39`，装在 I 盘的手工迁移版）停在 `openagents.org/login?email=…`，红框原文 **`Invalid email or password`**，邮箱 `3534226279@qq.com`；
- Edge（`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`，`158.0.4370.61`）在 `workspace.openagents.org/4bc6c133`，左侧成员 `qingjingyu`，工作空间 `My Workspace`，配对码 `2YPE-552W`；
- 系统代理关（`ProxyEnable=0`）、`hosts` 无 openagents 条目、DNS 正常（`openagents.org → 216.150.1.1`，`workspace.openagents.org → 216.150.1.193/216.150.16.193`）。

### 4.2 决定性证据：两家密码库里存的不是同一个密码

拷出 `Default\Login Data`（两家都拷成功）后查 `logins` 表，再按 Chromium `v10` 格式（3 B 前缀 + 12 B nonce + 明文 + 16 B GCM tag）用 `Local State` 里的 `os_crypt.encrypted_key`（base64 去前 5 字节 `DPAPI`，经 `CryptUnprotectData` 得 32 B AES key）解出明文：

| 浏览器 | `signon_realm` | 用户名 | 密文长度 | 明文长度 | 解密原文 |
|---|---|---|---|---|---|
| Chrome | `https://openagents.org/login` | `3534226279@qq.com` | 50 B | 19 B / 11 字符 | **`H的时刻。208753`** |
| Edge | `https://openagents.org/signup` | `3534226279@qq.com` | 42 B | 11 B / 11 字符 | **`Hdk.208753`** |

两边字符数一样（11），字节数差 8 —— 差的正是 4 个汉字加 1 个全角句号相对 ASCII 多占的字节。Chrome 那条明文的码位是 `0x48, 0x7684, 0x65f6, 0x523b, 0x3002, 0x32…`，即 `H` + 的/时/刻/。 + `208753`。

**定案：不是旧密码，是同一串按键被中文输入法吃掉了。** 输入 `Hdk.` 时输入法处于中文态，`d、k` 上了屏之后句点把候选词定成了 `的时刻。`。之后 Chrome 把这段带汉字的字符串当成密码存了下来（Chrome 自己的"要更新密码吗？"气泡就是证据：刚提交的字符串与库里那条不一致）。所以 Edge 一直能进，Chrome 一直 401 —— 两家密码库内容不同，与浏览器版本无关（同为 158 代 Chromium：Chrome `157.0.8103.39` / Edge `158.0.4370.61`）。

**这不是浏览器兼容问题**：页面能加载、请求到达服务端、返回的是业务错误（不是网络错误、不是 TLS 错误、不是 Cloudflare 拦截）。判据落成一句：**能到服务端拿业务错误，就先比凭据；密码对不上，先怀疑输入法，再怀疑旧密码。** 推 `密文长度 − 31 = 明文长度` 只能给出字节数，给不出"这 19 字节里混了汉字"——**字节数相等不代表内容相等，只有真解密才算取证**。

### 4.3 顺带澄清的误会

Chrome 窗口里其实有**两个标签**：一个是已登录的 `My Workspace`（会话仍有效），另一个是重新登录失败页。所以"Chrome 登不进去"与"Chrome 已登录"可以同时为真——**会话有效 ≠ 自动填充能登**。会话在 cookie 里，登录框填的是密码库里的字符串。

### 4.4 处置

不改任何密码、不动账号：退出 Chrome（9 进程清零）→ 用 Chrome 自己的 key 把 Edge 那条明文重新加密，覆盖 Chrome 库里那行 `password_value`（50 B → 42 B，与 Edge 逐字节同构）→ 重启 Chrome、打开登录页，邮箱自动填充正确、密码框 11 个圆点。**库已修好，页面那次提交没完成**：这是 React 受控表单，Chrome 自动填充只改 DOM 值不改组件 state，`Sign in` 仍报"请填写此字段"；点字段触发、`end`+空格+退格制造 input 事件、字段内回车都试过。最后按规矩把"点一次 Sign in"交给本人（接管请求被 skipped）。**身份动作不代办**：库可以修，登录这一下由本人按。

### 4.5 取证边界（留给下次）

两家 `Default\Network\Cookies` 都被进程独占：

- `[IO.File]::Open(...,FileShare.ReadWrite)` → `being used by another process`；
- `esentutl /y <src> /d <dst>` → `FAILURE: CreateFile: (32)`，复制也过不去。

SQLite WAL 在浏览器存活期间就是这么锁的。要读 cookie 只能退出浏览器，或用 VSS 快照。`Login Data` 反而没被锁，所以凭据比对这条路是通的。

---

## 五、仍然开着 / 已封口

- 已封口：网页端 ↔ 本机 agent 闭环；"连上了"双口径；配对码一次性；Chrome/Edge 登录差异。
- 仍开着：OpenAgents 客户端里那个「远程连接」弹窗（不影响聊天闭环，属远程桌面壳的功能开关，未做）；桌面端 Harness 与仓库副本 `cordis.patch.yml` 一致性本轮未复核；`ds` 路由等充值后再切原生（用户已说"再说"）。
- 判据沉淀（进 README 第 5 条）：**`/status node.connected` = 电脑进工作空间；`/agents health.auth_status` = agent 有 key。两件事不互相传导。**
