# 166 · 全量模型清单与 arkany 透传：50 个模型里 14 个能出字，豆包没全线阵亡

**日期**：2026-12-08 · **版本**：1.66.42 · **触发**："27 个模型你就拉了两个，全部拉一下"

## 一、之前为什么只看见两条

`hubrouter._models()` 探上游用 `/v1/models`（OpenAI 惯例）。方舟的清单端点是 **`/api/v3/models`**，探 `/v1/models` 必然 404，异常被 `except: continue` 吃掉。结果：

- 清单里只剩 `hub.json` 手写的十来条路由；
- 账号里另外二十几个模型"看得见但发不出去"；
- 我上一轮只实测了 turbo 与 lite 两条，据此下了"豆包全线 429"的结论 —— **样本太小，结论错了**。

## 二、全部拉一遍的结果（26 个 chat 模型）

直连 `POST /api/v3/chat/completions`，`max_tokens=1`，`thinking=disabled`，绕开网关（网关有降级链，会把 429 洗成 200）。结果 14 个 200 / 12 个不通：

| 结果 | 数量 | 模型 |
|---|---|---|
| 200 | 14 | deepseek-v4-1-flash-260910 / -261017 / -economy-261017、deepseek-v4-flash-ga-260731、deepseek-v4-pro-ga-260813、doubao-seed-2-0-lite-260428、doubao-seed-2-0-mini-260428、doubao-seed-character-251128、doubao-seed-character-260628、doubao-seed-evolving、glm-5-2-260617、glm-5-3-flash-260828、glm-5-4-261123、kimi-k3-1-pro-261024 |
| 429 `SetLimitExceeded` | 4 | doubao-seed-2-1-turbo-260628、doubao-seed-2-1-pro-260628、doubao-seed-2-1-pro-260915、doubao-seed-2-1-lite-260915 |
| 404 `InvalidEndpointOrModel.NotFound` | 8 | doubao-seed-2-0-pro-260215、doubao-smart-router-250928、glm-4-5-air-20250728、qwen2-5-72b-20240919、qwen3-0-6b / 8b / 14b / 32b-20250429 |

**两条必须更正旧结论**：

1. **429 只压在豆包 2.1 这一代（四款）**，2.0 的 lite / mini 仍是 200，豆包没"全线阵亡"。`docs/165` §一 那句"全部豆包档 `SetLimitExceeded`"作废。
2. **404 不等于没开通**：模型在目录里、在这把 key 上打不通，报 `NotFound`。这类名字以前会被降级链换成 deepseek 回 200，客户端以为在跟 qwen 说话 —— 假成功。

## 三、改了什么（三层，各管一件事）

### 1. 清单层：`sync_ark_models.py`（新增，`I:\AI\tokenhub\`）

打 `/api/v3/models`，落盘 `I:\AI\config\models.json`：账号 50 个模型，标记 `chat` / `domain` / `ctx` / `thinking_types`。没有猜，字段原样透传。

### 2. 实测层：`probe_ark_models.py`（新增）

逐模型真打（4 并发），结果写 `I:\AI\logs\ark_model_probe.{json,md}`，并**回写 `probe.ok/status/error_code` 到 models.json**。这一步是"目录"与"菜单"分开的关键：目录是账号有什么，菜单是现在真能出字的。

### 3. 路由层：`arkany/` 透传路由（`hubrouter.py` + `hub.json`）

- `hub.json` 加一条 `arkany`：**不设 `model`**，前缀后的名字原样发给方舟。`match_route` 本来就返回剥离前缀的上游名，`body["model"] = route.get("model") or upstream_model` 直接吃住，不用为 26 个模型各写一条配置。
- `_models()` 对方舟那段改为读 models.json，按 `probe.ok` 出菜单（现 14 条），不再对 `/v1/models` 白探。
- 白名单校验：不在目录 → `400 unknown_model`；在目录但实测打不通 → `409 model_unavailable`，带上 `upstream_status` / `upstream_code` / `verified_at`。**两种情况都不降级** —— `arkany` 的语义是"我点名要这个模型"，降级等于换脑子还回 200。
- thinking：按 models.json 里的 `thinking_types` 逐模型决定，清单写了支持 `disabled` 才发这个字段。实测 2-0-lite 从 23 个思考 token 降到 0。

## 四、实测（网关侧，四条路径）

