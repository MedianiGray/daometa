# R-003 Windows-MCP 储备调研 · 2026-12-02（硅元线参照）

> - 编号：R-003（Windows-MCP 储备调研）
> - 来源：飞书 docx `Qgt2dCea5okuNOxLFoqczi4vnLe`
> - 抽取口径：`docs +fetch --doc-format xml` 取结构化块树后还原为 md；`<title>` 作文档标题、`<h*>` 依次降一级、表格按 `<thead>/<tbody>/<td>` 还原并写标准分隔行、列表还原缩进与序号；未改写、未删节、未摘要
> - 结构：段 65 / 标题 11 / 表 5 张（26 行）
> - 文字守恒：与源 XML 叶子文本逐字比对通过（2880 字，`tools/audit/ref_restore.py --check`）
> - 版式说明：飞书自动编号（`seq-marker`）属版式，不计入正文；图片只留 token
> - 落盘后指纹见 `docs/_ref/_manifest.json`

---

# Windows-MCP 储备调研 · 2026-12-02（硅元线参照）

> 本调研归入硅元线参考储备位，与 HongClaw 鸿爪、影音互动 AI 多设备方案并列。性质：外部项目调研参照，非本项目编码任务；外部数据来自第三方站点与 PyPI，星数、用户量等口径需立项前复核。事实摘引与判断分开标注。

## 一、项目速览

|  |  |
| --- | --- |
| **仓库** | CursorTouch/Windows-MCP（github.com/CursorTouch/Windows-MCP），作者 Jeomon George；同作者另有 Android MCP、macOS-MCP |
| **定位** | 轻量级开源 MCP（Model Context Protocol）服务器，把 AI 智能体接到 Windows 操作系统，完成文件导航、应用控制、UI 交互、QA 测试等桌面任务 |
| **语言与许可** | Python 主写；MIT 许可，可商用、可修改、可再分发，保留版权与许可声明即可 |
| **规模口径（第三方统计）** | 2026 年 11 月底第三方榜单与 PyPI 页交叉显示约 1.20 万至 1.23 万 Star、Fork 约 1.3k、贡献者数十人；不同计数器日期与口径不同，用户提供的 12.3k 为量级近似，**立项前以 GitHub 主页实时数据为准** |
| **支持系统** | README 列 Windows 7 / 8 / 8.1 / 10 / 11；打包分类器较保守，主要声明 Windows 10 / 11 |
| **运行时与接入** | Python（README 称 3.13+，打包元数据要求 ≥3.14，以安装器实际约束为准）；经 uvx 安装；可接 Claude Desktop、Claude Code、Codex、Cursor、VS Code、Windsurf、Gemini CLI 等任一支 MCP 的客户端；传输支持 stdio、SSE、streamable-http |
| **两个 PyPI 包名** | `windows-mcp`（较新，0.8.x）与 `windows-mcp-server`（0.5.x）；接入命令以 README 与当前包为准 |

## 二、技术原理：读可访问性树，不靠截图猜坐标

**事实：**项目底层走 Windows UI Automation（UIA），经 comtypes、pywin32 调用；流程分两段：
1. **读（机器到人）：**服务端遍历前台窗口的 UIA 树，把按钮、输入框、菜单等元素连同名称、控件类型、automation ID 转成文本快照返回给模型；模型不需要视觉模型，也能读懂界面。
2. **做（人到机器）：**模型从快照里选定目标元素，服务端再对该 UIA 元素执行点击、输入、按键等动作；窗口移动不会使目标失效，因为寻址依据是树中位置而非屏幕坐标。
**与视觉方案的对比（判断）：**截图加视觉模型的路线要解决图像理解、空间定位与坐标稳定性问题；UIA 路线用结构化语义寻址，更准更省推理，但只能看到应用主动暴露给无障碍层的内容。浏览器 DOM 模式（use_dom）可聚焦网页内容、过滤浏览器控件，支持 Chrome / Edge / Firefox，Firefox 走 IAccessible2 兜底。

## 三、核心能力与工具集

**事实：**README 与 PyPI 列出约 25 个工具，分组如下：

|  |  |
| --- | --- |
| 界面读取与状态 | State-Tool 组合快照（活动应用、可交互 / 文本 / 可滚动元素，可选标注截图）；OCR-Tool 用 Windows 内置 OCR 提取区域文字；Screenshot-Tool 全屏或区域截图 |
| 鼠标键盘 | Click-Tool（单 / 双 / 三击）、Type-Tool 输入、Key-Tool 单键、Scroll-Tool 横竖滚动、Drag-Tool 拖拽、Move-Tool 移动指针、Clipboard-Tool 系统剪贴板读写 |
| 窗口与进程 | 窗口管理；Process-Tool 列进程或按名 / PID 结束；应用启停 |
| 命令与文件 | PowerShell / Shell 执行、文件导航；Scrape-Tool 抓网页信息（带 SSRF 防护）；另有通知、音频控制等工具 |
| 资源与配置 | 资源 URI：当前工作目录、安全配置（被拦命令、参数、操作符、允许路径）；可装成登录计划任务自启，日志落在用户目录 |

## 四、安全口径、限制与需要标注的冲突

### 4.1 命令安全层（README 自述）

- 拦截危险命令：format、shutdown、rm、del、regedit、net 等；
- 拦截注入风险参数：-enc、-encodedcommand、--exec 等；拦截命令串联操作符（分号、反引号）；
- 工作目录限制在用户主目录与服务工作目录；命令长度上限 2000 字符。

### 4.2 真实限制（评测与文档交叉）

