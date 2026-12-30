# 155 · 三家壳的改造盘点：豆包客户端、DeepSeek Harness、OpenAgents

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

> 用户判断"改造不足"，这个判断对，但要分开说：三家的差距不是进度差，是**可改的层级不同**。一家连配置面都没有，一家已经改完并在跑，一家只有壳改了一半。
> 全部结论有据：配置文件原文、控制面 `/catalog` 返回、账本 `client` 字段。不猜。

---

## 一、一句话结论

| 壳 | 改造层级 | 完成度 | 一句话 |
|---|---|---|---|
| **DeepSeek Harness** | 配置面（home patch） | **改完，在用** | `cordis.patch.yml` 把 provider 指到 8400，6 条模型可选，账本有 25 行它自己的打点 |
| **OpenAgents** | 环境变量面（env 文件） | **壳改了一半** | 只接了 1 种 agent（deepseek=dsh），目录里 27 种里 26 种没接；自身不产生模型调用 |
| **豆包客户端** | —— | **零改造，且最难** | 没有 base url 配置面，接口走自家 protobuf 网关，要改只能代理拦截或动 322 MB 主 DLL |

---

## 二、DeepSeek Harness：唯一真正"手在壳内、脑在 8400"的

### 2.1 配置面（已落地）

`C:\Users\35342\.dsh\cordis.patch.yml`（2,430 B，叠加在 home 层，优先级最高）：

```yaml
- id: agent-default-model
  config:
    provider: hub8400
    model: ark/doubao-seed-2-1-turbo-260628

- id: llm-pi-ai
  config:
    providers:
      hub8400:
        api: openai-completions
        baseURL: http://127.0.0.1:8400/v1
        headers:
          Authorization: Bearer hub-local-8400
        models: [ark/…, pro/…, ds/deepseek-v4-pro, kimi/kimi-k3, glm/glm-4-flash, local/qwen2.5-1.5B]
```

设计要点（写在文件头注释里）：`llm-pi-ai` 在 dsh-base 里是**休眠挂载**，不给 `providers` 就零路由；pi-ai 的 OpenAI 兼容实现强制要 API key/Authorization，所以用 provider 级 `headers` 塞占位凭据——比 `apiKeyEnv` 少一层环境变量依赖，配置自包含。模型 id 的第一段是 hub 路由前缀，实际打哪条腿以 `x-hub-route` 为准。

### 2.2 调用面（账本有据）

| client 字段 | 次数 | 路由 |
|---|---|---|
| `deepseek-harness/0.2.1-rc.5 (+github…)` | 17 | ark |
| `deepseek-harness/0.2.2-rc.5 … dsh-profile/headless` | 8 | ark |
| `deepseek-harness/0.2.1-rc.3 (+github…)` | 4 | — |

（近 300 行账本统计。）也就是它确实在拿 8400 当大脑，不是"配了没跑"。

### 2.3 缺口

- `.credentials.yaml` 里还留着 `deepseek-account-platform/default` 的 platform token（issuer `https://platform.deepseek.com`）。只要 baseURL 不动它就不生效，但**留着就是一条官方腿的暗门**，应该要么清掉、要么标注"仅原生腿用"。
- 只验过两种形态：`desktop`（人手动用）与 OpenAgents 里跑的 `headless`。`tui` profile 没实测。
- `ds` 原生腿等充值，切回去是一条命令的事。

---

## 三、OpenAgents：壳本身不产生模型调用，接线只做了 1/27

### 3.1 catalog 实测（`GET /catalog`，27 种）

| agent | installed | comingSoon |
|---|---|---|
| **deepseek** | **True** | False |
| aider | True | **True**（装了指纹但UI不放开） |
| copilot | True | False |
| opencode / codex / claude / cursor / gemini / kimi / cline / goose / qoder / qwen-code / mimo-code / codebuddy / hermes / openclaw / antigravity / codearts / commandcode / kiro / amp / pi / nanoclaw / openworker / mini-swe-agent / qoder-cn | False | 多数 False |

**27 种里只有 `deepseek` 真正注册成了工作区 agent**，`GET /agents` 只回一条 `deepseek-hub`（type=deepseek, state=running, network=4bc6c133, model=ark/doubao-seed-2-1-turbo）。

### 3.2 env 三件套的实际状态

```
~\.openagents\env\deepseek.env   → 生效（DEEPSEEK_BASE_URL=http://127.0.0.1:8400/v1）
~\.openagents\env\opencode.env   → 空壳（opencode 未安装，Get-Command 查无此命令）
~\.openagents\env\codex.env      → 空壳（codex 未安装）
```

写 env 是正确的姿势（OpenAgents 的 agent 配置就是 env 契约），但**没装 agent = 没接线**。

### 3.3 最关键的一条：OpenAgents 不产生自己的模型调用

近 300 行账本里 client 字段只有 `deepseek-harness/*`，**没有任何"openagents"标签**。因为它的 agent 本体就是 dsh——OpenAgents 是桌面壳 + 工作区/事件流的中转，模型请求由 dsh 发出。所以：

- "OpenAgents 接通 8400" = "它拉起的 dsh 接通 8400"，两者共用同一份 env。
- 它真正的价值不在模型，而在**网页端 ↔ 本机**这条通道（已验证 PASS，`check_openagents_workspace.ps1` 四组断言）。

### 3.4 缺口清单

