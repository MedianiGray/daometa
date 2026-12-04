# 工作模式：本机 agent 运行时与免费额度路由

> 建立日期 2026-12-04。解决的问题：会话额度是单点依赖，额度一断，项目开发就停。本文记录怎么把它拆成三个可互相顶替的支点，以及每一步的实测依据。

## 一、问题与判据

**问题**：此前所有开发推进都依赖同一套会话额度。额度用尽，连"改个函数"这种小事都做不了。

**目标**：让"能继续写代码"这件事不依赖任何单一服务。三个支点——本机模型、开源 agent 壳子、免费云额度——任一个活着就能干活。

**判据**（先定后做，避免边做边改口径）：

1. 零成本的路径必须**先跑通**，因为它决定"断网断额度"时的下限。
2. 需要外部凭据的路径**只做到"缺 key 就位"**，不代替用户注册。
3. 不引入需要 4GB 以上常驻内存的运行时——本机 7.4GB，没有余量。
4. 隔离优先用目录与 venv，不用虚拟化。

## 二、壳子选型

用户口语提的"DeepSeekharness""openagent"未指向确定项目，按"开源编码 agent 壳子"通类比较。

| 候选 | 依赖 | 本机判定 |
|---|---|---|
| OpenHands | Docker + 4GB 以上内存 | 排除（可核：本机 7.4GB 且无可用独显，起容器即换页） |
| Cline | VS Code 扩展 | 采用（侧栏面板，配 OpenAI 兼容端点） |
| aider | Python 包，终端交互，git 原生集成 | 主推（可脚本化、可无头 `--message` 单发、改动自动成 commit） |

选 aider 为主，理由是可核的三条：pip 即可安装、原生 OpenAI 兼容后端（因此任意档位可换）、git 集成让每次改动天然成回滚点。Cline 作为图形侧补充，两者共用同一套后端档位表。

## 三、已落地清单

| 部件 | 位置 | 状态 |
|---|---|---|
| aider 0.86.2 | `C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\Scripts\aider.exe` | 已装，已入用户 PATH |
| 启动器 | `I:\AI\bin\ai-work.ps1`、`ai-work.cmd` | 已写，已入用户 PATH |
| 后端档位表 | `I:\AI\config\profiles.json` | 10 档（local、local-q8、local-3b、or-code、or-cn、or-fast、sf、dashscope、zhipu、deepseek） |
| 换模型启动器 | `I:\AI\bin\ai-serve.ps1` | 已写（`-Model 3b/1.5b/1.5b-q8`，权重优先读 `C:\AI\models`、回落 `I:\AI\models`，探活失败自动回滚 1.5B） |
| 元灵记忆层索引 | `I:\AI\work\yuanling\kb.json`（`kb.py` 生成） | 88 文件 / 973 段 / 3.0 MB。**规范：改完 `docs/` 必须重跑 `kb.py`，否则问出来的是旧世界**（2026-12-04 实测教训，见 `docs/86` 第十节） |
| 密钥模板 | `I:\AI\config\keys.env` | 已写，值留空，附各平台申请入口 |
| 免费模型清单抓取 | `I:\AI\bin\fetch_free_models.py` | 已跑通 |
| 工作区 | `I:\AI\work` | 已建 |
| Cline 扩展 | VS Code，`saoudrizwan.claude-dev` v4.1.28 | 已装 |
| 说明文档 | `I:\AI\README-工作模式.md` | 已写 |

启动器行为：读档位表与密钥表 → 本机档自动探端口并拉起 11434/8420 → 设 `OPENAI_API_BASE`/`OPENAI_API_KEY` → 切到项目目录 → 调 aider。`-List` 打印档位，`-Message` 走一次性无头模式，`-Ide` 顺手开 VS Code。

## 四、实测（可核）

