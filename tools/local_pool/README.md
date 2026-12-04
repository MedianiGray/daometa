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

## 自测（不需要真模型）

```bash
python tools/local_pool/mock_server.py --port 18434 &
python tools/local_pool/submit.py --repo . --id t001 --prompt "test"
python tools/local_pool/worker.py --repo . --base http://127.0.0.1:18434 --once --no-push
```
