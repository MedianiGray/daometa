# 100 · 官方 llama-server 替换评估与排期

> 版本 1.47.0 ｜ 2026-12-04
> 问题：官方 llama-server 要不要安排、排在哪儿、换了得到什么。
> 结论：**该换，但它现在只值一件事——prompt cache。** 其余四条收益在本机当前条件下接近零。而下载被网络卡住，已挂后台续传。

---

## 一 先给结论

| 问题 | 回答 |
|---|---|
| 该不该换 | **该**。当前自写 `infer_server` 每次请求都是从零 prefill，agent 多轮里这是纯浪费 |
| 排第几 | **网络恢复后的第一优先**。它比加内存便宜，比换模型立竿见影 |
| 现在能做吗 | 二进制下不来（3 KB/s），已挂后台断点续传；配置与验证脚本可以提前备好 |
| 换了会不会推翻 8400 | **不会**。8400 是路由层，llama-server 只是 local 这一路的上游，换个端口就行 |

**一句话：这不是「要不要用官方工具」的面子问题，是「要不要停止重复计算」的账。**

---

## 二 五条收益，逐条称重

网上说 llama-server 好，通常一口气列五条。但在这台机器上，它们的权重差得很远。

| # | 收益 | 本机当前价值 | 理由 |
|---|---|---|---|
| 1 | **prompt cache / slot 复用** | **高** | agent 每轮重发全部历史，前缀重复率 90%+。见第三节的账 |
| 2 | 原生 `tool_calls` 解析（`--jinja`） | 中 | 兜底层已跑通；原生解析让兜底从「主力」降为「保险」，是可靠性提升不是从无到有 |
| 3 | KV cache 量化（`-ctk q8_0 -ctv q8_0`） | **≈0** | 1.5B / 2048 ctx 的 KV 才几十 MB，省不出东西。上 7B 或 8192 ctx 才值钱 |
| 4 | 多 slot 并行 | **0** | 可用内存常年在 1 GB 以下，只能开 1 个 slot。开了就是换页 |
| 5 | Vulkan 后端 | 另有目标 | 这是 docs/98 的待办（独显 prefill），不是「换 server」的收益，只是同一个包里顺带 |

**所以换的理由只有一个：第 1 条。** 如果第 1 条不成立，这次替换就不划算——这是判断标准，不是态度。

---

## 三 这笔账有多重（用今晚的实测反推）

当前 `infer_server` 的实测（2026-12-04，Qwen2.5-1.5B / 8 线程 / ctx 2048）：

| 场景 | prompt | completion | 总耗时 |
|---|---|---|---|
| 普通问答 | 37 | 15 | 1717 ms |
| 带工具定义 | 187 | 20 | 3418 ms |
| 工具往返第二轮 | 241 | 32 | 2940 ms |

反推 prefill 速度（扣掉 decode 时间后，按生成 90 tok/s 估）：

- 带工具定义那次：`(3418 − 20/90×1000) / 187 ≈ 17.1 tok/s`？—— 这个反推明显偏低，说明**模板渲染（tools 注入）本身有额外开销**，不能全算作 prefill。
- 不带工具的往返那次：`(2940 − 32/90×1000) / 241 ≈ 10.7 tok/s`。

两个数差得远，说明**单看 prompt token 数反推不可靠**，因为 prompt 结构不同、模板开销不同。

保守取一个区间：**有效 prefill 吞吐 15–60 tok/s**。

拿 40 tok/s 中位估算 agent 场景：

```
每轮历史 1000 token
无缓存：1000 / 40 = 25 秒，纯等待
有缓存（新增 100 token）：100 / 40 = 2.5 秒
每轮省 22.5 秒
五轮对话省 112 秒
```

**这就是 prompt cache 的价值：不是让每个 token 更快，而是让已经算过的不再算。**

对照 docs/96 的根本式子——`日产出 = 单次速度 × 可用时长 × 并行度 × 一次通过率`——prompt cache 打的是「单次速度」里的**引擎效率**项，属于不花钱就能拿的乘数。

