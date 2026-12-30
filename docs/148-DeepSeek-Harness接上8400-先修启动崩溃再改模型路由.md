# 148 · DeepSeek Harness 接上 8400：先修掉它一启动就崩的那面墙，再把模型路由全指向本地网关

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

- **日期**：2026-12-07
- **版本**：1.66.23
- **触发**：用户点出下一步——「接下来应该是这套自循环对 deepseekharness 和 openagent 的本地改造了，然后是 3+1 那个」。本文件只结 Harness 一半，OpenAgents 见 §八。
- **一句话结论**：`DeepSeek Harness 0.2.1-rc.3` 现在**不登 DeepSeek 账号、不花一分余额**，用 `hub8400` 这一条 provider 出字；实测 client 侧自报 `deepseek-harness/0.2.1-rc.3`，落账 `route=ark`、`status=200`、`stream=true`。

---

## 一、先修的是它自己崩：`.dsh` 目录不存在就起不来

`%APPDATA%\@deepseek-ai\dsh-desktop\logs` 里躺着两份同错崩溃日志（2026-11-24 14:01、14:02，宿主 pid 12048 / 18508）：

```
Error: ENOENT: no such file or directory, mkdir 'C:\Users\35342\.dsh\profiles\desktop'
    at DesktopProjectManager.withLock (...app.asar/lib/main.js:3600)
    at DesktopProjectManager.applyRelease (...app.asar/lib/main.js:3592)
```

即：桌面端启动时直接 `mkdirSync(<home>\profiles\desktop)`，**父目录 `.dsh` 不在就抛 ENOENT**，不自己建父目录。而 `~/.dsh` 从来没被创建过——Electron 的 userData（`%APPDATA%\@deepseek-ai\dsh-desktop`，2026-10-29 起）与 harness home 是两套目录，前者有、后者无，于是从 10 月 29 日第一次安装起，**每一次启动都死在同一个位置**。这也解释了为什么 `%APPDATA%\DeepSeek Harness`、`%LOCALAPPDATA%\DeepSeek Harness` 一律不存在：它根本没跑到建这些目录的阶段。

处置：预建 `C:\Users\35342\.dsh`。本轮三次拉起（首启、重启、再次重启）**零崩溃日志**，`.dsh` 下正常长出 `profiles\desktop`、`storages\workspace.json`、`.credentials.yaml`、`.anonymous-user-id`。这条修复写进了 `tools/harness/start_harness.cmd`（`if not exist ... mkdir`）与 `install_patch.ps1`，避免下一次换机器/换用户复现。

---

## 二、配置面：home patch 是唯一该动的地方

从 asar 里抽 `@deepseek-ai/dsh-app-boot` 的中文文档确认了叠加顺序：

```
组合包层（dsh-base → dsh-web-app） → profile 层（profiles/<name>/cordis.patch.yml） → home 层（~/.dsh/cordis.patch.yml）
```

- **home 层优先级最高**，同一份 patch 对 desktop / headless / tui 全生效，不用逐个 profile 改。
- patch 是**顶层 YAML 数组**，条目按 `id` 命中已有条目；`config` 是**整块替换**（要保留的字段必须重述），没命中的 id 只在 stderr 警告，不阻断启动。
- 空文件或纯注释文件会**启动失败**，要停用该层必须写 `[]`。

`dsh-base/cordis.patch.yml` 第 128–136 行的原文注释说明了机制：`llm-pi-ai` 是**休眠挂载**（"zero routes until a `llm-pi-ai:` settings section supplies provider profiles"）——不给 `providers` 就零路由、模型选择器里也不多出来；给了就当场注册。所以只要往这个 id 上补 `config.providers` 即可，不需要动组合包。

## 三、凭据：用 headers 塞占位 key，比 apiKeyEnv 少一层依赖

`dsh-llm-pi-ai` 的已知限制原文写着：OpenAI 兼容实现**强制**要求 API key 或 `Authorization` 头，无钥本地服务器必须由 `apiKeyEnv` 或 `headers` 里的 `Authorization` 提供占位凭据。两条路都试得起，选了后者：

