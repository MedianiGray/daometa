# resilience —— 让本地栈崩了能自己起来

三个服务的现状是"手工点起来，崩了没人管"。这个目录就是把"演示"变成"设施"的最小一套。

## 文件

| 文件 | 作用 |
|---|---|
| `watchdog.py` | 探测 11434 / 8420 / 8400，谁不在就按顺序拉起来。跨平台，只用标准库 |
| `watchdog.json` | 端口、启动命令、环境变量、日志路径。顺序即启动顺序（上游先起） |
| `install_autostart.ps1` | 注册"每 5 分钟跑一次看门狗"的计划任务 + 登录时跑一次 |
| `power_policy.ps1` | 接电源时合盖不休眠、硬盘不休眠（电池时保持原样） |
| `rotate_logs.ps1` | 日志超过 20 MB 自动切档，保留 3 份 |

## 装法（Windows 本机，按顺序）

```powershell
# 1. 先手动确认三个服务能正常起来（看门狗只负责"拉起"，不负责"第一次配通"）
#    照常启动 infer_server / tokenhub_queue / hubrouter，确认 8400 能回话

# 2. 装自启（会生成 run_watchdog.cmd，注册计划任务，并在启动文件夹放一份）
cd C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa\tools\resilience
powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1

# 3. 电源策略（可选，但笔记本必须做，否则合盖就断）
powershell -ExecutionPolicy Bypass -File .\power_policy.ps1

# 4. 验证
python watchdog.py --status          # 三个都应是 UP
schtasks /Query /TN daometa-watchdog # 看下次运行时间
```

## 手动做掉的两件事

脚本管不到这两样，但它们比脚本更容易让服务半夜消失：

1. **Windows 更新活动时间**：设置 → Windows 更新 → 高级选项 → 活动时间，设成你常开机的时段，避免半夜自动重启。
2. **不拔电源**：`power_policy.ps1` 只改了"接电源时"的行为，拔了电照样会睡。

## 它做不到什么

看门狗能补"进程崩了"，补不了：

- 断电（机器关机，什么都没了）
- 系统更新强制重启后的黑屏等登录（登录后才进 Startup 文件夹那一步）
- 内存耗尽导致的整机卡死（这时候看门狗自己也跑不动）

要真 7×24，得换一台常开设备。这一条写在 `docs/102` 第三节。

## 自测

不需要服务在跑也能验：

```bash
python3 watchdog.py --status     # 打印每个端口 UP/DOWN
python3 watchdog.py --dry-run    # 只报状态，不启动任何东西
python3 -m py_compile watchdog.py
```

`--status` 在服务全不在的机器上会输出三行 DOWN 并退出 0，这是预期行为。

## 日志

- 看门狗自己的日志：`tools/resilience/watchdog.log`
- 计划任务每次的 stdout：`tools/resilience/task.log`
- 被拉起服务的输出：`watchdog.json` 里每个服务指定的 `stdout` / `stderr`

轮转只针对 `I:\AI\logs` 下的 `*.log`。`watchdog.log` 和 `task.log` 不轮转——它们增长很慢，且出问题时正是要看它们。