> 说明：上面 15–60 tok/s 是**从总耗时反推的估算**，不是直接测量的 prefill 指标。要精确值，得等 llama-server 起来后用 `--verbose` 的 `prompt eval time` 读，那是它能给出的直接数字。

---

## 四 网络现实：这次真的卡在下载

| 尝试 | 结果 |
|---|---|
| GitHub API 取 release | 成功拿到元数据（v1.1.1 / b12986） |
| 直连下载 vulkan-x64（36.8 MB） | `Invoke-WebRequest` **996 秒超时**，只到 8.9 MB |
| 镜像 `gh-proxy.com` 续传 | 100 秒下 0.32 MB，**约 3 KB/s** |
| 国内反代 `bgithub.xyz` | HTTP 000，**不通** |
| winget 源 | **无 llama.cpp 官方包**（只匹配到一堆客户端） |

按 3 KB/s 算，36.8 MB 需要约 3.4 小时。这不是「慢一点」，是**在可用时间内下不完**。

已做的处理：后台起了一个 40 轮断点续传循环（`I:\AI\bin\_dl_llama.ps1`），每轮 150 秒上限、失败续传、下够 29,232,259 字节自动解压。日志在 `I:\AI\logs\llama_dl.log`。它自己跑，不占对话。

**换渠道的三个备选**（按成本排）：

1. **等后台下完**：0 成本，不确定何时。
2. **换更小的包**：`cpu-x64` 只有 24.4 MB，比 vulkan 少 12 MB。但这样就去掉了 Vulkan——**如果目标同时包含 docs/98 的显卡实测，那 12 MB 不能省**。
3. **在云电脑上下再传回来**：云侧网络通常比本机好，但云侧没有 `I:\AI`，需要走文件传输。多一道手续。

---

## 五 版本这件事，有个坑要先说

llama.cpp 已经**从 build 号改成 1.x 语义化版本**：

| tag | 时间 | 资产数 | 说明 |
|---|---|---|---|
| **v1.1.1** | 2026-12-04 08:21 | **1** | 「最新稳定」，但**没有 Windows 包** |
| b12986 | 2026-12-04 14:14 | 38 | 完整构建线，标 pre-release |

**所以不能按「装最新稳定版」的思路办**——v1.1.1 根本下不到 Windows 二进制。实际要装的是 **b12986**，尽管它挂着 pre-release 标签。

这是版本号迁移期的典型错位：**稳定性标签和可用资产不是一回事。**

另一个坑：1.x 迁移可能改动命令行参数。b12986 是 1.0 之后的构建，`-ctk/-ctv/--jinja` 这些参数是否还在原名，**必须以 `llama-server --help` 实际输出为准**，不能照抄老教程。

---

## 六 替换方案：不覆盖，先并行

**原则：不拆掉能用的东西去赌一个没验证的东西。**

### 步骤

