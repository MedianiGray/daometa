# 192 · WorkBuddy 接本机网关打通 + 方舟腿健康真值

日期：2026-12-25　｜　状态：客户端五档全部可用（200 出字），云端免费池腿位已按实测收敛

---

## 一、结论先说

WorkBuddy 5.13.2 里那 5 条"本地网关 / 本机离线"模型，**从"配置里有、下拉里看不到"变成了"下拉可选、点了能聊"**。验证不是看配置，而是看两条证据同时成立：

- 界面：会话里模型标签显示"本地网关 · DeepSeek V4 Pro:ds/deepseek-v4-pro-ga-260813"，用户消息发出后**回出"在线"**，标"已完成 39s"；
- 账本：`I:\AI\logs\usage.jsonl` 同一时刻出现 `client=WorkBuddy/5.13.2`、`route=kimi`、`status=200` 的记录。

也就是说，请求真的从客户端进程发到了 `127.0.0.1:8400`，并且把上游的流式响应回了 UI。之前"看起来配好了但用不了"的那种假阳性，这一轮被拆掉了。

---

## 二、两个现象，两个不同的根因

### 现象一：模型下拉里"没有"自定义条目

可核事实：那 5 条**一直都在**，只是排在列表最底部。下拉共 27 项，前 22 项是内置档位（快速 0.15x、均衡 0.50x、极致 1.00x、Hy4 … Qwen4-Max 0.53x），后 5 项是：

```
本地网关 · GLM-4-Flash:glm/glm-4-flash
本地网关 · Doubao Turbo:ark/doubao-seed-2-1-turbo-260628
本地网关 · DeepSeek V4 Pro:ds/deepseek-v4-pro-ga-260813
本地网关 · Kimi K3:kimi/kimi-k3
本机离线 · Qwen2.5-1.5B(q4):local/qwen2.5-1.5b-instruct-q4_k_m
```

显示名是 `name:id` 拼起来的，末尾那截就是请求 id。截图里只看到内置 9 档，是因为列表可滚动、自定义在下方视野外。

价值判断：这不是产品缺陷，是**滚动位置**给人造成的错觉。以后判断"在不在"，要用 DOM 枚举（`document.querySelectorAll('.cr-model-selector__item')`），不能靠一张截图。

### 现象二：选中后发消息，报 `HTTP 400`

原始错误串（客户端原样展示）：

```
400 invalid temperature: only 0.6 is allowed for this model
```

可核事实：`models.json` 里这条的 `temperature` 本来就写的是 0.6，但客户端实际发出去的值不是 0.6——它按"推理模型"的默认口径改写了参数。上游（方舟）对 `deepseek-v4-pro-ga` 这个模型把 temperature 钉死在 0.6，一改就 400。

推论：这类"上游只认一个值"的约束，靠改客户端配置堵不住——因为客户端有自己的一套参数改写逻辑。堵点必须在**网关**这一层。

---

## 三、修法：网关加"参数硬约束 + 400 自学习"

改的是 `I:\AI\tokenhub\hubrouter.py`，两处：

1. **转发前按表覆盖**
   `_TEMP_RULES` 表把已知的硬约束先摆上（当前只有 `deepseek-v4-pro-ga-260813: 0.6`），`_apply_param_rules()` 在 `do_POST` 组完 body 后、真正转发前执行，命中就覆盖 temperature。

2. **遇到新的 400 就学一次**
   `_forward()` 拿到 400 时，先读一次错误正文；`_learn_from_400()` 用 `only <数字> is allowed` 抽出上游允许值，改参数**重发一次**，并把规则补进 `_TEMP_RULES`。下次同模型直接预置，不再多花一个来回。

效果实测（日志原文）：`[param] force temperature=0.6 for deepseek-v4-pro-ga-260813`，客户端这一次看到的是成功，不是 400。

顺带修掉的一个记账漏洞：400 现在也会进账本（`status=400`），以前这类请求在账本里是空白，事后无法回溯"到底是谁拒的"。

---

## 四、方舟免费池真值表（强制透传，不让降级掩盖）

探法：带 `X-Hub-Route: arkany` 强制走透传腿，直发单模型；响应里若带 `x-hub-fallback` 就说明它自己被接走了。

| 模型 | HTTP | 结论 |
|---|---|---|
| doubao-seed-2-1-turbo-260628 | 503 | 不可用（免费池 429） |
| doubao-seed-2-1-pro-260915 | 503 | 不可用 |
| doubao-seed-2-1-lite-260915 | 503 | 不可用 |
| doubao-seed-2-0-mini-260428 | 503 / 时好时坏 | 波动，做备胎 |
| deepseek-v4-pro-ga-260813 | 503 | 不可用（免费额度暂停） |
| **deepseek-v4-1-flash-economy-261017** | **200** | 可用 |
| **glm-5-4-261123** | **200** | 可用 |
| **kimi-k3-1-pro-261024** | **200** | 可用 |

据此把路由表收敛了两处：

