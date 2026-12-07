# 「能解决的问题先解决」：GPU 腿退役、内存阈值对齐、DeepSeek 原生腿装上自动回切哨兵

> 对象：`I:\AI\config\hub.json`、`I:\AI\config\keys.env`、`I:\AI\tokenhub\hubrouter.py`、`I:\AI\tokenhub\ds_leg.py`（新）、`tools/resilience/watchdog.json`、计划任务 `daometa-dsleg`（新）。
> 起点：1.66.20 收尾时，DeepSeek 真 key 已入库但余额 ¥0，`ds` 暂指方舟；同时体检出三个本机可自解的缺陷——GPU 腿装了却不划算、内存阈值与分档留了 200 MB 死区、以及"充值后还得手动把 `ds` 切回原生"这一步。
> 授权口径：用户原话「**把能解决的问题解决先**」——本机自解的技术缺陷直接动手，资金（DeepSeek 充值）与提权（memsched 提 SYSTEM）留给他。
> 日期：2026-12-07｜版本：1.66.21

---

## 一、结论先摆

| 项 | 之前 | 之后 | 判定 |
|---|---|---|---|
| GPU 腿（8430，AMD R7 M440 OpenCL） | 常驻，占 1.75 GB 提交 + 2 GB 显存 | **退役**，`gpu/` `amd/` 前缀保留为 8420（CPU 实例）别名 | 同题三次实测全更慢，留着只吃内存 |
| 谁在偷偷拉起 GPU 腿 | `tools/resilience/watchdog.json` 里有一条 `gpu` 服务，每 60 s 拉起 | 该服务已从 `services` 摘除 | 这是"停掉又活过来"的真因 |
| memsched 动作阈值 | `--low 1400`，而 `level_of` 的分档是 1600 | `--low 1600` | 原来 1400–1600 这 200 MB 是死区：已报 L3 却不动作 |
| DeepSeek 原生腿 | 手动切，充完值还得记一条命令 | `ds_leg.py` 每 30 分钟查余额，有余额就**热切**回原生 | 充值那一刻自动生效，不重启网关 |
| `POST /api/routes` 能力 | 只能改 `base` / `prefix` / `model` / `kind` / `free` | **新增 `key_env`** | 换平台不换钥匙来源只会 401，之前热切换必然踩这个坑 |
| C: 空间（10.2 GB） | — | 扫描后确认**没有可安全清理的大块** | Temp 19 MB、WU 下载 0、回收站 0；有量的只有 WinSxS 8.4 GB（要 DISM）与豆包 UserData 1.8 GB（不能删） |

---

## 二、GPU 腿为什么退役：三次同题实测

不是"跑不起来"，是**跑得起来但更慢**。上一轮曾误判成"假 GPU"，实际 `I:\AI\logs\gpu.err.log` 里写得很清楚：

```
ggml_opencl: AMD GCN desktop GPU 'Iceland'
load_tensors: layer 0 is assigned to device GPUOpenCL
failed to fit params to free device memory ... n_gpu_layers already set to 99, abort
```

能用是因为 `I:\AI\work\run_amd_ocl.cmd` 设了 `GGML_OPENCL_PLATFORM=AMD` 与 `GGML_OPENCL_AMD_GCN=1`；裸跑 `--list-devices` 没有这两个环境变量，才会枚举出 `(none)`。

| 测法 | CPU（11434） | GPU（8430） | 结论 |
|---|---|---|---|
| 短题（同一 prompt，`max_tokens=32`） | 7.35 t/s | 3.85 t/s | 解码约一半 |
| 同题公平对比（359 pt，`max_tokens=32`，`temperature=0`） | **7.77 s**（pt 359 / ct 7） | **9.02 s**（pp 46.5 / tg 6.8） | 预填打平，解码更慢 |
| `run_amd_ocl.cmd` 自带基准 | — | pp64 ≈ 55 t/s，tg32 ≈ 7.4 t/s | 与前两项一致 |

代价：`llama-server` 进程 WS 仅 27 MB，但 **Private 1751 MB**（提交内存被锁），外加 2 GB 显存。在 8 GB 内存、`free` 常在 1.5 GB 徘徊的机器上，这是纯亏。

处置：

