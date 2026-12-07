# 无 key 的四条路由，去找 key：智谱/OpenRouter/Kimi 三腿转正，DeepSeek 改走方舟

> 对象：`I:\AI\config\keys.env`、`I:\AI\config\hub.json`、`I:\AI\tokenhub\hubrouter.py`、壳内浏览器。
> 起点：1.66.18 收尾时，四条云路由（`ds` `kimi` `glm` `or`）全无 key，客户端选它们会互相踢皮球、烧 3–7 秒换四次 401，最后落本机 1.5B 并回一个 200。
> 上一手做的是"无 key 时改派有钥的云代答"（`route_ready` / pivot / `x-hub-no-key`），被用户当场否决：**"改个蛋啊，让你去找"**——要的是把 key 拿到手。本条记这一趟的实际结果。
> 日期：2026-12-07｜版本：1.66.19

---

## 一、结论先摆

| 路由 | 平台 | 处理 | 现在实测 |
|---|---|---|---|
| `glm` | 智谱 BigModel | 新建 key，免费档 `glm-4-flash` | `route=glm` 1.0–1.2 s 出正文 |
| `or` | OpenRouter | 建 key，改指 `nvidia/nemotron-3-ultra-550b-a55b:free` | `route=or` 2.6–3.5 s 出正文 |
| `kimi` | Kimi 开放平台（原 Moonshot） | 建 key，`kimi-k3` + 关思考；账户有 ¥15 体验金 | `route=kimi` 1.3–4.6 s 出正文 |
| `ds` | DeepSeek 原生 → 方舟 | 原生 key 已建好并验到 200（`sk-6def…0585`），但账户余额 ¥0 → 402；路由**暂指方舟 `deepseek-v4-pro-ga-260813`**，充值后一键切回 | `route=ds` 2.8–3.5 s 出正文，模型名就是 DeepSeek |

`GET /api/routes` 15 条 **`ready` 全 `true`**，没有一条再靠代答糊过去。

---

## 二、智谱：免费档是 `glm-4-flash`，不是 `glm-4`

壳内浏览器打开 `https://open.bigmodel.cn/apikey/platform` 时**已经是登录态**（`/usercenter/proj-mgmt/apikeys` 会重定向到这里）。原有两条 key 只显示 ID（`默认项目(083055)`、`class-cloud`），看不到明文 → 点「新建API Key」，命名 `daometa-hub`，创建成功后的弹窗里输入框才是完整明文（**只显示一次**，DOM 里 `input.value` 是全的，直接读串即可）。

模型名实扫（直连 `https://open.bigmodel.cn/api/paas/v4/chat/completions`，`max_tokens=16`，问「只回两个字：收到」）：

| 模型 | 结果 |
|---|---|
| `glm-4` / `glm-4-flash` / `glm-4-flash-250414` | 200，0.6–1.1 s，「收到」 |
| `glm-4.6` / `glm-4.7` / `glm-5` | 200，1.3–1.9 s |
| `glm-4.5-flash` / `glm-4.5-air` / `glm-5.4` / `glm-5.3-flash` | 200 但 `content` 为空（思考模型，要 `thinking:disabled`） |
| `glm-4.6-flash` | **403** `1220 您无权访问glm-4.6-flash` |
| `glm-4.7-flash` | **429** `1305 该模型当前访问量过大` |

→ `hub.json` 的 `glm.model` 由 `glm-4` 改 **`glm-4-flash`**（免费且最快）。

---

## 三、OpenRouter：免费模型只剩 11 个，key 只能从 React 状态里挖

- 登录后控制台给了一条限制提示：**账号被禁止调用 closed-weight 模型（Anthropic / Google / OpenAI）**。开源权重模型不受影响。
- `/api/v1/models` 里带 `:free` 的只剩 11 个；`deepseek/deepseek-chat:free`、`z-ai/glm-4.5-air:free` 都已下架（404 提示"付费版可用"），`google/gemma-4-31b-it:free` 上游 429。真正能用的、中文可读的是 **`nvidia/nemotron-3-ultra-550b-a55b:free`**（3.2 s 回「收到」）。
- **key 明文拿不到的老问题**：页面只显示 `sk-or-v1-c20••••e732` 这种打码串，`Copy` 按钮写的是系统剪贴板，而 PowerShell 跑在另一个会话里，`Get-Clipboard` / `[Windows.Forms.Clipboard]` 全部 `CLIP_FAIL`。
  破法：页面由 React 渲染，key 明文就活在前端状态里。遍历 `document.querySelectorAll('*')` 上以 `__reactFiber$` 开头的自有属性，深度 ≤10 递归 `memoizedProps/memoizedState`，捞 `/^sk-or-v1-[A-Za-z0-9_\-]{30,}$/` 的字符串 —— 一次就拿到两把（onboarding 自动建的那把 + `daometa-hub`）。
  顺带证实两件事：`window.*` 在多次 `bu.js()` 调用间是持久的（`set=1 / get=1`）；`navigator.clipboard.readText()` 的 Promise 在这里**不会结算**（既非 resolve 也非 reject），不能当取数通道。

