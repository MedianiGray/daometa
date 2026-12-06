# 113 · AMD R7 M440 OpenCL 启用实录

> 一句话结论：**这块卡不是"插着不能算"，是"Vulkan 驱动实现断了，OpenCL 侧活着"**。2026-12-06 已用 llama.cpp 的 OpenCL 后端把它跑起来：`pp64 55.34 t/s`、`tg32 7.68 t/s`，输出正确；本机 `127.0.0.1:8430` 已常驻服务，并经 `8400` 网关以 `gpu/` 前缀对外可用。

## 一、结论先摆

| 项目 | 实测值 | 备注 |
|---|---|---|
| 设备 | `Iceland (OpenCL 2.0 AMD-APP (3075.13))` | OpenCL 报的设备名，实为 Radeon R7 M440 |
| 平台 | `AMD Accelerated Parallel Processing` | 需 `GGML_OPENCL_PLATFORM=AMD` 才选中 |
| 计算单元 | 6 CU | `clinfo` 报 `Max compute units: 6` |
| 显存 | 2,147,483,648 B（2 GB），可用 1,024 MiB | `-ngl 99` 全量 offload 1.5B Q4_K_M 可行 |
| prefill | **55.34 ± 0.02 t/s**（pp64） | 比 Intel UHD 620 Vulkan 的 32.22 高 **72%** |
| decode | **7.68 ± 0.04 t/s**（tg32） | 仍低于 CPU 的 12.84，这是 2 GB / GCN 1.0 的带宽税 |
| 输出质量 | 正确 | "显存是用于存储图像和视频数据的内存……" |
| flash-attn | 可用（tile 需调小） | 默认 `128:128 → bm=32`，否则 `CL_OUT_OF_RESOURCES` |

判定：**从"第四层断在驱动，等效于不存在"，改为"可用，定位是 prefill 加速器"**。

**复测（当日 13:0x，重编译后）**：独占 GPU 时 `pp64 53.22 ± 3.30 / tg32 8.08 ± 0.26`，与上表一致（差异在波动范围内）。**注意：基准必须在 8430 服务停止时跑**——服务常驻占着 1 GiB 显存与全部 6 个 CU，叠跑时实测掉到 `pp64 33.98 / tg32 2.99`，不是卡变慢，是两块负载抢同一批 CU。

## 二、Vulkan 为什么死、OpenCL 为什么活

同一张卡、同一个驱动包（Adrenalin `u0360470.inf\B360357`），两条路径一个崩一个通，差别不在硬件而在驱动实现：

- **Vulkan 侧**：ICD 只在 DriverStore（`amd-vulkan64.json` → `amdvlk64.dll`，api 1.2.133）。四条路都试过——禁用 switchable 层、用 AMD 自带 `vulkan64.dll` 劫持、显式 `VK_ICD_FILENAMES`、`-ngl 1` 单层 offload，**全部崩在 `vulkan-1.dll` 偏移 `0x5bb1a`（0xC0000005）**。`--list-devices` 能列出 `AMD Radeon R7 M440 (2048 MiB)`，说明枚举没问题，是提交/建 device 时崩。
- **OpenCL 侧**：同一目录下 `amdocl64.dll`（71,096,432 B）、`amdocl12cl64.dll`、`AMD_OpenCL64.dll`、`amd_comgr.dll`、`clinfo.exe` 一应俱全；`clinfo.exe` 直接证明设备活着（OpenCL C 2.0、6 CU、device driver 3075.13）。

**教训**：判断"卡能不能用"不能只看 Vulkan。老 GCN 在 2020 年之后的驱动里，Vulkan 实现常被降级或截断，而 OpenCL 的 ROCm/APP 路径仍完整。

## 三、打通 OpenCL 的三道门槛

llama.cpp 的 OpenCL 后端按下发平台写死，桌面 AMD 要过三关：

1. **平台选择**：默认取第一个平台（本机是 Intel）。设 `GGML_OPENCL_PLATFORM=AMD`（源码按子串匹配）后选中 AMD 平台，设备名报 `Iceland`。
2. **GPU 白名单**：`ggml_opencl_is_device_supported()` 原本只认 Adreno/Qualcomm/Intel，其余 `return false`。改为不拒绝，打印 WARN 并继续，同时把族标记为新加的 `GPU_FAMILY::AMD_GCN`。
3. **kernel 没有 AMD 分支**：40+ 个 `.cl` 只有 `#ifdef INTEL_GPU` / `#elif defined(ADRENO_GPU)` 两套 `N_DST` / `N_SIMDWIDTH`，AMD 两边都不进 → 宏未定义、编译失败。必须**源码级批量补 `#else` 分支**（不能用 `-D`，因为文件里有 `#undef`）。

补充三处硬伤：

