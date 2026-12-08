# hub_router —— 本地多上游模型路由网关

一个 OpenAI 兼容入口，按模型名前缀把请求分给不同后端。让任何 harness（dsh / aider / 自写脚本）只配一次 `base_url`，后端可以随时换源、降级、分级。

## 端口拓扑

```
客户端 (dsh / aider / 脚本)
        │  base_url = http://127.0.0.1:8400/v1
        ▼
hubrouter  127.0.0.1:8400        ← 本工具：路由 / 记账 / 降级 / 分流
        ├── local/*  或裸模型名 → 127.0.0.1:8420  tokenhub_queue（优先级队列 + 记账）
        │                              └── 127.0.0.1:11434  infer_server（GGUF 推理）
        ├── gpu/*    或 amd/*    → 127.0.0.1:8430  llama-server（AMD R7 M440 / OpenCL，见 docs/113）
        ├── both/*   或 pool/*   → 通道池：local 优先、gpu 溢出（见 docs/114）
        ├── ark/*    或 doubao/* → ark.cn-beijing.volces.com/api/v3（豆包）
        └── ds/*     或 deepseek/*→ api.deepseek.com（DeepSeek）
```

`gpu` 路由是本地第二条出口：走 AMD 卡（OpenCL）而非 CPU。**单条速率 CPU 更快**（1.5B：CPU 77/11.3 对卡 55/7.4），所以它的价值在"同时多干一条活"，不在替代 CPU。
启动脚本 `I:\AI\work\run_amd_ocl.cmd`（含单实例守卫），需 `GGML_OPENCL_PLATFORM=AMD` 与 `GGML_OPENCL_AMD_GCN=1`。

`both` 是通道池：同一条模型名，网关按在途请求数决定落 CPU 还是落卡。空载单发永远走 CPU（最快的先上），并发超出一条才把溢出交给卡；两条互为兜底（`local ↔ gpu`）。配置里 `capacity` 是各通道的并发闸门——实测 CPU 通道并发会自伤，故锁 1 条。

三个位置各自管一件事，互不越权：

| 层 | 端口 | 职责 |
|---|---|---|
| hubrouter | 8400 | 按模型名分源、统一记账、云端失败降级到本地 |
| tokenhub_queue | 8420 | 本地排队与优先级（`X-Priority`，1 高 9 低） |
| infer_server | 11434 | 加载 GGUF、串行推理、前缀 KV 缓存、工具调用兜底解析 |

## 前缀缓存（1.47.1）

`infer_server` 加载模型后挂上 `LlamaRAMCache`，命中判据是**最长公共前缀**，所以多轮对话每次重发历史时只算新增部分。容量由环境变量 `KV_CACHE_MB` 控制，默认 192，设 0 关闭。

```powershell
$env:KV_CACHE_MB = '128'   # 8GB 机器建议 128，可用内存充裕可放宽
I:\AI\bin\ai-serve.ps1 -Model 1.5b
```

实测（900 token 提示，`max_tokens=8`）：

| 组 | 形态 | 耗时 | 相对首轮 |
|---|---|---|---|
| A | 首轮 | 15.18 s | 100% |
| B | 完全相同 | 0.77 s | 5.0% |
| C | 同前缀 + 一轮追加 | 1.52 s | 10.0% |
| D | 前缀改一字 | 15.47 s | 101.9% |

复核：`python kvcache_probe.py`，结果写 `I:\AI\logs\kv_cache_test.txt`。`/health` 里的 `kv_cache_mb` 非 0 即说明挂上了。

## 用法

```bash
# 1. 本地推理（已有）
I:\AI\bin\ai-serve.ps1 -Model 1.5b

# 2. 排队网关（已有）
python I:\AI\tokenhub\tokenhub_queue.py --port 8420 --upstream-port 11434 --capacity 8

# 3. 本工具
python I:\AI\tokenhub\hubrouter.py          # 读 I:\AI\config\hub.json

# 4. 自检
python selftest.py                          # 8 项，需前三个服务已启动
```

## 模型名怎么填

| 写法 | 去哪 |
|---|---|
| `local/qwen2.5-1.5b-instruct-q4_k_m` | 本地 CPU |
| `qwen2.5-1.5b-instruct-q4_k_m`（无前缀） | 默认路由 = 本地 CPU |
| `gpu/qwen2.5-1.5b-instruct-q4_k_m` | 本地 AMD 卡（强制走卡） |
| `both/qwen2.5-1.5b-instruct-q4_k_m` | 通道池（CPU 优先、卡溢出） |
| `ark/ep-2026xxxx` / `doubao/doubao-seed-1-6` | 火山 |
| `ds/deepseek-chat` | DeepSeek |

