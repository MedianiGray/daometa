# R-007 本地模型与 Agent 部署储备调研 · 2026-12-03（CLI-Anything、Ollama、Hermes、PI、OpenJarvis、NemoClaw）· 硅元线参照

> - 编号：R-007（本地模型与 Agent 部署储备调研）
> - 来源：飞书 docx `Eh2GdDbJYouMb2xo1lKcjxYancb`
> - 抽取口径：`docs +fetch --doc-format xml` 取结构化块树后还原为 md；`<title>` 作文档标题、`<h*>` 依次降一级、表格按 `<thead>/<tbody>/<td>` 还原并写标准分隔行、列表还原缩进与序号；未改写、未删节、未摘要
> - 结构：段 80 / 标题 7 / 表 4 张（23 行）
> - 文字守恒：与源 XML 叶子文本逐字比对通过（3861 字，`tools/audit/ref_restore.py --check`）
> - 版式说明：飞书自动编号（`seq-marker`）属版式，不计入正文；图片只留 token
> - 落盘后指纹见 `docs/_ref/_manifest.json`

---

# 本地模型与 Agent 部署储备调研 · 2026-12-03（CLI-Anything、Ollama、Hermes、PI、OpenJarvis、NemoClaw）· 硅元线参照

> 本调研归入硅元线参考储备位，回答「本地跑模型 / Agent、Agent 反控桌面软件」两条外部路径。项目归属、版本、星数来自第三方站点与官方页面交叉核对，与用户原始材料不一致处单列第五节；立项前以 GitHub / PyPI / npm 实拉为准。事实摘引与判断分开标注。

## 一、速览对照

| 项目 | 归属 / 形态 | 定位与已核要点 | 口径状态 |
| --- | --- | --- | --- |
| CLI-Anything | HKUDS（香港大学数据智能实验室），Python，Apache-2.0 | 把仅有 GUI 的桌面软件生成 JSON 优先的命令行外壳（harness），供编码 Agent 打字驱动；CLI-Hub 包管理器按名安装社区外壳；可接 Claude Code、OpenCode、Codex、Copilot 插件 | v0.4.0（2026-06-25），2026-11 月底第三方约 6.6–6.7 万 Star；仓库 2026-03-08 创建；最近 push 2026-09-22，活跃度走低；issue 开启多于关闭。「CLI-Matrix」「115 issue / 227 PR」待复核 |
| Ollama | 本地模型运行底座，跨平台 | 一键拉取并运行开源模型（Qwen、Llama、Mistral 等）；本地 Agent 的推理后端选项之一，另有 vLLM、SGLang、llama.cpp 等 | 成熟底座，作为环境参照记录，不单独立项调研 |
| Hermes Agent | Nous Research，2026-02 发布，MIT；Linux / macOS / WSL2 | 住在自有服务器上的自主 Agent：跨会话分层记忆、离线 cron 调度、自动沉淀可复用技能；内置 47 个工具；一条 curl 安装 | 归属与许可已核；Star 各站点口径差异极大（1.97 万至 26.7 万不等），待复核；Termux 支持未在官方页核到 |
| PI（pi-coding-agent） | 原作者 Mario Zechner；2026-04/05 起归属 Earendil Inc.，仓库 earendil-works/pi；TypeScript / Bun，MIT | 极简终端编码 Agent：默认仅 read / write / edit / bash 四工具，系统提示词 <1000 token；自带模型（BYO model），可配 Ollama 本地模型 | **包名已迁移**：旧 `@mariozechner/pi-coding-agent` 被 `@earendil-works/pi-coding-agent` 取代；Star 各站 8 万–12.3 万（2026-08 至 11），版本号待复核 |
| OpenJarvis | 斯坦福 Hazy Research 与 Scaling Intelligence Lab（SAIL）；本地优先个人 AI 框架；PyPI 1.0.2（2026-05-26） | 五层可编辑原语：Intelligence / Engine / Agents / Tools & Memory / Learning；引擎接 Ollama、vLLM、SGLang、llama.cpp 与云 API；提供 OpenAI 兼容 API 服务；评测把能耗、FLOPs、时延、成本与准确率并列为约束 | 归属与架构已核；用户材料中的 install.sh 一键脚本未在官方页核到，官方路径为 PyPI 安装，待复核 |
| NemoClaw | NVIDIA 开源参考堆栈 | 编排 NVIDIA OpenShell 运行 OpenClaw 自托管网关，把消息平台接到由 Nemotron 等开放模型驱动的编码 Agent；提供引导载入、生命周期管理、镜像加固与版本化蓝图 | 定位已核；「隔离运行环境」「Telegram 远程访问」属网关与部署细节，接入前按官方文档复核 |
| 最小 Python 实现 | PyTorch + Transformers，模式示例 | 加载轻量指令模型（如 0.5B 级），自定义计算器 / 文件搜索等工具并接入 Agent 循环；CPU 可跑演示级闭环，不代表生产能力 | 通用范式记录；模型档位、显存占用与工具循环实现需按实机复核 |

