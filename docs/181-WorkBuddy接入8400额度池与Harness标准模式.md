# 181 · WorkBuddy 接入 8400 额度池 + Harness 标准模式落地

日期：2026-12-15（18:20–18:40）
状态：WorkBuddy 侧已写入配置并确认被客户端读取；Harness 侧改默认腿为云端 DeepSeek，标准模式可用。

## 一、结论（先看这三条）

1. **WorkBuddy 是"已经装好、只是没接模型"**。程序在 `I:\Users\35342\AppData\Local\Programs\WorkBuddy\versions\5.13.1`，主程序 `WorkBuddy.exe`，home 目录 `C:\Users\35342\.workbuddy`（1.79 GB、42k 文件），安装器 `C:\Users\35342\AppData\Local\@genieworkbuddy-desktop-updater\installer.exe` 只是留着的包，不是"没装"。
2. **额度池的载体是 8400，不是 WorkBuddy 自己**。8400（`I:\AI\tokenhub\hubrouter.py`）今天已重新拉起，`ledger` 记 `I:\AI\logs\usage.jsonl`，`daily_quota: 0`（不限额、只记账）。任何客户端把 OpenAI 兼容请求打到 `http://127.0.0.1:8400/v1`，就进同一本账、同一批免费额度。
3. **今天能用的免费腿只有 DeepSeek**。方舟 doubao 系（ark / arkpro / arklite）实测全部 429（免费额度打满），`arkds`（方舟同款 `deepseek-v4-pro-ga-260813`，1M 窗口）仍 200。因此 WorkBuddy 与 Harness 的默认腿都指向它。

## 二、WorkBuddy 接入（已落地）

### 2.1 落点
客户端读的是 `~/.workbuddy/models.json`（代码里 `getUserConfigPath()`：先认 `WORKBUDDY_CONFIG_DIR`，否则 `~/.workbuddy`）。原文件是 `[]`，已备份为 `models.json.bak-20261215`。

写入内容：

```json
{
  "models": [
    {
      "id": "ds/deepseek-v4-pro-ga-260813",
      "name": "Hub DeepSeek v4 Pro（8400 额度池）",
      "vendor": "hub8400",
      "url": "http://127.0.0.1:8400/v1/chat/completions",
      "apiKey": "hub-local-8400",
      "maxInputTokens": 1048576,
      "maxOutputTokens": 32768,
      "temperature": 1,
      "supportsToolCall": true,
      "supportsImages": false,
      "supportsReasoning": true,
      "onlyReasoning": false,
      "tags": ["custom", "hub8400"],
      "disabled": false
    }
  ]
}
```

### 2.2 字段依据（不是猜的）
- 字段集合来自 `app.asar` 内的校验函数 `isValidLocalCustomModel`：`id`（必填）、`name`/`vendor`/`url`/`apiKey`/`api`（字符串）、`maxInputTokens`/`maxOutputTokens`/`temperature`（数字）、`supportsToolCall`/`supportsImages`/`supportsReasoning`/`onlyReasoning`/`useCustomProtocol`（布尔）、`reasoning`（对象）。
- 必填只有 `id`、`url`、`apiKey`；且 `apiKey` 在**回环地址**（`127.0.0.1`/`localhost`）可省（`isLoopbackModelEndpoint`）。我们仍填了占位 `hub-local-8400`，因为 8400 不校验 Authorization，填了更稳。
- `url` 必须是**完整接口路径**（以 `/chat/completions` 结尾），这不是我们定的，是官方文档（CodeBuddy `models.json` 配置指南）与 DeepSeek 接入文档的同一口径。
- `id` 的第一段是 8400 的路由前缀（`ds/`），后半段是真实模型名。8400 命中路由后会用它自己的 `model` 覆盖后缀，所以 id 必须带前缀，否则回 `400 unknown_model`。

### 2.3 已被客户端读取（硬证据）
`C:\Users\35342\.workbuddy\logs\main.log`：

```
10:32:28.176 [CustomModelsProductProvider] … userConfigPath=C:\Users\35342\.workbuddy\models.json
10:32:28.176 "Loaded custom models config from user: C:\Users\35342\.workbuddy\models.json"
10:32:28.555 "[AgentModelResolver] product config input: 1 models, 21 agents"
```

即写入后不到 5 秒，客户端就把这条读进去了（当时客户端在跑会话，文件监听 `debounceSync` 直接触发）。

**有一处已修正**：首版多写了 `availableModels` 白名单，代码里 `applyAvailableModelsFilter()` 会拿它当过滤集合，可能把内置模型挡掉。已删掉，只留 `models` 数组。

### 2.4 怎么用（三步）
1. 确认 8400 在跑：浏览器或 `curl http://127.0.0.1:8400/v1/models`，应返回 53 条模型。
2. WorkBuddy → 设置 → 模型 → 「自定义模型」分组里选 **Hub DeepSeek v4 Pro（8400 额度池）**；新建对话时模型选择器同一位置。
3. 发一句话，然后回来看 `I:\AI\logs\usage.jsonl` 最后一行：`"route": "ds"`、`"status": 200`、`client` 为 WorkBuddy 的 UA，即接入成功。

