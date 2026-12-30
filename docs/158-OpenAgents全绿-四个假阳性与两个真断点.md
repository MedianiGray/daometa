# 158 · OpenAgents 全绿：三个真断点、一次探针假阳性、一个凭据假阳性

> **已被 `docs/204-三家壳接入总账-20261230.md` 收编为分册（2026-12-30）**：结论已上提进总账 §二（判据表）、台阶进 §四；本文保留全过程细节与原始证据，正文未改。

日期：2026-12-08　执行机：本机 Windows
上游：`157-剩余三问收口-自愈脚本与豆包封口.md`、`156-OpenAgents三处断点定案-控制面运行时模型名.md`

## 零、结论先说

`tools\openagents\repair_all_openagents.ps1 -CleanToken` 在本机跑出 **ALL PASS / exit 0**：

```
managed-node        PASS  node.exe v24.22.1 (22.19+/24 floor)
dsh-token           PASS  platform records commented out
control-plane       PASS  127.0.0.1:8470, daemonPid=27784
env:opencode-hub    PASS  written
env:deepseek-hub    PASS  written
agent:deepseek-hub  PASS  state=running model=ark/doubao-seed-2-1-turbo-260628
agent:opencode-hub  PASS  state=running model=hub8400/ark-turbo
reply:opencode-hub  PASS  got pong ope-121327
reply:deepseek-hub  PASS  got pong dee-121328
ledger:opencode-hub PASS  rows=2 client=opencode/*
ledger:deepseek-hub PASS  rows=3 client=deepseek-harness/*
```

两条腿都真的走到 8400 并落账：opencode 2 行、dsh 3 行，`client` 标签各自带版本号。
上一轮"脚本写好了但没跑"留下的三个问号，这一轮全部有了答案——**其中两个是我们自己的检查方法错了，不是被检查的东西错了**。

## 一、假阳性其一：Node 冒烟判死了一个健康的 node

第一遍跑出来：

```
managed node: exists=True version=BADEXIT usable=False
... 下载 37.7 MB → 备份 → 安装 → after install: version=BADEXIT
FAIL: installed node still unusable (check antivirus quarantine / disk)
```

但同一个 `node.exe` 直接执行是好的：

```
& 'C:\Users\35342\.openagents\nodejs\node.exe' --version   ->  v24.22.1
```

原因在探测实现：`Start-Process -RedirectStandardOutput ... -Wait -PassThru` 在 PS 5.1 下对**秒退的控制台程序**给出的 `ExitCode` 不可靠（拿到 -1），于是每次都被判 `BADEXIT`。改成调用运算符直接捕获 stdout：

```powershell
$out = (& $exe --version 2>&1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0) { return ('BADEXIT:' + $LASTEXITCODE) }
```

修完立刻 `version=v24.22.1 usable=True / PASS ... Nothing to do`。

**判据（新增）**：探针报"对象坏了"之前，先用一条最朴素的方式验证对象本身。探针失败 ≠ 被探对象失败；这次的代价是一次 37 MB 的无谓下载与一次备份文件。

## 二、真断点其一：孤儿 daemon 抢同一份 dsh profile

第一次"看起来能跑"的链条里，deepseek 那条彻底卡住：11:52 起 dsh 只写了 profile 就再无输出，7 分钟后被我们杀掉，退出码 `4294967295`（0xFFFFFFFF），adapter 只能发一句 `DeepSeek Harness failed (unknown)`。

证据链：

- `node.exe agent-connector.js` 有两个：pid 27784（09:52 起，一直在跑）与 pid 35928（11:54:56 起，后来自己退出）。
- 两个 daemon 都收到了同一条 workspace 消息，各自拉起一个 dsh，指向同一个 `dsh-homes\...` profile 目录。
- 第二个 daemon 的 node 运行时来自 `I:\UserData\35342\DevCache\.openagents\nodejs`，与主实例不同根；它不是"重启后的新 daemon"，而是**额外多出来的一个**。

根因不是 OpenAgents 的 bug，是我重启姿势的 bug：`start_openagents_control.ps1 -Restart` 只杀 `OpenAgents*.exe`，**没杀 node daemon**。UI 死了、daemon 活着，于是旧 daemon 继续服务，新实例又拉一个 daemon。

处置：

```powershell
Get-Process -Name OpenAgents,'OpenAgents-1.1.19-win-x64-portable' | % { $_.Kill() }
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
  ? { $_.CommandLine -like '*agent-connector.js*' } | % { Stop-Process -Id $_.ProcessId -Force }
```

并加一条更重要的策略：**控制面已经健康就不重启**。探一下 `/status`，能通就直接用；重启一次 5 分钟且要冒上面这个竞态，没有任何收益。