强制指定：请求头 `X-Hub-Route: local|gpu|both|ark|ds`。

响应头能看出这次落在哪：`x-hub-lane: local|gpu`（池化路由才有），`x-hub-fallback: gpu->local`（发生降级时）。`GET /healthz` 的 `lanes` 给出各通道在途数与累计服务数。

## 通道池的实现（1.62.0）

`kind: pool` 的路由没有自己的 `base`，靠 `members` 指向别的路由：

```json
{
  "name": "both",
  "prefix": ["both/", "pool/", "auto/"],
  "kind": "pool",
  "members": ["local", "gpu"],
  "strategy": "spill",
  "spill_after": 1,
  "capacity": { "local": 1, "gpu": 3 },
  "model": "qwen2.5-1.5b-instruct-q4_k_m"
}
```

- `strategy: spill`：按 `members` 顺序找第一条 `在途 < capacity` 的通道；都满了退化为"最闲的"。
- `strategy: rr`：纯轮询，用于两条通道能力等价、只想要吞吐的场景。
- 在途计数在 `do_POST` 里 `_lane_enter/_lane_leave`（`try/finally`），因此看的是真实并发而不是历史均值。
- 池化不影响记账：账本里记的是**实际服务的那个成员路由名**。

## key 从哪来

不写进配置文件，走环境变量：

```powershell
# 火山方舟：控制台 → API Key 管理 → 创建
$env:ARK_API_KEY = "xxxxxxxx"
# DeepSeek：platform.deepseek.com → API keys
$env:DEEPSEEK_API_KEY = "sk-xxxx"
```

没有 key 时云端路由返回 401，不会静默降级（401 是配置问题，不该被掩盖）。

## 降级规则

只在**连不上**或 **5xx** 时降级，且仅在响应头还没写出时。降级成功会在响应头打 `x-hub-fallback: ark->local`，调用方据此判断这次是不是被换了后端。

## 记账

与 tokenhub 同账本 `I:\AI\logs\usage.jsonl`，多一个 `route` 与 `status` 字段，可区分本地与云端的消耗：

```bash
curl http://127.0.0.1:8400/stats
```

## arkany/ —— 透传路由（1.66.42）

方舟账号里的模型不是每条都值得手写一条路由。`arkany/` 解决这件事：**前缀之后的名字原样发给方舟**，26 个 chat 模型共用一条配置，靠白名单把关。

```bash
curl -s http://127.0.0.1:8400/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"arkany/doubao-seed-2-0-lite-260428","messages":[{"role":"user","content":"hi"}],"max_tokens":8}'
```

三条语义，都由 `I:\AI\config\models.json` 决定：

| 情形 | 返回 |
|---|---|
| 名字在册且实测 200 | 正常转发，`x-hub-model` 就是它本身，**不降级** |
| 名字在册但实测打不通（429 额度暂停 / 404 未开通） | `409 model_unavailable`，带 `upstream_status` / `upstream_code` |
| 名字不在册 | `400 unknown_model` |

**为什么不降级**：`arkany` 的语义是"我点名要这个模型"。降级会让 429 的豆包请求被 deepseek 接走并回 200，客户端以为在跟豆包说话 —— 这类假成功是本项目反复踩的坑，宁可直接报错。

两条维护脚本（都在 `I:\AI\tokenhub\`，仓库内是本副本）：

```powershell
python I:\AI\tokenhub\sync_ark_models.py     # 拉 /api/v3/models → I:\AI\config\models.json
python I:\AI\tokenhub\probe_ark_models.py    # 逐模型真打，回写 probe.ok/status，输出 ark_model_probe.md
```

清单按 mtime 热载，改完不用重启网关。

## 文件

| 文件 | 说明 |
|---|---|
| `hubrouter.py` | 网关本体，零第三方依赖 |
| `hub.json` | 路由配置（同步自 `I:\AI\config\hub.json`，含 `arkany` 透传路由） |
| `sync_ark_models.py` | 拉方舟 `/api/v3/models` 落成 `models.json`（副本） |
| `probe_ark_models.py` | 逐模型真打，回写实测状态（副本） |
| `models.snapshot.json` | 2026-12-08 18:32 的清单快照（26 chat / 14 可用） |
| `selftest.py` | 8 项端到端自检 |
| `kvcache_probe.py` | 前缀缓存四组对照（同前缀／追加／破前缀），实测 15.18s → 0.77s |
| `probe_llamaserver.py` | llama-server 到货验收：速度、前缀缓存、工具原生命中率三项 |
| `reference/infer_server.py` | 推理服务快照，含工具调用透传、兜底解析与 `LlamaRAMCache` 前缀缓存 |