1. `hub.json` 里 `gpu.base` 由 `http://127.0.0.1:8430` 改为 `http://127.0.0.1:8420`（与 `local` 同一个 CPU 实例），**前缀 `gpu/` `amd/` 全部保留**——"可以弱但不能没有"，别名仍然是可用的入口；`note` 写清退役缘由与复活办法。
2. 停 8430 进程 → 一分钟后又活过来。追父进程链才发现是 `watchdog.json` 的 `services` 里第四条 `gpu`，`check_interval: 60`，端口没了就拉。**把这条服务从 `services` 删掉**（备份 `watchdog.json.bak_gpu_20261207_164945`），并把复活步骤写进 `_note_gpu`：
   - 服务加回 `services`；
   - `hub.json` 的 `gpu.base` 改回 `http://127.0.0.1:8430`。
3. 复验：8430 监听 0、8420 与 8400 正常、`/api/routes` 仍 15 条 `not_ready=[]`、`gpu/` `amd/` `both/` `local/` 四腿全 200。

---

## 三、内存：阈值对齐 + 一次手动回收

`memsched.level_of` 的分档是 ≥4200 L0 / ≥2600 L1 / ≥1600 L2 / **<1600 L3**，而计划任务传的是 `--low 1400`。也就是说 1400–1600 之间，系统已经报"L3，只能跑 1.5B"，调度器却认为"还没到动手线"。改 `I:\AI\tokenhub\run_memsched.cmd` 的 `--low 1600`，与分档同一根线。

手动回收两轮（`python I:\AI\tokenhub\memsched.py --ensure 2600`）：

- 第一轮：`free 1063 → 1762 MB`（trim 15 个进程）；
- 第二轮：收益 < 20 MB 自动停（`RESULT SHORT free=1608`）；
- 之后回落到约 1513 MB / 80% / L3。

两个读数值得记：

- `infer_server`（pid 912）**Private 2914 MB / WS 1475 MB**，是最大单一占用——1.5B q4 模型加载在 `llama_cpp` 里的正常体量，不是泄漏；
- 豆包族被 trim 后 **WS 合计从 2021 MB 降到 321 MB**。这条说明"内存不够"很大一部分是豆包自身膨胀，且这部分是**可再生**的（下次用会重新拉起来），所以定时 trim 是有效手段而不是伤害。

`--purge` 仍然全线 `purge=-1`：任务身份是 `35342 / Limited`，缺 `SeProfileSingleProcessPrivilege`。这条要提权，留给用户。

---

## 四、真 bug：热切换只换 `base` 不换钥匙来源

`POST /api/routes` 原先只认 `name` / `base` / `prefix` / `model` / `kind` / `free`（`hubrouter.py` ~1208 起）。这意味着把 `ds` 从方舟热切到原生时，`base` 变成 `https://api.deepseek.com`，但 `key_env` 仍是 `ARK_API_KEY` —— 拿方舟的 key 打 DeepSeek 的域，结果是 **401**，而不是"余额不足 402"。两者在壳里表现为"同一个失败"，日志里却完全不同性质，排查时极易误判成"key 又坏了"。

补法：`POST /api/routes` 增加 `key_env` 字段（字母数字/-/_ 校验，空值忽略，改动随 `save_config` 落盘并 `reload_cfg`）。改完 `Copy-Item` 到仓库镜像、kill 8400 pid、`hub.ps1 up`。

实测（`/v1/chat/completions`，`model` 带前缀）：

| 状态 | 请求 | 上游状态 | 网关行为 |
|---|---|---|---|
| 原生 + `DEEPSEEK_API_KEY` | `ds/deepseek-flash` | **402** `insufficient_balance_error` | 兜底到 `kimi`，`x-hub-route=kimi`、`x-hub-fallback=ds->kimi`，壳里看到的是真答案 |
| 方舟 + `ARK_API_KEY` | `ds/deepseek-v4-pro` | 200 | `x-hub-route=ds`，`fb` 空 |

顺带记住一条调用约定：**路由前缀写在 `model` 字段里，不在 URL 上**。`POST /ds/chat/completions` 会被判 `unsupported path`，合法路径只有 `/v1/chat/completions`、`/v1/completions`、`/v1/embeddings`、`/api/chat`、`/api/generate` 五个。

---

## 五、新增：DeepSeek 原生腿的余额哨兵

`I:\AI\tokenhub\ds_leg.py`（新）+ `run_dsleg.cmd`（cmd 包装，供计划任务调用）+ 计划任务 `daometa-dsleg`（每 30 分钟，身份 `35342 / Limited`）。

