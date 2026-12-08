# OpenAgents 本地腿接 8400

把 OpenAgents Launcher 里的**本地 agent** 指向 daometa 的 8400 网关，不登任何账号、不花余额。

## 它为什么能改

OpenAgents 不是"自己说话"的客户端——它是编排层：把 Claude Code / Codex / OpenCode / **DeepSeek Harness** 这类 agent 装到本机，再把它们接到工作空间。所以模型端点不在壳里，在**每个 agent 自己的环境变量**里。而环境变量的落盘位置只有一个：

```
%USERPROFILE%\.openagents\env\<type>.env      # 一行一个 KEY=value，# 开头是注释
```

启动时 `agent-launcher/src/env.js` 读这个文件，按注册表的 `resolve_env` 规则把通用的 `LLM_*` 映射成各家 agent 认的名字，再交给子进程。

对 `type=deepseek`（就是 DeepSeek Harness，headless 跑在私有 `DSH_HOME` 里）还有一层：base URL 的路径**以版本段结尾**（`…/v1`）时被判为 OpenAI 兼容网关，适配器会自己写一份私有 `cordis.patch.yml`：

```yaml
- id: llm-pi-ai
  config:
    providers:
      openai-gateway:
        api: openai-completions
        baseURL: "http://127.0.0.1:8400/v1"
        apiKeyEnv: DEEPSEEK_API_KEY
        models:
          - id: "ark/doubao-seed-2-1-turbo-260628"

- id: agent-default-model
  config:
    provider: openai-gateway
    model: "ark/doubao-seed-2-1-turbo-260628"
```

也就是说：**不必动 Electron 壳**，写 env 文件就够。

## 用法

