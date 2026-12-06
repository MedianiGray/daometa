# 128 · 道元闸门 D-CHECK 落地：五条规则、四条例外、远端 CI

> 版本 1.65.19 ｜ 2026-12-06 ｜ 依据：底本 A 第 1770–1784 行（D-CHECK 设计清单）、`docs/125` §五-1
> 定位：把"道元四原则"从文档变成**每次提交都会跑的闸门**。不能自动判的，不假装判。

---

## 一、为什么是这五条

A 书给的 D-CHECK 示例有四条（每个公开类有 disable/enable、配置定义资源上限、API 命名规范、新增文件 >500 行与函数 >50 行）。照搬到这个仓库会遇到两个问题：固件是 C、没有"类"；命名规范无法机械判定（会变成噪音）。

于是按"能机械判、判错代价低、判对有价值"三条筛，落成五条：

| 规则 | 内容 | 依据 | 级别 | 为什么这么定 |
|---|---|---|---|---|
| R1 | 核心模块文件 ≤500 行 | A 书 1524、1699 | FAIL | 数字硬，口径唯一（按文件行数，Python 计 `\n`），不会误判 |
| R2 | 声明了 `*_init` 的模块，必须有回收/干净态入口（`deinit/shutdown/free_all/reset/is_clean/destroy`） | 有无相生·可释放 | FAIL | 判"有没有入口"，不判"做得好不好"，避免主观 |
| R3 | 固件内禁止 `malloc/calloc/realloc/free` | 极简而用 + 无堆设计 | FAIL | 现在 0 处；这是一条**防回归**规则，将来谁加了就红 |
| R4 | 函数 ≤50 行 | A 书 1699 | WARN | 粗解析（花括号配平）会有偏差，先只告警，等规则稳定再升 FAIL |
| R5 | `Makefile` 里 `[PASS]` 断言 ≥33 | 相克相成·防退化 | FAIL | 防"删断言换绿灯"；只许增不许减 |

R5 是这次新加的、A 书里没有的一条：**闸门本身也要有闸门**。没有它，前面四条都可以靠删测试通过。

---

## 二、四条例外（豁免台账）

豁免写在 `tools/dao/daocheck.allow`，格式 `规则|路径|理由|日期`。豁免不是"通过"，是"已知的例外"，每条都要说清为什么不做。

| 规则 | 对象 | 理由 |
|---|---|---|
| R1 | `firmware/kernel/main.c`（3,577 行） | 自检台：30 个 `selftest_*` 集中于此，不进生产调用路径；拆开只会让断言更难对照 |
| R1 | `firmware/task/task.c`（2,331 行） | 调度器单文件：P1-5～P1-27 全部策略共享同一份任务表与队列字，拆分要动调用链 |
| R1 | `firmware/sync/sync.c`（675 行） | 同步原语集合：8 类原语共享内部等待表，拆开会产生跨文件静态状态 |
| R2 | `firmware/sync` | 同步对象静态分配、生命周期与任务表同生共死，无堆可释放，故无 `destroy`；干净态由各 `selftest` 结束时断言代替 |

注意：这三份超限文件都是**这一代真实长出来的**（调度策略 23 项、同步 8 类原语、30 个自检），不是懒。豁免理由写的是"为什么不拆"，将来要拆，删掉对应行即可，闸门会立刻开始盯。

---

## 三、首跑结果（2026-12-06，本机）

```
DAO-CHECK 道元闸门 v1（A 书 1770–1784 / docs/125 §五-1）
[PASS] R1 核心模块 ≤500 行          豁免 3 项
[PASS] R2 模块有可逆/干净态入口      豁免 1 项
[PASS] R3 禁止动态分配              0 处
[WARN] R4 函数 ≤50 行               超限 5 个（全在 main.c 的自检函数里，99–131 行）
[PASS] R5 断言账 ≥33                当前 33 条
合计：FAIL 0 / WARN 1 / 规则 5
```

R4 的告警不是新问题：`selftest_*` 每个都写"造场景→跑→断言→清场"，本来就在 100 行上下。**这条先不动**——把它压到 50 行只会把断言拆碎，违背"自检要能一眼看懂"。等哪天有非自检函数超限，才是真信号。

---

## 四、怎么跑

```bash
python tools/dao/daocheck.py          # 人读，有 FAIL 退出码 1
python tools/dao/daocheck.py --json   # 机读
make dao-check                        # 只跑道元闸门
make static-check                     # 先道元闸门，再 cppcheck
```

接入点两处：