- `apiKeyEnv` 要走 harness 凭据 seam + 进程环境（`.env` 层还禁设 `PATH`/`DSH_*`/`XDG_*` 一类变量），多一层状态；
- `headers` 直接写在 provider 上，配置自包含、可整体搬走；8400 侧本就不校验 Authorization，占位值无意义。
- 代价记录在案：`headers` 里的凭据 redactor 看不到（官方文档明说），将来若真要接有鉴权的端点，仍应改回 `apiKeyEnv`。

## 四、模型 id 的真相：第一段是路由前缀，后半段只是标签

`hubrouter.py::match_route` 的规则是「最长前缀匹配 → 剥离前缀」，随后 `body["model"] = route.get("model") or upstream_model`：**路由自带固定模型时，前缀后面的东西会被覆盖**。所以 Harness 里写 `pro/doubao-seed-2-1-pro-260915` 与写 `pro/x` 打到的是同一条腿，后缀只对选择器里显示有意义。

六条入册（实测全 200，`x-hub-route` 依次为 ark / arkpro / kimi / glm）：

| Harness 里的 id | 实际腿 | 用途 |
|---|---|---|
| `ark/doubao-seed-2-1-turbo-260628` | `ark`（方舟免费额度池） | **默认**，快、几乎不排队 |
| `pro/doubao-seed-2-1-pro-260915` | `arkpro` | 难题、长上下文 |
| `ds/deepseek-v4-pro` | `ds`（现挂方舟 v4-pro） | 换口味；充值后 `ds` 自动回切原生 |
| `kimi/kimi-k3` | `kimi` | 中文长文 |
| `glm/glm-4-flash` | `glm` | 免费、0.7 s 级，适合跑批量 |
| `local/qwen2.5-1.5b-instruct-q4_k_m` | `local`（8420，ctx 2048） | 断网兜底；**无工具能力** |

## 五、默认模型：改 `agent-default-model` 一处，三个 profile 通吃

`dsh-base` 里这条是 `config: { provider: deepseek-official, model: deepseek-flash }`。home patch 同 id 覆盖成 `provider: hub8400 / model: ark/doubao-seed-2-1-turbo-260628`，desktop、headless、tui 全部默认走 8400，不必在 UI 里手点。

## 六、验证：从 CLI 打通的一条可复现链路

asar 里带了一个此前没注意的入口——`resources\runtime\cli\bin\dsh.cmd`，它其实是 `ELECTRON_RUN_AS_NODE=1 <exe> app.asar\dsh\node_modules\@deepseek-ai\dsh-desktop-host\lib\cli.js`。由此得到三条命令：

```
dsh --profile headless --dump-config        # 打印合成后的条目树（含 home patch 层）
dsh --help                                  # 顶层帮助（--patch / --dump-config-schema …）
dsh --profile headless "只回两个字：在的"     # 答完即退，答案走 stdout
```

注：`--profile desktop --dump-config` 会被拒——`error: profile "desktop" is managed exclusively by the Electron application`。验 Home patch 用 headless 即可，两者共用同一个 home 层。

实测三段：

1. `--dump-config` 的输出里，`llm-pi-ai` 条目下已带 `providers.hub8400`（六模型齐全、`baseURL: http://127.0.0.1:8400/v1`、`headers.Authorization`），`agent-default-model` 已是 `hub8400`——**说明 home 层确实合成进去了**。
2. `dsh --profile headless "只回两个字：在的"` → stdout `在的`，退出码 0。
3. `I:\AI\logs\usage.jsonl` 每次新增两条，字段如下（两次复跑一致）：

```json
{"ts":"2026-12-07T20:28:29","model":"ark/doubao-seed-2-1-turbo-260628","prompt_tokens":175,"completion_tokens":4,
 "total_tokens":179,"latency_ms":1915,"stream":true,
 "client":"deepseek-harness/0.2.1-rc.3 (+https://github.com/deepseek-ai/deepseek-harness)","route":"ark","status":200}
{"ts":"2026-12-07T20:28:31","model":"ark/doubao-seed-2-1-turbo-260628","prompt_tokens":6405,"completion_tokens":2, …}
```