逻辑（三态，只有"状态翻转"才写日志，避免半小时一条刷屏）：

| 余额 | `ds` 当前指向 | 动作 |
|---|---|---|
| `is_available=true` | 方舟 | **热切原生**（`base` = `https://api.deepseek.com`，`model` = `deepseek-flash`，`key_env` = `DEEPSEEK_API_KEY`），回读 `/api/routes` 校验，落 `state=native` |
| 余额 0 | 原生 | 反向切回方舟（`deepseek-v4-pro-ga-260813` + `ARK_API_KEY`），不让壳里出现连续 402 |
| 与现状一致 | — | 只读，不动配置 |

三种命令行用法：

```
python I:\AI\tokenhub\ds_leg.py            # 巡检（计划任务跑的）
python I:\AI\tokenhub\ds_leg.py --status   # 只看余额与 ds 指向
python I:\AI\tokenhub\ds_leg.py --ark      # 强制切回方舟（回滚）
```

日志 `I:\AI\logs\dsleg.log`、状态 `I:\AI\config\.dsleg_state`。首次实跑输出：

```
2026-12-07 16:51:59 status: is_available=False balance=0.00 CNY；ds.base=https://ark.cn-beijing.volces.com/api/v3 model=deepseek-v4-pro-ga-260813；原生指向=False
2026-12-07 16:52:00 OBSERVE ds.base=https://ark.cn-beijing.volces.com/api/v3 余额=0.00 CNY is_available=False（不改配置）
```

计划任务用 `schtasks /create ... /sc minute /mo 30 /rl LIMITED` 建（`Register-ScheduledTask` 那条在 `-Force` 下"报成功但查不到"，改用 schtasks 才真落地），实跑 `Last Result 0`。

**这样"充值"这一步之后不需要任何手工动作**：钱到账后最迟 30 分钟内，`ds/` 自动变成真·DeepSeek 原生（1 M 上下文、可收图），余额再花完又会自动退回方舟，壳始终有字出。

---

## 六、磁盘：紧张但不该乱动

| 位置 | 剩余 | 扫描结论 |
|---|---|---|
| `C:`（SSD 120 GB 的分区，57 GB 容量） | **10.2 GB** | Temp 19 MB、Windows 更新下载 0、回收站 0 —— 没有可安全清理的大块 |
| `J:`（页文件所在） | 2 GB | `pagefile.sys` 8192 MB（当前用 1434 MB），不能动 |
| `I:` | 39.6 GB | 模型与日志都在这，够用 |

唯一"有量"的两块：`C:\Windows\WinSxS` 8.4 GB（需 `DISM /StartComponentCleanup`，属系统操作，会让后续更新变慢，不在本轮自解范围）、豆包 `UserData` 1.8 GB（在用，不能删）。**结论：C: 紧张是容量问题，不是垃圾问题**，靠清理救不回来，真要腾地得搬模型或换盘。

---

## 七、留给用户的（本机解不了）

1. **DeepSeek 充值**（最低 ¥10）：钱到位后哨兵自动接手，不需要再做任何配置。
2. **memsched 提权到 SYSTEM**（一次 UAC）：解锁 `--purge`（standby list），当前 `purge=-1`。
3. **C: 空间**：10.2 GB 是硬约束，DISM 组件清理属系统层操作，明确要做再动手。

---

## 附：本轮产物与提交

- `I:\AI\config\hub.json`：`gpu.base` → 8420 + 退役 `note`；`ds.key_env` 归位 `ARK_API_KEY`。
- `I:\AI\tokenhub\run_memsched.cmd`：`--low 1400` → `1600`。
- `I:\AI\tokenhub\hubrouter.py` + `tools/hub_router/hubrouter.py`：`POST /api/routes` 支持 `key_env`。
- `I:\AI\tokenhub\ds_leg.py`、`I:\AI\tokenhub\run_dsleg.cmd`：新增（仓库镜像 `tools/hub_router/`）。
- `tools/resilience/watchdog.json`：摘除 `gpu` 服务，加 `_note_gpu` 复活说明。
- 计划任务 `daometa-dsleg`：每 30 分钟。
- 备份：`hub.json.bak_gpualias_20261207_164306`、`watchdog.json.bak_gpu_20261207_164945`。
