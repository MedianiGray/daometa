# 151 · 真机验收：OpenAgents 的 deepseek 腿真的打到了 8400

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

> 2026-12-07 深夜。`docs/150` 的验证停在"配置能被正确解析、patch 能被正确生成"，并写明"真机跑通与否，看 `I:\AI\logs\usage.jsonl` 是否出现新的 `client=deepseek-harness/*`"。这一轮把客户端在真机上跑起来，把这句话结掉了：账本里出现了三条 `client=deepseek-harness/0.2.1-rc.5`、`route=ark`、`status=200` 的记录。

## 一、结论

| 问题 | 实测答案 |
|---|---|
| OpenAgents 装的 dsh 能不能走本机 8400 | 能。`dsh 0.2.1-rc.5` 实跑一问一答，200，走 `route=ark` |
| 要不要改客户端本体 | 不要。env 文件 + 它自己生成的私有 patch，一行二进制都没动 |
| 要不要点 UI 才能配 | 不要。客户端自带 HTTP 控制服务（本次用 `--control-port=8470`），`/agents/*` 全套路由可直接操作 |
| 和桌面版 Harness 冲不冲突 | 不冲突。rc.5 跑在每 agent 私有 `DSH_HOME` 里，桌面 rc.3（`~/.dsh`）照常在线 |
| 还差什么才算"能用" | 只差用户本人登录/配对一次工作空间。没有工作区时 agent 是 `local only`，能起但不能开会话 |

## 二、对象与现场

| 项 | 值 |
|---|---|
| 客户端 | `launcher-v1.1.19` Windows 便携版，121,067,072 B，SHA256 `ba744ba4…ee3d2` |
| 引导器解包目录 | `I:\WindowsCache\Temp\3MwxyPuAANRyE1wCide5nniNUBC\`（NSFX 自解压，每次换名） |
| 用户数据 | `C:\Users\35342\.openagents\` |
| 私有 Node | `~\.openagents\nodejs\node.exe`（v24.22.1，23.x 以下不收） |
| core | `@openagents-org/agent-launcher` v0.2.259 |
| dsh | `~\.openagents\runtimes\deepseek\node_modules\@deepseek-ai\dsh`，`0.2.1-rc.5` |
| 网关 | `I:\AI\tokenhub\hubrouter.py`，pid 5964，`GET /v1/models` 200 |

首启之所以"点了没反应"，不是 bug：它要先下 Node → 装 core → 拉 93.9 MB 的 workspace OTA，中途多个 CDN `net::ERR_FAILED`，主线程被阻塞 8s/30s/49s，splash 和主窗因此迟迟不出现。这些都缓存好之后，再启动约 70–80 秒窗口正常出现。判据：`startup.log` 里那三段下载收尾 + `windowOpen=true`。

另有一个当时被误判成"客户端问题"的真实原因：内存。commit 打到 15,332/15,803 MB、页面文件固定在 J: 8 GB 且 `AutomaticManagedPagefile=False` 时，任何新进程都会 `paging file is too small`，`node --version` 都起不来。杀掉占着 `computer_use` 通道的 `gac_runtime` runner 与本地 1.5B 的 `infer_server` 后 commit 降到 11,730 MB，窗口才出得来。**这不是客户端的坑，是本机的坑。**

## 三、控制服务：不点 UI 也能把 agent 配完

`resources/app.asar` 主进程里 `configuredControlPort()`：`--control-port=<N>` 或 `OPENAGENTS_CONTROL_PORT` 即可。token 每次启动重生成，写在 `~\.openagents\control.token`，鉴权 `Authorization: Bearer <token>`（也接受 `?token=`）。

本轮实际用到的路由：

| 方法 路径 | 用途 |
|---|---|
| `GET /status` | 版本、`windowOpen`、`coreReady`、daemonPid、node 连接态 |
| `GET /agents` | 实例列表 + `health`（installed / version / compatible / auth_mode / execution_mode） |
| `GET /catalog` | core 版本、27 种 agent 类型 |
| `GET /agents/env-fields?type=deepseek` | 该类型认哪几个变量（`DEEPSEEK_API_KEY / _BASE_URL / _MODEL / DSH_PERMISSION_MODE`） |
| `POST /install {type}` | 实跑 `npm install --prefix ~\.openagents\runtimes\<type> <pkg>` |
| `POST /agents/env {type, env}` | 写 type 级 env（等价于手写 `~\.openagents\env\<type>.env`） |
| `POST /agents/create {name, type}` | 建实例 |
| `POST /agents/start / agents/stop / agents/remove` | 起停删 |
| `GET /screenshot` | 主窗 PNG（比 GDI 抓屏稳，不受遮挡影响） |
| `GET /logs?file=startup\|daemon\|renderer&tail=N` | 三份日志 |

实做序列（全部返回 `success:true`）：`POST /install {type:deepseek}`（约 17 分钟，npm 走 `registry.npmmirror.com`）→ `POST /agents/env`（四项）→ `POST /agents/create {name:"deepseek-hub"}` → `POST /agents/start`。`daemon.log` 落 `deepseek-hub running (local only, no workspace connected)`。

当前 `GET /agents` 的实例状态：

```
name=deepseek-hub  type=deepseek  state=running  model=ark/doubao-seed-2-1-turbo-260628
health: installed=true version=0.2.1-rc.5 compatible=true
        auth_mode=api_key auth_status=ready execution_mode=direct message=Ready
env: DEEPSEEK_API_KEY=hub-local-8400
     DEEPSEEK_BASE_URL=http://127.0.0.1:8400/v1
     DEEPSEEK_MODEL=ark/doubao-seed-2-1-turbo-260628
     DSH_PERMISSION_MODE=workspace-write