1. 解压到 `I:\AI\bin\llama-b12986-vulkan\`
2. **在 11435 起 llama-server**，与现有 11434 并存：
   ```bat
   llama-server.exe -m C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf ^
     --host 127.0.0.1 --port 11435 ^
     -c 2048 -t 8 -ngl 0 --jinja ^
     -ctk q8_0 -ctv q8_0 --parallel 1
   ```
   （参数名待 `--help` 核对；`-ngl 0` 先用纯 CPU，Vulkan 另开一次对照）
3. 在 hubrouter 加一条路由 `lls/` → 11435，**不动 local**
4. 跑对照测试（第七节）
5. **只有三项都不差，才把 11434 换掉**

### 换掉之后会坏的五处（提前列清）

| 位置 | 问题 | 处理 |
|---|---|---|
| `tokenhub_queue` 的 `/v1/models` | 它转发到上游 `/api/tags`（Ollama 风格），llama-server **没有这个端点** | 改 tokenhub_queue 走 `/v1/models`，或让 hubrouter 的聚合跳过 local 失败 |
| `/health` 返回体 | 现在靠 `{"ok":true,"model":...,"ctx":...}` 判断就绪；llama-server 返回 `{"status":"ok"}` | 启动脚本改判据 |
| `tokenhub_queue` 的 `/api/chat` | llama-server 无 Ollama 原生接口 | 只用 OpenAI 协议，不用 `/api/chat` |
| 工具兜底解析 | llama-server 原生解析可能吞掉 `<tool_call>`，兜底层看不到 | **保留**兜底层作为二次保险，它对「文本里出现 tool_call」仍然生效 |
| 启动参数 | 1.x 可能改名 | `--help` 核对后再写死到脚本 |

### 回滚

保留 `infer_server.py` 与 `_restart_infer.ps1` 原样不动。回滚 = 停 llama-server、起 infer_server、把 11434 抢回来。**五分钟的事**，因为两者对外都是 OpenAI 兼容。

---

## 七 接受标准：三项全过才算成功

| # | 指标 | 门槛 | 怎么测 |
|---|---|---|---|
| 1 | 工具调用原生命中率 | ≥ 80%（20 次同一 prompt） | 关掉兜底层跑，看 `tool_calls` 是否直接出现 |
| 2 | **多轮 prefill 命中** | 第 2 轮起 prompt 耗时降 ≥ 50% | `--verbose` 读 `prompt eval time`，对比首轮与次轮 |
| 3 | 生成速度 | 不低于 infer_server 的 95% | 同一 prompt 各跑 5 次取中位 |

第 2 项是这次替换的**唯一理由**，它不过，整个替换就失去意义——那就别换，省下的精力去加内存。

> 补记（见第十节）：第 2 项已在自研栈上直接实现并实测通过——`llama-cpp-python` 自带最长前缀缓存，改动十来行，实测第 2 轮耗时降到首轮的 5%。因此本节三项标准现在只剩第 1 项还有意义，第 2 项已不再是替换的筹码。

补充一项（可选，另开对照）：`-ngl 99` 开 Vulkan 后，同一长 prompt 的 `prompt eval time` 是否下降。这是 docs/98 的独显 prefill 实测，与第 2 项分开记，不要混为一谈。

---

## 八 排期

| 时点 | 动作 | 前置 |
|---|---|---|
| 现在 | 后台续传下载（已跑） | 无 |
| 下载完成 | `--help` 核对参数、11435 起服务、跑第七节三项 | 二进制到位 |
| 三项通过 | 把 11434 换给 llama-server，改 tokenhub_queue 的 `/v1/models` 与启动判据 | 接受标准达标 |
| 三项任一不过 | **不换**，保留 infer_server，把结论写回 docs/97 的 R-20 | 同上 |
| 顺带 | `-ngl 99` 测 Vulkan prefill，回填 docs/98 待办 | 同上 |

---

## 九 依据分档

**可核事实**

- llama.cpp 最新稳定 tag 为 v1.1.1（2026-12-04 08:21 发布），该 release 仅 1 个资产且不含 Windows 包；同期完整构建为 b12986（2026-12-04 14:14，38 个资产，标 pre-release）。来源：GitHub Releases API 实查。
- Windows 资产中 `cpu-x64` 24.4 MB、`vulkan-x64` 36.8 MB、`openvino-2026.5-x64` 102.6 MB。来源：同上。
- 下载实测：直连 996 秒超时仅得 8.9 MB；`gh-proxy.com` 100 秒 0.32 MB（约 3 KB/s）；`bgithub.xyz` 不可达；winget 无官方包。来源：本机 2026-12-04 实测。
- 本机现有推理服务五处接口差异（`/api/tags`、`/health` 结构、`/api/chat`、工具解析路径、启动参数）。来源：`infer_server.py` 与 `tokenhub_queue.py` 源码。

**我的推论**

- 「prompt cache 每轮省 20 秒量级」——由总耗时反推 prefill 吞吐（15–60 tok/s）再乘历史长度，属估算。**精确值必须等 llama-server 的 `prompt eval time` 直接读数**，本文不把它当结论。
- 「KV 量化当前收益≈0」——按 1.5B / 2048 ctx 的 KV 体量推算，未实测。
- 「多 slot 不可行」——按可用内存 <1 GB 判断，未实测。

**价值判断**

- 「只在第 1 条成立时才换」是取舍标准，不是行业共识。若你更看重原生工具调用的可靠性，第 2 条也可以构成独立理由。
- 「不覆盖、先并行、三项接受标准」是工程偏好，代价是多维护一个端口。

---

## 十 路径 B：这条收益，不换引擎就到手了（已实测）

写完前九节之后，还有一个更省事的问题没问：**前缀缓存真的一定要 llama-server 吗？**

查本机已装的 `llama-cpp-python 0.3.38`，答案是**自带**。

### 10.1 源码里查到的事实

`llama_cpp/llama_cache.py` 提供 `BaseLlamaCache`、`LlamaRAMCache`、`LlamaDiskCache`，`Llama` 上挂着 `set_cache`。

关键在命中判据：

```python
def _find_longest_prefix_key(self, key):
    min_len = 0; min_key = None
    keys = ((k, llama_cpp.llama.Llama.longest_token_prefix(k, key))
            for k in self.cache_state.keys())
    for k, prefix_len in keys:
        if prefix_len > min_len:
            min_len = prefix_len; min_key = k
    return min_key
