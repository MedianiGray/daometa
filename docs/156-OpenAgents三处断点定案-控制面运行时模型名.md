# 156 · OpenAgents 三条腿全部落到 8400 —— 控制面、运行时、模型名三处断点的定案

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

日期：2026-12-08
上一份相关文档：`155-三家壳的改造盘点…md`（盘点）、`153-OpenAgents网页端闭环…md`（网页端连接）

## 一、一句话结论

**OpenAgents 已经不是"改了一半"，而是改完了**：`deepseek-hub` 与 `opencode-hub` 两条 agent 都在跑，网页端发一句话、经本机 agent、打到 `127.0.0.1:8400`、由 8400 路由到云端模型，账本里两家的 `client` 标签分别落地：

| agent | 账本 `client` | 路由 | 结果 |
|---|---|---|---|
| `deepseek-hub`（DeepSeek Harness 0.2.1-rc.5） | `deepseek-harness/0.2.1-rc.5 (+https://github.com/deepseek-ai/deepseek-harness)` | `ark/200` | `pong via openagents` |
| `opencode-hub`（opencode-ai 1.19.6） | `opencode/1.19.6 ai-sdk/provider-utils/4.0.23 runtime/bun/1.4.4` | `ark/200` | `pong via openagents` |

去掉 dsh 那条老的 platform token 之后，这条链上**没有任何一处用到账号或余额**：`8400` 只认 `Bearer hub-local-8400` 占位，`8420` 记账，`ark` 走云端。三家壳里只有豆包客户端仍是零改造、无口子（见 155 §三）。

## 二、断在三处，不是一处

上一轮的现象是"8470 连不上 → 所有接口 `Unable to connect to the remote server`"。这次把它拆开看，是三个独立断点叠在一起，任何一个没解决都会表现成同一句报错，所以特别容易误判成"客户端坏了"。

### 断点一：客户端没有 Node 运行时

`~\.openagents\nodejs\node.exe` 在某次启动时被客户端自己的冒烟测试判死并删掉重下：

```
2026-12-08T01:50:57Z bundled node at C:\Users\35342\.openagents\nodejs\node.exe failed smoke test — wiping for re-download
2026-12-08T01:51:27Z candidate failed (cdn.npmmirror.com): net::ERR_FAILED
2026-12-08T01:52:01Z Node.js install FAILED: Bundled node.exe failed smoke test (--version did not exit cleanly).
```

重下失败后目录里只剩 `npm.cmd`、`node_modules`、`package.json`，**`node.exe` 不存在**。客户端于是退到 `process.execPath`，即 `I:\ProgramFiles\_Tools\nodejs\node.exe`（Node **22.12.0**）。而 dsh 的门槛是 22.19+/24，于是：

```
deepseek-hub preflight failed (version_incompatible):
DeepSeek Harness cannot run on Node 22.12.0 (I:\ProgramFiles\_Tools\nodejs\node.exe)
— it requires Node 22.19.0+ (22.x) or Node 24+; Node 23.x is not supported.
```

修法：手动下 `node-v24.22.1-win-x64.zip`（curl 走 npmmirror，37.7 MB），把 `node.exe` 连同 `npm/npx` 入口补回 `~\.openagents\nodejs`。适配器的候选顺序是 **托管版优先**（`_nodeCandidates()`：`~\.openagents\nodejs\node.exe` → `process.execPath`），补回后自动选中 24.22.1：

```
adapter [deepseek-hub]: Using DeepSeek Harness: …\@deepseek-ai\dsh\lib\bin.js (node: C:\Users\35342\.openagents\nodejs\node.exe)
adapter [deepseek-hub]: DeepSeek Harness 0.2.1-rc.5 resolved (node 24.22.1)
```

**不去动 `I:\ProgramFiles\_Tools\nodejs`**：那是别的脚本在用的共享 Node，升级到 24 会牵连无关工具；托管版补回来是最小改动，且正好落在产品自己的候选列表第一位。

### 断点二：控制面默认根本不起

`8470` 不是常驻端口。客户端里只有一处 `startControlServer(controlPort, …)`，而 `controlPort` 来自 `configuredControlPort()`：

```js
function configuredControlPort(argv = process.argv, env = process.env) {
  for (const arg of argv) { const m = /^--control-port=(\d+)$/.exec(arg); if (m) return Number(m[1]); }
  const fromEnv = env.OPENAGENTS_CONTROL_PORT;
  if (fromEnv !== void 0 && /^\d+$/.test(fromEnv)) return Number(fromEnv);
  return null;
}
// …
const controlPort = configuredControlPort();
if (controlPort !== null) { startControlServer(controlPort, {…}) }
```

没有 `--control-port` 也没有那个环境变量，返回值是 `null`，**服务压根不 start**。之前那段时间 8470 能用，是因为当时是用带参方式拉起来的；后来"正常双击"启动，就没有了。

两个坑：
- **环境变量方式对 portable 包无效**：NSFX 自解包用 ShellExecute 拉起内层进程，不继承父进程环境变量。实测 `$env:OPENAGENTS_CONTROL_PORT='8470'` 再启动 portable，300 秒仍无监听；改成启动参数 `--control-port=8470` 后 50 秒就起来。
- **控制面启动时会重写 `control.token`**：`fs.writeFileSync(tokenFile, token, {mode:384})` 就在 `startControlServer` 里。拿启动前读到的旧 token 去调，只会拿到 401/超时，表现和"端口没起"一模一样。所以**必须"先等端口、再重读 token"**——这一条是这次绕最久的坑。

