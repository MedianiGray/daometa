# 196 · forge 升级两件：优先级队列 + 收件箱守护进程（schtasks 被拒后改目录监听）

- 日期：2026-12-25
- 类型：运维 / 本地 AI 生产链路（未升体系版本）
- 前序：`docs/195`（forge.py 首次交付）

## 触发

195 交付完 forge.py 后列了四个待办：优先级队列、定时触发/文件触发、运行期资源阈值降级、轻量 RAG。用户说"下一步，试试水"——按"阻力最小、最快出闭环"挑，前两个的依赖全部在本地、不碰外部账号、不碰硬件边界，适合先做。后两个（资源阈值要读运行时内存并与网关耦合、RAG 要嵌入模型和向量库）留后面。

## 变更点

**① 优先级队列（`--order priority`）**

任务行新增可选 `priority`（整数，越大越先）。实现用 `sorted(rows, key=lambda r: -int(r.get("priority") or 0))`，**故意不用 `reverse=True`**：Python 的排序是稳定的，用负数键就能让"同优先级保持文件里的书写顺序"这件事由语言免费提供，不用额外记原始下标再二次排。默认 `--order file`，行为与 195 完全一致，不破坏已有作业。

**② 收件箱守护进程（`watch` 子命令 + `forge-watch.ps1`）**

盯一个目录，丢进去的 `*.jsonl` 自动开跑，按退出码归档到 `done/` 或 `failed/`。

三条设计决策，每条都是踩过的坑：

1. **尺寸稳定判定**：每个文件必须连续两轮 `getsize` 相同才开跑。手工复制大文件、或者别的程序正在写，都会让监听器读到半截 JSON。这一条比"文件存在就跑"多花一轮轮询（默认 15 s），但避免了把半成品当任务。
2. **归档目录即幂等标记**：跑完 `shutil.move` 到 `done/`，文件就不在收件目录里了，天然不会被重复处理，不需要额外的状态文件。`run` 自己也有"已 ok 跳过"的续跑能力，两层互不冲突。
3. **异常隔离**：`cmd_run` 抛 `SystemExit`（模板缺变量走这条）和任意 `Exception` 都在 watch 内部捕获成 `rc`，只影响当前文件的归档去向，不往外逃。**一条坏数据不能杀死守护进程**——这是守护进程与批处理脚本的本质区别。

**③ 为什么不用 schtasks**

本机 `schtasks /create` 返回 `Access is denied`（195 已记）。计划任务这条路在当前权限下不通，而目录监听不需要任何系统权限。另外从用法上说，"我把文件丢进去"比"等某个时刻"更贴合实际：任务什么时候来是不确定的，用时间驱动是拿确定的东西去套不确定的需求。要开机自动收件，注册 `HKCU:\...\Run` 即可（当前用户级，不需要管理员），命令写在 README 里，**未实际注册**，留给用户决定是否常驻。

**④ 顺带修掉一个 PS 变量坑**

启动脚本里最初把参数数组命名为 `$args`——这是 PowerShell 的自动变量，赋值会覆盖它，`Start-Process -ArgumentList $args` 行为不可靠。改名 `$argList`。

**⑤ 修掉 01 日志的一处结构破损**

`docs/01-版本演进日志.md` 里 194 条目的标题行前半被吃掉了（只剩 `：排序符号写反、同族判据放宽…`，`## 日期 / 标题` 和 `---` 分隔都没了），导致 194 看起来挂在 195 的"提交凭证"下面。本次补回标题行与分隔线。这不是漏记，是上一轮插入时的字符串匹配失误。

## 实测（三组，全部本机跑）

**A. 优先级队列**（4 条，priority 1/5/2/9，`glm/glm-4-flash`）

```
[1/4] ok p004(9) 2532ms  answer=C      IPv6 128 位
[2/4] ok p002(5) 2154ms  answer=B      交换机按 MAC 表转发
[3/4] ok p003(2) 1909ms  answer=B      DNS 用 UDP 53
[4/4] ok p001(1) 3327ms  answer=B      OSI 传输层
完成 4 / 失败 0  成功率 100%  平均 2480 ms  tokens 1016  墙钟 9.9s
```

执行顺序与 priority 降序完全一致，4 题全对。

**B. 收件箱 · 云端腿**（一次投 2 条）

```
[watch] 开跑 batch-001.jsonl
[1/2] ok w001 2862ms answer=B   三次握手第二次 SYN=1,ACK=1
[2/2] ok w002 2303ms answer=B   172.16.0.0/12 是私有段
[watch] batch-001.jsonl -> done/
```

