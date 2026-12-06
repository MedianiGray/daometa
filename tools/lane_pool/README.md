# tools/lane_pool — 双通道分流与验证脚本

配套文档：`docs/114-双通道兼容-CPU与AMD卡不是二选一.md`

## 这套东西在干什么

8400 网关上有两条本地通道：

- `local/*` → 8420 排队 → 11434（CPU，8 线程）
- `gpu/*` → 8430（AMD R7 M440，OpenCL，6 CU）
- `both/*` → 通道池：**CPU 优先、GPU 溢出**（`kind: pool`，见 `tools/hub_router/hub.json`）

单条速率 CPU 更快，卡的价值在多一条并行通道；池化让调用方只写一个模型名，由网关按在途请求数决定去哪条。

## 脚本

| 文件 | 作用 | 前置 |
|---|---|---|
| `pool_test.py` | 单发/3 并发，打印每次落在哪条通道（读 `x-hub-lane`） | 8400/8420/11434/8430 全部就绪 |
| `pool_bench.py` | 10 请求、并发 2，对比 `local/` 与 `both/` 的聚合 tok/s | 同上 |
| `fallback_test.py` | 两条同时发，验证一条挂掉时自动回落并回写 `x-hub-fallback` | 先 `Stop-Process` 掉 8430 制造故障 |
| `lane_speed.py` | 用两种输出长度求边际解码速率（模型会提前 EOS 时参考价值有限） | 直接打 11434 / 8430 |
| `par_test.py` | 早期版：单条 vs 并行墙钟、吞吐倍数 | 同上 |

## 跑之前的两条纪律

1. **卡只能有一个实例**。重复的 `llama-server` 会把第二份权重压进同一块 2 GB 显存并抢 CU，速率直接除以 3（`predicted_per_second` 7.4 → 2.75）。`run_amd_ocl.cmd` 已有守卫，但手工 `Start-Process` 时仍要自己确认 `Get-Process llama-server` 只有一个。
2. **测卡性能必须独占**。服务常驻时叠跑 `llama-bench`，`pp64` 从 53–55 掉到 34。

## 常见读法

- `x-hub-lane: local` — 这次走 CPU；`gpu` — 走卡；缺头 — 直接指定了 `local/` 或 `gpu/`（没经过池）。
- `x-hub-fallback: gpu->local` — 派给卡但没连上，已回落到 CPU。
- `GET http://127.0.0.1:8400/healthz` 的 `lanes` — 各通道当前在途数与累计服务数。