- **本机档端到端**：aider → `127.0.0.1:8420/v1` → `127.0.0.1:11434` → Qwen2.5-1.5B Q4_K_M，回话成功，`Sent 619 tokens, received 6 tokens`。这是第一个走通"agent 壳子 + 自造 token"的完整闭环。
- **Cline 安装**：`v4.1.28` 装成，耗时 28 秒。扩展市场与更新端点均可达。
- **路径注册**：Python312-cc 的 `Scripts` 与 `I:\AI\bin` 已写入用户 PATH。
- **端点可达性**（本轮复测，curl `-m 8`）：deepseek 401/1.0s、siliconflow 401/1.4s、zhipu 401/5.7s、dashscope 401/0.5s（401 = 域名可达、缺 key）；openrouter 200/1.7s（无需 key 即可读公开模型列表）；`generativelanguage.googleapis.com` 与 `models.inference.ai.azure.com` 直连不可达。
- **OpenRouter 免费池**（2026-12-04 快照）：468 个模型中价格全零的 15 个，上下文最大 `google/lyria-3-pro-preview` 约 105 万，`baidu/ernie-5.5-flash-preview:free` 约 102 万，`google/gemma-4-26b-a4b-it:free` 约 26 万。

### 过程中修掉的两个环境缺陷

1. `C:\Users\35342\.vscode` 是指向 `I:\UserData\35342\.vscode` 的 junction，但目标目录不存在，导致 VS Code 建扩展目录时报 `ENOTDIR: mkdir c:\Users\35342\.vscode`，扩展根本无法安装。补齐目标目录后恢复。
2. 启动器初次把 aider 参数塞进 `$args` —— 那是 PowerShell 自动变量，赋值即失效。改为自定义变量名。

## 五、免费额度的三条路

| 平台 | 入口 | 门槛 | 成熟度 |
|---|---|---|---|
| OpenRouter | `openrouter.ai/keys` | **GitHub 登录即可，免手机号** | 免费池 15 个模型，有速率限制 |
| 硅基流动 | `cloud.siliconflow.cn/account/ak` | 手机号，部分模型要实名 | 新用户赠额度，小模型长期免费 |
| 阿里百炼 / 智谱 | `bailian.console.aliyun.com` / `open.bigmodel.cn` | 实名 | 新用户 token 包 / `glm-4-flash` 免费 |

取用顺序：OpenRouter 先拿（最省事），日常主力仍是本机档，硅基流动与百炼等真正遇到"本机 1.5B 干不了"再补。铺太多平台的结果是 key 分散、额度遗忘。

**注**：以上额度条款随平台政策变化，属可核事实中的易变项，实际以注册时页面为准。

## 六、不做 WSL2 与容器的依据

- 内存 7.4GB，WSL2 最低常驻 2GB；Docker Desktop 官方要求 4GB 以上可用内存，本机在边缘。
- 无可用独显（UHD620 + R7 M440 2GB），容器内无 GPU 加速可言。
- 替代隔离：项目放 `I:\AI\work\<项目名>`、每项目独立 venv、git 分支管版本、删目录即彻底清理。

推论（非事实）：本机 1.5B 模型的实际边际收益集中在"单文件级改写与脚本生成"，跨文件重构会显著劣化。若后续确需 Linux 环境（如 RISC-V 项目的 QEMU 全量复验），应作为独立议题单独评估，不并入日常工作流。

## 七、边界（价值判断，非事实）

这套方案解决的是**连续性**，不是**算力**。它把单点依赖变成三支点，代价是要维护一层自己的运行时。

- 免费额度换的是排队与日限，"免费"不等于"随便用"。
- 本机 1.5B 是能干活的底线，不是能干重活的水平。指望它顶替云模型是自欺。
- 本机档位不产生任何外部请求，代码不出本机——处理班级资料、学生信息一类内容时，这是它相对云端的实质优势。

## 八、首次真实编辑验证与暴露的两个边界

2026-12-04 追加。前七节记录的是"能不能接起来"，本节记录"接起来以后能不能真干活"。

**验证动作**：让本机档给 `calc.py` 增加 `mul(a, b)` 函数。

**成功的一半（可核）**：模型补丁正确，aider 应用到文件，自动生成 commit `8ae6d83 feat: 增加 mul(a, b) 函数，返回两数相乘`，`Sent 787 tokens, received 34 tokens`。这一幕是"agent 壳子 + 自造 token 能改真代码"的实证，不是演示。

**卡住的一半（可核）**：测试源文件由 PowerShell 5.1 的 `Out-File -Encoding utf8` 生成，带 BOM。Python 报 `SyntaxError: invalid non-printable character U+FEFF`；aider 把该报错回灌给模型自纠，模型连试三轮、每轮输出同一份补丁（每轮 `received 34 tokens`），随后 `Only 3 reflections allowed, stopping`。