1. `Makefile`：新增 `PYTHON ?= python3` 与 `dao-check` 目标；`static-check: dao-check`，即原有静态分析入口自动带上闸门。
2. `scripts/static_check.sh`：在 `exec cppcheck` 之前插一段，`python3` 不在则回退 `python`。这样即便有人绕过 make 直接调脚本，也不会漏；make 那条路径已先跑过 `dao-check`，故传 `--skip-dao`，同一份报告不打两遍（首跑时确实打了两遍，日志里可见）。

---

## 五、远端 CI：补的是一条一直缺的线

此前 `.github/workflows/` 只有 `docs-audit.yml`——**代码侧在远端没有任何闸门**，`make test`、`static-check` 全靠本机自觉。新增 `firmware-ci.yml`：

- 触发：push main / PR / 手动
- 步骤：装 cppcheck（`apt-get`）→ `python tools/dao/daocheck.py` → `make static-check`
- 不装 RISC-V 工具链：`static-check` 不需要交叉编译器，装了是浪费 3 分钟

这一条的价值不在"多跑一次"，在于：**换台机器 clone 下来，闸门照样在**。本机钩子会丢（`.git/hooks` 不入库），CI 不会。

### 5.1 首次运行：红了，而且红得有价值

`20f157c` 首次触发，`firmware-ci` **failure**，道元闸门全绿、cppcheck 那步红，四条：

```
firmware/kernel/main.c:563:36: portability: Casting non-zero decimal integer literal to pointer. [intToPointerCast]
    int a = task_create(preempt_a, (void *)100, 1U, -1);
firmware/kernel/main.c:564 / 2549 / 2620 同类
```

原因不是代码错，是**判据漂移**：本机（Linux 开发机）那版 cppcheck 没有 `intToPointerCast`，GitHub 的 `ubuntu-24.04` 上是 **Cppcheck 2.13.0**，多出这条 portability 检查。自检里 `task_create` 的 arg 本来就是"区分标记"（100 / 200 / 1），从不解引用，被当成跨平台指针问题属于误报。

处理方式是**改代码而不是关规则**：

1. `main.c` 加一个 12 行的 `arg_tag(uintptr_t)`，把"标记值转指针"这件事收成一处，并在注释里写明它不是真指针；四处 `(void *)100/200/1` 改为 `arg_tag(...)`，三处 `(void *)0` 直接写 `NULL`。
2. CI 的 `runs-on` 从 `ubuntu-latest` 改成 **`ubuntu-24.04` 固定**。镜像浮动，判据就浮动；要换版本应当是改这一行、看一次结果，而不是某天突然变红。
3. `cppcheck --version` 与 `python --version` 留在安装步里，下次再红，第一眼就知道是哪个版本。

`0bb96b8` 重跑：`[PASS] dao check` → `[PASS] static analysis clean`，`firmware-ci` success（run 47649209266）。**本机从没跑过的这条线，第一次替我们抓到了真东西**——尽管抓的是误报，但它证明了闸门在别人机器上确实会响。

---

## 六、这套闸门抓不到什么（写清边界）

1. **抓不到语义**：能判"有没有 `is_clean`"，判不了"`is_clean` 写得对不对"——后者靠 `make test` 的 33 条断言。
2. **抓不到设计**：500 行是上限不是目标；把 480 行的烂结构判成 PASS 是这套规则的天花板。
3. **抓不到命名**：A 书的"API 命名符合规范"没有机械判据，强行做会变成一堆正则误报，故不做。
4. **cppcheck 只查通用缺陷**：越界、空指针、未用变量——不是形式化验证（见 `docs/125` §三-7 的欠账）。

---

## 七、下一步（规则候选，不急着上）

1. **R6 断言与模块对应**：现在 R5 只数总数，判不了"某个模块的断言被整条删掉"。做法是把 `[PASS]` 文本与模块名建映射表，缺一条即 FAIL。
2. **R7 能力校验路径不可绕过**：A 书第 1434 行"内核确保验证路径不可绕过"。可机械判的形态是：所有 `dev_*` 访问入口必须以 `cap` 句柄为参数（现在的 `dev_access` 已如此），实现成"缺少 cap 参数的公开访问函数即 FAIL"。
3. **R4 升 FAIL**：等非自检函数出现超限、且确认粗解析无误差后再升。
4. **判据写进库**：这次栽在「工具版本」，不是「代码质量」。凡入库的闸门，都该把工具版本固定下来（镜像固定 / 版本号写进 CI），否则绿与红取决于跑在哪台机器上——那就不是闸门。
