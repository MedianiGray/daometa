# 173 · 回收 WinSxS、灭掉黑窗、把两套清理软件的本事并进 memsched

> **已被 `docs/202-内存与进程总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二，实测数字并进 §四；本文保留全过程细节与原始证据，正文未改。

日期：2026-12-09
对象：`C:\Windows\WinSxS`、豆包「剪映 MCP」控制台链、`memsched.py`、`stack_control.ps1`。

用户这一轮三句话：回收 WinSxS；使用过程中不能有 `system32\cmd.exe` 弹窗；
微软电脑管家和 Mem Reduct 既然常驻，就把它们对内存的做法学过来、改到自己的调度里。

## 一、WinSxS：跑了，回收 ≈ 0，原因在 DISM 的规则

08:01 提权启动 `tools\stack\clean_winsxs.cmd`，08:08 结束（DISM 日志 `Reboot required=no`）：

```
2026-12-09T08:08:19 6.58 GB     <- 清理前的 C 盘
C free = 6.57 GB                <- 清理后
```

**没有变多。** 判据：`Dism /StartComponentCleanup` 只删"被取代 **且** 超过 30 天"的组件，
这台机的组件都是近期更新装上的，没有够格被删的旧副本。所以"WinSxS 能回收几个 GB"
在这台机上不成立——不是命令没跑，是规则不删。

下一步只有两个选择（都要再点一次 UAC）：

| 手段 | 能拿多少 | 代价 |
|---|---|---|
| `Dism /Online /Cleanup-Image /AnalyzeComponentStore` | 先看到"实际可回收"数字 | 无 |
| 同命令加 `/ResetBase` | 通常 0.5~2 GB | 之后不能卸载已装更新 |

`clean_winsxs.cmd` 已改成先打 `AnalyzeComponentStore`，需要激进时运行
`clean_winsxs.cmd reset`。**不建议为了几 GB 现在就 ResetBase**：C 盘真正的大头不在 WinSxS。

C 盘现在 6.57 GB，账已经算过：`Windows` 24 GB 是系统本体，`Program Files*` 10 GB 已装软件，
`.openagents` 4.84 GB 是 20 个 CLI 运行时 + kiro 副本，`C:\AI` 1 GB 是故意留在 SSD 的模型。
能动的只剩"迁 `.openagents\runtimes` 到 I 盘 + junction"，那是另一个工程，不在本轮。

## 二、黑窗：7 个进程全灭，4 分钟没有复活

```
targets=7
killed 12916 cmd.exe     <- cmd /d /s /c jianying-mcp
killed 10180 node.exe    <- npx-cli.js --package=@capcut/jianying-mcp
killed 8412  cmd.exe     <- 那个 system32\cmd.exe 空窗
killed 13984 node.exe    <- jianying-mcp.cjs
killed 8796  node.exe    <- server.mjs --standalone
killed 6868  node.exe    <- JianyingHubMCP server.mjs --shared-backend
killed 5524  node.exe    <- JianyingHubMCP gateway.mjs
remaining=0   cmdWins=0
```

4 分钟后复查：`respawn=0`、`cmdCount=0`。**当前这层黑窗已经不存在了。**

判据：这条链是豆包客户端的 MCP 插件在启动时拉起的，父进程是 `Doubao.exe --type=utility`，
不在任何 `Run` 键、启动文件夹或计划任务里；所以杀掉之后不会像服务那样自动重来，
只有当客户端再次调用「剪映」工具时才会重新拉起。要永久不弹，只能在豆包插件设置里停用该插件；
它的注册项不在 `Preferences`、不在 `.doubao\agent_mode` 的 120 个 json 里，属于客户端内部状态，代改不了。
如果再冒出来，一条命令就能再灭一次（脚本已在 logs 侧留了完整命令行判据）。

## 三、把 Mem Reduct / 微软电脑管家 的本事并进 memsched

「学它们」这件事，代码里其实早写明了：PC Manager 的加速就是四个调用

1. `EmptyWorkingSet` / `SetProcessWorkingSetSize`
2. `NtSetSystemInformation(MemoryPurgeStandbyList)`
3. `SetSystemFileCacheSize`（我们故意不用，它和系统文件缓存打架）
4. `SetProcessInformation(ProcessMemoryPriority)` 降内存优先级

`memsched.py` 原来的 `--deep` 就是 1+2+4。这一轮补的是它们的**判断方式**，不是动作。

新增三项：

| 新东西 | 做法 | 为什么 |
|---|---|---|
| `meminfo()["commit_pct"]` | 用 `ullTotalPageFile/ullAvailPageFile` 算提交率 | 决定"还能不能再开程序"的是提交上限，不是可用物理 |
| `--smart` | 提交率 ≤ `--on`（默认 80）**且** 可用 ≥ `--low` 就直接跳过；否则只清"近 0.25 s 没吃 CPU 且不是前台窗口"的进程；两次动作之间至少 `--interval`（240 s） | 这一条同时否掉两种错：按定时器盲清、清掉正在用的那个 |
| `--boost` | 手动一键：降优先级 + 清工作集 + 清 standby，跑完打一行账 | 对应管家的"立即加速"按钮 |

实测：

```
# 高门槛，应当什么都不做
smart: skip commit=46% free=1664MB (gate 90% / 400MB)

