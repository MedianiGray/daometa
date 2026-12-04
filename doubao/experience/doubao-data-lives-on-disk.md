---
name: doubao-data-lives-on-disk
description: 豆包的项目数据大部分在本机磁盘与 git 里，不在云端；真正需要跨端延续的是上下文而不是文件
metadata:
 type: work_experience
 source: harness
 created_at: 2026-12-05
 tags: [数据位置, 迁移, 上下文包, 经验库, 端侧, 豆包目录]
---
## 适用场景
用户担心"额度停了项目数据就取不出来"，或提出要把项目搬到别的客户端／别的 agent 壳子继续做时使用。

## 关键做法
- 先分清三层归属，再决定要不要搬：
  - **代码与文档**：在用户自己的目录与 git 仓库，任何端都能读，不属于豆包。
  - **会话正文**：在豆包客户端目录，这一层确实被豆包独占，但它只是"过程记录"，不是"资产"。
  - **模型权重与配置**：在 `C:\AI`、`I:\AI`，本机所有工具共用。
- 结论：需要搬的是**上下文**（做到哪、下一步、判据），不是文件。上下文可以压成一个 md。
- 上下文包生成：`python tools\migrate\build_context.py`，输出 `PROJECT_CONTEXT.md`，实测 16938 字符约 8500 token，含项目说明／进度／任务栈／判据／运行手册／版本日志／最近会话／目录树／给接手者的话。任何模型或支持 base_url 的客户端粘进去即可接手。
- 让豆包继续当中枢的开关不在"迁移"，而在两个本地目录：
  - `…\User Data\Default\.doubao\agent_mode\workspace\experience\`：纯 md 经验条目，带 YAML frontmatter（name / description / metadata），可被检索，可自行增删，**无需任何签名或安装**。
  - `…\workspace\.user_skills\`：用户技能目录，放 SKILL.md 即被识别。
- 所以"换端"不是搬家，是让新端有能力读到同一份判据与同一份上下文；而"不换端"时，只要经验条目在，豆包自己就知道有本地网关可用。

## 踩过的坑
- 把"会话在云上"误当成"项目在云上"，于是得出"额度停了就完了"的错误结论。
- 以为豆包需要改主程序（dll/exe）才能扩展能力；实际 connector 包有 sha256 收据校验，硬改会被拒，而 experience 与 user_skills 是无校验的正规入口。
- 只写文档不写经验条目，下一个会话的豆包不会知道这件事，等于每次都从头解释。
- `background_history_task\index.json` 是后台任务（shell 命令与输出）索引，不是对话正文，别拿它当聊天记录导出。

## 可复用的产物或模板
- 经验条目骨架：frontmatter 四项 + 适用场景／关键做法／踩过的坑／可复用的产物或模板 四节。
- 仓库内源副本：`daometa\doubao\experience\*.md`，改完用 `Copy-Item` 同步到豆包 `experience\` 目录，两处一致即"可还原、可版本管理"。
- 目录物理位置：豆包数据在 `I:\UserData\35342\Doubao` 与 `I:\UserData\35342\AppData\Local\Doubao`，C 盘是 junction，**不要搬走**。