1. `opencode` / `codex` 没装 → 两条 env 是死的。装哪个取决于要不要第二条本地 agent 腿（OpenAgents 里同时跑 dsh + opencode 才能验证"一个工作区多 agent"）。
2. `aider` 已装但 `comingSoon=true`，UI 不放开 —— 想用只能等官方或走控制面 API 硬接，属官方未开放。
3. `copilot installed=true` 但没注册成 agent，同理是"装着没接"。
4. 客户端「远程连接」弹窗（远程桌面壳功能）没做，不影响聊天闭环。

---

## 四、豆包客户端：零改造，而且不是"没来得及"，是"没有这个面"

### 4.1 它没有可写 base url 的地方（三条证据）

1. **Preferences 键表里没有代理/接口相关项**：`C:\Users\35342\AppData\Local\Doubao\User Data\Default\Preferences` 的顶层键是 `account_tracker_service / autofill / bookmark / extensions / gaia_cookie / password_manager / saman / signin / sync …`，**没有 `proxy`**；`Local State` 里也没有 `proxy`（只有 `os_crypt`、`profile_network_context_service`）。
2. **可信域名单里只有官方域**：`app\manifest.json` 内嵌的 trusted origins 是 `cici.com / doubao.com / ciciai.com / dola.com / doubao.com` 及其子域，**没有任何 `127.0.0.1` 或本地回环条目**。
3. **二进制里没有改造入口字符串**：`Doubao.exe` 内 `proxy-server`、`no-proxy-server`、`base_url`、`mcpServers`、`OPENAI` 出现次数**全部为 0**（主逻辑在 322 MB 的 `Doubao.dll` 里，本轮只扫了 exe）。

### 4.2 它走的是自家 protobuf 网关，不是 OpenAI 兼容

`app\pb.desc` 里的接口族是 `/v1/commands`、`/v1/office_ai_common`、`/v1/auth`、`/v1/cerberus`、`/v1/smart_memory`、`/v1/machine_translation` 等——飞书/办公那套 protobuf 契约。也就是说：**即使拦截到请求，也不是改个 JSON 字段就能转发的，要按 pb 描述符重编。**

### 4.3 所以三条改造路径的代价

| 路径 | 做法 | 代价 / 风险 |
|---|---|---|
| 系统代理 + MITM | mitmproxy 起本地代理，装根证书，改写 pb 请求指向 8400 | 需要证书信任；客户端可能校验证书链；pb 要按描述符重编；**改动全局代理会影响其他程序** |
| 动主 DLL | 改 `Doubao.dll` 里的接口域名常量 | 322 MB 签名二进制，一改就破坏签名与自动更新；属于"改官方壳"范畴 |
| MCP 层挂载 | 用它的 `mcp_helper` 挂一个本地 MCP server，间接把能力接到 8400 | 只解决"工具调用"，**不解决对话主链路的模型来源**——豆包对话仍走自家云端 |

结论一句：**豆包客户端在本机上不具备"手在壳内、脑在 8400"的改造面**；能做的是外围（MCP/插件/脚本），不是主链路。这一条不是"做得不够"，是"这个壳不给口子"。

---

## 五、三家横向对照（同一张尺子）

| 维度 | 豆包客户端 | DeepSeek Harness | OpenAgents |
|---|---|---|---|
| 壳形态 | 官方 Electron/Chromium 147 打包 | Node CLI + 桌面端 | 桌面壳 + 本机 daemon |
| 模型协议 | 自家 protobuf 网关 | OpenAI 兼容 HTTP | 不产生（由 agent 产生） |
| 有无 base url 配置面 | **无** | 有（home patch） | 有（agent env） |
| 改造成本 | 代理拦截 / 改 DLL（高） | 写 2430 B YAML（低） | 写 env + 装 agent（低） |
| 改造状态 | **零** | **完成，账本 25 行** | **1/27 agent，1 条能用** |
| 可用模型条数 | 不适用（不可换） | 6 条（ark/pro/ds/kimi/glm/local） | 取决于 agent，实际 = dsh 的 6 条 |
| 对外价值 | 对话体验、官方能力 | 终端里干活 | 网页端 ↔ 本机通道（已验证） |
| 缺口 | 无改造面 | credentials 残留、tui 未测、ds 等充值 | opencode/codex 未装、aider/copilot 未接 |

---

## 六、下一步（按性价比排序）

1. **装 opencode，把 OpenAgents 接到 2/27**：env 已写好，只差 `npm i -g opencode` 一类安装；装上后 `/agents` 应能起第二个 agent，同一工作区两 agent 并行才算壳用起来。
2. **清 `.dsh\.credentials.yaml` 里的 platform token**（或加注释说明用途），断掉官方腿的暗门。
3. **dsh `tui` profile 实测一次**，补齐三形态（desktop/headless/tui）。
4. **豆包客户端不动主链路**，只考虑 MCP 层外围接入；要动代理层，先单独评估证书与 pb 重编成本，再决定。
5. `ds` 原生腿等充值后再切，不提前改。

---

## 七、产物与口径

- 本篇为盘点文档，不含新脚本；数据来自 `GET /catalog`、`GET /agents`、账本近 300 行、三份配置原文。
- 口径修正：此前把"OpenAgents 能改"讲得比实际乐观，实际是**壳能改、agent 只接了 1 种**。判断标准统一为一条：**账本里有没有这个壳自己的 client 标签**——有才算真接通。