修法固化进脚本：`tools/openagents/start_openagents_control.ps1`（带 `--control-port=8470` 拉起 → 轮询 300 秒 → 重读 token → 打印 `/agents`）。

### 断点三：opencode 的 `LLM_MODEL` 必须是 `provider/model`

`~\.openagents\env\opencode.env` 里原来写的是 hub 的路由 id `ark/doubao-seed-2-1-turbo-260628`。opencode 的 `-m` 参数要的是 `<provider>/<model>`，给路由 id 会直接被它判成"未知模型"退出，网页端只显示：

```
⚠️ **OpenCode couldn't run** — OpenCode exited unexpectedly.
```

修法：`POST /agents/env {name:"opencode-hub", env:{LLM_MODEL:"hub8400/ark-turbo"}}`，配合 `~\.config\opencode\opencode.json` 里定义的 `hub8400` provider（`@ai-sdk/openai-compatible`、`baseURL=http://127.0.0.1:8400/v1`、`apiKey=hub-local-8400`）。重启后 daemon 日志露出真正执行的命令：

```
adapter [opencode-hub]: CLI: …\opencode.exe run --format json --thinking --dangerously-skip-permissions --dir …\workspaces\opencode-hub --model hub8400/ark-turbo
adapter [opencode-hub]: OpenCode session for channel main: ses_dac6f28acffe2GNNAYyeM0TRO5
```

## 三、复验证据（2026-12-08 10:50–10:55）

**`GET /agents`**

```
deepseek-hub  state=running model=ark/doubao-seed-2-1-turbo-260628
  health: version=0.2.1-rc.5 compatible=true ready=true auth_mode=api_key auth_status=ready execution_mode=direct
opencode-hub  state=running model=hub8400/ark-turbo
  health: version=1.19.6 compatible=true min_version=1.17.0 ready=true auth_mode=api_key auth_status=ready execution_mode=direct
```

**工作区消息（`POST /chat/send` → agent 回话）**

```
02:50:50  reply one line: pong via openagents      ← 我们自己投的探针
02:50:51  reply one line: pong via openagents      ← 同上（第二条投给另一个 agent）
02:52:40  pong via openagents                      ← opencode-hub 回
02:54:15  pong via openagents                      ← deepseek-hub 回
```

**账本 `I:\AI\logs\usage.jsonl`（472 → 477 行）**

```
10:52:22  prompt 2213 / compl 6   client=opencode/1.19.6 … runtime/bun/1.4.4   route=ark/200
10:52:35  prompt 15893 / compl 5  client=opencode/1.19.6 … runtime/bun/1.4.4   route=ark/200
10:54:08  prompt 266 / compl 5    client=deepseek-harness/0.2.1-rc.5           route=ark/200
10:54:10  prompt 6482 / compl 106 client=deepseek-harness/0.2.1-rc.5           route=ark/200
10:54:13  prompt 17459 / compl 5  client=deepseek-harness/0.2.1-rc.5           route=ark/200
```

dsh 那次任务的 prompt 是 31,148 字节的 `dsh-task-*.md`（`--profile headless --patch <private>`，`mode=workspace-write`），17459 token 的请求说明整份任务描述确实灌进了 dsh 的上下文，而不是只发了个问句。

## 四、排障判据（以后遇到同类壳，按这个顺序看）

1. **账本有没有这个壳自己的 `client` 标签** —— 有，说明改造成了；没有，先别怀疑模型。
2. **进程在不在**：`OpenAgents.exe` 主进程 + `node.exe agent-connector.js` 是两套东西；主进程在、connector 不在，说明 daemon 挂了。
3. **端口在不在**：`Get-NetTCPConnection -State Listen | ? LocalPort -eq 8470`。主进程在但端口不在，先查是不是没带 `--control-port`。
4. **令牌新不新**：`control.token` 的 mtime 是否等于本次启动时间。旧 token 造成的 401 和"没起服务"在报错上无法区分。
5. **运行时版本**：`~\.openagents\nodejs\node.exe --version` 是否满足 agent 的 `min_version`；不满足会以 `version_incompatible` 而不是"启动失败"呈现。

一句话：**壳的失败是分层的（运行时 → 守护 → 控制面 → 令牌 → 模型名），但报错只有一句"连不上"。**

## 五、产物

| 文件 | 作用 |
|---|---|
| `tools/openagents/start_openagents_control.ps1` | 一键带参启动控制面、等就绪、重读 token、打印 `/agents` |
| `C:\Users\35342\.config\opencode\opencode.json` | `hub8400` provider（8400 + 两条模型，默认 `hub8400/ark-turbo`） |
| `~\.openagents\nodejs\node.exe` | 24.22.1，替换掉缺失的托管运行时 |
| `~\.openagents\env\opencode.env` | `LLM_MODEL=hub8400/ark-turbo`（经控制面 `/agents/env` 写入） |

## 六、仍未做

- 豆包客户端：仍无口子（`Preferences`/`Local State` 无 proxy 键、manifest 无 127.0.0.1、`Doubao.exe` 内无 `base_url`），要动只能 MITM/改 DLL/MCP 外围三选一，见 155 §三。
- `deepseek-hub` 的 `~\.dsh\.credentials.yaml` 里那条 platform token（issuer `https://platform.deepseek.com`）还没清；它不影响 8400 链路，是"暗门"性质的遗留。
- 客户端升级（bundle OTA 每晚拉一次）可能再触发一次 Node 冒烟失败；`start_openagents_control.ps1` 已经覆盖了带参启动，但 Node 缺失时仍需按 §二·断点一 补回。