### 2.5 回滚
把 `C:\Users\35342\.workbuddy\models.json.bak-20261215` 复制回 `models.json`，客户端一秒内重新同步。

## 三、8400 网关实测（18:25–18:30）

| 项 | 结果 |
|---|---|
| `GET /v1/models` | 200，53 条，7.08 s（方舟模型清单远端慢） |
| `chat` ark turbo | 200，7.27 s，**被降级**：`x-hub-route=ds`，回复 `model=deepseek-v4-pro-ga-260813`（ark 先 429） |
| `tools`（function calling） | 200，2.22 s，正常返回 `tool_calls`（WorkBuddy 这类 agent 客户端的硬门槛） |
| `stream` | 200，首帧 2.25 s，SSE 帧格式合规 |
| 16.8 KB(≈4k token) 前缀 | 200，2.1 s，`x-hub-route=ds`，无降级 |

账本证据（`usage.jsonl`）：

```
18:27:11 ark … status 429        ← ark / arkpro / arklite 三连 429
18:27:16 arkds … 200  130 token
18:27:19 arkds … 200  424 token
```

**判据**：方舟 doubao 系免费额度今天已打满（可核事实）；DeepSeek 腿仍有额度（可核事实）；"换腿不换客户端"正是 8400 存在的意义（推论）。

## 四、DeepSeek Harness：极简 → 标准

### 4.1 改了什么
线上 patch：`I:\UserData\35342\DevCache\.dsh\cordis.patch.yml`（仓库副本 `daometa/tools/harness/cordis.patch.yml`）。

1. `agent-default-model`：`ark/doubao-seed-2-1-turbo-260628` → **`ds/deepseek-v4-pro-ga-260813`**。
2. `llm-pi-ai.providers.hub8400.models` 补全并按能力标注：
   - `ds/deepseek-v4-pro-ga-260813` 1,048,576 窗口 / 32,768 输出（标准模式主腿）
   - `pro/doubao-seed-2-1-pro-260915` 1,048,576
   - `ark/doubao-seed-2-1-turbo-260628` 262,144，注明"额度打满会 429 并降级"
   - `local/qwen2.5-1.5b-instruct-q4_k_m` 8,192，名称改为"**仅极简模式可用**"

三套 preset（standard / ptc / minimal）保持原样，没有删工具。

### 4.2 为什么标准模式必须走云端（把话说死）
- 标准模式前缀实测 **10,168 token**（请求体 43–46 KB），本机 `llama-server` 窗口 8,192 直接拒；把 1.5B 窗口抬到 8,192 也没用，因为请求本身超了。
- 就算强行截断到 8k，i5-8250U 上 prefill 速度 ~46 t/s，8,000 token 光"读题"就要 ~3 分钟，还没开始出字。历史实测 8,000 token 请求 **360 s 超时**。
- 结论不是"再调参"，是**结构性不可用**：标准模式（全工具、全前缀）只配云端腿；本地 1.5B 固守极简模式（616 token 前缀，实测 19 s / 17 s 一轮）。

### 4.3 标准模式现在的体验
16.8 KB 前缀（≈4k token）实测 2.1 s；按线性外推 40 KB（≈10k token）在 5–7 s 量级，属可用。这就是"把全部性能用出来"的现实上限——性能瓶颈已经从模型换成了本机 CPU，而云端腿把这层瓶颈拿掉了。

## 五、还要用户点头/动手的两件事

1. **8400 开机自启**（本机服务配置按既有规矩由本人操作，命令如下，一次性）：

```powershell
schtasks /Create /TN hub8400 /SC ONLOGON /RL LIMITED /F `
  /TR "\"C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\pythonw.exe\" \"I:\AI\tokenhub\hubrouter.py\""
```

之后每次登录机器，8400 自动在后台，WorkBuddy 与 Harness 都不用手工拉起。

2. **方舟额度要复核**：doubao 系今日 429，属"当天免费额度打满"，次日通常恢复；若长期 429，需在方舟控制台看免费额度余量与限速策略，再决定是否把默认腿固定在 DeepSeek。

## 六、遗留风险（写明，不藏）

- WorkBuddy 是闭源壳，`models.json` 属"客户端认的本地配置"，官方升级大版本有改字段的可能；改动前先看 `isValidLocalCustomModel` 是否变化。
- 8400 的降级链是 `ark → ds → kimi → glm → local`。云端全挂时会落到本地 1.5B，**标准模式那 10k 前缀会直接卡死**。要避免"静默落到小模型"，可在 hub.json 把 `fallback` 里的 `local` 摘掉，改成显式 503。
- WorkBuddy 自带订阅额度（`subscription-gate` 插件）与自定义模型是两套账：自定义模型走 8400，不消耗 WorkBuddy 的 credits。
