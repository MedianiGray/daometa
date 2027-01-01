# 交接单

> 任何客户端（豆包 / Claude Code / Codex / 命令行 / 网页）开新会话，先读这一页。
> 这里只放"人一走就会丢"的东西：服务在哪个端口、做到哪一步、下一步是什么、哪些坑别再踩。
> 详细内容在 `docs/`，版本脉络在 `docs/01-版本演进日志.md`。
>
> **工程规矩的单一事实源在 [`rules/INDEX.md`](rules/INDEX.md)**：协作并发、入站流水线、交付口径、命名定名各有分册；开工前先读本页指针，再按任务翻分册，不用在对话里重讲规矩。挂没挂到位跑 `python3 tools/rules/check.py`（六项自检，任一 FAIL 退出码 1）。

**推进态（比本页新，先读这份）**：`tools/progress/`——`python3 tools/progress/progress.py --show` 三行给出现在在哪／下一步／第一刀，`--verify` 九条断言，收工前 `--sync`。本页讲「服务在哪、坑在哪」，那一份讲「今天该动哪一刀」，两份不互相代替。

**更新时间**：2026-12-12 · **最后版本号**：1.66.42 · **运维支线**：已到 `docs/180` / 提交 `2859210`（此后只做运维，未升固件版本）

**工作副本（两份，互不自动同步，靠 origin 对齐）**

| 副本 | 路径 | 能干什么 | 不能干什么 |
|---|---|---|---|
| 本机 Windows | `C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa` | 跑推理栈（8400/8420/11434）、调 GPU、改注册表与桌面、动盘 | 没有 RISC-V 工具链，编不了固件 |
| 云沙箱 Linux | `/home/user/work/daometa` | 编固件、跑 QEMU 冒烟、跑三道 Python 审计 | 碰不到本机的盘、服务、桌面与显卡 |

两边同一个 origin（`MedianiGray/daometa`）。**接手第一件事先 `git fetch` 看远端有没有新提交**——本轮就是这样发现云侧落后 96 个提交的。

---

## 零、先读这段：这个沙箱里什么能跑（2026-12-12 实测）

工具链与 QEMU 不在 PATH 里，要显式指过去：

```bash
TC=/home/user/toolchains/xpack-riscv-none-elf-gcc-14.2.0-3/bin
QE=/home/user/toolchains/xpack-qemu-riscv-9.2.4-1/bin
cd /home/user/work/daometa
PATH="$TC:$QE:$PATH" make CROSS=riscv-none-elf- all
PATH="$TC:$QE:$PATH" make CROSS=riscv-none-elf- QEMU_BIN=$QE/qemu-system-riscv64 test
PATH="$TC:/home/user/toolchains/cppcheck:$PATH" make CROSS=riscv-none-elf- static-check
```

实测结果（`1.66.42` / `2859210`，`-smp 2`）：

| 动作 | 结果 |
|---|---|
| `make all` | 通过；text 68,152 / data 52 / bss 48,224 |
| `make test` | **30 项 `[PASS]`**，收尾 `smoke test passed` |
| `make static-check` | 道元闸门 PASS（R4 一条告警：自检台 5 个函数 >100 行，规则本身只告警）+ cppcheck clean |
| `python3 tools/audit/docs_audit.py --strict` | 182 篇 / 1,182,506 字，**致命 0** |
| `python3 tools/audit/claim_audit.py` | 裸声明 0 |
| `python3 tools/audit/gap_audit.py` | 开放缺口 1 条（R-020，已归属） |

**本沙箱没有 `pwsh`**，`tools/audit/run_audits.ps1` 与 `tools/stack/*.ps1` 在这里跑不了；审计主体是 Python，直接跑那三个 `.py` 即可。

---

## 一、一句话现状

本机有一套**不依赖任何客户端**的推理栈：`8400 路由 → 8420 排队 → 11434 推理`。
客户端（豆包、命令行、浏览器页面）只是显示器，换掉任何一个，栈照跑。

## 二、服务清单

