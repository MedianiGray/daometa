# 150 · OpenAgents 本地腿接 8400：它自己就包着 DeepSeek Harness，改 env 文件即可

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

> 2026-12-07。上一份 `docs/149` 判"没有可改对象、路线要绕"，那是只看了文档的结论。这一轮把客户端下下来拆开，结论反过来了：**OpenAgents Launcher 1.1.19 自带 27 个 agent 适配器，其中 `deepseek` 那个就是 DeepSeek Harness**；它对外只认一个开关——`~/.openagents/env/<type>.env`。**不改壳、不注入、不重打包**，写一个文本文件就把它接上 8400。

## 一、对象先落地

| 项 | 值 |
|---|---|
| 版本 | `launcher-v1.1.19`（GitHub `openagents-org/openagents`） |
| Windows 便携版 | `OpenAgents-1.1.19-win-x64-portable.exe`，121,067,072 B，SHA256 `ba744ba48a3e78aacdf064384fea62d7c59fc248217ac6500cdd3656493ee3d2` |
| Linux 包 | `OpenAgents-1.1.19-linux-amd64.deb`，114,783,704 B（拆开用来看实现） |
| 其它资产 | `.exe`(NSIS) / `.msi` / `.dmg` / `.AppImage` / `latest*.yml` |
| 形态 | Electron；`resources/app.asar` + `app.asar.unpacked`（适配器源码是明文的，省了一层 asar 抽取） |

GitHub API 无 token 被限流（`API rate limit exceeded`），所以资产清单是从 `releases/expanded_assets/launcher-v1.1.19` 的 HTML 里取的，不依赖 API。

## 二、注册表：27 个 agent，两条命名线

`@openagents-org/agent-launcher/registry.json` 27 条，逐条有 `vendor / protocol / install / check_ready / env_config / resolve_env`。三条命名线要分清：

- **通用线**：`LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` —— 用户在 Configure 里填的是这三个。
- **解析线**：`resolve_env.rules` 把它们映射成各家认的名字。例：
  - `opencode` → `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENCODE_MODEL`
  - `claude` → `ANTHROPIC_API_KEY|AUTH_TOKEN` / `ANTHROPIC_BASE_URL` / `ANTHROPIC_MODEL`
  - `deepseek` → `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`
- **原生线**：agent 自己读的变量（`CODEX_API_KEY`、`XIAOMI_API_KEY`、`GOOGLE_GEMINI_BASE_URL` 等），在 `NATIVE_CREDENTIALS` 里单独列，避免系统级变量误伤 CLI 登录态。

同时看清一件上一轮推断错的事：**`deepseek` 适配器 = DeepSeek Harness，但装的是另一份 dsh**。

```
install: npm install -g @deepseek-ai/dsh@0.2.1-rc.5
```

桌面端我们改的是 rc.3（`I:\...\DeepSeek Harness`，home `~/.dsh`）；OpenAgents 装 rc.5 的 CLI，跑在**每个 agent 私有的 `DSH_HOME`** 里。两套互不影响，`~/.dsh/cordis.patch.yml` 对它无效——这是"为什么不能复用上一轮那份 patch"的根因。

## 三、开关只有一个：env 文件

`agent-launcher/src/env.js` 是全部逻辑，共 289 行，四个函数：

| 函数 | 行为 |
|---|---|
| `load(type)` | 读 `~/.openagents/env/<type>.env`，跳过空行与 `#`，按第一个 `=` 切 key/value |
| `save(type, env)` | **合并**写回，空值不落盘 |
| `resolve(type, saved, registry)` | 按 `resolve_env.rules` 映射；带 `if_base_url_contains` / `unless_base_url_contains` 条件；`ANTHROPIC_BASE_URL` 去尾 `/v1`（Anthropic SDK 自己会加，否则 `…/v1/v1/messages` 404） |
| `getEffective` | `saved + resolved`，即交给子进程的完整环境 |

`typeEnvFor()` 还有一层保护：agent 若自己带了 key（或走 CLI 登录），type 级的凭据与模型就**不注入**，避免 relay 配置覆盖掉单实例配置。这条对我们有利——我们只写 type 级，单实例留空即可。

## 四、为什么 `http://127.0.0.1:8400/v1` 会被当成"网关"

`deepseek-runtime.js:classifyDshEndpoint()`：

```js
const p = parsed.pathname.replace(/\/+$/, '').toLowerCase();
return /\/v\d+$/.test(p) ? 'openai' : 'anthropic';
```

