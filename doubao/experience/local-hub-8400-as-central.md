---
name: local-hub-8400-as-central
description: 本机 8400 网关是项目中枢，豆包只当调度台，云端额度与本地算力都从这里进出
metadata:
 type: work_experience
 source: harness
 created_at: 2026-12-05
 tags: [本地网关, 8400, 多源路由, 模型调度, 中枢, tokenhub]
---
## 适用场景
需要调用大模型（写文档、改代码、批量处理）而豆包额度有限、或要把任务分给别家云与本机模型时使用。

## 关键做法
- 中枢是本机 `http://127.0.0.1:8400/v1`，OpenAI 兼容，`api_key` 随便填，`model` 名当遥控器用。
- 六条路由：`local/`（本机 8420→11434 qwen2.5）、`ds/` `deepseek/`（DeepSeek）、`kimi/` `moonshot/`（Kimi）、`glm/` `zhipu/`（智谱）、`or/` `openrouter/`（OpenRouter）、`ark/` `doubao/`（火山）。
- 调用方式只有一种，换模型就是换字符串：
  `curl.exe -sS http://127.0.0.1:8400/v1/chat/completions -H "Content-Type: application/json" -d '{\"model\":\"ds/deepseek-chat\",\"messages\":[{\"role\":\"user\",\"content\":\"...\"}]}'`
- 三条服务：8400 网关、8420 排队层、11434 本地推理。任一条掉了先跑 `python tools\resilience\watchdog.py --once`，实测三服务 6/2/2 秒拉起。
- 配置文件 `I:\AI\config\hub.json`（路由与降级链），密钥 `I:\AI\config\keys.env`（哪家填了哪家进链）。
- 账本 `I:\AI\logs\usage.jsonl`，每次调用一行，含 route 与 status，查"到底走了哪家"只看这里。

## 踩过的坑
- 改完仓库里的 `tools\hub_router\hubrouter.py` 必须 `Copy-Item` 到 `I:\AI\tokenhub\hubrouter.py` 再重启，否则运行的是旧副本，改动看不到效果。
- base 已带 `/v1` 时，path 再以 `/v1/` 开头会拼成 `/v1/v1/...` 直接 404。网关已修，但自建客户端时要注意。
- `Invoke-WebRequest` 遇非 2xx 会抛异常，必须 try/catch 读 `$_.Exception.Response` 才拿得到状态码。
- Stop-Process 后要 `Start-Sleep 2` 再起，否则端口占用。

## 可复用的产物或模板
- 探活：`curl.exe -sS http://127.0.0.1:8400/healthz`
- 一键拉起：`python tools\resilience\watchdog.py --once`
- 查最近走了哪家：`Get-Content I:\AI\logs\usage.jsonl -Tail 20`
- 项目：`C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa`（GitHub `MedianiGray/daometa`）