```

## 四、rc.5 实测：三步，只信账本

私有 `DSH_HOME`（按 workspaceId+agentName 的 slug 命名）在"没连工作区"时**不会生成**，所以 `~\.openagents` 下找不到 `agents/`，也没有现成的 `cordis.patch.yml`。于是不猜格式，直接让客户端自己的代码生成：

1. **生成 patch** —— `require` 已装 core 的 `adapters/deepseek-runtime.js`，调 `buildPrivatePatch({gatewayBaseUrl:'http://127.0.0.1:8400/v1', model:'ark/…'})`，取 `.text`（返回的是对象，不取 `.text` 会写出 `[object Object]`）。产出 913 字节，`classifyDshEndpoint` 判 `openai`。内容与 `docs/150` §四预测一致：`user-questions` 关、`approval.policy=never`、`permission.presets` 三档、`llm-pi-ai.providers.openai-gateway`（`api: openai-completions`、`apiKeyEnv: DEEPSEEK_API_KEY`、`models: [ark/…]`）、`agent-default-model`。
2. **真跑** —— `node …@deepseek-ai/dsh/lib/bin.js headless --patch <patch> "…"`，环境四项照 env 文件给。`exit=0`，回答：`I'm powered by the ark/doubao-seed-2-1-turbo-260628 model, running under DeepSeek Harness.`
3. **对账本** —— `I:\AI\logs\usage.jsonl` 新增两条：

```
00:19:15  prompt=176   completion=7   latency=3590ms  client=deepseek-harness/0.2.1-rc.5  route=ark  status=200
00:19:16  prompt=6387  completion=33  latency=4206ms  client=deepseek-harness/0.2.1-rc.5  route=ark  status=200
```

同一时段桌面版 rc.3 也在账本里（`20:33:08 … rc.3 … 200`），两套并存互不影响，这就是"私有 DSH_HOME"这条设计的实证。

## 五、为什么 env 就够了

`deepseek` 适配器拿到 env 后自己走这条链：`DEEPSEEK_BASE_URL` → `classifyDshEndpoint()` 判 `openai` → `buildPrivatePatch()` 把 `llm-pi-ai` 的 provider 指向我们的网关 → 拉起 `dsh headless`/`tui`。**patch 是它每一次运行时重写的，我们不碰。**所以改造面就是一个文本文件，而 `POST /agents/env` 写的就是同一个文件——UI 里那份 Configure 表单和 API 是同一件事。

## 六、现状与边界

- **能起的部分**：客户端、core、dsh rc.5、实例 `deepseek-hub`、type 级 env、控制服务，全部就绪；`GET /workspaces` 为空。
- **没做、也不该由我做**：登录（Google/GitHub/Apple、邮箱、或"已有配对码"）。这是身份动作，且没有它就没有工作区 → agent 只能 `local only`，`POST /chat/send` 无对象可发。
- **网页端**：`workspace.openagents.org` 那一侧的 Yumi 跑在对方机器上，`127.0.0.1:8400` 对它无意义。网页端要用 8400，前提是同工作空间里连的是本机 agent。这条 `docs/150` §七已经写过，实测仍然成立。
- **裸模型 id**：`/v1/models` 聚合上游原始 id，UI 里若手填不带 `ark/` 前缀的裸 id，`match_route` 会落到 `default_route=local`。要用 `ark/doubao-seed-2-1-turbo-260628` 这种带前缀的。
- **`dsh.cmd` shim 的有无**：`health.binary` 报 `…\node_modules\.bin\dsh.cmd`，但 `daemon.log` 里 launcher 实际用的是包入口 `…\@deepseek-ai\dsh\lib\bin.js`。两者都通，别被 `.cmd` 的存在误导去重复装。
- **`computer_use` 通道**：本机 `cu` 调用偶发 `already_starting`，根因是一个残留的 `gac_runtime.runner` 进程（`python -m gac_runtime.runner <b64>`）挂着不退，杀掉即恢复。这一轮 UI 取证因此改用 `GET /screenshot`。
- **窗口不会自己抢焦点**：`POST /window {action:"show"}` 只保证窗口可见（`windowOpen=true`），不抢前台；被 QQ 等全屏窗压住时，主窗就"看不见但在"。上位办法是先 `hide` 再 `show`，仍不抢焦点时按一次 Alt+Tab。要确认它到底在哪，用 Win32 `EnumWindows + GetWindowRect` 读矩形，比截图快。
- **渲染层与屏幕层要分开看**：`GET /screenshot` 抓的是 renderer 的画面，被遮挡也照样是对的——这一轮界面状态就是靠它确认的（`此电脑 › 连接智能体`，`deepseek-hub` 在列、模型 `ark/doubao-seed-2-1-tur…`、认证 `API 密钥`、状态"未连接工作区"、左下角"1 个智能体运行中 v1.1.19"）。

## 七、落地物与复验

- `tools/openagents/verify_openagents_8400.ps1`（新增，纯 ASCII，PS 5.1）：探测 8400 → 用 core 自己生成 patch → `dsh headless` 问一句 → 打印回复与账本尾部三条 `deepseek-harness` 记录。实跑 `rc=0`。
- `tools/openagents/seed_openagents_8400.ps1`：第 56 行的兜底提示由不存在的 `hub.ps1 up` 改为实际存在的 `powershell -File I:\AI\tokenhub\start-ai.ps1`。
- `tools/openagents/README.md`：补控制服务一节与复验命令。

复验一条命令：

```
powershell -File daometa\tools\openagents\verify_openagents_8400.ps1
```

## 提交凭证

`1fabf2a`（本文件与 `tools/openagents/verify_openagents_8400.ps1`、README 控制服务一节、版本日志 1.66.26 同批入库）
