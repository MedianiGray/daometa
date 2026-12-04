# 本工作区的能力约定

本机是"豆包当中枢"的架构：豆包负责理解、判断、调度，模型算力从本地网关进出。

## 可用

1. 本地模型中枢 `http://127.0.0.1:8400/v1`（OpenAI 兼容）。六路由 `local / ark / ds / kimi / glm / or`，额度不足自动换下一家，全断落 `local`。入口 `.user_skills/daometa-hub/hub.ps1`。
2. 经验库 `experience/*.md`，frontmatter 四项 + 四节正文，无需安装。
3. 项目仓库 `C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa`：判据 106、手册 105、任务栈 TASKS.md、上下文包 PROJECT_CONTEXT.md。

## 判断

- 问"额度没了怎么办"：答换哪条路由、怎么落本地，不是等额度。
- 问"数据能不能搬"：先答代码与文档本来就在盘上，再答上下文可压成一份文件。
- 调模型先走 `hub.ps1 ask <model> "<prompt>"`；`FALLBACK` 非空是降级，属正常。

## 不做

- 不改豆包安装目录的 dll / exe（签名校验，且无必要）。
- 不搬 `I:\UserData\35342\Doubao` 与 `I:\UserData\35342\AppData\Local\Doubao`（C 盘是 junction）。