投递到出结果 5.4 s（含轮询等待），两条全对。

**C. 收件箱 · 坏文件隔离**（一次投 1 坏 1 好）

```
[watch] 开跑 bad-001.jsonl
[1/1] FAIL bad-001  0ms  '模板缺变量: options'
[watch] bad-001.jsonl -> failed/
[watch] 开跑 batch-002.jsonl
[1/1] ok w003 4348ms answer=A   ARP 由 IP 解析 MAC
[watch] batch-002.jsonl -> done/
```

坏文件 0.2 s 内被判失败并隔离，监听进程存活，后续文件照常处理。

**D. 收件箱 · 本机模型**（1 条，`local/qwen2.5-1.5b-instruct-q4_k_m`）

```
[1/1] ok local-001 14493ms answer=C   HTTP 默认 80
[watch] local-001.jsonl -> done/
```

14.5 s/条，答案正确。全链路（收件 → 网关 → 本机 llama.cpp → 归档）不出网。

**E. 幂等启动**

```
== 1. 启动 ==  watch 已启动 pid 9052
== 2. 再启动 ==  已经在跑：pid 9052（要重启先 -Stop）
== 3. 状态 ==     运行中 pid 9052
```

`Get-CimInstance Win32_Process` 按命令行匹配 `forge.py watch`，避免重复起进程。

## 影响范围

- `I:\AI\bin\forge.py`：新增 `cmd_watch`、`--order` 参数、watch 子命令（约 +90 行）
- `I:\AI\bin\forge-watch.ps1`：新增，启动/停止/状态三合一，幂等
- `I:\AI\forge\README.md`：新增，完整用法 + 实测表 + 排错 + 开机自启命令
- `I:\AI\forge\jobs\demo-prio.jsonl`：新增，优先级样例
- `I:\AI\forge\inbox\`（收件箱 + done/failed）、`I:\AI\forge\out\inbox-out\`：新增
- `I:\AI\logs\forge-watch.log`、`forge-watch.err.log`：新增
- `I:\AI\forge\out\forge-toolkit-20261225-v2.zip`：17,641 bytes，含 forge.py / forge-watch.ps1 / README / 3 模板 / 2 样例作业 / 方案原文
- 云盘归档：已上传到 `本地AI · 分层自建` 文件夹（`VoZTfBiBvlEKAJdLPK2cw9gRngt`），`forge-toolkit-20261225-v2.zip` → file_token `NvHrbQly8o1dzcx0RLUcNhvjnbf`（v1 的 `B4YxbXgIdoyVKkxMPVecklpNn4f` 保留不删，便于对照）
- `docs/01-版本演进日志.md`：插入本条，并修复 194 条目标题破损

## 判据归纳（可复用）

1. **受限权限下的"定时"要改"被动收件"**：`schtasks` 要管理员，目录监听不要任何权限；而且"文件出现"本身就是幂等信号，比"到点了"更能表达"活来了就干"。凡是任务到达时间不确定，被动触发优于主动定时。
2. **任何读外部文件的自动化，必须有稳定判定**：尺寸/时间双稳定，否则一定会在某个大文件上读到半截内容，且这种错误只在文件大、复制慢时才出现，测试时最难复现。
3. **批处理的异常必须收在单条内，守护进程的异常必须收在单文件内**：两个层级都要兜，缺一层就是"一条坏数据杀死整个系统"。
4. **队列排序能用语言特性表达就别自己写**：`-key` + 稳定排序 = 降序保序，比 `reverse=True` 加原始下标少一半代码、少一类 bug。

## 未做 / 待定

- **运行期资源阈值降级**：网关目前只有 `serve.ps1` 启动前的内存预检，跑起来之后没有运行时判断（内存跌破阈值时该怎么办没定：拒收新任务？降到 0.5B？排队等？）。这是四个待办里唯一需要跟网关耦合的，下一轮再做。
- **轻量 RAG**：未开始。方向已定（CPU 跑嵌入 + SQLite 存向量，不碰 R7 M440），但需要先确定嵌入模型和切分粒度。
- **开机自启未注册**：命令已写进 README，等用户决定是否常驻。当前 watch 进程（pid 9052）是手动起的，日志在 `I:\AI\logs\forge-watch.log`。
- 收件箱没有并发上限控制（`--concurrency 1` 已经是最保守的，但多个大文件同时进箱是串行跑的，批量大时会排队很久，暂无优先级跨文件调度）。
