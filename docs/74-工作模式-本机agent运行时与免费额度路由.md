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
| 后端档位表 | `I:\AI\config\profiles.json` | 9 档（local、local-q8、or-code、or-cn、or-fast、sf、dashscope、zhipu、deepseek） |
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
