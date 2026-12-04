---
name: daometa-hub
description: 调用本机 8400 模型网关与生成项目上下文包。当需要写长文、批量处理、换模型出字、检查本地服务是否在跑、或把项目状态压成一份可交接的上下文时使用。豆包额度不足时优先走这里，而不是停下来等额度。
---

# daometa-hub

本机模型中枢的统一入口。一条命令，模型名当遥控器。

## 什么时候用

- 要写长文档、代码、批量文本，豆包额度不够 → 走 `ask`
- 想换别家云或本机模型出同一份活 → 改 `Model` 参数，其余不变
- 接手项目、跨端延续、或担心上下文丢失 → 走 `ctx`
- 调用报错、怀疑服务挂了 → 先 `health`，再 `up`
- 想知道刚才到底走了哪家云 → `log`

## 怎么用

脚本：`hub.ps1`（与本文件同目录）

```powershell
# 探活
powershell -NoProfile -File hub.ps1 health

# 一键拉起三个服务（网关 8400 / 排队 8420 / 本地推理 11434）
powershell -NoProfile -File hub.ps1 up

# 出字：模型名决定走哪家
powershell -NoProfile -File hub.ps1 ask local "用三句话说明这个项目在做什么"
powershell -NoProfile -File hub.ps1 ask ds/deepseek-chat "把下面这段改成正式公文体：..."
powershell -NoProfile -File hub.ps1 ask kimi/moonshot-v1-8k "..."
powershell -NoProfile -File hub.ps1 ask glm/glm-4 "..."
powershell -NoProfile -File hub.ps1 ask or/anthropic/claude-3.5-sonnet "..."

# 生成上下文包（约 8500 token 单文件）
powershell -NoProfile -File hub.ps1 ctx

# 最近 20 条调用账本
powershell -NoProfile -File hub.ps1 log
```

## 模型名对照

| 前缀 | 走哪 | 备注 |
|---|---|---|
| `local` / `local/` | 本机 qwen2.5-1.5b（8420→11434） | 不耗任何额度，速度约 15 tok/s |
| `ds/` `deepseek/` | DeepSeek | 需 `DEEPSEEK_API_KEY` |
| `kimi/` `moonshot/` | Moonshot | 需 `MOONSHOT_API_KEY` |
| `glm/` `zhipu/` | 智谱 | 需 `ZHIPU_API_KEY` |
| `or/` `openrouter/` | OpenRouter | 需 `OPENROUTER_API_KEY` |
| `ark/` `doubao/` | 火山方舟 | 需 `ARK_API_KEY` |

## 关键判据

- 返回里 `FALLBACK=` 非空，说明发生了降级，看它写了哪几家失败、最后落在谁身上。
- `MODEL=` 与请求的不一致，说明是降级后由别家出字，属正常，不是错误。
- 全部云不可用会自动落 `local`，任务不会中断，只是质量下降。
- 需要真实用上某家云，只往 `I:\AI\config\keys.env` 填那家的 key，不要改代码。

## 边界

- 只做"调模型"与"压上下文"，不代用户操作账号、支付、实名等身份类动作。
- 本机 1.5B 不适合长文一次性生成，长活按 `docs/105` 拆成小段。
- 上下文包是快照，交接前重跑一次 `ctx` 即可刷新，不要手工编辑它。

## 相关文件

- 网关源：`tools/hub_router/hubrouter.py`（运行副本在 `I:\AI\tokenhub/`）
- 配置：`I:\AI\config\hub.json`、`I:\AI\config\keys.env`
- 账本：`I:\AI\logs\usage.jsonl`
- 上下文包生成器：`tools/migrate/build_context.py`
- 手册与判据：`docs/105-额度断供运行手册.md`、`docs/106-判据总表.md`