**归因（分三档）**：

- 可核事实：文件带 BOM 是我写入方式造成的，与 aider 无关；剥掉 BOM 后代码立即正常。
- 我的推论：1.5B 无法感知文件中的 BOM 字节，因此在"有 lint 反馈的自纠环"里只能重复同一动作。这是小模型在此类回路中的真实上限，不是配置错误。
- 价值判断：这类"机器级硬错误"（BOM、行尾、权限）应由人直接修，不该交给小模型自纠；遇到"反复改同一处不生效"，先怀疑硬错误，再考虑换档。

**由此定下的工程规矩**：Windows 上写 Python / JS 源文件禁用 `Out-File -Encoding utf8`（5.1 版带 BOM），改用 `[IO.File]::WriteAllText($p, $s, (New-Object Text.UTF8Encoding $false))`。

### 账本实证：真实负载下的性能落点

同日核对 `I:\AI\logs\usage.jsonl`，aider 六次请求全部如实入账，无漏记：

| 时刻 | prompt | 生成 | 耗时 | 折算 tps |
|---|---|---|---|---|
| 08:15:12（冷启动） | 574 | 4 | 44.5s | 0.09 |
| 08:20:15 | 740 | 34 | 10.1s | 3.37 |
| 08:20:24（非流式） | 345 | 19 | 7.9s | 2.40 |
| 08:20:50 | 935 | 34 | 22.2s | 1.53 |
| 08:21:06 | 1093 | 34 | 14.3s | 2.37 |
| 08:21:23 | 1251 | 34 | 15.1s | 2.25 |

**口径说明（可核）**：单次改写 10–22 秒，首请求因模型冷加载达 44.5 秒。此处的 tps 是"完成 token ÷ 总耗时"，包含 prompt 预填，故远低于纯生成阶段的 12–17 tok/s。推论：本机档在 agent 场景的真实瓶颈不是生成速度，而是 CPU 预填千 token 级 prompt 的成本。

**一处账面澄清**：`usage.jsonl` 中存在 5 条 `model: local / 0 token` 记录（01:18–01:20），系修流式记账缺陷之前的 bench 请求遗留。经核对，缺陷修复后所有流式记录均带真实模型名与正确计数（含本次 25 号记录 `1 prompt / 8 completion`）。历史记录保留不删，以保证账面能还原过程。

## 九、工作副本拓扑与同步规矩（2026-12-04 实测）

这是「信息为什么对不上」的根子，必须记在明面上。

**同一台机器上有三个仓库副本，分别在三个版本上：**

| 路径 | HEAD | 版本 | 用途 |
|---|---|---|---|
| `C:\Users\35342\Doubao\chats\2026-11-29\**new-chat-1**\daometa` | `01716f8` | **1.31.0** | **唯一在用的工作副本** |
| `...\new-chat\daometa` | `f0e4030` | 0.5.2 | 早期快照，停在附属材料归档 |
| `...\new-chat-2\daometa` | `1a2a494` | 0.8.0 | 早期快照，停在 P1-3 平台总线 |

另有一份在云主机（`/home/user/Doubao/chats/38457235185283330/daometa`），是独立克隆，只作临时任务用。

**这解释了两类看起来像"没记住"的现象**：一是读到旧副本会把 0.5.2 的结论当成现状；二是云主机上的产出不进本机，除非 push 后在本机 pull。本轮开头本机就停在 1.28.0，是拉取后才对齐到 1.30.0。

**规矩三条：**

1. **唯一工作副本是 `new-chat-1`**。写文档、改代码、提交，只在这一份里做。
2. **云主机副本只做临时任务**，产出必须 push 到 `origin/main`，回到本机第一件事是 `git pull --ff-only`。
3. **动笔前先看 HEAD**。`git log --oneline -1` 与 `README.md` 的文档版本对不上，说明读到了旧副本，停手。

另两条已踩过的坑：本机 `git config user.name/email` 已设为 `MedianiGray / 3534226279@qq.com`（云主机为空，须 `-c` 传入）；页文件在本机是 `J:\pagefile.sys` 固定 8 GB，不是 C 盘，别按默认路径找。
