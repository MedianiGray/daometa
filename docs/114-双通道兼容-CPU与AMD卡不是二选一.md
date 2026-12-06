# 114 · 双通道兼容：CPU 与 AMD 卡不是二选一

> 2026-12-06 · 1.62.0 · 归属线：硅元
> 触发：用户对 113 结尾「`llama-server` 自动禁用 FA 要不要修，你定」的回应——「我是更希望有兼容平衡的方式，而不止是二选一，这是道元」。

## 一、问题重述

113 交付时的隐含结构是二选一：

- 要么用这张卡（单条更慢），要么用 CPU（单条更快）；
- 要么开 FA，要么关 FA；
- 要么修 `kv_rows` 让多序列上卡，要么不用。

用户拒绝的不是某个具体选项，而是**"必须放弃一边才能得到另一边"这个结构**。所以本轮要回答的是：这张卡和 CPU 能不能同时在场、各干各该干的部分。

## 二、先把三件事实钉死，再谈平衡

### 2.1 FA 并没有被禁用（纠正 113 的错误表述）

113 写「`llama-server` 在 `resolve_fused_ops` 里判定 Flash Attention over K/V rows 不支持，自动禁用」。复核结论：**FA 一直是开着的**。

- 日志里没有 "Flash Attention enabled" 那行，是因为 `-lv 3` 只放行 `WARN` 及以上，`LLAMA_LOG_INFO` 被过滤。凭"没看到 enabled 行"推断"被禁用"不成立。
- 用 `-fa auto` 显式启动对照（8431 临时端口），行为与默认完全一致：同样只出现两条 `WARN` 级的 `K/V rows` 提示。
- 真正被关掉的只有 `fused_kv_rows`（把「统一 KV 缓存下每个序列各看自己的行」融合进 FA 节点）。它的作用是**多序列**；单序列下退化成普通 dense mask 的 FA，结果等价、代价 ≈ 0。

### 2.2 FA 不能按层、按形状混用，是结构约束不是偷懒

`cparams.flash_attn` 深度参与构图，在模型/图构建期一次性定死：

| 位置 | 受 FA 影响的东西 |
|---|---|
| `llama-graph.cpp` | mask 类型 `cparams.flash_attn ? F16 : F32` |
| `llama-model.cpp` | 二十多处 `attn_v_trans = !cparams.flash_attn`（V 是否走转置布局） |
| `llama-graph.cpp:3250` | `kv_rows` 只在 FA 路径下走 `flash_attn_ext_rows` |

要做 per-layer / per-ubatch 的 FA 切换，等价于同时维护两套 KV 缓存布局与两套 mask。**收益是零**（单序列下 FA 开关的差别在噪声内：55.34/7.68 对 59.65/7.58），代价是整套图构造分叉。判定：不做，这不是本轮要解的平衡点。

### 2.3 单条速率：CPU 全面胜出（含 3B）

同一份 `build-opencl` 的 `llama-bench`，独占显卡（**必须独占，见第五节**）：

| 模型 | CPU（`-ngl 0 -t 8`） | AMD OpenCL（`-ngl 99`） |
|---|---|---|
| 1.5B Q4_K_M | pp64 **76.98 ± 2.14** / tg32 **11.27 ± 3.43** | pp64 **55.25 ± 0.18** / tg32 **7.38 ± 0.13** |
| 3B Q4_K_M | pp64 **29.84** / tg16 **8.75** | pp64 **27.82** / tg16 **4.96** |

服务端自报 timings（`llama-server` 单实例，`prompt_n=62`）与基准吻合：`prompt_per_second 48.68`、`predicted_per_second 7.42`。

结论：**这张卡不可能是"主力"，但它可以不当废物**——只要它的价值不在"替代 CPU"，而在"多一条同时干活的通道"。

## 三、平衡点放在系统层：一条入口，两条通道

单条打不过，就把评价指标从「单请求延迟」换成「同一段时间里能完成多少活」。两条独立后端本来就并存：

```
                 ┌──────────────────────────────┐
  客户端 ──────▶ │ 8400 hubrouter               │
  (一个 base_url)│  both/* → 通道池              │
                 └───────┬──────────────┬───────┘
                         │              │
              local/*    ▼              ▼  gpu/*
                 ┌───────────────┐  ┌──────────────────┐
                 │ 8420 排队      │  │ 8430 llama-server │
                 │  → 11434 CPU   │  │  AMD OpenCL, ngl99│
                 └───────────────┘  └──────────────────┘
```

### 3.1 网关新增 `kind: pool`

