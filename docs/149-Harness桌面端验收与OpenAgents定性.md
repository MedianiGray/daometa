# 149 · Harness 桌面端验收与启动链加固；OpenAgents 定性结案（本地没有可改的对象，但改造路线已定）

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

> 2026-12-07。紧接 `docs/148`。本文结两件：① Harness 桌面端到底起没起、为什么看着像没起；② OpenAgents 那半边为什么不能像 Harness 那样改。**一句话结论：Harness 桌面端早就在跑，只是窗口以"最小化且坐标在屏幕外"的状态创建，截图看不见；OpenAgents 本机没有程序本体，它不是"一个能改模型的客户端"，而是"把别的 agent 装到你机器上再接到云端"的启动器。**

## 一、Harness 桌面端：不是没起，是最小化到 -25600

前一轮反复 `Start-Process` 之后 `EnumWindows` 里找不到标题含 Harness 的窗口，判断成"没起/起了没窗口"。这一轮按 PID 逐个枚举顶层窗口，真相立刻出来：

```
pid=21472 hwnd=3801856 vis=True icon=True cls=C rect=-25600,-25600,-25441,-25573
pid=21472 hwnd=1574480 vis=False icon=False rect=26,26,1178,624
```

- `rect` 的四个负值是 Win32 的**最小化窗口**约定坐标（`-25600 = 0xFFFF9C00`），`icon=True` 即 `IsIconic`；`vis=True` 并不代表"在屏幕上能看见"。
- 另一条 `1574480` 是正常尺寸（1152×598）但 `vis=False` 的隐藏窗口——Electron 的主内容窗。
- 之前按标题匹配失败，是因为被枚举到的那条标题是乱码空串（窗口未完成初始化时 `GetWindowTextW` 取到空）。

一次 `ShowWindow(SW_RESTORE)` + `SetWindowPos` 之后：`vis=True / icon=False`，窗口落在 (120,60)，界面完整可用——左栏是 `deepseek HARNESS`、`新会话 / 插件 / 自动化任务 / 更多`，工作区里已有两个会话：**「在的」12 分钟前、「在的应答测试」16 分钟前**，正文标记 `用量 6.4K tok`、`20:33`。

### 账本对得上

`I:\AI\logs\usage.jsonl` 尾部的两条 20:33 记录，正是 GUI 那次会话：

| ts | model | prompt | completion | route | stream | client |
|---|---|---|---|---|---|---|
| 20:33:08 | `ark/doubao-seed-2-1-turbo-260628` | 175 | 2 | ark | true | `deepseek-harness/0.2.1-rc.3` |
| 20:33:08 | `ark/doubao-seed-2-1-turbo-260628` | 6405 | 2 | ark | true | `deepseek-harness/0.2.1-rc.3` |

175 + 6405 ≈ 6.5K，与界面上的 `6.4K tok` 一致。第二条 6405 pt 是 system prompt + 全套工具定义——**证明 GUI 侧不是只有"能出字"，agent 的 tool 定义也原样透传到了 8400**。也就是说：桌面端不登 DeepSeek 账号、不花余额，走本地网关出字，这件事在 GUI 上已经发生了，不是只有 CLI 能。

## 二、启动链加固：两件小工具，把"看不见"变成"一眼可见"

问题不在能不能跑，在**每次启动都落进最小化**，人点完图标以为没反应。补两个纯 ASCII 脚本：

**`tools/harness/focus_harness.ps1`** — 轮询 `Get-Process 'DeepSeek Harness'` 直到出现非零 `MainWindowHandle`（默认 60 s），`IsIconic` 就先 `SW_RESTORE` 再 `SW_SHOW`，`SetWindowPos` 到 (120,60,1160,760)，`BringWindowToTop` + `SetForegroundWindow`，最后回 `focus=ok hwnd=<十进制>`。

**`tools/harness/start_harness.cmd`** — 原有逻辑（先 `mkdir %USERPROFILE%\.dsh` 再启 exe、8400 未起给提示）不动，`start` 之后追加一行调用上面的脚本。这样"双击启动 → 窗口自己到前台"。

**`tools/harness/check_harness.ps1`** — 六项一体检，退出码 0/1：

| # | 检查 | 判据 |
|---|---|---|
| 1 | 8400 | `Get-NetTCPConnection -LocalPort 8400 -State Listen` |
| 2 | patch 一致性 | live `~/.dsh/cordis.patch.yml` 与仓库正本 SHA256 相同 |
| 3 | 合成树 | `dsh.cmd --profile headless --dump-config` 里出现 `hub8400` |
| 4 | 默认模型 | dump 中 `agent-default-model` 附近 200 字符内有 `hub8400` |
| 5 | 账本 | `usage.jsonl` 末 400 行有 `deepseek-harness`，打印最后一条 ts/route/model/tok |
| 6 | 桌面壳 | 进程数、有窗口者数量、总内存 |