- 空值、或 `api.deepseek.com` 的裸根 / `/v1` → `native`（走 DeepSeek 官方 Anthropic Messages 端点）；
- 路径以版本段结尾 → `openai`（OpenAI 兼容，走 chat completions）；
- 其它 → `anthropic`（按 Messages API 原样用）。

我们的 base 是 `…/v1`，判 `openai`。于是 `buildPrivatePatch()` 生成的私有 patch 里出现 §README 那段 `llm-pi-ai` + `agent-default-model`——**和我们上一轮手写的那份结构一致**，只是 provider 名不同（它叫 `openai-gateway`，`apiKeyEnv` 指向 `DEEPSEEK_API_KEY`）。这也解释了它的报错文案："多数 OpenAI 风格 relay 只服务 chat completions，dsh 的 DeepSeek provider 用 Messages API 打过去，一律 404。"

## 五、实跑验证（在云上，用客户端自己的代码，不是复刻）

三步，全部是 Node 直接 `require` 客户端里的 `env.js` / `deepseek-runtime.js`：

1. **写入 → 解析**（`EnvManager.save` + `getEffective`）
   `deepseek.env` 三行进去，`getEffective('deepseek')` 原样三项；`opencode.env` 写 `LLM_*` 三项，解析出 6 项，多出 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENCODE_MODEL`。

2. **patch 生成**（`buildPrivatePatch`，参数 `gatewayBaseUrl=http://127.0.0.1:8400/v1`）
   `mode=workspace-write`，尾部即 §README 那段 YAML，`api: openai-completions`、`models: [ark/doubao-seed-2-1-turbo-260628]`。

3. **自写文件被客户端读回**（`EnvManager.load` 指向脚本写出的目录）
   ```json
   {"DEEPSEEK_API_KEY":"hub-local-8400","DEEPSEEK_BASE_URL":"http://127.0.0.1:8400/v1","DEEPSEEK_MODEL":"ark/doubao-seed-2-1-turbo-260628"}
   ```
   即"我写的文件 = 它认的文件"，中间没有格式假设。

另外 `classifyDshEndpoint('http://127.0.0.1:8400/v1')` 实测返回 `openai`；`SUPPORTED_DSH_VERSION = 0.2.1-rc.5`。

## 六、落地物

- `tools/openagents/seed_openagents_8400.ps1`（Windows，纯 ASCII）：探测 8400 → 合并写 `deepseek/opencode/codex` 三个 env → 备份 → 回读打印。
- `tools/openagents/apply_openagents_env.py`（跨平台参考实现）：同上逻辑，**已实跑**，验证了保留未知键（`SOMETHING=keepme` 未丢）与幂等（二次运行值不变、只多一个 `.bak`）。
- `tools/openagents/README.md`：用法、变量表、四条注意事项。
- 安装包放在仓库外的 `openagents-client/`（121 MB / 115 MB，不进 Git）。

## 七、边界（照实例说，不扩大）

- **网页端改不了云端 agent**：`workspace.openagents.org` 的 Yumi 跑在对方侧，`127.0.0.1:8400` 对它无意义。网页端要用 8400，前提是同工作空间里连的是**本机 agent**。
- **配对/登录是身份操作**：装完 launcher 要登录一次工作空间拿配对码，这一步只能本人做。
- **未在本机实跑端到端**：云上没有 8400，也没有图形界面；本轮验证到"配置被正确解析、patch 被正确生成"为止。真机跑通与否，看 `I:\AI\logs\usage.jsonl` 是否出现新的 `client=deepseek-harness/*`。
- **网关侧无需改动**：`/v1/models` 本来就放行（`hubrouter.py:869`），模型清单由各上游聚合而来；前缀 id 由 `match_route` 处理。

## 八、上一份结论要改哪一句

`docs/149` §三的"本机没有可改的对象"**在当时的事实上仍然成立**（那时确实没装），但 §四"不能照 Harness 的路子改"是**错的**：能改，而且比 Harness 更省——Harness 要写 `cordis.patch.yml`，OpenAgents 只要写 env，patch 由它自己生成。判断错的根因是只读了官网文档（文档把 DeepSeek 只说成"可接入的服务商之一"），没拆包看适配器。教训归到判据里：**"能不能改"要看二进制，不看文档。**

## 提交凭证

`1c26498`（本文件与 `tools/openagents/` 三件、版本日志 1.66.25 同批入库）
