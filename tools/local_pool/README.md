# 本地算力池（local_pool）

云端额度紧张时，把**重复、批量、长文本**的活交给本机模型跑，云端只做投递与验收。

设计说明见 [`docs/92`](../../docs/92-本地算力池-额度不足时的用法.md)。零第三方依赖，纯标准库。

## 目录约定（仓库内）

```
pool/
├─ inbox/     # 待执行任务（云端投递，本机消费）
├─ outbox/    # 执行结果（本机写，云端读）
├─ failed/    # 失败任务（含原文，便于换档重投）
└─ ledger.jsonl  # 记账，一行一任务
```

## 三步接上（本机 Windows）

```powershell
I:\AI\bin\ai-serve.ps1 -Model 3b -Threads 4 -Ctx 2048
cd C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa
python tools\local_pool\worker.py --repo . --loop 30
```

开机自启：

```powershell
schtasks /create /tn "daometa-local-pool" /tr "python C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa\tools\local_pool\worker.py --repo C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa --loop 30" /sc onlogon
```

## 投递任务（云端或任意机器）

```bash
# 单条
echo "把这段文档压成 5 条要点" | python submit.py --repo . --tag digest

# 批量
python submit.py --repo . --file tasks.jsonl --push

# 指定档位
python submit.py --repo . --id t001 --prompt "..." --model local-q8 --max-tokens 800
```

`tasks.jsonl` 每行一个：

```json
{"prompt": "…", "max_tokens": 512}
{"id": "t002", "model": "local-q8", "messages": [{"role":"system","content":"你是校对"},{"role":"user","content":"…"}]}
```

## worker 参数

| 参数 | 含义 |
|---|---|
| `--repo` | 仓库根（必须含 `.git`） |
| `--base` | 本地端点，默认 `http://127.0.0.1:11434` |
| `--model` | 任务未指定时的默认档位 |
| `--once` / `--loop N` | 跑一轮 / 常驻 N 秒轮询 |
| `--limit N` | 本轮最多跑几个 |
| `--no-push` | 只本地提交 |
| `--skip-probe` | 跳过探活（自测用） |

## 规则

- **串行**。7.43 GB 内存，并发只换页。
- **幂等**。`outbox` 有同 id 即跳过。
- **探活失败退出码 3**，不空转。
- **选活标准**：能离线化的（摘要、打标、初稿、格式清洗）；判断类的不投。

## MCP 直连（不需要网络，客户端直接拉起本机模型）

客户端配置里加：

```json
{
  "mcpServers": {
    "local-pool": {
      "command": "python",
      "args": ["C:\\...\\tools\\local_pool\\mcp_local_server.py",
               "--base", "http://127.0.0.1:11434", "--model", "local-3b"]
    }
  }
}
```

两个工具：`local_generate`（生成）、`local_status`（查算力状态）。自测：

```powershell
python mcp_local_server.py --selftest
```

支持 MCP 的客户端：Cline、Cherry Studio、Claude Desktop（豆包 PC 端是否开放自定义 MCP 待核）。

## 后端探测与 bench

```powershell
python runtime.py --base http://127.0.0.1:11434
python runtime.py --base http://127.0.0.1:11434 --bench 5
python runtime.py --scan 11434,8420
```

自动识别 llama.cpp / ollama / vLLM / openai-compatible，并给出模型、ctx、量化。

## 体检（先跑这个）

```powershell
python doctor.py --bw 22.9
```

五段输出：CPU/内存、端点、已加载模型、实测 tok/s、判定。判据：≥12 舒服 / ≥6 可用 / ≥2.5 只适合跑批 / <2.5 别做人机交互。

## 三种用法

| 用法 | 怎么接 |
|---|---|
| IDE 直连 | aider / Cline 的 base_url 设为 `http://127.0.0.1:11434/v1`，key 随意 |
| 批量任务 | 投 json 进 `pool/inbox`，跑 `worker.py` |
| 云端调度 | 云端 `submit.py` 投递，worker 执行，云端读 `outbox` |

**借用节点**（如学校服务器）：`--tier borrow`，只接可中断任务，掉线由 dispatch 挂起，不写个人数据。

## 多节点（加机器只改参数，不改代码）

```powershell
# 笔记本当随身节点（快、小模型）
python worker.py --repo . --node-id laptop --tier fast --models local-3b,local-q8 --ram-gb 7.4 --loop 30

# 服务器当常驻车间（大模型、慢但准）
python worker.py --repo . --node-id srv01 --tier deep --models local-7b,local-14b --ram-gb 64 --loop 30

# 任何一台机器上跑路由
python dispatch.py --repo . --loop 60
```

任务只写「要多强」，不写「谁来跑」：

```json
{"id":"t1","prompt":"…","tier":"fast"}
{"id":"t2","prompt":"…","tier":"deep","max_tokens":900}
{"id":"t3","prompt":"…","model":"local-14b"}
{"id":"t4","prompt":"…","min_ram_gb":16}
```

能力不足时进 `pool/pending/`，附 `.reason.txt` 说明缺哪一项；条件变了重跑 `dispatch.py` 就能接上。

## 自测（不需要真模型）

```bash
python tools/local_pool/mock_server.py --port 18434 &
python tools/local_pool/submit.py --repo . --id t001 --prompt "test"
python tools/local_pool/worker.py --repo . --base http://127.0.0.1:18434 --once --no-push
```