实跑输出（本轮）：

```
[ok] hub 8400 listening pid=5964
[ok] patch in sync sha256=4FD9B6C53D80
[ok] composed config carries provider hub8400
[info] route-prefixed model ids seen in dump: 7
[ok] agent-default-model -> hub8400
[ok] last harness call 2026-12-07T20:33:08 route=ark model=ark/doubao-seed-2-1-turbo-260628 tok=6407
[ok] desktop shell running procs=5 with-window=1 memMB=580
[PASS] harness retrofit healthy
```

一处读数的口径要记住：`with-window=1` 只说明**存在**主窗口句柄，不代表它没被最小化——这正是第一节那个坑。要看"能不能看见"，得再看 `IsIconic`，所以脚本第 6 项在有窗口时仍会提示"no window handle → 跑 focus_harness.ps1"的姊妹情形。

## 三、OpenAgents：本机没有可改的对象

再核一遍（比上一轮更细）：

- 安装位：`I:\ProgramFiles` 只有 `CodeArts Agent`、`OpenSSH`；`I:\Users\35342\AppData\Local\Programs`、`C:\Program Files`、`C:\Program Files (x86)` 无匹配。
- 卸载表三处（HKLM / WOW6432Node / HKCU）：只有 `OpenSSH 10.0.0.0` 与 `CodeArts Agent 26.11.400`。
- 快捷方式：开始菜单与公共桌面只有 `CodeArts Agent.lnk`。
- AppData：`%APPDATA%\OpenAgents`（2026-11-24 15:49）、`%LOCALAPPDATA%\openagents-updater`（2026-11-06），`%APPDATA%\codearts-agent`（12-05）。

结论与上一轮一致：**程序本机不存在**，残留的只是 Chromium 用户数据与更新器缓存。

## 四、它是"云工作空间 + 帮你装别的 agent"，不是"能改 base_url 的壳"

查官方文档（openagents.org，2026-12-04/07 更新）确认其架构：

- 两个产品：**Workspace**（浏览器里的共享空间，云端智能体托管跑，零安装）与 **Launcher**（桌面应用，把 Claude Code / Codex / Aider / OpenCode 这类 agent 装到你的机器上，再接到工作空间）。
- 安装只有两条路：Launcher（macOS/Windows/Linux）或 `agn` CLI（`irm https://openagents.org/install.ps1 | iex`）。
- 平台 Apache-2.0，可自托管 workspace server 与 launcher。
- 本地 agent 的模型**配置在它包的那个 agent 里**，不在 OpenAgents 壳里；工作空间自己的 LLM 路由器才有 `ROUTER_LLM_*`（含 `ROUTER_LLM_BASE_URL`，仅 `provider=openai` 时生效，且属于自托管服务端变量）。

这就解释了为什么它不能照 Harness 的路子改：**Harness 自己是 LLM 客户端，改 provider 就完事；OpenAgents 是编排层，模型凭证与端点由被它启动的 agent 持有。** 想让 OpenAgents 走 8400，必须落在"被包的那个 agent"上。

## 五、改造路线（对象装上以后，三步）

1. **装本地腿**：Launcher（GUI，图形化装 agent）或 `agn` CLI（终端/服务器）。二选一，不必都装。
2. **选一个支持 OpenAI 兼容端点的 agent**：OpenCode 是文档里明确"可接入任意服务商"的那个；Codex/Claude Code 系要看各自是否吃自定义 base_url。选定后把 provider 指向 `http://127.0.0.1:8400/v1`，模型填 `ark/doubao-seed-2-1-turbo-260628`（或 `pro/`、`kimi/`、`glm/` 任一条已入册前缀），key 随便给（8400 不校验）。
3. **配对**：工作空间用**配对码**把机器连进来。这一步要登录 openagents.org（Google/GitHub/邮箱）——**属于身份操作，只能本人做**，我做不了也不该代做。

判据说明：第 1 步是"装一个本机没有的程序"，会改动系统；第 3 步必然要登录。所以这条线到"装与配对之间"为止，由用户点头再动，不凭猜装一个来路不明的二进制——这正是 `docs/148` §八留下的那条边界，本文只是把它写实。

## 六、产物

- `tools/harness/focus_harness.ps1`（新，纯 ASCII）
- `tools/harness/check_harness.ps1`（新，纯 ASCII，六项体检）
- `tools/harness/start_harness.cmd`（改：启动后调用 focus）
- `I:\AI\logs\usage.jsonl`（证据：20:33 两条 harness 记录）
- 截图：`%TEMP%\ps_shot.jpg`（桌面端界面，含两个会话与 6.4K tok 标记）

**提交凭证**：`549b9d4`（本文件与 `focus_harness.ps1`、`check_harness.ps1`、`start_harness.cmd` 改动、版本日志 1.66.24 同批入库）