## 二、CLI-Anything 机制与成熟度

**三步链路（事实，据官方与第三方文档）：**
1. 读取目标软件的源码 / 界面与能力面；
2. 由编码 Agent 生成带测试、文档与技能文件的命令行外壳；
3. Agent 通过命令行与 JSON 调用驱动该软件，不再靠截图猜坐标。
- CLI-Hub：`pip install cli-anything-hub`，按名浏览、安装、管理社区外壳；新外壳可提 PR 入库；
- 已核到的外壳示例：GIMP、Blender、FreeCAD、LibreOffice、Inkscape 等；用户材料所列 ArcGIS Pro、Calibre、Stata、思源笔记等 30+ 软件，目录名单待到 CLI-Hub 实拉复核；
- README 口径：约 30 个外壳、2461 项测试通过；第三方沙箱复测 164 项中 157 项通过；生成外壳质量因软件而异；
- 成熟度判断（推论）：v0.4.0 仍属 1.0 前阶段，最近代码推送在 2026-09-22，issue 累积速度高于关闭速度；适合做机制参照与单点试用，不宜直接纳入生产链路。

## 三、本地部署分层

| 层 | 职责 | 候选 |
| --- | --- | --- |
| 推理底座 | 拉取、加载、运行模型，暴露本地推理接口 | Ollama、vLLM、SGLang、llama.cpp；轻量演示可用 Transformers 直载 0.5B 级模型 |
| Agent 内核 | 工具调用循环、记忆、调度、技能沉淀 | Hermes（记忆 + 调度 + 技能）、PI（极简编码循环）、OpenJarvis（五层原语可组合） |
| 部署与治理 | 隔离环境、生命周期、镜像加固、远程接入、审计 | NemoClaw 参考堆栈（OpenShell + OpenClaw 网关）；企业级自托管路径参照 |
| 软件反控层 | 把既有桌面 / 专业软件变成 Agent 可调用的命令行工具 | CLI-Anything 生成外壳 + CLI-Hub 复用；与 MCP 工具化路线互为对照 |

## 四、口径冲突与待复核清单

| 项 | 原始材料口径 | 核对结果与处理 |
| --- | --- | --- |
| PI Agent 包名 | `npm install -g @mariozechner/pi-coding-agent` | 已迁移至 Earendil，新作用域 `@earendil-works/pi-coding-agent`；旧包名可能停更，安装前到 npm 复核最新包名与版本 |
| CLI-Anything 规模 | 6.9 万+ Star、趋势榜第 3、115 待修 issue、227 待合 PR、CLI-Matrix 一句话拼工作流并一键安装 | Star 量级与 v0.4.0 已核（约 6.6–6.7 万）；issue / PR 具体数字、趋势榜名次、CLI-Matrix 功能未在官方与第三方页核到，标待复核，不作为结论引用 |
| Hermes Star 与平台 | 5.28 万+ Star；兼容 Linux / macOS / WSL2 / Termux | 官方核到 Linux / macOS / WSL2；Star 口径冲突大，Termux 支持待官方仓库 README 复核 |
| OpenJarvis 安装 | curl 安装脚本 `open-jarvis.github.io/OpenJarvis/install.sh`，启动 `jarvis` | PyPI 包为 `OpenJarvis`（1.0.2）；一键脚本与 `jarvis` 命令名待复核，以官方 quickstart 为准 |
| 模型与显存 | Qwen2.5-coder:7b 8GB 显存可跑；Qwen2.5-0.5B CPU 可跑 | 属经验性估算，受量化方式、并发与上下文长度影响；实机按目标模型量化档位复核占用 |