`tools/hub_router/hubrouter.py` 增加池化路由类型：

```json
{
  "name": "both",
  "prefix": ["both/", "pool/", "auto/"],
  "kind": "pool",
  "members": ["local", "gpu"],
  "strategy": "spill",
  "spill_after": 1,
  "capacity": { "local": 1, "gpu": 3 },
  "model": "qwen2.5-1.5b-instruct-q4_k_m"
}
```

- `resolve_pool()`：按 `members` 顺序找第一条"在途数 < 容量"的通道；前面那条没满就不动后面那条。
- 在途计数 `_POOL_INFLIGHT` 在 `do_POST` 里 enter/leave（`try/finally` 保证异常也归还），因此池的判定看的是**真实并发**，不是历史平均值。
- 响应头 `x-hub-lane` 回写这次落在哪条通道；`GET /healthz` 的 `lanes` 字段给出 `inflight` 与累计 `served`。
- `strategy: rr` 保留给"两条通道完全等价、只想要吞吐"的场景。

### 3.2 容量闸门为什么是 `local:1 / gpu:3`

实测 CPU 通道并发会自伤：同一批 6 个请求，串行 25.06 s、3 并发 29.98 s（慢 20%）。原因是 `infer_server` 的 8 线程被多个请求分食，每个都变慢而总吞吐不增。所以：

- CPU 那条**严格只放一条**，保住单请求延迟；
- 溢出的全部交给卡——`llama-server` 自己排队，并发只是分摊，不会让单条更慢；
- 卡满三条之后再按"最闲"退化分配。

### 3.3 两条通道互为兜底

`fallback` 从 `local: null` / `gpu: null` 改为：

```json
"local": ["gpu"],
"gpu":   ["local"],
"both":  ["local", "gpu"]
```

实测（杀掉 8430 模拟卡不可用，同时发两条 `both/` 请求）：

```
基线（两路都活）  status=200 lane=local fallback=None      3.12s
                  status=200 lane=gpu   fallback=None      5.20s
GPU 挂掉          status=200 lane=local fallback=None      2.82s
                  status=200 lane=gpu   fallback=gpu->local 4.73s
```

第二条请求本来派给卡，连不上后自动落到 CPU 并出字，响应头留下 `x-hub-fallback: gpu->local`——降级可见、不静默。

## 四、实测：平衡到底换来了什么

### 4.1 分流是否按预期发生

`both/` 单发一律落 `local`（CPU 空着就用最快的）；3 并发时 1 条落 `gpu`、2 条落 `local`：

```
[单发]  lane=local   1.44s  out=13
[单发]  lane=local   2.32s  out=21
[3 并发] wall=4.76s
  c0  lane=local   2.73s
  c1  lane=gpu     4.27s
  c2  lane=local   4.76s
healthz lanes: local {inflight:0, served:6}  gpu {inflight:0, served:1}
```

### 4.2 聚合吞吐（10 请求，并发 2，一一对应两条通道）

| 场景 | 墙钟 | 总输出 | 聚合 |
|---|---|---|---|
| `local/` 单通道 | 101.32 s | 960 tok | **9.47 tok/s** |
| `both/` 双通道 | 80.05 s | 954 tok | **11.92 tok/s** |

同一批活快了约 26%，两条通道各承担 5 条（`{'local': 5, 'gpu': 5}`）。

更早一版测试（40 token 输入、短输出、3 并发）拿到的是并行/串行吞吐比 **1.55×**。两个数不矛盾：收益随"输出长度 / 并发度 / 当时机器负载"变化，**量级在 1.25–1.55× 之间，不是固定倍数**。本机 CPU 通道本身抖动大（同一配置两次跑出 25.06 s 与 31.00 s），所以对外只说区间。

### 4.3 单条延迟没有被牺牲

`both/` 在空载时永远先落 CPU，和直接写 `local/` 没有差别（1.44–2.32 s 对同一提示词）。也就是说：**单请求不降级，多请求才提速**——这正是"兼容"而不是"折中"的地方。

## 五、踩到的坑：重复实例让卡"看起来退化三倍"

中途出现过一个假象：服务在跑，但 `predicted_per_second` 只有 **2.75**、`prompt_per_second` 只有 **14.69**，不到基准的三分之一。

排查路径与结论：

1. 先怀疑服务端参数（`-b 512 -ub 512 --jinja`）。用同参数跑 `llama-bench`，得 24.80/1.83——仍然低，说明不是参数。
2. 再怀疑降频。把参数换回默认 `-b 2048`，仍是 24.90/1.83。
3. 停掉 8430 再跑，回到 **55.25/7.38**。差异只在"服务是否在跑"。
4. 查端口与进程：8430 由一个实例持有，但机器上**还有第二个 `llama-server`**——它没抢到端口，却已经把约 1 GiB 权重压进同一块 2 GB 显存，并和真正服务的实例抢那 6 个 CU。

