---
name: quota-exhaust-auto-fallback
description: 一家云额度用完不该让任务停摆，网关按 401/402/403/404/429/5xx 自动换下一家，全断落本地
metadata:
 type: work_experience
 source: harness
 created_at: 2026-12-05
 tags: [额度断供, 降级链, 自动切换, 401, 402, 429, 容灾]
---
## 适用场景
某个云厂商额度耗尽、限流、欠费、key 失效，或希望任务在无人值守时继续跑下去。

## 关键做法
- 降级判据是状态码，不是异常类型：`401`（鉴权失效）`402`（欠费）`403`（无权限）`404`（模型不存在／网关拒）`429`（限流）以及 `5xx` 一律换下一家。
- 降级链已配好：`ark→ds→kimi→glm→or→local`，`ds→kimi→glm→or→local`，`kimi→glm→or→ds→local`，`glm→or→kimi→ds→local`，`or→kimi→glm→local`，`local` 是终点不再降。
- 只看响应头判断有没有降级：`X-Hub-Fallback: kimi->glm->or->local` 表示前四家都不可用、由本地出字。实测该链路返回 200，模型落 `qwen2.5-1.5b-instruct-q4_k_m`。
- 要新增一家云，只改 `I:\AI\config\hub.json`：加一条 route（前缀 + base + key 环境变量），再把它插进各条 fallback 列表，不用改代码。
- 真要用上别家云，唯一动作是往 `I:\AI\config\keys.env` 填 key，填了哪家哪家才进链。全空时的表现是"全部 401/404 后落本地"，这不代表方案失效。

## 踩过的坑
- 早期实现只在 `status >= 500` 时降级，导致 402 欠费与 429 限流直接透传给调用方，"额度一没整条链路卡死"。
- OpenRouter 无 key 时返回 **404 而不是 401**，只判 401 会卡在链条中间；404 必须纳入降级集合。
- 非流式分支曾经在 `payload = resp.read()` 之后才判断，响应体已被消费，降级重发拿不到重启点，必须把判断提到读体之前。
- 降级要给下一个候选传"已试过的名单"（`tried_in`），否则会来回重试同一家，形成死循环。

## 可复用的产物或模板
- 验证一条链：向 8400 发 `model=kimi/moonshot-v1-8k`，看 `X-Hub-Fallback` 与响应里的 `model` 字段是否变成了本地模型。
- 账本核对：`I:\AI\logs\usage.jsonl` 里应出现 `kimi 401 → glm 401 → or 404 → local 200` 这样逐条记录。
- 判据归属：这类"什么情况该切换"属于 `docs/106-判据总表.md` 的"分层与降级"组，新增情形先归类再补条目。