- **无 `cl_khr_subgroup_shuffle`**：24 个 kernel 用 `sub_group_shuffle_xor` / `sub_group_shuffle`。用 `sub_group_broadcast` 等价模拟（`lane ^ mask` / 指定 lane），条件编译只在无 intel/qcom 扩展时启用。
- **地址空间不相交**：OpenCL C 2.0 拒绝对 `global void*` 与 `private` 指针做 `!=`（"Operands are in disjoint address spaces"）。强转 `(global void*)` 无效，必须改成整数比较 `(ulong)srcX != (ulong)src0`，共 5 个文件。
- **`REQD_SUBGROUP_SIZE_*` 未定义**：kernel 直接引用这些 attribute 宏。编译时追加空定义（`-DREQD_SUBGROUP_SIZE_16= ...`），只在 `GGML_OPENCL_AMD_GCN` 存在时生效。

## 四、数值错的三层根因

第一版能跑出 51.36 t/s，但生成是 `beg####` 乱码。根因不在 kernel 数学，而在 **host 侧几何参数与 kernel 编译期几何不匹配**：

1. **族枚举不认**：引入 `AMD_GCN` 后，`gated_delta_net.cpp` 的 `sg_size` 三元判断对未知族返回 `-1` 并 `exit(1)`；`rms_norm.cpp` / `norm.cpp` / `group_norm.cpp` / `l2_norm.cpp` 的 `else GGML_ASSERT(false && "Unsupported GPU")` 同样直接打挂。修法是给这些分支加 AMD 项。
2. **`==ADRENO` 判断漏了 AMD**：`mul_mat.cpp:5641` 等位置的 `else GGML_ASSERT("TODO: Unknown GPU")`，以及 78 处按族取 `nth0/nth1/ndst/sgs` 的分支——AMD 走不进去。统一改成"ADRENO 或 AMD_GCN"（几何取 wave64 那一套）。
3. **专有 kernel 不能跟着开**：`l4_dr_ls` / `l4_dr_lq` 只在 `==ADRENO` 时创建，AMD 上要跳过（否则 `clCreateKernel` 报 `-46`）。所以两处保持只认 ADRENO：kernel 创建处与 `adreno_use_lane_split` 开关。

一句话：**host 给的 workgroup 必须与 kernel 里 `N_SIMDWIDTH × N_DST` 对齐；AMD 的 wavefront 是 64，所以走 Adreno 那套几何，但不能启用 Adreno 专有 kernel。**

## 五、flash-attn 的 LDS 墙

FA 打开后，`FLASH_ATTN_EXT` 报 `clEnqueueNDRangeKernel err=-5`（`CL_OUT_OF_RESOURCES`）。诊断办法：在 `enqueue_ndrange_kernel` 失败分支打印 `kernel` 名、`global/local work size` 与 `CL_KERNEL_LOCAL_MEM_SIZE`，拿到 `global=(128,12) local=(128,1) localMem=41472`。

原因：GCN 1.0 每 CU 的 LDS 64 KB，128 线程（2 个 wave）时按 wave 计的 local 需求翻倍越界。解法是把 128 维的 FA tile 从 `bm=64` 降到 `bm=32`（`fa_tune.h` 里 `{128,128,...}` 一行），`n_split` 随之关掉。改完默认即通，无需环境变量。

`GGML_OPENCL_FA_TUNE=128:128:32:32:1:0` 是现成的运行期旋钮，便于以后在不重编译的情况下试别的组合。

## 六、启动与集成

`I:\AI\work\run_amd_ocl.cmd`：

```
set GGML_OPENCL_PLATFORM=AMD
set GGML_OPENCL_AMD_GCN=1
llama-server.exe -m qwen2.5-1.5b-instruct-q4_k_m.gguf -ngl 99 -c 2048 -b 512 -ub 512 --host 127.0.0.1 --port 8430 --no-warmup --jinja
```

- 网关：`I:\AI\config\hub.json` 增加路由 `gpu`（前缀 `gpu/`、`amd/`，base `http://127.0.0.1:8430`），各云端 fallback 链尾补 `gpu`。
- 实测：`POST http://127.0.0.1:8400/v1/chat/completions`，`model=gpu/qwen2.5-1.5b-instruct-q4_k_m` → 200，回答"显存是计算机显卡中用于存储图像数据的内存。"，usage `35 -> 15`。
- 编码坑：PowerShell `Invoke-RestMethod` 默认按 Latin-1 发中文，必须 `[Text.Encoding]::UTF8.GetBytes($json)` + `charset=utf-8`，否则模型收到空 prompt 回"I don't see any text"。
- 端点坑：`llama-server` 在模型加载完成前对 `/health` 返回 **503**，此时经网关转发也是 503。1.5B 从 I 盘冷读约 30 秒，脚本里要等 `health=200` 再发请求。
- 自愈：`tools/resilience/watchdog.json` 已加第四项 `gpu`（端口 8430、`startup_grace` 90、带 `GGML_OPENCL_PLATFORM/AMD_GCN` 环境变量）。实测杀掉进程后 `watchdog.py --once` 2 秒内拉起、`状态：infer=ok queue=ok hub=ok gpu=restarted`，随后经 8400 请求正常出字。开机自启沿用既有计划任务 `daometa-watchdog`，无需另建。
- 并发坑：服务与 `llama-bench` 同时跑会互相抢 CU，基准数直接腰斩（53 → 34）。测性能先停服务，`Stop-Process` 掉 8430 的监听进程再跑。
- 重复实例坑（2026-12-06 补）：手工起过一次后没清干净，残留的第二个 `llama-server` 仍占着约 1 GiB 显存与 6 个 CU，端口由另一个实例持有，于是"服务在跑、速率却只有 1/3"（prefill 48.7 → 14.7、decode 7.4 → 2.75）。`run_amd_ocl.cmd` 已加单实例守卫（`netstat` 发现 8430 已监听就直接退出），复用同一个端口前先确认 `llama-server` 进程只有一个。