| 端口 | 进程 | 启动方式 | 健康检查 |
|---|---|---|---|
| 8400 | `hubrouter.py` | `python I:\AI\tokenhub\hubrouter.py` | `GET /healthz` |
| 8420 | `tokenhub_queue.py` | `--port 8420 --upstream-port 11434 --capacity 8` | `GET /v1/models` |
| 11434 | `llama-server.exe`（1.66 起替代 `infer_server.py`） | `I:\AI\bin\ai-local.ps1 up`（CPU 分支 `-t 6`；要 530 用 `-Gpu radeon`） | `GET /health` |

> 11434 这一行以 `docs/180` 第十三节为准：CPU 现行 `-ngl 0 -t 6 -tb 6 -b 2048 -ub 1024 -c 8192 -fa auto`，实测 pp 21.3 / tg 11.9、84 token 完整中文。旧的 `infer_server.py` / `KV_CACHE_MB` 那套只在 1.57 及以前的记录里成立。

- 模型：`C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf`（1.04 GB）、`3b`（1.96 GB）
- 环境变量：`KV_CACHE_MB=128` 开前缀缓存，设 0 关闭
- 日志：`I:\AI\logs\{hub,infer,qusage,usage}*.log`

## 三、客户端怎么接

| 客户端 | 怎么配 |
|---|---|
| 本项目网页 | 双击 `tools/local_client/chat.html`，地址栏填 `http://127.0.0.1:8400` |
| 命令行 | `python tools/local_client/chat.py`（`/stat` 看速度，退出自动存档） |
| dsh | `baseURL: http://127.0.0.1:8400/v1`，`api: openai-completions`，模型写 `local` |
| aider | `--openai-api-base http://127.0.0.1:8400/v1` |
| 局域网 / 手机 | 8400 需绑 `0.0.0.0`，地址 `http://10.0.156.150:8400` |

模型名前缀决定去哪：`local/…` → 8420 本地，`ark/…` → 火山方舟，`ds/…` → DeepSeek，无前缀走默认。

## 四、当前做到哪一步

- **1.47.1**：`infer_server` 挂上 `LlamaRAMCache`，900 token 提示从 15.18 s 降到 0.77 s（前缀缓存实测）。
- **1.48.0**：多客户端入口（`chat.html` / `chat.py`）、网关加 CORS、本交接单。
- **1.49.0**：能力边界说清（KV 量化≈0 的算式、多 slot 为什么开不动）、12 条缺陷清单、`tools/resilience/` 看门狗与自启。
- **1.50.0**：极限实测（`docs/103`）。KV 量化全线亏、多 slot 慢 52%、8K 不可用、3B 是 8 GB 天花板、7B 装不下。看门狗实测三服务 6/2/2 秒恢复。
- **1.51.0**：7B 复测（`docs/104`）。两轮实测：加载 310 秒、CPU 仅 21%、空闲 60–117 MB，判**抖动不可用**；内存算式 −429 MB；豆包两额度分线（思考/产物）与第三方客户端零额度直连。
- **1.52.0**：断供运行手册（`docs/105`、`docs/106`、`tools/dispatch/route_task.py`、`TASKS.md`）。额度降级为评审资源；四层分工 L0/L1/L2/L3；任务分流器七组用例实跑；19 条判据；任务栈四态落地。
- **1.53.0**：多源降级与数据搬迁（`docs/107`、`tools/migrate/build_context.py`）。六路由 kimi/glm/or 接入；401/402/403/404/429 自动降级；实测 `kimi->glm->or->local` 返回 200；上下文包 8500 token 一键交给任何壳子。
- **1.54.0**：豆包中枢化改造（`docs/108`、`doubao/`）。不搬数据，豆包自己长出对外接口：经验库三条落盘（57→60）、`daometa-hub` 技能六子命令、`AGENTS.md` 兜底；实测 `ask ds` 无 key 自动顺链落本地出字。
- **1.55.0**：右下角模型切换器（`docs/109`、`tools/hub_router/modelhub.html`、`ModelHub.cmd`）。`/console` 悬浮球面板：自填 Base/Key/模型/前缀、免费优先自动切换、接本机；`load_keys_env()` 修好 keys.env 不生效的真因，保存即写盘热重载。
- **1.56.0**：控制台加"对话"页。`/console` 两个页签（路由 / 对话），`#chat&auto=<prompt>` 可直接发问；本地 1.5B 经 8400→8420→11434 真实出字。**至此不依赖豆包也能对话**。
- **1.57.1**：补上开机自启。体检发现计划任务里无一条属于本项目、`install_autostart.ps1` 从未执行；已注册 `daometa-watchdog`（每 5 分钟）+ 启动文件夹条目，实测 `Status: Ready`、三服务 UP。`rotate_logs.ps1` 同步跑通。**认知修正**：最脆的不是豆包额度，是三个进程无人看管。
- **1.57.0**：豆包内置模型与额度档位实测（`docs/110`）。侦察 `Preferences` 得到**服务端下发的 19 档模型全表**：豆包 2.1 四档 + 14 个第三方（DeepSeek/GLM/Qwen/Kimi/Step/MiMo）。**倍率跨度 0.03x ~ 1.48x**，"自动"档标"小额免费"；配置无 `baseUrl`/`mcpServers`，**确认不支持 BYOK**。`Default\History` 281 条含 `172.16.4.42` 内网 5 次，**确认客户端是完整 Chromium、可开 `127.0.0.1:8400/console`**。结论：**不迁移，改换档**。
- **火山引擎核心技能包 v1.9.0 已安装**（`VERIFIED=doubao-work:ok`），六项 Skills 在 `.user_skills`，**需新开任务或重启应用才加载**；装的是"操作火山云的手册+遥控器"，不产出任何 API。

