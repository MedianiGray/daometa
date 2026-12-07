# tools/selfloop — 自循环一条命令复验

把「壳内三腿 → 8400 → 上游」这条链一次验完：不登录、不花钱、不需要管理员。

## 用法

```powershell
# 清单 + 三条云/本机路由 + 桌面 DeepSeek Harness
powershell -File daometa\tools\selfloop\check_selfloop.ps1

# 再加上 OpenAgents 那条腿
powershell -File daometa\tools\selfloop\check_selfloop.ps1 -Agents

# 只验网关（跳过聊天与客户端）
powershell -File daometa\tools\selfloop\check_selfloop.ps1 -SkipChat -SkipHarness
```

参数：`-Hub`（默认 `http://127.0.0.1:8400`）、`-UsageLog`、`-Prompt`、
`-Routes`（默认 `local,ark,glm`，每个前缀取清单里第一条去实测）、
`-HarnessCmd`、`-AgentsScript`。

## 它到底在验什么

| 步 | 断言 | 为什么这么断言 |
|---|---|---|
| 1 | `healthz` 通 | `/v1/models` 要逐条探上游，慢；判就绪用 `healthz` |
| 2 | 清单里没有裸名、没有 `*/local` 占位 | 裸名会被 `default_route` 静默接走，`200` 但不报错 |
| 3 | 拿清单 id 发 chat，账本 `route` 必须等于 id 前缀 | 这是防"看起来成功、其实换了脑子"的硬闸 |
| 4 | 桌面 Harness `headless` 真跑 + 账本出现 `deepseek-harness` 的 `200` | 只看配置文件不算验，得看账本 |
| 5 | `-Agents` 时串 `verify_openagents_8400.ps1` | 两条腿共用一个账本，分开验才对得上 |

退出码 `0` = 全过；`1` = 有失败项。任何一项 `[FAIL]` 都别当成"偶发"。

## 踩过的坑（判据，不是故事）

- **node 版本不能按"文件存在"判**：node 22.12.0 跑 `dsh --version` 会**无输出且 exit 0**，headless 同样静默、账本零新增。所以 node 的解析方式是按能力挑——逐个候选跑一次 `dsh --version`，吐 `0.x` 的才算数。
- **`~/.openagents/nodejs/node.exe` 可能不在**：launcher 的守护进程可能借了别的运行时启动。候选顺序是 `I:\AI\runtimes\node` → `~/.openagents/nodejs` → 系统 Node → PATH。
- **桌面 Harness 与 OpenAgents 不是同一份 rc.5**：前者 `dsh.cmd` 自报 `0.2.2-rc.5`，后者是 `0.2.1-rc.5`，各用私有 `DSH_HOME`，互不干扰但共用 `usage.jsonl`。
- **网关改完必须回写仓库**：运行现场是 `I:\AI\tokenhub\hubrouter.py`，仓库副本 `tools/hub_router/hubrouter.py` 只是镜像；不回写，下次照仓库恢复就退回 bug 版本。