判定：**2 GB 卡上，重复实例不是"起不来"，而是"起来了但互相踩"**，表现是速率除以 3，很容易被误读成"卡不行"。

修法（已入库）：`tools/opencl_amd/run_amd_ocl.cmd` 加单实例守卫——

```bat
netstat -ano | findstr /R /C:"127.0.0.1:%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo [run_amd_ocl] port %PORT% already listening, skip launch
  exit /b 0
)
```

实测：在服务已就绪时再执行该脚本，输出 `port 8430 already listening, skip launch`，进程数仍为 1。

另一条纪律：**测卡必须独占**。服务常驻时叠跑基准会抢 CU，`pp64` 从 53–55 掉到 34；跑基准前先 `Stop-Process` 掉 8430 的监听进程，测完再拉回来。

## 六、边界：这套平衡不做的事

- **不承诺单条更快**。卡的单条（7.4 / 55.3）仍低于 CPU（11.3 / 77.0）。任何"用它当主力"的用法都会拿到更差的首字延迟。
- **不实现 `kv_rows` 的 GPU 路径**。OpenCL 后端在 `ggml-opencl.cpp` 的 `FLASH_ATTN_EXT` 分支明确拒收 `src[5]`（`// K/V row lists and bias are not supported`）。要支持多序列共用一份 KV 缓存并都跑在卡上，需要在 vec / tile / prefill 三条 kernel 路径里实现 I32 行索引间接寻址——改动面大、当前单序列场景代价为零，本轮不做。
- **不做按层搬层**。见 2.2，FA 的耦合决定了"一半层在卡、一半层在 CPU"要维护两套布局，且 decode 是带宽瓶颈，混合只会取两者的慢。
- **3B 只到基准，未服务化**。3B 在卡上 `27.82 / 4.96`、1.95 GiB 能全量 offload，但 2 GB 显存装不下两个实例，它和 1.5B 服务互斥；要上 3B 得改 `run_amd_ocl.cmd` 的模型路径并接受 decode 更慢。
- **池化不解决长上下文**。8430 是 `-c 2048`，超过就截断；池只看"谁闲着"，不看"谁的上下文够"。

## 七、复现清单

| 动作 | 命令/文件 |
|---|---|
| 起卡服务（带单实例守卫） | `I:\AI\work\run_amd_ocl.cmd` → 8430 |
| 网关配置 | `I:\AI\config\hub.json`（八路由，含 `both` 池） |
| 网关实现 | `I:\AI\tokenhub\hubrouter.py`（`resolve_pool` / `_lane_*` / `x-hub-lane`） |
| 分流验证 | `tools/lane_pool/pool_test.py` |
| 聚合吞吐 | `tools/lane_pool/pool_bench.py` |
| 互为兜底 | `tools/lane_pool/fallback_test.py`（先杀 8430 再跑） |
| 服务端分段速率 | `tools/lane_pool/lane_speed.py`、内联取 `timings` |
| 独占基准 | `llama-bench -m <模型> -ngl 99 -p 64 -n 32 -r 3`（先停 8430） |

## 八、证据索引

| 结论 | 证据 |
|---|---|
| FA 实为开启 | `I:\AI\work\_fa_auto_pick.txt`（`-fa auto` 对照日志）、`_srv3_fa.txt` |
| FA 与 mask/V 转置耦合 | `src/llama-graph.cpp:3228/3250/3378`、`src/llama-model.cpp` 的 `attn_v_trans` |
| OpenCL 拒收 `src[5]` | `ggml/src/ggml-opencl/ggml-opencl.cpp:1653` |
| 独占基准 55.25/7.38 | `I:\AI\work\_bench_ex1.txt` |
| 服务端 timings 48.68/7.42 | `I:\AI\work\_srv_timings2.txt` |
| 重复实例导致三倍慢 | `_srv_timings.txt`（2.75/14.69）对 `_srv_timings2.txt`（7.42/48.68） |
| 分流落点与 healthz | `I:\AI\work\_pool_result2.txt` |
| 聚合吞吐 9.47 → 11.92 | `I:\AI\work\_pool_bench3.txt` |
| 互备 `gpu->local` | `I:\AI\work\_fb_gpudown.txt` |
| 单实例守卫 | `I:\AI\work\_guard.txt` |