- **无沙箱：**服务以启动它的用户权限驱动真实桌面，README 未描述应用白名单、动作确认步或独立权限模型；智能体的触达范围即该用户的系统权限范围。
- **界面盲区：**自绘画布、游戏、部分 Electron 界面若不暴露 UIA 提供方，对智能体不可见；主 State-Tool 不以截图兜底。
- **语言依赖：**建议 Windows 默认显示语言为英文；非英文环境需关闭 App-Tool，应用管理覆盖面下降，本地化元素名称的退化程度文档未充分说明。
- **输入工具边界：**Type-Tool 面向文本输入，不适合在 IDE 中写代码（整段键入而非结构化编辑）；段落内局部文本选取仍依赖无障碍树，属待改进项。
- **遥测存疑：**依赖中含 posthog 分析组件，README 未说明发送内容、目的地与关闭方式；接入长期运行环境前需自行核查。

### 4.3 口径冲突（如实记录，不替来源圆场）

| 项 | 口径 A | 口径 B 与处理 |
| --- | --- | --- |
| 动作延迟 | README：相邻动作间隔 0.2–0.5 秒，不含模型思考时间 | 较早 PyPI 版：端到端单动作 1.5–2.3 秒，随应用数量、负载与模型推理速度变化；二者口径不同（纯动作执行 vs 含推理），引用时分开写 |
| Python 版本 | README：3.13+ | 打包元数据：≥3.14；以安装器实际解析结果为准 |
| 星数 / 用户量 | 第三方榜单约 1.20 万 Star；README 自报 Claude 目录 200 万+ 用户 | 用户量为项目自报、非独立测量；Star 以 GitHub 主页实时计数为准 |

## 五、同类与相邻方案（仅登记，不展开选型）

|  |  |
| --- | --- |
| Pathlight MCP | 把桌面应用与浏览器转成可导航无障碍树，覆盖原生应用、系统对话框、旧软件、控制面板；Chromium 系走 CDP |
| SOAR Desktop MCP | UIA 读树，desktop_snapshot 取元素 ref，再 desktop_click 等语义动作 |
| nexus-windows | 后台运行的 Windows 计算机使用 MCP，用户保留鼠标键盘与前台窗口；Windows 10/11，MIT |
| dsh-computer-use-win | DSH 生态的 Windows 桌面引擎，22 个工具，UIA 树 + 裁剪截图 + OCR 词框，鼠标键盘与语义动作并存 |
| Microsoft Windows 365 for Agents | 官方 MCP 服务器，控制云 PC：鼠标键盘、截屏、命令执行、Edge 浏览器自动化、UIA 语义检查；预览阶段 |
| UFO²（论文参照） | 面向 Windows 桌面的多智能体 AgentOS：宿主智能体拆解协调，应用专用智能体配原生 API 与统一 GUI-API 动作层；UIA 与视觉解析混合；隔离虚拟桌面内执行 |

## 六、对大道元灵项目的参照价值

**定位判断：**Windows-MCP 是 Windows 上位机侧的 Python 服务，与本项目 RISC-V 裸机固件不在同一运行时；只作架构与治理参照，不直接引入工程链路。对照三线归位如下：

| 线 | 可对照的点 | 对应本项目位置 |
| --- | --- | --- |
| 硅元 | UIA 把界面元素抽象成带名称、类型、automation ID 的可寻址对象，与设备注册表、统一驱动接口「对象—接口—能力」的抽象思路同构；MCP 把自然语言指令转成结构化工具调用，是上位智能体接系统的协议样板 | 对照 P0-5 设备注册表、driver_t 统一接口；阶段 2 SDL 服务描述 / 服务发现；阶段 4 AI 代理、microGPT 上位接入参照 |
| 道元 | 命令黑名单、参数拦截、目录限制、长度限制是「相克相成」「最小权限」在命令入口的落地形态；其无沙箱、权限即用户权限的反面，正是能力模型要提前设防的位置 | 对照 P0-3 能力令牌五原语与委托收敛；E16 沙箱隔离；D-CHECK 治理检查项；四原则中的有无相生、相克相成 |
| 合一 | 读—选—做闭环是「思想落成行为」的一种现成形态：模型理解意图，服务端执行动作；但闭环必须挂在权限与审计之上才成体系 | 对照活体协议与智能体台账；后续智能体框架调研（HongClaw）的上位机侧补充参照 |

## 七、风险与待复核清单

- 立项引用前复核：GitHub 实时 Star / Fork / 贡献者、最近提交活跃度、open issues 与 PR；
- 核查 posthog 遥测去向与关闭开关，确认是否有数据外发；
- 在非英文 Windows、自绘界面、Electron 应用上实测覆盖率，判断 UIA 盲区对目标场景的影响；
- 若未来做上位智能体接入，权限模型（能力令牌、动作确认、审计留痕）需先于工具集落地；
- MIT 许可可商用，但再分发时须保留版权与许可声明；思想文档与工程代码的许可分层仍按本项目既定体系执行。

## 八、来源

- [PyPI：windows-mcp-server 0.4.0（工具集、安全层、系统支持、许可）](https://pypi.org/project/windows-mcp-server/0.4.0/)
- [PyPI：windows-mcp 0.8.7（仓库 Star / Fork / Issue 统计）](https://pypi.org/project/windows-mcp/0.8.7/)
- [MCP Toplist：Windows MCP 榜单与注册表收录情况](https://mcptoplist.com/server/io.github.CursorTouch/Windows-MCP)
- [Hysen Labs：原理、限制、依赖与延迟口径分析](https://hysenlabs.com/en/projects/cursortouch-windows-mcp)
- [Top AI Repos：Star / Fork / 贡献者与趋势](https://topairepos.com/repos/CursorTouch/Windows-MCP)
- [UFO²: The Desktop AgentOS（桌面智能体架构论文参照）](https://openreview.net/pdf/480181d05d662b8858afdba83246a9ff756836fe.pdf)
