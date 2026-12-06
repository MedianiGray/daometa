# opencl_amd — 让桌面 AMD（GCN 1.0）跑起 llama.cpp OpenCL 后端

配套文档：`docs/113-AMD-R7-M440-OpenCL启用实录.md`

本机实测目标：Radeon R7 M440（OpenCL 设备名 `Iceland`，6 CU，2 GB），OpenCL C 2.0，驱动 3075.13。
结果：`pp64 55.34 t/s` / `tg32 7.68 t/s`，输出正确。

## 为什么需要补丁

llama.cpp 的 `ggml-opencl` 只按 Adreno(intel/qcom) 两族写死：kernel 里 `#ifdef INTEL_GPU` / `#elif defined(ADRENO_GPU)` 两套几何，host 侧 `if (gpu_family == ADRENO)` 分发。桌面 AMD 两边都不进，表现为
kernel 编译失败（宏未定义）、或 host 抛 `TODO: Unknown GPU` / `Unsupported GPU`，或几何不匹配导致输出乱码。

## 执行顺序（对 `llama.cpp` 源码树）

```
python patch_amd_kernels.py      # 58 个 .cl 补 #else 几何分支，引入 AMD_GCN_SHUFFLE_FALLBACK
python patch_amd_shuffle.py      # 24 个 .cl 用 broadcast 模拟 sub_group_shuffle*
python patch_amd_addrspace.py    # 指针比较改 (ulong) 整数比较（5 个 .cl）
python patch_amd_addrspace2.py   # 同上，补漏
python patch_amd_host.py         # 78 处 ==ADRENO -> (==ADRENO || ==AMD_GCN)，跳过 2 处专有 kernel
python patch_amd_norm.py         # norm/rms_norm/group_norm/l2_norm 的 Unsupported GPU 断言
python patch_fa_wg.py            # flash_attn.cpp n_q==1 分支 local tile：AMD 用 64
python patch_fa_bm.py            # fa_tune.h 的 128 维 tile bm 由 64 降到 32（GCN 1.0 LDS 上限）
```

全部脚本幂等（第二次执行计数为 0），可直接重跑。

前置：`ggml-opencl.cpp` 里 `ggml_opencl_is_device_supported()` 需改为不拒绝未知厂商，并把族设为
`GPU_FAMILY::AMD_GCN`（`cl-common.h` 的 enum 需先加该成员）——这一步是手工小改，脚本不覆盖。

## 编译

`build_ocl.cmd`：vcvars64 + Ninja，关键开关
`-DGGML_OPENCL=ON -DGGML_OPENCL_TARGET_VERSION=200 -DGGML_OPENCL_EMBED_KERNELS=ON`
加自建 OpenCL SDK 的 `-DOpenCL_INCLUDE_DIR` / `-DOpenCL_LIBRARY`（本机 `I:\AI\work\opencl-sdk`）。

产物在 `llama.cpp\build-opencl\bin`。CMake 里写的 `CMAKE_RUNTIME_OUTPUT_DIRECTORY` 实际不生效，别去那里找。
exe 只有 11 KB，是 launcher，真逻辑在 `ggml-opencl.dll`——判断"是否真编译进去"看这个 DLL 的时间戳。

## 运行

`run_amd_ocl.cmd` 起 `llama-server` 于 `127.0.0.1:8430`，需要两个环境变量：

- `GGML_OPENCL_PLATFORM=AMD` —— 否则选中本机第一个平台（Intel）
- `GGML_OPENCL_AMD_GCN=1` —— 让编译期追加上 `-DREQD_SUBGROUP_SIZE_*=`

FA 调试旋钮：`GGML_OPENCL_FA_TUNE=128:128:32:32:1:0`（bm 必须 32，64 会 `CL_OUT_OF_RESOURCES`）。

## 已知边界

- decode 7.68 t/s 低于 CPU 12.84，价值在 prefill（比 Intel Vulkan 高 72%）。
- 2 GB 只够 1.5B Q4_K_M 全量 offload。
- `llama-server` 会自行禁用 FA（`resolve_fused_ops` 判定不支持），cli/bench 可开。
- 不升级 Adrenalin：GCN 1.0 已移出主线，现版驱动是最后一个 OpenCL 完整的版本。