### 1.58 → 1.66.42 与运维支线（2026-12-06 ~ 12-11）

> 下面这段**不复制细节**，只给接手人要用的方位；每条都有条目与凭证在 `docs/01-版本演进日志.md`。

- **1.58～1.66.42（网关与壳）**：方舟路由打通并默认关思考（71 s → 7.7 s）、免费池 50 万 → 950 万、降级链修掉"只换 base 不换模型名"的真 bug；DeepSeek Harness / OpenAgents / dsh / OpenCode 三家壳逐个接进 8400，判据是"请求落进同一本账"而不是"界面显示连上"；26 个 chat 模型逐个实测（`docs/160` 是 ark 全线 429 的最后一跳）。
- **运维支线（`docs/167`～`docs/180`，未升版本）**：27 类收成 20 类、探针风暴定因、开机不预设服务改按需启停、C 盘回收 8.54 GB、页文件三次换口径（定稿 J/K 各 10158、I 退出）、R7 M440 的 `0xC0000005` 定根 `fp16:0`、Radeon 530 server 配方定稿 `-fa auto`。
- **这一段的教训只有一条**：`-fa off` 在单序列 `llama-cli` 里正常，一进 `llama-server` 就 2-token 静默截断——**同一个参数在两种入口下不是一件事**，验完要按"交付入口"复验，不能拿 cli 的结论去推 server。
- **日志缺口已闭合（2026-12-12）**：`docs/160`、`167`–`180` 共 15 篇当时没有版本日志条目，本轮补录并按时间倒序入册；同时给 `tools/audit/docs_audit.py` 加了**入口闸**（编号文档必须在 `docs/01` 或 `docs/118` 里被指到，否则计致命项）。反向验证：拿补录前的日志跑同一判据，正好点出这 15 篇。

## 四之一、实测极限（照这个配，别再试别的）

| 用途 | 配置 | 实测 |
|---|---|---|
| 日常对话 | 1.5B / ctx 2048 / f16 KV / **flash 开** / 8 线程 | **15.7 tok/s**，峰值 1.8 GB |
| 稍难任务 | 3B / ctx 2048 / f16 KV / 8 线程 | 7.2 tok/s，峰值 3.15 GB（贴边） |
| 读长文 ≤3500 token | 1.5B / ctx 4096 / f16 KV | 11.4 tok/s，prefill 75 秒 |
| 跑 7B | 8 GB **实测抖动不可用**（加载 310 s、CPU 仅 21%、空闲 60 MB） | 软件解：换 Q3_K_M(3.6 GB)/Q2_K(2.9 GB)；根本解：16 GB |