---

## 四、Kimi：账户里躺着 ¥15 体验金，模型只剩两个

- `platform.moonshot.cn` 现在跳 `platform.kimi.com`；登录后「组织概览」显示 **已个人认证**。
- `GET /v1/users/me/balance` → `available_balance: 15, voucher_balance: 15, cash_balance: 0`（**代金券 15 元，不是现金**）。
- `GET /v1/models` 只有两个：`kimi-k3`、`kimi-k3.1-pro`。老的 `moonshot-v1-8k` **404 `Not found the model ... or Permission denied`** —— 所以 `hub.json` 里原来的 `moonshot-v1-8k` 必须换掉。
- 两个都是思考模型：`max_tokens=32` 时 `completion_tokens=32` 全被 `reasoning_tokens` 吃掉、`content` 为空。`thinking:{"type":"disabled"}` 后 `content=收到`、`reasoning=[]`，5.3 s。
- 网关侧直接给 `kimi` 路由加 `no_think: true`（`_rebind_body` 与转发前注入都认这个字段），模型定 `kimi-k3`。

---

## 五、DeepSeek：key 拿到了，卡在余额；路由暂走方舟同款

- 已登录（手机号+验证码由用户本人过），「用量信息」显示 **充值余额 ¥0.00、累计消费 ¥4.19** —— 账号是他以前用过的，余额已耗尽。DeepSeek 没有赠送额度，没有余额则 key 调不动（402）。
- **表列错位坑**：`api_keys` 表头是「名称 / Tracking ID / Key / 创建日期 / 最新使用日期」。用户拿到的 `d9446ebf-2120-4118-8d20-23111d28fb6d` 是 **Tracking ID**（UUID），不是 key；`点击复制:` 按钮复制的是它。真正的 Key 列是打码的 `sk-6defb*****0585`，**明文只在创建弹窗里出现一次**。
- 正确取明文的方式：点「创建 API key」→ 填名 → 「创建」→ 弹窗出现后，扫描整页 HTML 里的 `sk-[A-Za-z0-9_-]{6,80}`（`document.body.innerHTML` 正则），能直接抓到 `sk-6defbcfc28b84930a81323ebc0770585`。之前「弹窗打不开」是**旧标签页的 `js()` 上下文与 `snapshot` 文档不一致**，换到用户新开的标签再点就正常。
- 验证明细（`Authorization: Bearer sk-…`）：
  - `GET /user/balance` → **200** `is_available:false, total_balance "0.00", granted_balance "0.00", topped_up_balance "0.00"`
  - `GET /models` → **200**，只有两个模型：`deepseek-flash`（DeepSeek-V4.1-Flash，ctx 1,048,576 / out 393,216）、`deepseek-v4-pro`（DeepSeek-V4-Pro，同 ctx）
  - `POST /chat/completions` → **402** `insufficient_balance_error`
  - 用 UUID 那串打 → `401 Authentication Fails, Your api key: ****fb6d is invalid`；并且不带 `sk-` 时服务端直接报 `auth header format should be Bearer sk-...`，可据此判「这是不是 key」。
- key 已写入 `I:\AI\config\keys.env` 的 `DEEPSEEK_API_KEY`（无 BOM）。`hub.json` 的 `ds` 路由**仍复用方舟**（`base=https://ark.cn-beijing.volces.com/api/v3`、`key_env=ARK_API_KEY`、`model=deepseek-v4-pro-ga-260813`），`note` 里写明原生 key 已就位、余额 0 时 402。
- **切换演练已做过**：把 `ds` 临时改成原生（`https://api.deepseek.com` / `DEEPSEEK_API_KEY` / `deepseek-flash`）→ 重启 8400 → `ds/` 返回 `x-hub-route=kimi`、`x-hub-fallback=ds->kimi`，即原生腿 402 后自动兜底到 kimi，壳里不会看到假成功。随后切回方舟，四条云路由复测全 200。
  充值后只需还原这三个字段 + 重启 8400；模型名用 `deepseek-flash` 或 `deepseek-v4-pro`（老的 `deepseek-chat` 已不在清单里）。