## 六点五、诊断补丁的收尾

`enqueue_ndrange_kernel` 里原本为定位 `-5` 加的 `GGML_ABORT` 已降级为 `GGML_LOG_ERROR` + 原生的 `CL_CHECK(clEnqueueNDRangeKernel(...))`：失败时依旧按上游语义报错退出，但会先把 `kernel / global / local / devMaxWG / localMem / privMem` 打进日志。这样保留诊断价值，又不改变 llama.cpp 的错误处理契约。

## 七、边界与不做的事

- **单条速率不如 CPU**（2026-12-06 独占复测）：1.5B 上 `pp64 55.25 / tg32 7.38`，CPU `pp64 76.98 / tg32 11.27`。两条都慢于 CPU，所以它的价值不在"替掉 CPU"，而在"多一条并行通道"——见 `docs/114`。
- **只到 1.5B**：2 GB 显存，Q4_K_M 的 1.5B（1.04 GiB）刚好全量 offload；3B（约 1.9 GiB）已贴边，7B 不可能。
- **server 侧 FA 其实是开着的**（2026-12-06 复核，纠正本节早前表述）：早前"被自动禁用"的判断是误读——`-lv 3` 只放行 `WARN` 及以上，`LLAMA_LOG_INFO`（"Flash Attention enabled"那行）被过滤掉了；用 `-fa auto` 显式启动对照，行为完全一致。`resolve_fused_ops` 关掉的只是 `kv_rows` 融合：OpenCL 后端在 `ggml-opencl.cpp` 的 `FLASH_ATTN_EXT` 分支明确拒收 `src[5]`（K/V 行索引）与 bias，单序列下退化为普通 dense mask 的 FA，结果等价、代价≈0。另：FA 不能按层或按形状混用——mask 类型（F16/F32）与 V 是否转置都在构图期随 `cparams.flash_attn` 一次性定死。
- **不装新 Adrenalin**：GCN 1.0 已移出主线驱动，现有 `27.20.1034.6` 是能用的最后一版，OpenCL 组件完整，不动它。

## 八、复现清单

源码：`I:\AI\work\llama.cpp`（`ggml/src/ggml-opencl`）

| 脚本 | 作用 | 幂等 |
|---|---|---|
| `tools/opencl_amd/patch_amd_kernels.py` | 58 个 `.cl` 补 `#else` 几何分支 | 是（靠 MARK 注释） |
| `tools/opencl_amd/patch_amd_shuffle.py` | 24 个 `.cl` 补 shuffle fallback | 是 |
| `tools/opencl_amd/patch_amd_addrspace.py` / `...2.py` | 5 个 `.cl` 指针比较改整数比较 | 是 |
| `tools/opencl_amd/patch_amd_host.py` | 78 处 `==ADRENO` 纳入 AMD（排除 2 处专有 kernel） | 是 |
| `tools/opencl_amd/patch_amd_norm.py` | norm 类 6 处 `Unsupported GPU` 断言补 AMD | 是 |
| `tools/opencl_amd/patch_fa_bm.py` | `fa_tune.h` 的 128 维 tile 降为 bm=32 | 是 |

编译：`I:\AI\work\build_ocl.cmd`（vcvars64 + Ninja + `-DGGML_OPENCL=ON -DGGML_OPENCL_TARGET_VERSION=200 -DGGML_OPENCL_EMBED_KERNELS=ON -DOpenCL_INCLUDE_DIR/I_LIBRARY=自建 SDK`），产物在 `llama.cpp\build-opencl\bin`，末行 `BUILD_OK`。

注意：CMake 里写的 `CMAKE_RUNTIME_OUTPUT_DIRECTORY=I:/AI/downloads/oclbin` 实际未生效，产物仍在 `build-opencl\bin`，别去 `oclbin` 找。

## 附：证据文件索引（会话目录）

| 文件 | 内容 |
|---|---|
| `_ocl1.txt` | `clinfo` 双平台输出（AMD 6 CU / OpenCL C 2.0） |
| `_oclbench7.txt` | 第一次跑通（51.36 / 9.33） |
| `_oclgen1.txt` | 乱码 `beg####` 证据 |
| `_oclgen10.txt` | 修好后正确输出 |
| `_oclbench14.txt` | 关 FA 的基准（59.65 / 7.58） |
| `_oclbench15.txt` | 开 FA + bm=32 的基准（55.34 / 7.68） |
| `_oclbuild*.txt` | 各轮编译日志 |
| `_vktry1~6.txt`、`_amd5.txt` | Vulkan 判死证据链 |
