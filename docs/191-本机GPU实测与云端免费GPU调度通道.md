# 191 · 本机 GPU 实测与云端免费 GPU 调度通道（Kaggle 打穿验证）

日期：2026-12-24　｜　状态：本机腿已通，云端腿机件已通、卡在一条手机验证

---

## 一、这一轮拿到了什么硬数字

同一份权重（Qwen2.5-1.5B-Instruct Q4_K_M，1.04 GiB）、同一套 llama.cpp（Vulkan 构建 b13598）、同一组测试（pp32 预填充 / tg16 生成）：

| 算力腿 | 预填充 pp32 | 生成 tg16 | 备注 |
|---|---|---|---|
| Intel UHD 620（`-ngl 99 -dev Vulkan0`） | **17.53 t/s** | **10.05 t/s** | 全量卸载成功，含着色器编译总耗时 485 s |
| CPU（`-ngl 0 -t 6`） | 未能出数 | 未能出数 | 进程多次以 `0xC0000005`（访问违例）退出，见下 |
| 本地 llama_cpp 服务（实测） | — | **≈1.32 t/s** | 内存仅剩 1~2 GB 时磁盘颠簸，同一模型退化十倍 |
| AMD R7 M440（`Vulkan1`） | 未能出数 | 未能出数 | 崩溃；历史实测（359pt 同题）也比 CPU 慢：CPU 7.77 s vs GPU 9.02 s |

**结论（可核事实 + 推论分开写）**

- 可核事实：Intel 核显全量卸载后，生成速度 10.05 t/s；CPU 侧历史实测约 11~12 t/s（docs/104）。
- 推论：这块硬件上 **GPU 推理不比 CPU 快**。原因不是驱动没装好，是算术强度不够——batch=1 的 1.5B 解码，每搬一个权重只做一次乘加，瓶颈在显存/内存带宽（核显与 CPU 共用 7.43 GB DDR4，UMA 架构，`fp16:1` 但带宽共享），GPU 那点多出来的算力根本喂不饱。
- 价值判断：本机两块 GPU 的正确定位是**视频编码、图像滤镜、DML 小算子**，不是 LLM 推理。想要数量级提升，只有云端 GPU 一条路——这与上一轮判断一致，本轮拿到了它自己的实测背书。

**关于 `0xC0000005` 崩溃（已定位，不是驱动坏）**

同一条 `llama-bench` 命令，在可用内存 2.08 GB 时能跑满 485 s 出数，在可用内存 1.20~1.60 GB 时 6~27 s 就崩。判据是**提交额度（commit）不足**：模型 1.04 GB + 计算缓冲 + 分页文件余量不够，mmap 失败直接表现为访问违例。处置：先压缩工作集（`EmptyWorkingSet` 逐个进程压，本轮压了 24 个进程，回收 ~0.9 GB），再跑；仍不够就停掉本地推理服务腾出 1.1 GB。

---

## 二、GPU 到底是怎么被"调用"起来的（链路拆开看）

用户问得很实在：程序点一下，GPU 就动了，中间发生了什么。链条是四层：

1. **应用层**：进程调用某个库的接口（`torch.matmul`、`ggml_backend_graph_compute`、DirectML 的 `IDMLDevice`）。
2. **运行时层**：库把算子翻译成该 GPU 的原生指令——NVIDIA 走 CUDA，AMD/Intel 走 Vulkan 或 OpenCL，Windows 通用走 DirectML。这一层负责编译内核（shader）、管理命令队列。
3. **驱动层**：内核态驱动（`nvlddmkm.sys` / `amdkmdap.sys` / `igdkmd64.sys`）把命令队列交给 GPU 硬件队列，分配显存，处理缺页。
4. **硬件层**：GPU 的 SM/CU 阵列执行，结果写回显存，驱动发中断通知 CPU。

对我们这台机器：`llama-bench` → ggml 的 Vulkan 后端 → `ggml-vulkan.dll` → Intel 的 Vulkan 驱动（`igvk64.dll`）→ UHD 620。`-ngl 99` 的意思是"把 99 层全部放进显存"，它才真正走 GPU；`-ngl 0` 就退回 CPU 的 AVX2 内核，GPU 一点不参与。

**决定快慢的三个量**：算力（FLOPS）、带宽（GB/s）、数据复用次数（算术强度）。小模型 + 单条请求 = 算术强度极低，带宽说了算，所以共用内存的核显赢不了 CPU。

---

## 三、云端免费 GPU：Kaggle 通道被打穿了三层，只剩一层人工

### 已经跑通的（本轮实测）

| 环节 | 手段 | 结果 |
|---|---|---|
| 登录态 | `kaggle config view` | `username=medianigray`、`auth_method=OAUTH`、凭据 `C:\Users\35342\.kaggle\credentials.json`，**无需验证码** |
| 推内核 | `kaggle kernels push -p <dir>` | `Kernel version 1 successfully pushed` |
| 云上执行 | 内核自拉模型、跑评测 | **25 秒**从推送到 COMPLETE（探针） |
| 取回结果 | `kaggle kernels output` | `probe.json` / `res.json` 自动落回本地 |

