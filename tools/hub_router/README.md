# hub_router —— 本地多上游模型路由网关

一个 OpenAI 兼容入口，按模型名前缀把请求分给不同后端。让任何 harness（dsh / aider / 自写脚本）只配一次 `base_url`，后端可以随时换源、降级、分级。

## 端口拓扑

```
客户端 (dsh / aider / 脚本)
        │  base_url = http://127.0.0.1:8400/v1
        ▼
hubrouter  127.0.0.1:8400        ← 本工具：路由 / 记账 / 降级
        ├── local/*  或裸模型名 → 127.0.0.1:8420  tokenhub_queue（优先级队列 + 记账）
        │                              └── 127.0.0.1:11434  infer_server（GGUF 推理）
        ├── ark/*    或 doubao/* → ark.cn-beijing.volces.com/api/v3（豆包）
        └── ds/*     或 deepseek/*→ api.deepseek.com（DeepSeek）
```

三个位置各自管一件事，互不越权：

| 层 | 端口 | 职责 |
|---|---|---|
| hubrouter | 8400 | 按模型名分源、统一记账、云端失败降级到本地 |
| tokenhub_queue | 8420 | 本地排队与优先级（`X-Priority`，1 高 9 低） |
| infer_server | 11434 | 加载 GGUF、串行推理、工具调用兜底解析 |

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
| `local/qwen2.5-1.5b-instruct-q4_k_m` | 本地 |
| `qwen2.5-1.5b-instruct-q4_k_m`（无前缀） | 默认路由 = 本地 |
| `ark/ep-2026xxxx` / `doubao/doubao-seed-1-6` | 火山 |
| `ds/deepseek-chat` | DeepSeek |

强制指定：请求头 `X-Hub-Route: local|ark|ds`。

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

## 文件

| 文件 | 说明 |
|---|---|
| `hubrouter.py` | 网关本体，零第三方依赖 |
| `hub.json` | 路由配置（同步自 `I:\AI\config\hub.json`） |
| `selftest.py` | 8 项端到端自检 |
| `reference/infer_server.py` | 推理服务快照，含工具调用透传与兜底解析 |