## 五、对大道元灵项目的参照价值

**定位判断：**外部本地 Agent 生态参照，对照阶段 3/4 的代理循环、工具接入与部署治理设计；不直接引入现有裸机固件链路。

| 线 | 可对照的点 | 对应本项目位置 |
| --- | --- | --- |
| 硅元 | 分层清晰：推理底座 / Agent 内核 / 部署治理 / 软件反控；OpenJarvis 五层原语把栈拆成可独立优化的字段；PI 的极简工具集与小提示词路线；CLI-Anything 的「源码 → 外壳 → 可调用工具」生成链路；本地优先、云 API 可选 | 对照固件分层与阶段 4 代理 SDK 设计；工具调用循环、记忆与调度模块的外部参照；设备 / 软件能力抽象的又一路径（与 MCP、UIA、WebUSB 并列登记） |
| 道元 | 本地优先对应数据主权与可控性；评测把能耗、成本、时延与准确率并列为一等约束；生成外壳须经测试与人工复核才能进权威版本；第三方脚本安装需先审来源与依赖 | 对照道元四原则、价值定稿与 D-CHECK 合规检查项；引入外部 Agent 栈时的评估维度清单 |
| 合一 | 记忆—调度—技能沉淀的闭环：经验跨会话累积并转成可复用技能；本地轨迹数据反哺学习环；选择本地 / 云协作模式时保留可回退路径 | 对照活体协议、智能体台账与后续 HongClaw / OpenClaw 类框架调研；技能沉淀形态与 R-006 技能仓库调研衔接 |

## 六、风险与待复核清单

- 供应链：一键 curl 安装脚本与全局 npm 包在安装前须审脚本内容、锁定版本与来源；对照最小权限与沙箱隔离；
- 成熟度：CLI-Anything 处于 1.0 前、活跃度走低；Hermes / PI / OpenJarvis 迭代快，版本与包名易变，引用前复核现行状态；
- 能力边界：本地小模型在复杂工具调用上与云端前沿模型存在精度差距（OpenJarvis 论文摘要：直换本地模型个人 AI 任务准确率下降 25–39 个百分点），选型须带实测基准；
- 治理：自托管 Agent 接消息平台与桌面软件，涉及权限边界、操作审计与可回滚；NemoClaw 的镜像加固与蓝图版本化思路可作参照；
- 立项引用前复核：各仓库实时 Star / Fork / 提交活跃度、最新版本号与许可、npm / PyPI 现行包名、官方安装命令。

## 七、来源

- [GStars：CLI-Anything Star 与发布版本](https://gstars.dev/repo/HKUDS/CLI-Anything)
- [ReviewRamble：CLI-Anything 外壳数、测试与许可复核](https://reviewramble.com/github-repos/cli-anything)
- [LockerGnome：CLI-Hub 与外壳机制](https://lockergnome.com/cli-anything-gives-blender-gimp-and-freecad-a-command-line-so/)
- [Hermes Agent 官方站（中文）](https://hermes-agent.org/zh/)；[About 页：归属、发布时间与平台](https://www.hermes-agent.org/about/)
- [PI 仓库归属、npm 包与工具集对照](https://andrew.ooo/posts/pi-coding-agent-minimal-terminal-harness-review/)；[BetterClaw：PI 极简路线与许可](https://www.betterclaw.io/blog/pi-coding-agent-setup)
- [Ollama 博客：OpenJarvis 本地优先框架与集成](https://ollama.com/blog/openjarvis)
- [斯坦福 Scaling Intelligence：OpenJarvis 论文（五层原语与本地—云端差距数据）](https://scalingintelligence.stanford.edu/pubs/openjarvis.pdf)
- [NVIDIA 开发者：NemoClaw 参考堆栈与 OpenClaw 网关](https://developer.nvidia.cn/blog/build-a-secure-always-on-local-ai-agent-with-nvidia-nemoclaw-and-openclaw/)