# 压低门槛强制跑，验证筛选逻辑
[08:12:21] smart: commit=46% free=1663->1681MB (+18) trimmed=8 skipped=3

# 一键加速（普通令牌，purge 无权限，这符合预期）
[08:25:33] boost start: commit=45% free=1115MB
deep: 1115 -> 1405 MB (+290)  demoted=13 trimmed=23 purge=no-privilege
```

`stack_control.ps1 -Start` 里的内联循环已从 `--auto --low 300` 换成
`--smart --on 80 --low 400 --interval 240`，仍是 5 分钟一轮、8 小时自退。

桌面新增 `daometa 加速.lnk`（`WindowStyle=7`，无控制台），跑 `tools\stack\boost_memory.ps1`，
日志 `I:\AI\logs\mem_boost.log`。顺手把两处日志重定向从 PowerShell 默认的 UTF-16 改成 UTF-8
（`*>>` 会写 UTF-16，日志工具读起来像二进制）。

## 四、两套常驻的现状（只报，未代改）

| 软件 | 常驻方式 | 现状 |
|---|---|---|
| 微软电脑管家 | Windows 服务 `PCManager Service Store`，`StartMode=Auto` | 3 个进程约 254 MB；它和 Mem Reduct 功能重叠，关服务要管理员 |
| Mem Reduct | 不是自启（Run/任务里都没有），当前进程是提权起的 | `Access is denied`，普通会话杀不掉；右键托盘退出即可，重启后不会再自己回来 |

判据：**"能清内存"不等于"该常驻"**。现在这套判断已经在 `--smart` 里，两个第三方常驻属于重复建设；
但它们的清理动作比我们更激进（会清 standby），留着反而拉高磁盘读。建议各留一个手动用的即可。

## 五、依据分级

- **[可核]** DISM 时间线与 `Reboot required=no`、C 盘 6.58/6.57 GB、7 个进程 PID 与命令行、
  4 分钟后 `respawn=0`、`--smart` 两行输出、`--boost` 的 1115→1405 MB、`purge=no-privilege`，
  均来自本轮实测，落在 `I:\AI\logs\`（`winsxs_clean.log`、`dism_check.txt`、`kill_jianying.txt`、
  `respwn_check.txt`、`memsched_test.txt`、`mem_boost.log`）。
- **[推论]** "提交率才是能不能再开程序的判据""清正在用的进程就是卡顿的来源"是机制推断，
  与 docs/168、docs/172 的判据同源，可复测。
- **[价值判断]** "不值得为 WinSxS 去 ResetBase""两套清理软件留一个手动"是取舍建议。

## 后续

清理之后转回 agent 铺开主线，27 类的末段（goose / mini-swe-agent / amp / antigravity / openworker / hermes / nanoclaw）
收官记录见 [docs/174](174-27类收官-镜像三跳与四家直装.md)：gh-proxy 的三跳用法、四家直装、hermes 三处补丁与搬家到 I 盘。