探针内核（`I:\ai_gpu\cloud\kaggle\probe\kernel.py`）实测环境：Python 3.13.18、**4 核 CPU、31.3 GB 内存**、torch 2.11.0+cpu、transformers 5.20.2、datasets 4.8.5。

### 卡住的是这一层（可核事实）

`"cuda_available": false`、`nvidia-smi` 空输出、`huggingface.co` 与 `api.github.com` 都 DNS 失败。原因是 Kaggle 的硬规则：**GPU 与 Internet 开关都要求账号完成短信手机验证**（`kaggle.com/settings/phone-verification`）。多份 2026 年的资料口径一致：没有验证号码，Accelerator 和 Internet 两个开关就是灰的。验证后额度为 **每周 30 小时**，T4×2（15 GB×2）或 P100（16 GB），单次最长 12 小时。

这条是**身份类操作，只能本人做**（短信码）。做完这一条，剩下的全自动。

### 另一条路：Google Colab

Colab 免费 T4 只需要一个 Google 账号，**没有手机验证这一关**（这是它相对 Kaggle 的主要优势）。代价是要先有 Google 账号——用户之前提过想顺手注册，那属于账号身份流程，同样要本人过验证环节。两条路的取舍：Kaggle 一步短信就开工（现有账号、现有 CLI、已跑通），Colab 要新号但后续更宽松。

### 顺带排掉的一条假设（省得以后再试）

试过"把模型打成 Kaggle 数据集上传，绕开无 Internet"：`kaggle datasets create` 与 python API `dataset_create_new` 都**卡死无返回**（>240 s），而同一凭据下 `datasets list` 秒回。判断是上传端点被当前网络挡掉。**结论：数据集staging 这条路在现行网络下不可用**，云端要模型就必须开 Internet，也就是必须验证。

---

## 四、统一调度器：`I:\ai_gpu\dispatch\gpu_bridge.py`

不是又写一套引擎，是一张**路由表 + 一本台账**。因为一轮 WSP 的三种活吃的东西完全不同：

- 出编辑提案 → 吃 LLM 质量 → 本机 8400 网关（`ds/` 腿）
- 算分评测 → 吃 GPU 吞吐 → 云端；本机 GPU 实测不如 CPU，不接
- 记台账/裁剪 → 吃内存耐心 → 本机 numpy

```powershell
python gpu_bridge.py probe                 # 刷新能力表 → dispatch\capabilities.json
python gpu_bridge.py probe --cloud         # 推一次探针核，cuda 通了就自动把 gpu_verified 置 true
python gpu_bridge.py route  --job job.json # 只算路由，不动手
python gpu_bridge.py score  --job job.json # 执行：有 edits 走云端，无 edits 走本地基线
python gpu_bridge.py ledger --tail 10      # 台账 dispatch\ledger.jsonl
```

本轮实测：`score --job job_local_base.json --backend local` 走本地腿 2/2 正确、
61.6 s（含冷启动），结果已入台账。云端腿同一入口，`probe --cloud` 会在 GPU 解锁后自动切换。

### 云端批处理为什么这样设计

Kaggle kernel 是"推送→排队→跑→结束"，没有交互通道，所以：

- job（编辑清单 + 练习批次 + 采样口径）**随内核源码 base64 内嵌**推上去，不走网络；
- 权重不推（1.6 GB 推不动），内核自己从 HF 拉；
- 每轮结果 `res.json` 落 `/kaggle/working`，跑完取回；
- 云端**无状态**：`reset=False` 时 job 里带全量编辑，逐轮重放；状态只在本地的编辑账本里——与 `I:\ai_gpu\wsp` 现有的文件桥协议完全一致。

入口：`I:\ai_gpu\cloud\kaggle\kaggle_runner.py`（`--job` 一条命令跑完一轮，`--build-only` 只生成目录）。

---

## 五、下一步（按阻力排序，不需要再拍板）

1. **本人做一次**：打开 `https://www.kaggle.com/settings/phone-verification` 填手机号收码（1 分钟）。做完说一声，我这边 `probe --cloud` 立刻复核，`cuda:true` 即自动解锁。
2. 解锁后第一条命令（已备好）：`python gpu_bridge.py score --job I:\ai_gpu\dispatch\job_baseline20.json` —— 0.8B 在 20 题 ×2 采样上的**动笔基线**，这是"6 倍"倍率的起点数字。
3. 基线出来后再开 WSP 轮次：本地 8400 出编辑 → 云端算分 → 台账累加，目标是把 MATH/GSM8K 的实测倍率填进第 190 篇的空格里。
4. 本地腿定位照旧：只当"云全断"兜底与视频/图像算力，不再指望它跑 LLM。