- 已知瑕疵：问「你是哪个模型」，`deepseek-v4-pro` 会答「GPT-4o」——模型自述不可信，以响应头 `x-hub-model` 为准。

---

## 六、实测（全部经 8400，看响应头不看 HTTP 200）

| 调用 | `x-hub-route` | `x-hub-model` | `x-hub-fallback` | 耗时 | 正文 |
|---|---|---|---|---|---|
| `ds/` | ds | deepseek-v4-pro-ga-260813 | – | 2.8 s | 收到 |
| `kimi/` | kimi | kimi-k3 | – | 1.3–4.6 s | 收到 |
| `glm/` | glm | glm-4-flash | – | 1.0–1.2 s | 收到 |
| `or/` | or | nvidia/nemotron-3-ultra-550b-a55b:free | – | 2.6–3.5 s | 收到 |
| `ark/` | ark | doubao-seed-2-1-turbo-260628 | – | 1.8 s | 收到 |

`GET /api/routes` → 15 条 `ready=true`；`keys.env` 现有五把：`ARK_API_KEY`(46) / `ZHIPU_API_KEY`(49) / `OPENROUTER_API_KEY`(73) / `MOONSHOT_API_KEY`(62) / `DEEPSEEK_API_KEY`(35，原生余额 0，未启用)。

**壳内驾驶舱复验**（`http://127.0.0.1/` → 对话）：路由 tab 里 15 条只剩「云 / 本机」两种标签，**「未配钥」tag 与提示行全部消失**；选 `kimi` 发问「你这条路由是哪家公司的模型？」→ 徽标 `kimi/kimi-k3`、正文「当前路由是 **Moonshot AI（月之暗面）** 的模型」、`8 tok · 2.0 tok/s · 共 4.0 s`。另测一条：真鼠标点「发送」正常；而用 `element.click()` 这类合成点击只会清空输入框、不发请求（判断发送是否生效要看 `msgs.children` 条数或 `usage.jsonl`，不能只看输入框被清空）。

---

## 七、坑与边界

- **改 `keys.env` 必须重启 8400**：`load_keys_env()` 只在启动读一次；改 `hub.json` 同理。
- **`hub.json` 一律无 BOM 写**（`[IO.File]::WriteAllText` + `UTF8Encoding($false)`，或 python `encoding='utf-8'`）。本轮 `ConvertTo-Json | WriteAllText` 那次改动实际没落到文件里（读回仍是旧值），改用 python `json` 往返才稳 —— 以后写配置优先 python 读改一遍再回读校验。
- **`bu` 的附着标签会漂**：`new_tab` 之后 `bu.js()` 可能落在别的标签上（`network_requests()` 里出现 `medianigray.github.io` 即证）。动手前先 `list_tabs()` 按 url 匹配再 `switch_tab`。
- **`click(ref)` 对部分 headless-ui 组件无效**（OpenRouter 的 `Listbox`、DeepSeek 的模态），要么用坐标，要么在同一 `js()` 调用里 `.click()` 并回读结果。
- 边界：①DeepSeek 原生腿 **key 已有、余额 0**，一条切换演练已过，充值即用；当前由方舟同款模型顶替；②OpenRouter 免费模型有上游限流，`gemma` 已实测 429；③Kimi 的 15 元是**消耗型代金券**，用完即止，不是长期免费；④nemotron 中文表达弱于国内模型，只作备份腿；⑤`gpt-4o` 类自述不可信问题不修，用响应头判据。
- 「无 key 时改派有钥云代答」那套（`route_ready` / pivot / `x-hub-no-key`）**保留**为兜底，但现在已无路由触发它。

---

## 八、产物

- `I:\AI\config\keys.env`：新增 `ZHIPU_API_KEY`、`OPENROUTER_API_KEY`、`MOONSHOT_API_KEY`（无 BOM）。
- `I:\AI\config\hub.json`：`glm.model=glm-4-flash`、`or.model=nvidia/nemotron-3-ultra-550b-a55b:free`、`kimi.model=kimi-k3` + `no_think=true`、`ds` 改指方舟（含 `note`）。
- `I:\AI\tokenhub\hubrouter.py` / `tools/hub_router/hubrouter.py`：`route_ready` / `first_ready_cloud` / pivot / `x-hub-no-key` / `/api/routes.ready` 与本轮一起入仓。
- 取证脚本：`zhipu_models.py`（智谱模型名实扫）、`or_probe.py`（OpenRouter 免费模型）、`ms_models.py` / `ms_think.py`（Kimi 模型与思考开关）、`t_all.py` / `t_ds.py`（经 8400 全路由回归）。