**判据（新增）**：重启一个"UI + 后台守护进程"两段式的应用，要按进程树杀，不能按进程名杀。名字只覆盖看得见的那一半。

## 三、真断点其二：写 env 触发 reload，紧接着的 stop/start 把它按死

清完 daemon 之后跑第二遍，deepseek 通了，opencode 却是 `state=stopped`，探针无人应答。daemon.log 把时序写得很清楚：

```
04:05:53 Reload: restarted 'deepseek-hub' (config changed)     <- 写 env 触发
04:05:54 Command: stop opencode-hub
04:05:57 Command: start opencode-hub — already running, skipping   <- start 打在旧标志上
04:05:58 WARNING: opencode-hub adapter did not exit after stop — force-releasing slot
04:06:01 WARNING: opencode-hub adapter did not exit after stop — force-releasing slot
04:06:02 opencode-hub adapter stopped (state: stopped)
```

也就是说：`/agents/env` 写入后 daemon 自己会 reload 并重启 adapter；脚本紧接着 `stop` 再 `start`，`start` 撞上"已在运行"被跳过，最后那次 `stop` 收尾把它按死。

处置：**不再盲目 stop/start**。先读 `/agents`，只在 `state != running` 时发 `start`；然后在 150 秒内轮询，要求 `state=running` **且** `health.ready`（旧判据只看 `health.ready`，于是 `state=stopped` 也能 PASS——这也是一个假阳性）。

## 四、假阳性其三：一条消息就算两条腿都通

旧探针：两个 agent 共用一个 stamp，只要 workspace 里出现任意一条含 stamp 的消息就判 PASS。12:05 那次 opencode 死了、deepseek 答了，脚本照样 `[PASS] reply`。账本判据也只看"行数变多"，且是在写盘瞬间读的，会跟写入竞态。

改成三条硬判据：

1. 每个 agent 一条**独立 stamp**（`pong ope-HHMMSS` / `pong dee-HHMMSS`）。
2. 回复按 `senderName` 归因：必须出现 `senderName=<agent>` 且内容含**它自己的** stamp。
3. 账本按**时间**过滤（`ts >= probeStart`）再按 **client 前缀**归属：`opencode/` ↔ opencode-hub，`deepseek-harness/` ↔ deepseek-hub。行数差有竞态，时间戳没有。

由此得到的证据才有意义：opencode 2 行、dsh 3 行，各自 client 带版本号。

## 五、假阳性其四（凭据侧）：按顶层键扫描，扫了个空

`clean_dsh_platform_token.ps1` 第一版把 `deepseek-account-platform:` 当**顶层键**找，于是永远"already clean"。真实结构是两层：

```yaml
version: 1
records:
    client-connection/browser-session:
        kind: ...
    deepseek-account-platform/device:
        kind: ...
    deepseek-account-platform/default:
        kind: ...
```

处置：改为"按前缀 `deepseek-account-platform/` 匹配记录名，整段子树逐行注释（保留缩进），空行跳过，遇到缩进不深于起始行就停"。校验三重：

- `after: live-target=0 browser-session=1`
- PyYAML 真解析：`yaml-ok keys=client-connection/browser-session`（`pip install pyyaml` 装的）
- 备份 + `-Restore` 实测还原

实跑结果：`commented 10 line(s)`，备份 `C:\Users\35342\.dsh\.credentials.yaml.bak-20261208-120545`。browser-session 的 secret 原样保留——dsh 的本地 UI 不受影响，云端平台token 那条暗门关了。

**判据（新增）**：验证"某个键不存在"之前，先打印文件真实层级。我们的正则只认自己想象的结构时，"已清理"与"没找到"长得一模一样。

## 六、这一轮沉淀的四条判据

1. 探针失败先怀疑探针：最朴素的方式（直接执行一次）能证伪它。
2. 两段式应用按进程树杀；控制面健康就不要重启。
3. 会触发 reload 的写入之后，不要叠加 stop/start；先读状态，只补 start。
4. "通没通"要按身份归因（sender + client + 时间），不能按"有动静"归因。

## 七、产物

| 文件 | 本轮改动 |
|---|---|
| `tools/openagents/fix_managed_node.ps1` | 冒烟改用调用运算符；不再假报 BADEXIT |
| `tools/openagents/clean_dsh_platform_token.ps1` | 按 `records:` 真实层级重写；前缀子树注释；PyYAML 校验；Restore |
| `tools/openagents/start_openagents_control.ps1` | 健康优先不重启；`-Restart` 杀 UI + node daemon；超时参数化 |
| `tools/openagents/repair_all_openagents.ps1` | 先读状态再 start；`state=running && health.ready`；每 agent 独立 stamp；账本按时间+client 归因 |
| `C:\Users\35342\.dsh\.credentials.yaml` | `deepseek-account-platform/*` 两段记录共 10 行已注释（备份在旁） |