- `ark/` 首选模型从 `doubao-seed-2-1-turbo` 换成 `doubao-seed-2-0-mini`（唯一还在免费池里的 doubao），失败仍按原链降级；
- `ds/` 的降级链首位插 `arkdsf`（deepseek-v4-1-flash），让"DeepSeek 家族"内部降档，而不是一跳跳到 Kimi 换脑子。实测 `ds->arkdsf` 1329 ms 出字。

---

## 五、五档体检表（客户端同一条 8400 入口）

| 显示名 | 请求 id | HTTP | 实际腿 | 降级链 | 耗时 | 首字 |
|---|---|---|---|---|---|---|
| 本地网关 · GLM-4-Flash | `glm/glm-4-flash` | 200 | glm | 直达 | 772 ms | 好 |
| 本地网关 · Doubao Turbo | `ark/doubao-seed-2-1-turbo-260628` | 200 | arkglm | ark->arkpro->arklite->arkds->arkglm | 3037 ms | 好 |
| 本地网关 · DeepSeek V4 Pro | `ds/deepseek-v4-pro-ga-260813` | 200 | arkdsf | ds->arkdsf | 2060 ms | 好 |
| 本地网关 · Kimi K3 | `kimi/kimi-k3` | 200 | kimi | 直达 | 990 ms | 好 |
| 本机离线 · Qwen2.5-1.5B(q4) | `local/qwen2.5-1.5b-instruct-q4_k_m` | 200 | local | 直达 | **330 ms** | 好 |

**关于本机腿的 330 ms**：这是热态。同一个请求在冷启动（模型刚加载）时要 71 s。判据是权重加载 vs 解码，不是"本地慢"这个笼统说法。要让它长期热着，服务别停。

**关于"名不副实"**：显示名写 DeepSeek V4 Pro，实际跑到 `arkdsf`（V4.1 flash）；写 Doubao Turbo，实际到 `arkglm`。可核事实是账本里的 `route` 字段；推论是——免费池今天就是这个状态，名字保留是为了不改客户端配置（改配置要重启客户端，会打断正在用的会话）。价值判断：宁可让名字暂时不精确，也不做"改个名字假装它在跑 Pro"这种事。

---

## 六、操作通道：为什么最后是 CDP，不是图形自动化

`omni_device_use`（gcu）在这个内存状态下三次失败（一次 `DEADLINE_EXCEEDED`、两次 `AX_DISCONNECTED`），根因是无障碍服务被内存压力挤掉。按 skill 的两次无效即换路，改走 **CDP 直连渲染进程**：

- 启动参数加 `--remote-debugging-port=9223`；
- Python 侧 `websocket-client` 连接必须带 `suppress_origin=True`（不带会被拒：`WebSocketBadStatusException`）；
- React 元素 `el.click()` 无效，必须发 `Input.dispatchMouseEvent`（mouseMoved / mousePressed / mouseReleased）。

脚本都在 `I:\ai_gpu\wb\`：`cdp.py`（单次求值）、`models_probe.py`（点开下拉列条目）、`send_test.py`（切模型+发消息）、`click_text.py`（按文字点）、`key.py`（发按键）、`reload.py`（重载）。

**踩到并已修的一个坑（重要）**：WorkBuddy 有多个 page target，其中一个是 `windowKind=global-search` 的独立搜索窗。脚本按"第一个 page"取 target，会**打错窗口**——表现为点按钮没反应、莫名其妙跳出搜索面板、消息发出但回复只有 1 个 token。判据与修法：`/json/list` 里选 `url` 不含 `global-search` 的那个；六个脚本已统一改过。

---

## 七、现在还不能算完的地方

- **方舟免费池是活的**：`doubao-seed-2-0-mini` 在 12 分钟内出现过 200 也出现过 503。所以"首选直达"随时可能变"降级链兜住"，这不是 bug。
- **`ds/` 这条腿本身仍是 429**：要恢复真正的 DeepSeek-V4-Pro，得去方舟控制台看该模型的免费额度/开通状态，属于账号侧操作。
- **Kaggle 免费 GPU 还卡在手机验证**（`cuda_available:false`）：那条腿的机件（push→run→fetch 25 s）已验证可用，只差账号验证这一步，验证完就能接进调度。

---

## 八、下一步最顺的一条路

按"水的原则"，阻力最小的下一跳不是继续磨 UI，是：

1. 把 `leg-report.py` 挂成开机后的自检（已有 `boot-ai.ps1`，加一行调用即可），每次登录留一份 `leg-health.json`，腿位波动就有连续记录，不用靠回忆；
2. 等 Kaggle 手机验证一过，把 `cloud_gpu_bench.py` 接到 `gpu_bridge.py` 的 `route` 上，本地 CPU 腿与云端 GPU 腿就在同一张能力表里；
3. 客户端那 5 条的显示名，等用户方便重启客户端时一次性改准（改成带实际腿提示的名字），不必现在打扰会话。