两条的性质不同，都有信息量：前者 175 pt 是会话标题那条小请求；后者 **6405 pt** 是完整 system prompt + 全套工具定义——说明 Harness 的 agent 主循环（含 function calling 的 `tools` 字段）是**原样透传**到上游的，8400 没有裁字段。这同时证明了 `hubrouter.py` 只重绑 `model`、其余 body 整体转发这条设计，正是为这种客户端准备的。

## 七、还没解决 / 不该由我决定的

- **桌面端要人点一下**：本轮末次拉起后 welcome 窗口已在会话 2（物理屏），但窗口标题句柄一直为空、截图里被一个空的 `cmd.exe` 挡着；UI 里的模型分组要不要留六条、默认选谁，等用户看完再定。headless 一侧已经证明配置是对的。
- **工具能力与腿的匹配**：`local/` 那条 1.5B 只适合出字兜底，agent 要调工具必须留在云端腿；不要把默认模型设成 `local/`。
- **`~/.dsh\.credentials.yaml`** 里目前只有 `client-connection/browser-session` 一条（桌面端自己写的浏览器会话凭据），**没有 DeepSeek 账号凭据**——即"跳过官方登录"这条路已经实证可行。
- **窗口/进程**：本轮结束后 Harness 仍在运行（5 个进程），如需彻底退出用任务管理器或 `Stop-Process -Name 'DeepSeek Harness'`。

## 八、OpenAgents：本机没装，只有残留

排查结论（逐条可核）：

- `%LOCALAPPDATA%\Programs` 只有 `Common`、`Python`；无 OpenAgents 目录；
- 开始菜单与桌面 `.lnk` 里没有匹配项；
- `HKLM/HKCU` 三处 Uninstall 里与 agent 相关的只有 `CodeArts Agent 26.11.400`；
- `%LOCALAPPDATA%\openagents-updater` 只有 `current.blockmap`（301,848 B），无二进制；
- 下载目录（C: 与 I:）没有它的安装包。

留下的只有 `%APPDATA%\OpenAgents`（Chromium 用户数据：`Cache`/`GPUCache`/`Partitions\workspace`/`Local Storage` 等，时间戳 2026-10-29 与 11-24）以及 `settings.json`（仅 UI 偏好：`language: zh`、`themeMode: light`、`accent: oa`、`skin: openagents`、`lastSeenRelease: 1.1.8`）、`account.json`（云端 workspace 的 JWT：`iss: openagents-workspace`、`sub: oaweb:69422fd2…`，`exp: 1795804779`）。另有两个空目录 `C:\Users\35342\.openagents`、`I:\UserData\35342\DevCache\.openagents`。

判断：这**不是一个还装着的本地程序**，无法像 Harness 那样改 `cordis.patch.yml` 指 8400；而且 `iss: openagents-workspace` 说明它的 agent 跑在对方云端 workspace，客户端只是壳。要往下走，前提是先定"改造"的对象是哪一个——重新装它家的桌面端（拿安装包），还是改用可自托管的那一支。这一条不含资金也不含身份，但**缺对象**，不能凭猜动手。

## 九、产物

- `C:\Users\35342\.dsh\cordis.patch.yml`（2430 B，home patch：`agent-default-model` + `llm-pi-ai.providers.hub8400` 六模型；旧版留 `.bak-<时间戳>`）
- `daometa\tools\harness\cordis.patch.yml`（同一份的仓库正本，带"为什么这么写"的注释）
- `daometa\tools\harness\install_patch.ps1`（ASCII；建 `.dsh`、备份旧 patch、落新 patch、顺手探 8400 是否在听）
- `daometa\tools\harness\start_harness.cmd`（ASCII+CRLF；先建 `.dsh` 再启 exe，附 8400 未起时的提示）
- 同批入库的还有上一轮遗留：`tools\resilience\{memsched.py, run_memsched.cmd, elev_once.cmd, elev_system.ps1, run_purge.cmd}` 与 `I:\AI\tokenhub\` 实跑版逐字节一致
- 日志证据：`%APPDATA%\@deepseek-ai\dsh-desktop\logs\crash-2026-11-24T06-0{1,2}-*Z-host.log`（崩溃原件）、`I:\AI\logs\usage.jsonl`（tail 两条即本轮 Harness 的落账）
- **提交凭证**：`926c912`