| 请求 | HTTP | route | x-hub-model | 说明 |
|---|---|---|---|---|
| `arkany/doubao-seed-2-0-lite-260428` | 200 | arkany | doubao-seed-2-0-lite-260428 | 无降级，ct=1 rt=0 |
| `arkany/glm-5-4-261123` | 200 | arkany | glm-5-4-261123 | 无降级 |
| `arkany/deepseek-v4-pro-ga-260813` | 200 | arkany | deepseek-v4-pro-ga-260813 | 无降级 |
| `arkany/doubao-seed-2-1-turbo-260628` | 409 | — | — | `model_unavailable` + `upstream_status:429` + `SetLimitExceeded` |
| `arkany/qwen3-14b-20250429` | 409 | — | — | `model_unavailable` + `upstream_status:404` |
| `arkany/doubao-seed-2-1-turbox` | 400 | — | — | `unknown_model` |

`/v1/models` 现在 49 条，其中 `arkany/*` 14 条（只列真能出字的）。

## 五、客户端默认模型跟着换

三处全部从"已被额度暂停的 turbo"改到"活着的 2.0-lite"，各留一条 deepseek-pro / glm 备选：

| 位置 | 值 |
|---|---|
| `~\.openagents\env\deepseek.env` | `DEEPSEEK_MODEL=arkany/doubao-seed-2-0-lite-260428` |
| `~\.config\opencode\opencode.json` | `model: hub8400/doubao-2-0-lite`（另有 deepseek-v4-pro / glm-5-4 / local-qwen） |
| `tools\openagents\dsh_overlay\openagents.patch.yml` | models 三条 + default `arkany/doubao-seed-2-0-lite-260428` |

**为什么不是把 `ark` 路由的 model 改成 2.1-pro**：那会让 `ark/doubao-seed-2-1-turbo` 这个名字静默换成别的模型回答 —— 正是上面要消灭的假成功。路由名与模型名必须一一对应。

### 顺带修正一条旧认识：改 env 文件不等于改已建 agent

`docs/150` 的判据是"写 `~\.openagents\env\<type>.env` 就能接上 8400"。这一轮实测发现：**agent 建好之后，type 级 env 不再生效**。写了 type 级 env（`POST /agents/env {type:...}`）、重启两腿，`GET /agents` 里 `model` 仍是旧的 `ark/doubao-seed-2-1-turbo-260628`；改用 `POST /agents/env {name:"deepseek-hub", env:{...}}` 按实例写，20 秒后 `model` 才变成 `arkany/doubao-seed-2-0-lite-260428`。

所以改模型要走两条：
- 实例级：`POST /agents/env {name, env}`（**真正生效的那条**，`docs/150` 只管新建时）；
- 文件级：`~\.openagents\env\<type>.env`（新建 agent 时的默认值，现有 agent 不看它）。

另外，`POST /agents/env` 写完会让 daemon 自己 reload 并把两条腿打成 `stopped`，需要在 reload 之后再 `POST /agents/start`，否则会误以为"改了没效果"（`docs/158` 记过同一形状）。

## 六、端到端复跑（两腿都绿）

`bench_agents.ps1 -Prompts p1 -Repeat 1 -SkipGuard`：

| agent | ok | fail_kind | wall | chars | ledger rows | ptok(max) | route | status | model |
|---|---|---|---|---|---|---|---|---|---|
| deepseek-hub | True | ok | 250.4 s | 98 | 3 | 19820 | arkany | 200 | arkany/doubao-seed-2-0-lite-260428 |
| opencode-hub | True | ok | 46.9 s | 93 | 1 | 32388 | arkany | 200 | arkany/doubao-seed-2-0-lite-260428 |

账本时间戳把"慢在哪"又量了一遍：dsh 那三次上游调用落在 `18:56:09 → 18:56:13`（单次 2.8–3.8 s，合计约 9.4 s），而墙钟从 18:51 就开始走 —— **约 241 s 在适配器，不在模型**，与 `docs/165` 同一结论，现在有了同一轮内的直接对照（同一模型、同一 patch）。opencode 腿 1 次调用 3.6 s、墙钟 46.9 s，约 43 s 在壳上。

线上 patch 事后已由适配器自己按新 env 重写（`mtime 18:52:19`，`model: "arkany/doubao-seed-2-0-lite-260428"`），`reapply_dsh_patch.ps1 -DryRun` 判 **matches overlay** —— 说明 overlay 现在与适配器自己的产出同形，不会来回漂。

## 七、仍未解决


1. 豆包 2.1 四款仍是 `SetLimitExceeded`，恢复要你去方舟控制台调「安全体验模式」，我不动。
2. 8 个 404 模型（qwen 全系、glm-4-5-air、2.0-pro、smart-router）在目录里但打不通，是否需要在控制台单独开通，属账号侧操作。
3. `doubao-seed-translation-250915`、`doubao-smart-router-250928` 走的是非 chat 端点，本轮没纳入 chat 菜单。
4. 适配器 ~200 s 延迟与 `docs/165` 一致，未定位。