### 一条命令全修（推荐先跑这个）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File repair_all_openagents.ps1 -CleanToken
```

串五步：托管 Node 自愈 → 控制面（健康就不重启）→ 写 env → 只对未运行的 agent 发 start → 每 agent 独立探针并按其 client 标签核对账本，最后打 PASS/FAIL 表，退出码即结论。实测见 `docs/158`。

**别做的事**：不要手动"先 stop 再 start"。写 env 会让 daemon 自己 reload 重启 adapter，紧随其后的 stop 会把 adapter 按死（`state=stopped`，探针从此无人应答）。

**重启的姿势**：必须连 node daemon 一起杀，只杀 `OpenAgents*.exe` 会留下孤儿 daemon，两条 daemon 抢同一 dsh profile 会让 dsh 卡死（`exit 0xFFFFFFFF`）。`-Restart` 已经替你做了。

### 分步

| 脚本 | 什么时候用 |
|---|---|
| `fix_managed_node.ps1` | agent 报 `version_incompatible`、或 `~\.openagents\nodejs\node.exe` 不见了（客户端冒烟判死后重下失败） |
| `start_openagents_control.ps1` | 接口全报 `Unable to connect`：8470 默认不起，必须带 `--control-port`；已健康则只报告不重启 |
| `clean_dsh_platform_token.ps1` | 清 dsh `~\.dsh\.credentials.yaml` 里 `records:` 下的 `deepseek-account-platform/*`；`-Restore` 可回滚 |
| `probe_doubao_mcp.ps1` | 只读探测豆包客户端有没有 MCP/local-API 口子 |
| `repair_all_openagents.ps1` | 上面几件一起做 |

Windows（PowerShell）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File seed_openagents_8400.ps1
```

Linux / macOS 或想先看效果：

```bash
python3 apply_openagents_env.py --dry-run
python3 apply_openagents_env.py
```

换模型就换前缀（`ark/` `pro/` `ds/` `kimi/` `glm/` `local/`）：

```powershell
powershell ... -Model "pro/doubao-seed-2-1-pro-260915"
```

## 写进去的东西

| agent 类型 | 变量 |
|---|---|
| `deepseek`（DeepSeek Harness） | `DEEPSEEK_API_KEY` `DEEPSEEK_BASE_URL` `DEEPSEEK_MODEL` |
| `opencode` / `codex` | `LLM_API_KEY` `LLM_BASE_URL` `LLM_MODEL` + 各自 `OPENAI_*` / `*_MODEL` |

key 随便填（8400 不校验），脚本默认写 `hub-local-8400`。

脚本会**合并**而不是覆盖：文件里原有的其它键保留，同名键用新值；改动前留 `.bak-<时间戳>`。

## 五条要注意的

1. **模型 id 必须带路由前缀**。`ark/doubao-seed-2-1-turbo-260628` 才是方舟那条腿；写成裸 `doubao-seed-2-1-turbo-260628` 会落到网关默认路由 `local`，由本机 1.5B 回答。
2. **launcher 会自己装一份 dsh**（`npm i -g @deepseek-ai/dsh@0.2.1-rc.5`），跑在私有 `DSH_HOME` 里，跟桌面端 Harness（rc.3，`~/.dsh`）互不干扰；`~/.dsh/cordis.patch.yml` 对它无效，env 文件才是唯一开关。
3. **网页端（workspace.openagents.org）的云端 agent 改不了**：Yumi 之类跑在 OpenAgents 那边，`127.0.0.1:8400` 对它没有意义。网页端能用到 8400 的前提，是同一工作空间里连上的是**本机 agent**。
4. **网关要先起**：`powershell -File I:\AI\tokenhub\start-ai.ps1`（本机没有 `hub.ps1`）。`/v1/models` 已放行，launcher 的模型下拉能正常读。
5. **“连上了”有两个意思，别混**。`/status` 的 `node.connected` 才是**这台电脑加入了工作空间**；`/agents` 里 `health.auth_mode=api_key` + `auth_status=ready` 只表示**这具 agent 有 key 能说话**，跟账号登录、工作空间没有任何关系。而且电脑加入工作空间后 agent 也不会自动跟着进去——`/agents` 的 `network` 字段为空、daemon 日志写 `running (local only, no workspace connected)`，这时网页端发的消息没有任何人读。补一刀：`POST /agents/connect {"name","workspace"}`。


## 不点 UI 也能配：客户端自带控制服务

启动时加 `--control-port=8470`（或设 `OPENAGENTS_CONTROL_PORT`），主进程会开一个本地 HTTP 服务；token 每次启动重写，读 `%USERPROFILE%\.openagents\control.token`，鉴权 `Authorization: Bearer <token>`。

```powershell
$tok = (Get-Content "$env:USERPROFILE\.openagents\control.token" -Raw).Trim()
$h = @{ Authorization = "Bearer $tok" }
Invoke-RestMethod http://127.0.0.1:8470/status  -Headers $h
Invoke-RestMethod http://127.0.0.1:8470/agents  -Headers $h
```

可用路由：`GET /status /agents /catalog /logs?file=startup|daemon|renderer&tail=N /screenshot /workspaces /agents/env-fields?type= /chat/messages`；`POST /pair /window /install /agents/create /agents/env /agents/connect /agents/start /agents/stop /agents/remove /chat/send /quit`。UI 里那份 Configure 表单写的就是 `POST /agents/env` 背后的同一个 env 文件，两条路等价。

`POST /agents/env` 的 body：`{"type":"deepseek","env":{"DEEPSEEK_API_KEY":"hub-local-8400","DEEPSEEK_BASE_URL":"http://127.0.0.1:8400/v1","DEEPSEEK_MODEL":"ark/doubao-seed-2-1-turbo-260628","DSH_PERMISSION_MODE":"workspace-write"}}`。

**改已有 agent 的模型要用 name，不要用 type**（2026-12-08 实测）：`{"name":"deepseek-hub","env":{...}}` 才写进实例记录，`GET /agents` 的 `model` 字段 20 秒内跟着变；`{"type":"deepseek",...}` 只改 `~\.openagents\env\deepseek.env`（新建 agent 的默认值），已建 agent 不读它，重启也不会变。两种写法都会让 daemon reload 并把腿打成 `stopped`，写完要再 `POST /agents/start`。

模型名建议带 `arkany/` 前缀走透传路由，见 `tools/hub_router/README.md` 的 `arkany` 一节与 `docs/166`：`arkany/doubao-seed-2-0-lite-260428` 现在可用，`ark/doubao-seed-2-1-turbo-260628` 因额度暂停会回 `SetLimitExceeded`。

## 验证方法

一条命令复验（生成 patch → dsh headless 问一句 → 读账本）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File verify_openagents_8400.ps1
```

期望输出：`[ok] hub … -> 200`、`[gen] patch bytes=913 endpoint=openai`、`[dsh] exit=0`、一段回复，最后是 `usage.jsonl` 尾部带 `client=deepseek-harness/0.2.1-rc.5`、`route=ark`、`status=200` 的行。

或者看两处：

- `I:\AI\logs\usage.jsonl` 新条目里 `client` 出现 `deepseek-harness/`，`route=ark`；
- launcher 里该 agent 显示"已配置"（env 文件里有 key），发一句话能回。

本目录四个脚本的分工：`apply_openagents_env.py` 是跨平台参考实现（含幂等与保留未知键，云上实跑过），`seed_openagents_8400.ps1` 是同一逻辑的 Windows 版本，`verify_openagents_8400.ps1` 负责“这具 agent 打得到 8400”的复验，`check_openagents_workspace.ps1` 负责“网页端发消息这具 agent 真能回”的复验。真机验收记录见 `docs/151`、`docs/153`。

## 网页端闭环复验

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File check_openagents_workspace.ps1
```

四组断言：`/status` 已连工作空间 → agent 的 `network` 等于工作空间 slug（不等就先自己 `POST /agents/connect` 再判）→ 往工作空间发一条带随机 nonce 的探针并等 agent 用 `in_reply_to` 回它 → 账本新增行全部 `status=200` 且 **没有一行 `route=local`**。

为什么最后一条必须是断言：网关把裸模型名降级到本地 1.5B 时照样回 200，只看状态码会把“本机小模型接话”当成“云端模型答对了”。实测通过时输出：

```
[ok]   node connected: workspace=My Workspace slug=4bc6c133
[ok]   agent deepseek-hub joined workspace (network=4bc6c133, state=running)
[ok]   agent replied: "pong probe-055102-812" (sender=deepseek-hub)
[ok]   all new rows route in {ark}, status 200 (no silent local downgrade)
RESULT: PASS (4 groups: status, agent-joined, round-trip, ledger)
```


## 三个维护脚本（道元四条落地，见 docs/164）

| 脚本 | 用途 | 退出码 |
|---|---|---|
| `reapply_dsh_patch.ps1`（配 `dsh_overlay\openagents.patch.yml`） | 比对线上 patch 与仓库 overlay，漂移则备份后按 overlay 重写；幂等 | 0 已一致或已重写，2 找不到私有 home，3 overlay 缺失 |
| `heal_dsh.ps1` | 派发后无账本行即判挂死；`-Auto` 调复位脚本释放 | 0 健康/待判/闲置，2 无证据，3 判挂死（未 -Auto），4 复位失败 |
| `probe_agent_versions.ps1` | 直接问 `dsh.cmd` / `opencode.exe` 要版本，补控制面 `health.version=null` | 0 两个都答，5 有失败 |

`bench_agents.ps1` 跑前依次调 guard（等 install 收尾）→ heal（自动释放挂死）→ overlay（恢复 patch），三行都会打在报告头。

事故形状备忘：控制面从 shell 拉起的 portable 实例解包耗时 187 s～10 min，解包期间 8470 不监听且进程可能先退出；先看端口再决定是否重拉，别把它当"脚本坏了"。
## keep_control_up.ps1（控制面守护，见 docs/165）

| 参数 | 含义 |
|---|---|
| `-Port 8470` | 监控端口 |
| `-IntervalSec 30` | 轮询间隔 |
| `-MaxRelaunch 6` | 重拉预算，用完 exit 7 |
| `-Once` | 单次判定：监听 exit 0，端口掉但进程在 exit 6，已重拉也是 6 |

判据：端口不监听且 `OpenAgents*` 进程数为 0 才重拉；进程还在只是没监听就只等，避免叠开第二个栈。

## 27 类全量铺开（provision_all_agents.ps1 / install_catalog_agents.ps1）

`GET /catalog` 的 `catalog` 数组就是全部可装类型，实测 27 类；`supportedTypes` 与之一致。原先只有 deepseek / opencode 两个实例，客户端里自然只看得见两三个。

```powershell
# 干跑看映射，不写任何东西
powershell -File provision_all_agents.ps1
# 真下发：每类型写一份 <type>.env，再建一个 <type>-hub 实例
powershell -File provision_all_agents.ps1 -Apply
```

`-Apply` 只建实例、**不 start**：8 GB 内存塞不下 27 个进程，实例在客户端里列出来、按需再开。

端点映射按 catalog 的 `env_config` 自动挑：优先 `OPENAI_BASE_URL`，其次 `LLM_BASE_URL`，再其次任何非 `ANTHROPIC` 的 `*_BASE_URL` / `*API_BASE` / `*__HOST`；key 由选中字段把 `BASE_URL` 换成 `API_KEY` 得到，模型取第一个 `*MODEL`。实测 13 类有端点开关（可真正指向 8400），14 类只能走厂商登录：

| 能指向 8400 | 只能厂商登录 |
|---|---|
| openclaw / codex / opencode / hermes / kimi / aider / deepseek / mimo-code / mini-swe-agent / openworker / pi / qwen-code / codebuddy | claude / cursor / amp / antigravity / cline / codearts / commandcode / gemini / copilot / goose / kiro / nanoclaw / qoder / qoder-cn |

`install_catalog_agents.ps1` 只装 npm 全局包那 11 类（claude / openclaw / codex / kimi / cline / commandcode / copilot / gemini / pi / qwen-code / codebuddy），串行是故意的：并行 npm 会把 120 GB 系统盘打满、还抢本地模型的内存带宽。`POST /install` 的 body 是 `{"type":"..."}`（给 `name` 会 400 `missing 'type'`），返回 202，装完 `GET /catalog` 的 `installed` 里多一条。

## 建完必须绑定工作区（bind_agents_to_workspace.ps1）

`POST /agents/create` 建出来的是**本地孤岛**：`daemon.yaml` 里只有 `name/type/role`，没有 `network` / `node_id`。客户端「本地智能体」按 `network` 分组渲染，未绑定的实例不计数 —— 这就是「建了 27 条、界面只显示 2 条」的全部原因（详见 `docs/167`）。装 CLI 只改 `health.installed`，不改可见度。

```powershell
# 干跑，只打印会补哪些实例
powershell -File bind_agents_to_workspace.ps1
# 补 network + node_id，写前自动备份，写完自动核对 GET /agents
powershell -File bind_agents_to_workspace.ps1 -Apply
```

- 绑定值默认从已绑实例推断（`network` 取工作区 slug，`node_id` 取本机 node），也可 `-Network/-NodeId` 显式给。
- `daemon.yaml` 被守护进程监视，改完热加载，不用重启控制面（实测 5 秒内 `GET /agents` 分组变 27/27）。
- 绑定即入网：各类型轮询器会自动起来连工作区事件流（`Poll #1..3: 0 messages` 是正常日志）。它们只是轮询器，不是完整 CLI，实测 6 个 node 进程合计 258 MB。

判据：

> 客户端「本地智能体」条数 = `daemon.yaml` 中带 `network` 的实例数；
> 与 `POST /agents/create` 建了多少条、`/install` 装了多少个都无关。

## 探针风暴与批量续装（sweep_stale_probes.ps1 / install_remaining.ps1，见 docs/169）

控制面会对每个已注册类型做健康检查，跑 `<cli> status` 或 `--version`。某个 CLI 的 `status`
挂住不返回时，每轮轮询都留下一个不退出的 node，几十轮之后就是几十个进程把物理内存吃光。
实测一次清掉 48 个，提交量从 18.38 GB 回到 12.36 GB，8470 立即恢复响应。

```powershell
# 单次清扫：只杀"探针型"进程（命令行同时命中 .openagents\runtimes 与 status/--version）
powershell -File sweep_stale_probes.ps1 -MinAgeSec 60
# 循环清扫：安装期间挂着跑
powershell -File sweep_stale_probes.ps1 -MinAgeSec 60 -IntervalSec 20 -LoopSec 9000
```

判据：**`runtimes\*` 下 node 进程数持续上涨、命令行是 `status`/`--version` = 探针堆积**，
不是安装也不是 agent 在干活。`npm-cli.js` 与 postinstall 脚本命令行不含 ` status`，
清扫不会误伤正在进行的安装；daemon 本体与 `agent_infra` 后端 utility 永远不杀。

续装一批类型用包装脚本（队列写在脚本里），别在 `powershell.exe -File` 后面直接传 `-Types`：

```powershell
powershell -File install_remaining.ps1
```

原因：`-Types a b c` 会把后面的 token 吞进其它参数（报 `无法将值"aider"转换为类型 System.Int32`），
逗号串 `-Types a,b,c` 又整体变成一个 type（日志出现 `start pi,goose,aider,...` 单行）。
只有 PowerShell 会话内部传真数组才绑定正确。

npm 走国内镜像（`~\.npmrc` 里 `registry=https://registry.npmmirror.com`），
每类从 320~470 s 降到约 180 s；缓存仍在 `I:\UserData\35342\AppData\Local\npm-cache`。