**四条不要再试的**：KV 量化（省 22–49 MB，降速 10–43%）、8K 上下文（7000 token 读 440 秒）、多进程并行（比串行慢 52%）、8 GB 上跑 7B（空闲内存打到 67 MB）。

**一条反直觉但值得做**：`flash_attn=True`。1.5B/2048 上 prefill +7.7%、decode +6.7%，内存不变。

复测工具：`python tools\limits\run_matrix.py --set 1.5b --out r.jsonl`。

## 四之一之二、额度断了先看哪

**顺序固定，别乱：**

1. `docs/105-额度断供运行手册.md` 第二节 → 日运行流程
2. `docs/106-判据总表.md` → 判断类问题先查表，覆盖不到再挂起
3. `TASKS.md` → 昨天停在哪、哪些在等额度
4. `python tools\dispatch\route_task.py "任务描述"` → 这件活归哪层

**一句话原则**：额度从生产资源降级为评审资源。生产走脚本与本地模型，判断走判据表，取舍走人。

## 四之一之三、换壳子接着干（三步）

```powershell
# 1. 生成上下文包（约 8500 token，2 秒）
python tools\migrate\build_context.py

# 2. 客户端 base_url 填 http://127.0.0.1:8400/v1，api_key 随便填
# 3. model 写哪家就走哪家：
#    local       本机 1.5B
#    ds/...      DeepSeek
#    kimi/...    Kimi
#    glm/...     智谱
#    or/...      OpenRouter
#    ark/...     火山
```

`PROJECT_CONTEXT.md` 粘进对话开头，任何模型都知道项目做到哪、下一步干嘛。

**降级已验证**：`kimi->glm->or->local`，四家云全不可用后自动本地出字，返回 200。

key 填在 `I:\AI\config\keys.env`，填哪家哪家进链；一家不填就一直落本地。

## 四之二、两个不依赖豆包的入口

| 入口 | 怎么开 | 验证过的表现 |
|---|---|---|
| 网页 | 双击 `tools/local_client/chat.html`，地址填 `http://127.0.0.1:8400` | CORS 204/200 全通，SSE 流式 |
| 命令行 | `python tools/local_client/chat.py` | 首字 1.34 s，退出自动存档 |

会话存档在 `I:\AI\logs\sessions\<时间戳>.json`，是标准 OpenAI `messages` 数组——**换任何客户端都能 `--load` 接着聊**。

## 四之三、让豆包自己调本地（插件，不是换模型）

豆包工作支持自定义连接器（HTTP / STDIO，**仅本地电脑可用**）。所以豆包能把活交给本机跑，但**它自己的对话仍走云端模型**。

| 字段 | 填什么 |
|---|---|
| 名称 | `本机算力` |
| 传输类型 | `STDIO` |
| 命令 | `C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe` |
| 参数 | `C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa\tools\local_pool\mcp_local_server.py` |
| 参数 | `--base` |
| 参数 | `http://127.0.0.1:11434` |
| 参数 | `--model` |
| 参数 | `local` |

路径：客户端左侧「插件·技能·伙伴」→ 插件 → 右上 `+ 添加` → 新建自定义连接器。
省的是**产物**的额度，不是**思考**的额度。详见 `docs/102` 第四节。

## 四之四、启停：开机不预设任何服务（`docs/171`、`docs/172`）

2026-12-09 起改口径：**开机不拉任何模型/网关/队列/看门狗/内存调度**，6 个开机计划任务全部 Disabled，启动文件夹里的 `.cmd` 已移走。要用才从桌面点一下。