```

取的是**最长公共前缀**，不是键相等的精确匹配。这一点决定它能不能用于多轮对话——精确匹配只在完全重发时命中，最长前缀匹配则能在「历史 + 一句新话」时命中。

再看 `llama.py:1371-1386` 的消费端：

```python
if self.cache:
    try:
        cache_item = self.cache[prompt_tokens]
        cache_prefix_len = Llama.longest_token_prefix(cache_item.input_ids.tolist(), prompt_tokens)
        eval_prefix_len  = Llama.longest_token_prefix(self._input_ids.tolist(), prompt_tokens)
        if cache_prefix_len > eval_prefix_len:
            self.load_state(cache_item)
    except KeyError:
        pass
```

它同时比较**缓存里的前缀**与**当前上下文里已有的前缀**，取更长的那份直接 `load_state`。也就是说连续请求连序列化都不用做，直接接着算。

### 10.2 改动：三处，共十来行

| 位置 | 改法 |
|---|---|
| import | `from llama_cpp import Llama, LlamaRAMCache` |
| `load_model` | 模型加载后 `llm.set_cache(LlamaRAMCache(capacity_bytes=KV_CACHE_MB*1024*1024))` |
| `do_GET /health` | 多返回一个 `kv_cache_mb`，便于确认真的挂上了 |

容量走环境变量 `KV_CACHE_MB`，默认 192，本机实跑设 128（可用内存 <1 GB 的机器要压着给）。设 0 即退回旧行为，等于一个开关。

一份 KV 的体量：Qwen2.5-1.5B 是 28 层、2 个 KV head、head_dim 128、f16，每 token `2×28×2×128×2 ≈ 28.7 KB`，2048 ctx 满载约 **57 MB**。128 MB 够存两份多一点，正好覆盖「上一个会话 + 当前会话」。

### 10.3 实测：四组请求，把话说死

条件：`qwen2.5-1.5b-instruct-q4_k_m`，8 线程，ctx 2048，`max_tokens=8`，温度 0。同一段约 900 token 的 system 提示。

| 组 | 请求形态 | prompt_tokens | 总耗时 | 相对首轮 |
|---|---|---|---|---|
| A | 首次发送 | 911 | **15.18 s** | 100% |
| B | 完全相同再发一次 | 911 | **0.77 s** | **5.0%** |
| C | 同一前缀 + 助手回一句 + 用户再问 | 947 | **1.52 s** | **10.0%** |
| D | 前缀改一个字（破坏公共前缀） | 914 | **15.47 s** | **101.9%** |

三个读数互相印证：

- B 与 A 内容完全一致，耗时降到 5%，这 0.77 s 基本就是 8 个 token 的解码时间——**前缀整体被跳过**。
- C 只多 36 个 token，耗时 1.52 s，与「只算这 36 个 token 加 8 个解码」相符。
- D 只改开头一个词，耗时回到 101.9%，说明缓存是**严格按前缀逐 token 比对**的，没有任何含糊的近似。

反推 prefill 吞吐：911 token / 15.18 s ≈ **60 tok/s**；C 的增量 36 token 落在约 0.5 s 内，与之同量级。这个数比第三节用当晚请求反推的 15–60 tok/s 偏高，原因是第三节的请求混着解码与内存压力。**prefill 60 tok/s、首轮 900 token 等 15 秒**现在是实测值，不再是估算。

### 10.4 这条落地之后，评估结论要改

第二节把「prompt cache」列为五条收益里的第一位、也是唯一的高价值项。**这一项现在已由自研栈白拿到**，不需要下 30 MB 二进制、不需要起第二个端口、不需要改 `tokenhub_queue` 的 `/v1/models` 与健康判据。

于是 llama-server 的替换理由只剩：

- 原生 `tool_calls` 解析（中价值，且现有括号配平兜底已 8/8 通过）
- KV 量化（≈0）
- 多 slot（0，内存不允许）
- Vulkan prefill（属 docs/98 的独立目标，与替换无关）

**结论从「该换，但只值一件事」收紧为「不换也不亏，除非原生工具解析在实际使用中反复出错」。** 二进制下载降级为「有网络窗口时顺带做」，不再阻塞任何事。

### 10.5 代价与风险（照实记）

- **内存**：128 MB 常驻，加模型本身 1.04 GB。本机实测加载后可用内存掉到 270 MB 上下，换页压力变大。这是缓存唯一的成本，也是为什么默认给 192 但本机只给 128。
- **序列化开销**：`LlamaState` 存取是整份 KV 拷贝，在 57 MB 量级上是几十毫秒，相对于省掉的十几秒可忽略；但若把 `KV_CACHE_MB` 开到 2 GB，favicon 级别的请求也会触发整份拷贝与淘汰，得不偿失。
- **并发**：`GPU_LOCK` 已经把请求串行化，缓存不会出现两线程抢同一个 state 的问题；反过来，多客户端交错请求会让 state 反复加载，命中率下降。真实场景是「一个 agent 连续多轮」，正好是命中最优的形态。
- **未验证**：流式路径是否同样命中（本次四组都是非流式）；带 tools 的缓冲流式是否影响 state 保存。两项都值得补测，但不影响主结论。

### 10.6 依据分档（第十节）

**可核事实**

- `llama-cpp-python 0.3.38` 含 `LlamaRAMCache` / `LlamaDiskCache` / `set_cache`，`_find_longest_prefix_key` 使用 `longest_token_prefix`。来源：本机 `site-packages/llama_cpp/llama_cache.py` 与 `llama.py:1371-1386` 实读。
- 四组耗时 15.18 / 0.77 / 1.52 / 15.47 秒，prompt_tokens 911 / 911 / 947 / 914。来源：本机 2026-12-04 实测，日志 `I:\AI\logs\kv_cache_test.txt`。
- 改动后 `/health` 返回 `kv_cache_mb=128`，服务冷启 2 秒就绪。来源：同上。

**我的推论**

- 「prefill 约 60 tok/s」由 911 token / 15.18 s 直接除得，但这一次请求里也含 8 token 解码，真实值略高于 60。
- 「128 MB 够用」按每份 KV 57 MB 推算，未在长会话下压测淘汰行为。

**价值判断**

- 「不换也不亏」是把「唯一高价值收益已到手」作为前提的取舍。若之后 agent 真的跑起来、原生工具解析的失败率被证明有害，换引擎仍可重启评估——五处兼容差异已经写清，回滚路径也在。

