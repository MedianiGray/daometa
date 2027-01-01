# SCRIPTS.md —— 全仓脚本版本覆盖清单（E7）

> 规则版本 `RULES v1.9.1`。盘点 2027-01-02：daometa `tools/` 下 **58 个 py** + 2 个 ps1，灵度 `tools/q/` 3 个 py。
> 本页要解决的是一个看起来像体力活、其实是判据问题的事：**哪些脚本该挂规则版本号，哪些挂了反而是噪音。**

## 〇、为什么不一刀切全挂

盘完的实况：58 个 py 里，**只有 2 个**（`tools/rules/{check,gate}.py`）挂 `RULES v*`，其余 56 个一个没挂。如果按"全覆盖"处理，要给 56 个业务脚本逐个加一行注释——**成本不小，收益是零**：它们跟规则版本没有关系，规则从 v1.5 升到 v1.6 不会让 `hubrouter.py` 改变行为。

所以判据不是"挂全"，是**"改规则要不要连带核它的口径"**。按这一条分三级。

## 一、三级清单

### A 级 · 必须挂、且必须与 `RULES` 同版本（改规则就得同时看它）

| 路径 | 为什么必须在 A 级 |
|---|---|
| `daometa/tools/rules/check.py` | 自检本体，规则变了它就得变 |
| `daometa/tools/rules/gate.py` | 规则闸，写账前的强制口 |
| `daometa/tools/progress/progress.py` | `collab.md 五` 写死的固定工序（`--show`／`--sync`／`--verify`） |
| `daometa/tools/selfloop/check_selfloop.ps1` | 同上，`collab.md 五` 的循环复验 |
| `daometa/tools/selfloop/probe_models.ps1` | 同上 |
| `lingdu/tools/q/q_post.py` | 川序投递口，`collab.md 二` 的工序实现 |
| `lingdu/tools/q/q_pub.py` | 发号人＋规则闸调用点 |
| `lingdu/tools/q/q_status.py` | 回执与状态，写账口径 |
| `daometa/tools/rules/evidence.py` | 证据链：十一项各自的负向实测（`docs/246`），判据变了它也得变 |
| `daometa/tools/rules/evidence_page.py` | 证据链页面渲染，随 `evidence.py` 的字段一起变 |
| `daometa/tools/next/next.py` | 下一步账生成器：判据名称、状态口径、头部字段都跟着 `check.py` 走 |
| `daometa/tools/loopd.py` | 接力棒执行器：队列字段、施工单模板、签字口径都随这套工序变 |

**A 级铁则**：规则升版 → A 级全部同步；任一处不同步，`check.py` 第 10 项 FAIL。

### B 级 · 挂"它自己验的那套判据版本"，不强求等于 RULES

| 路径 | 它验的是 |
|---|---|
| `tools/audit/docs_audit.py` | 编号／断链／空壳／登记一致（`docs/70`、`106` 那套） |
| `tools/audit/gap_audit.py` | 缺口台账双向一致（`docs/121`） |
| `tools/audit/claim_audit.py` | 完成声明必须带凭证（`docs/106`） |
| `tools/audit/ref_manifest.py` | `docs/_ref` 底本指纹（`docs/120`） |
| `tools/audit/derived_sites_smoke.py` | 12 个线上地址冒烟（`docs/229` 四版判据） |
| `tools/audit/source_coverage.py` | 底本引用覆盖率（`docs/216`） |

B 级不强制版本号，但**改它验的那套判据时，必须回本页登记一次**（哪条判据变了、为什么）。

### C 级 · 不挂（业务脚本，与规则版本无关）

其余 46 个 py：`hub_router/`、`lane_pool/`、`local_pool/`、`limits/`、`opencl_amd/`、`doubao_probe/`、`dispatch/`、`device_adapt/`、`resilience/`、`migrate/`、`openagents/`、`gap/`、`dao/`、`local_client/`。

C 级要挂的是**它自己的出处**（哪篇 `docs/` 定的），不是 `RULES` 版本。这条写在这里，是为了下次有人问"为什么它没挂版本号"时，有答案可指。

## 二、机器怎么盯

`check.py` 第 10 项：从本页「A 级」表里解析出路径，逐个核

1. 文件存在；
2. 头 8 行内出现 `RULES v<当前版本>`。

任一处缺 → FAIL 并指路径。

## 三、维护规矩

1. 新增脚本先判级：会不会"改规则就要连带改它"？会 → A 级，加进上表并挂版本。
2. A 级脚本改口径 → 与本页同批提交，不单独漂。
3. 规则升版 → A 级全量同步（`grep -rl "RULES v" tools/ lingdu/tools/q` 逐个核）。
4. B 级判据变动 → 回本页补一行。
5. **不许为了"看起来整齐"把 C 级批量挂版本**——那是把一处判据变成四十处噪音。

## 四、边界

- **可核**：58 py + 2 ps1 的实扫结果、A 级 8 个路径、第 10 项负向实测。
- **推论**：「C 级挂了是噪音」——依据是规则版本与这些脚本的行为无因果关系，且批量挂会把"版本号"变成不可信信号。
- **判断**：B 级不给强制版本号是我的取舍：它们的判据来自各篇 docs，不属于 `rules/` 的版本线。