```powershell
powershell -File tools\stack\stack_control.ps1 -Start    # 8400 网关 / 8420 队列 / 11434 模型 / 8470 OpenAgents + 探针清扫 + memsched
powershell -File tools\stack\stack_control.ps1 -Stop     # 全停：按命令行精确匹配，不做"杀光 python/node"
powershell -File tools\stack\stack_control.ps1 -Status   # 四端口 + 提交量 + 探针子进程数 + helper loops
```

桌面两个快捷方式：`daometa 启动.lnk`、`daometa 停止.lnk`。后台循环带 `-LoopHours 8`，跑满自己退出，不留孤儿。

`-Stop` 曾经留活口（只杀 `memsched.py`、杀不到父循环，五分钟后自己又活），172 已把 `memsched_loop` 补进 patterns。不预设服务的收益是可核的：常驻少 **1.3 GB**（9.02 GB → 7.68 GB 提交量）。

## 五、下一步（按优先级）

**先做，不需要新信息**

1. **重启让页文件生效**。注册表已定 `J` 与 `K` 各 `10158`、`I` 退出；运行态仍是 `J 8192 + I 9791`。登录后看 `I:\AI\logs\pf_after_reboot.txt`（计划任务 `pfverify-atlogon` 自动写）。
2. **定位 I 盘 34 GB 缺口**。主嫌疑是 `I:\$RECYCLE.BIN\S-1-5-18`（SYSTEM 账户，普通权限 Access denied，`fsutil volume diskfree` 同样拒绝），须提权跑 `I:\AI\logs\bigfiles.ps1`——脚本早备好，结果一直没落地。
3. `I:\WindowsCache\Temp`（379 MB）删除失败，原因未查明（疑被进程占用）。

**要你拍板**

4. **内存 8 → 16 GB（2×8 DDR4-2400）**。这是唯一能一次同时解开 7B、双后端、豆包膨胀的升级，属采购。
5. K 盘页文件维持铺满 10158 还是撤空（注册表已按铺满写）。

**等外部反馈**

6. R7 M440（另一台）：`--device Vulkan0` + `-fa auto` + `-nkvo` + 两禁 + `-ngl 99` + `-c 4096` 跑一次，把 `0xC0000005` 还复现不复现回传。

**已证否，别再试**

- 530 + CPU 双后端并行：聚合 8.95 t/s，低于 CPU 单跑 14。
- 530 不带 `-nkvo`：数字漂亮但输出乱码。
- `-fa off` 进 `llama-server`：2 token 静默截断（单序列 `llama-cli` 下正常，会误导人）。
- `-ngl 12` 部分层卸载进 server：挂起 >5 分钟。

## 六、未决问题

- BIOS 里 VT-x 当前状态未核实（影响 WSL2 / Docker）。
- 内存升级待拍板（见五-4）。
- M440 配方尚未收到另一台的验证反馈。

## 七、环境坑（照抄，别重新踩）

这些是实测撞出来的，换客户端也照样适用：

1. 本机 `Bash` 工具实际是 PowerShell：没有 `&&`、没有 heredoc、没有 `<<'EOF'`。
2. `.ps1` 文件必须纯英文。UTF-8 无 BOM 会被 PS 5.1 按 GBK 读，中文导致解析崩溃。
3. PowerShell 的 stdout 经常被吞：结论写文件再 `Read`，或 `Out-File` 后读回。
4. PS 5.1 会把 native exe 的 stderr 当异常抛（`git push` 明明成功却报 exit 1）。判成败看内容，不看退出码；或用 `Start-Process -RedirectStandardError`。
5. `Get-PnpDeviceProperty` 逐设备取属性会 90 秒超时，改用一次 `Win32_PnPSignedDriver`。
6. 递归扫 `I:\` 极慢（机械盘），定点列目录。
7. `infer_server` 用 `SingleInstanceServer` 防端口抢占；重启后靠 `/health` 判就绪。
8. 豆包数据物理在 `I:\UserData\35342\…`，C 盘是 junction，不要搬。

## 八、验证这套栈还活着（一条命令）

```powershell
$py='C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe'
& $py daometa\tools\hub_router\selftest.py      # 期望 PASS 8/8
```
