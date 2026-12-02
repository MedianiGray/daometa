/*
 * task.c —— 任务控制块、trap frame、抢占式调度与阻塞延时实现
 */
#include "task.h"
#include "hal.h"
#include "pmm.h"
#include "smp.h"

#ifndef TASK_TABLE_SIZE
#define TASK_TABLE_SIZE   8U
#endif
#define TASK_INVALID      (-1)
#define STACK_BYTES       4096U          /* 每个任务一个 4 KiB 页帧作为栈 */
#define TASK_LOCK_BIND_SIZE 8U           /* 锁归属表项数，与任务表同量级 */

/* mstatus 位（构造首次 frame 用） */
#define MSTATUS_MPIE_BIT  (1UL << 7)
#define MSTATUS_MPP_M     (3UL << 11)

typedef struct {
    bool          used;
    bool          is_idle;
    task_entry_t  entry;
    void         *arg;
    uint32_t      base_prio;              /* 创建时的原始优先级 */
    uint32_t      prio;                   /* 生效优先级（优先级继承时临时提升） */
    int           cap;
    uint32_t      owner;              /* 归属 hart：只在该核上被选中运行 */
    void         *stack_base;
    uint64_t      frame_sp;               /* 恢复该任务时的 trap frame 指针 */
    uint64_t      wake_tick;              /* 时间睡眠到期的系统 tick */
    uint64_t      wait_chan;              /* 通道阻塞标识：0=未在等待，非0=等待对象地址 */
    uint64_t      timeout_tick;           /* 通道等待的到期 tick：0=无限等待 */
    bool          timed_out;              /* 本次等待是否因超时返回 */
    uint32_t      weight;                 /* CPU 权重乘数 1..TASK_WEIGHT_MAX，默认 1 */
    uint32_t      slice_ticks;            /* 配置的时间片，0=沿用全局默认 */
    uint32_t      slice_left;             /* 本片剩余 tick，0=已用尽/未装载 */
    uint64_t      slice_tick;             /* 上次记账的系统 tick（只对运行时间计费） */
    uint64_t      run_ticks;              /* 累计实际占用 CPU 的 tick（不含睡眠/被抢占） */
    uint32_t      slice_len;              /* 本次装载的实际片长（补差调整后的值） */
    uint64_t      wait_start;             /* 本次进入阻塞的 tick，0=当前不在阻塞 */
    uint64_t      wait_ticks;             /* 累计处于 SLEEPING 的 tick */
    bool          boost_pending;          /* 刚脱离阻塞，下一次装载给短片 */
    int           q_next;                 /* 等待队列后继槽位，-1 为队尾 */
} task_t;

static task_t   s_tasks[TASK_TABLE_SIZE];
static size_t   s_used;

/*
 * 核私有状态。current 与 idle 的槽位必须是「每核一份」：两核各跑各的任务，
 * 共用一个 current 会让 A 核的切换把 B 核的现场写坏。
 * 用宏把原名映射到本核槽位——调用点一个字不改（可赋值、可比较、可取地址），
 * 这是把单核代码改成多核改动面最小的办法；越界由 smp_cpu_index() 钳制。
 * 初值必须显式给 TASK_INVALID：静态数组默认是 0，而 0 是合法槽位，
 * 会被 task_schedule 当成「有当前任务」而写坏 0 号任务。
 */
static int      s_cur[SMP_MAX_HARTS]  = { TASK_INVALID, TASK_INVALID };
static int      s_idle[SMP_MAX_HARTS] = { TASK_INVALID, TASK_INVALID };

#define s_current    (s_cur[smp_cpu_index()])
#define s_idle_tid   (s_idle[smp_cpu_index()])

static void create_idle(void);   /* 前置声明：task_ensure_idle 要提前用到 */
/* 待回收栈页表：按「页地址」记账，而不是按槽位。任务退出时把自己的栈页摘下
   放进这张表（此刻还跑在这张栈上，不能就地释放），由下一次回收时机统一归还。
   槽位可能被新任务复用，地址不会——按地址记账从结构上免疫这种混淆。 */
/* 待回收栈页表按核分区：各核只摘自己的、只还自己的，省掉一把锁，
   也避免「A 核的退出登记被 B 核的回收顺手清空」。 */
static uintptr_t s_recl_pages[SMP_MAX_HARTS][TASK_TABLE_SIZE];
static size_t    s_recl_n[SMP_MAX_HARTS];
#define s_reclaim_pages (s_recl_pages[smp_cpu_index()])
#define s_reclaim_n     (s_recl_n[smp_cpu_index()])

/* 时间片全局默认与调度统计（统计在 task_init 清零，便于逐段断言） */
static uint32_t s_slice_default = 1U;
static uint64_t s_switches;
static uint64_t s_preempts;
static uint64_t s_slice_expire;

/* 采样窗口基线：snapshot 时把当时累计抄进来，since 取差值 */
static uint64_t s_run_base[TASK_TABLE_SIZE];
static uint64_t s_run_base_total;
static uint64_t s_wait_base[TASK_TABLE_SIZE];
static uint64_t s_wait_base_total;

/* 自适应时间片开关：默认关闭，开启后同级按 CPU 时间补差 */
static bool     s_adaptive_slice;

/* 唤醒补贴档位与计数：默认关闭，开启后醒来首片减半 */
static task_boost_mode_t s_boost_mode;
static uint64_t s_boost_applied;
static uint64_t s_idle_ctxs[SMP_MAX_HARTS][14];   /* 内核 callee-saved 上下文，每核一份 */
#define s_idle_ctx   (s_idle_ctxs[smp_cpu_index()])

/* 内部 idle 任务的静态栈（内核设施，不占 pmm 页），16 字节对齐 */
static uint8_t  s_idle_stacks[SMP_MAX_HARTS][STACK_BYTES] __attribute__((aligned(16)));
#define s_idle_stack (s_idle_stacks[smp_cpu_index()])

/* ---------------- 任务表锁 ----------------
 *
 * 1.18.0 起任务表是「按核分区」的：各核只改自己任务的运行态字段，所以 tick、
 * pick_ready、tick_wake 都不需要锁。真正会跨核同时碰同一个槽位的是三件事：
 *   ① 分配槽位 —— 两核同时 alloc_slot 会拿到同一个空槽；
 *   ② 出版新任务 —— 填字段期间别的核不能看到「used 已真、字段半成品」；
 *   ③ 销毁槽位 —— used 置假与别人的读并发。
 * 所以锁只保护这三类结构性改动。临界区内不睡眠、不让出、不调 pmm（pmm 有
 * 自己的锁，持表锁再求它会把锁顺序绑成两级，将来任一方改顺序就死锁）。
 * 关中断 + 自旋双保险：本核持锁被 tick 打断，tick 里的调度若再求同一把锁，
 * 就是自己等自己（1.18.0 在 pmm 上踩过这个坑）。MIE 旧值只存本次调用栈上的
 * 局部变量，不做全局嵌套计数——全局计数在任务切换后永远对不上账。
 */
static smp_spin_t s_tbl_lock;

#define MIE_BIT_L 8UL

static inline uint64_t tbl_irq_save(void)
{
    uint64_t m;
    __asm__ volatile("csrrc %0, mstatus, %1" : "=r"(m) : "r"(MIE_BIT_L));
    return m;
}

static inline void tbl_irq_restore(uint64_t m)
{
    if ((m & MIE_BIT_L) != 0U) {
        __asm__ volatile("csrs mstatus, %0" : : "r"(MIE_BIT_L));
    }
}

/*
 * 两个观测量，只给自检用：
 *   inside  —— 此刻有几个核在临界区里。有锁时恒为 1；无锁时两核会同时在里面。
 *   overlap —— 出现过几次「进来时已经有别人」。这是「锁到底生效没有」的直接证据。
 *
 * 为什么要单独统计，而不是看「结果对不对」：1.17.0 已经证明过一遍——把自旋锁
 * 换成空函数，共享计数器仍然是 400，因为原子加本身就不丢更新。结果正确不等于
 * 互斥成立，唯一抓得住失效的是「进入次序」。
 *
 * slow 是测试脚手架：把临界区人为拉长，好让两核的重叠从「偶发」变成「必然」。
 * 平时关闭，只多一次 bool 判断。
 */
static volatile uint32_t s_tbl_inside;
static volatile uint32_t s_tbl_overlap;
static volatile bool     s_tbl_slow;

void task_tbl_slow_set(bool on)
{
    s_tbl_slow = on;
}

uint32_t task_tbl_overlap(void)
{
    return __atomic_load_n(&s_tbl_overlap, __ATOMIC_ACQUIRE);
}

void task_tbl_overlap_reset(void)
{
    s_tbl_overlap = 0U;
}


static inline uint64_t tbl_lock(void)
{
    uint64_t m = tbl_irq_save();
    smp_spin_lock(&s_tbl_lock);
    if (__atomic_add_fetch(&s_tbl_inside, 1U, __ATOMIC_ACQ_REL) > 1U) {
        __atomic_add_fetch(&s_tbl_overlap, 1U, __ATOMIC_RELAXED);
    }
    if (s_tbl_slow) {
        for (volatile uint32_t k = 0; k < 256U; k++) {
            /* 只为了让并发窗口可见，不做任何事 */
        }
    }
    return m;
}

static inline void tbl_unlock(uint64_t m)
{
    __atomic_sub_fetch(&s_tbl_inside, 1U, __ATOMIC_ACQ_REL);
    smp_spin_unlock(&s_tbl_lock);
    tbl_irq_restore(m);
}
/*
 * 确定的互斥验证，不靠概率。
 *
 * 概率型判据（「两核同时进临界区」）在 QEMU/TCG 下靠不住：两核的时间差、
 * TCG 的执行粒度都可能大到让重叠永远不发生，看到 overlap=0 并不能说明锁生效。
 * 所以改成两步：一个核在锁里停住一段时间（hold），另一个核去 trylock。
 * 拿到锁说明「本该被挡住却没挡住」——这是确定性的证据，跑一次就够。
 */
bool task_tbl_hold(uint64_t us)
{
    uint64_t fl = tbl_lock();
    uint64_t t0 = hal_get_mtime();
    while ((hal_get_mtime() - t0) < us) {
        /* 停在临界区里，把窗口留给对方 */
    }
    tbl_unlock(fl);
    return true;
}

/* 返回 true 表示「被挡住」（锁生效）；false 表示居然拿到了锁 */
bool task_tbl_probe(void)
{
    if (smp_spin_trylock(&s_tbl_lock)) {
        smp_spin_unlock(&s_tbl_lock);
        return false;
    }
    return true;
}

/* 槽位发布位：create 在填完所有字段之后才置真（release），读者用 acquire */
static inline bool slot_used(const task_t *t)
{
    return __atomic_load_n(&t->used, __ATOMIC_ACQUIRE);
}

/* ---------------- 状态矩阵与存活计数 ----------------
 *
 * 1.20.0 的 pick_ready 是「无锁扫全表」，正确性靠两件纪律：used 发布位、
 * 「运行态字段各核只改自己的」。1.21.0 把「就绪集合」挪进一个字，但状态仍留在
 * TCB 里：位说 READY、TCB 说 SLEEPING 这种半程，只能靠「先写 state 后置位」的
 * 写序去挡——那还是纪律，不是结构。
 *
 * 1.22.0 再往前一步：**状态本身进字**。每核一个 uint32，8 个槽各占 4 位：
 *
 *   s_qd[h] 的 bit[4i .. 4i+3] = 槽 i 的状态码，0 表示「槽 i 不归核 h」。
 *
 * 于是「哪一份字的某段非零」就直接等于「这个槽归谁」，不必回头查 TCB；
 * 「字里是 READY」也直接等于「它确实就绪」——两者是同一段位，不存在半程。
 * TCB 里不再有 state 字段，结构上不可能出现两份互相追赶。
 *
 * 写规则只有一条：**所有状态写都在表锁内做 RMW**。热路径的 pick 与观测函数
 * 只做无锁读。代价是每 tick 一次自旋锁（2 核几乎不争，且只在切换那一次拿），
 * 换来的是「字是唯一真相」：读方永远看到完整的一段，写方永远成块改完。
 *
 * 状态码 = task_state_t + 1，0 留给「不归本核」。4 位而非 3 位，是为了让移位
 * 与掩码都是常数（编译成 slli/srli + andi），也给以后加状态留余量。
 */
#define QD_MASK      0xFU
#define QD_SHIFT(i)  (4U * (uint32_t)(i))

static volatile uint32_t s_qd[SMP_MAX_HARTS];
static volatile int32_t  s_live[SMP_MAX_HARTS];   /* 有符号：搬 owner 时成对加减，回绕会掩盖漏账 */

/* 读指定份里某槽的状态码；越界与空段都返回 0 */
static inline uint32_t qd_at(uint32_t hart, size_t idx)
{
    if (hart >= SMP_MAX_HARTS || idx >= TASK_TABLE_SIZE) {
        return 0U;
    }
    uint32_t v = __atomic_load_n(&s_qd[hart], __ATOMIC_ACQUIRE);
    return (v >> QD_SHIFT(idx)) & QD_MASK;
}

/* 写指定份：**调用者必须已持表锁**。这是本项唯一的结构约束，也是唯一的代价。 */
static inline void qd_put_at(uint32_t hart, size_t idx, uint32_t code)
{
    if (hart >= SMP_MAX_HARTS || idx >= TASK_TABLE_SIZE) {
        return;
    }
    uint32_t v = __atomic_load_n(&s_qd[hart], __ATOMIC_RELAXED);
    v = (v & ~(QD_MASK << QD_SHIFT(idx))) | ((code & QD_MASK) << QD_SHIFT(idx));
    __atomic_store_n(&s_qd[hart], v, __ATOMIC_RELEASE);
}

/* 状态码与枚举互转：0 是「不归本核」，不映射成任何活状态 */
static inline uint32_t code_of(task_state_t s)
{
    return (uint32_t)s + 1U;
}

static inline bool code_is_ready(uint32_t c)
{
    return c == code_of(TASK_READY);
}

/* 按 TCB 的归属读：无效槽退回 0，绝不越界 */
static inline uint32_t st_code(size_t idx)
{
    if (idx >= TASK_TABLE_SIZE) {
        return 0U;
    }
    return qd_at(s_tasks[idx].owner, idx);
}

/* 按 TCB 的归属写：须持表锁 */
static inline void st_put_locked(size_t idx, uint32_t code)
{
    if (idx >= TASK_TABLE_SIZE) {
        return;
    }
    qd_put_at(s_tasks[idx].owner, idx, code);
}

/* 跨核移交的请求槽（每核一个：请求方、目标、目标任务） */
static volatile uint32_t s_mig_req[SMP_MAX_HARTS];
static volatile uint32_t s_mig_from[SMP_MAX_HARTS];
static volatile int      s_mig_tid[SMP_MAX_HARTS];
static volatile uint32_t s_mig_done;

/*
 * 锁归属表：登记「哪把锁被谁持有、天花板多高」。
 * 优先级传播需要从等待者沿持有链逐级向上算，因此必须能按通道反查持有者。
 * 同时被持有的锁数不超过任务数，故与任务表同尺寸。
 */
typedef struct {
    bool          used;
    uint64_t      chan;
    int           owner;
    uint32_t      ceiling;
} lock_bind_t;

static lock_bind_t s_binds[TASK_LOCK_BIND_SIZE];

extern void task_trampoline(void);
extern void enter_first_task(uint64_t *idle_ctx, uint64_t frame);
extern void exit_to_kernel(uint64_t frame, uint64_t *idle_ctx);
extern void switch_to_frame(uint64_t frame);

static bool lookup(int tid, task_t **out)
{
    if (tid < 0 || (size_t)tid >= TASK_TABLE_SIZE || !s_tasks[tid].used) {
        return false;
    }
    *out = &s_tasks[tid];
    return true;
}

static int alloc_slot(void)
{
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (!s_tasks[i].used) {
            return (int)i;
        }
    }
    return TASK_INVALID;
}

/* 是否还有普通任务处于睡眠阻塞。只看本核那份字，不扫表——
   这是 1.21.0 留下的最后一处「无锁读共享表」，1.22.0 一并收掉。 */
static bool any_sleeping(void)
{
    uint32_t me = smp_cpu_index();
    uint32_t qd = __atomic_load_n(&s_qd[me], __ATOMIC_ACQUIRE);
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (((qd >> QD_SHIFT(i)) & QD_MASK) == code_of(TASK_SLEEPING) &&
            !s_tasks[i].is_idle) {
            return true;
        }
    }
    return false;
}

/* 本核还有没有普通任务（不管什么状态）。idle 用它判断「自己该不该退场」：
   退出条件必须按核算，用全局的 s_used 会让一核的 idle 因另一核有活而永远不退。
   1.21.0 起用本核存活计数，不再扫全表。 */
static bool hart_has_jobs(void)
{
    return __atomic_load_n(&s_live[smp_cpu_index()], __ATOMIC_ACQUIRE) > 0;
}

/* 内部 idle 任务：无普通任务可跑时 wfi 等待；全部普通任务结束则回内核 */
/*
 * 把一个任务置为就绪，并在它「不归本核」时通知它的归属核。
 *
 * 分区的含义是「本核只能选本核的任务」，所以别的核把任务置就绪之后，
 * 它自己那一侧不会自动知道——必须发一次 IPI 让对方重新看一遍任务表。
 * IPI 放在锁外：它是个慢操作（写 msip + fence），不该占着表锁做。
 *
 * 状态写从「TCB 字段 + 位图两步」变成「一段 4 位」，所以这里只剩一次持锁 RMW。
 */
static void mark_ready(size_t idx)
{
    if (idx >= TASK_TABLE_SIZE) {
        return;                     /* 越界的索引只可能来自算错的指针差，宁可丢一次唤醒 */
    }
    uint32_t owner;
    uint64_t fl = tbl_lock();
    if (!slot_used(&s_tasks[idx])) {
        tbl_unlock(fl);
        return;                     /* 槽位已被销毁：别把一个已回收的任务「复活」成 READY */
    }
    owner = s_tasks[idx].owner;
    if (owner >= SMP_MAX_HARTS) {
        tbl_unlock(fl);
        return;                     /* 归属已坏：置位只会让 pick 反复跳过它 */
    }
    qd_put_at(owner, idx, code_of(TASK_READY));
    tbl_unlock(fl);
    if (owner != smp_cpu_index()) {
        smp_ipi_send(owner);
    }
}

static void idle_entry(void *arg)
{
    (void)arg;
    for (;;) {
        if (!hart_has_jobs() && !any_sleeping()) {
            exit_to_kernel(s_tasks[s_idle_tid].frame_sp, s_idle_ctx);
            return;
        }
        __asm__ volatile("wfi");
    }
}

/* 时间片生效值：任务自己的配置优先，否则取全局默认，并夹到合法区间 */
/* 配置片长（不含权重）：自适应求同级均值用它，否则权重会被均值拉平 */
static uint32_t raw_slice(const task_t *t)
{
    uint32_t v = (t->slice_ticks != 0U) ? t->slice_ticks : s_slice_default;
    if (v == 0U) {
        v = 1U;
    }
    if (v > TASK_SLICE_MAX) {
        v = TASK_SLICE_MAX;
    }
    return v;
}

static uint32_t weight_of(const task_t *t)
{
    uint32_t w = (t->weight != 0U) ? t->weight : 1U;   /* 0 视为未设置，按 1 兜底 */
    return (w > TASK_WEIGHT_MAX) ? TASK_WEIGHT_MAX : w;
}

/* 生效片长基准 = 配置片长 × 权重，仍受 TASK_SLICE_MAX 约束 */
static uint32_t eff_slice(const task_t *t)
{
    uint32_t v = raw_slice(t);
    uint32_t w = weight_of(t);
    if (w == 1U) {
        return v;
    }
    uint64_t m = (uint64_t)v * (uint64_t)w;
    return (m > TASK_SLICE_MAX) ? TASK_SLICE_MAX : (uint32_t)m;
}

/*
 * 同级补差：把片长向「同级配置片长的平均」缓慢推进，削峰填谷。
 *
 * 首版按「累计 CPU 时间超过平均两倍才减半」判，问题是阈值太粗——片长 8 与 1
 * 的两个任务，A 的 CPU 时间一直在平均的 1.5~1.8 倍之间，永远触发不了，等于没生效。
 * 改成直接对配置片长的平均收敛：每次装载最多移动 2 格，天然不会抖动，也不会
 * 因为一次采样偏差就把片长甩到极端。
 *
 * 片长配置仍然生效，只不过是「起点」——收敛后的目标是同级趋同，而不是放大差异。
 */
static uint32_t adapt_slice(const task_t *t, uint32_t base)
{
    if (!s_adaptive_slice) {
        return base;
    }
    uint64_t sum = 0U;
    uint32_t n = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && !s_tasks[i].is_idle && s_tasks[i].prio == t->prio) {
            sum += raw_slice(&s_tasks[i]);   /* 均值按配置片长算，权重只作用在自己身上 */
            n++;
        }
    }
    if (n < 2U) {
        return base;                         /* 同级没有比较对象，保持原样 */
    }
    uint32_t avg = (uint32_t)(sum / n);
    if (avg == 0U) {
        return base;
    }
    uint64_t tgt = (uint64_t)avg * (uint64_t)weight_of(t);
    uint32_t target = (tgt > TASK_SLICE_MAX) ? TASK_SLICE_MAX : (uint32_t)tgt;
    if (target == 0U) {
        target = 1U;
    }
    if (base > TASK_SLICE_MAX) {
        base = TASK_SLICE_MAX;
    }
    uint32_t cur = (t->slice_len != 0U) ? t->slice_len : base;
    if (cur > target) {
        cur = ((cur - target) >= 2U) ? (cur - 2U) : target;
    } else if (cur < target) {
        cur = ((target - cur) >= 2U) ? (cur + 2U) : target;
    }
    if (cur == 0U) {
        cur = 1U;
    }
    if (cur > TASK_SLICE_MAX) {
        cur = TASK_SLICE_MAX;
    }
    return cur;
}

/* 装载整片：切片归位，记账时刻对齐到此刻 */
/*
 * 补贴是否适用于这个任务。三档里 AUTO 要看两件事：它是不是真的在等
 * （等不短于跑），以及同级有没有别的任务在竞争。
 */
static bool boost_applies(const task_t *t)
{
    if (s_boost_mode == TASK_BOOST_OFF) {
        return false;
    }
    if (s_boost_mode == TASK_BOOST_ALWAYS) {
        return true;
    }
    /* AUTO */
    uint64_t extra = (t->wait_start != 0U) ? (hal_get_tick() - t->wait_start) : 0U;
    uint64_t w = t->wait_ticks + extra;
    if (w == 0U || w < t->run_ticks) {
        return false;                        /* 没等过，或跑得比等得多 */
    }
    uint32_t peers = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && !s_tasks[i].is_idle && s_tasks[i].prio == t->prio) {
            peers++;
        }
    }
    return peers >= 2U;                      /* 独占 CPU 时补贴没有收益 */
}

static void slice_load(task_t *t, uint64_t now)
{
    uint32_t len = adapt_slice(t, eff_slice(t));
    if (t->boost_pending) {
        t->boost_pending = false;             /* 每次醒来只补贴一次 */
        if (boost_applies(t) && len > 1U) {
            len /= 2U;                        /* 首片取半，快速响应后回去等 */
            s_boost_applied++;
        }
    }
    t->slice_len = len;
    t->slice_left = len;
    t->slice_tick = now;
}

/*
 * 扣减本任务自上次记账以来实际运行掉的 tick，返回是否用尽。
 * 调用点只有「任务此刻处于 RUNNING」这一处：离开 CPU 时记账时刻会被推平，
 * 因此睡眠、被抢占、等锁的时长都不会被算进本任务的额度里。
 */
static bool slice_consume(task_t *t, uint64_t now)
{
    if (t->slice_tick == 0U) {
        t->slice_tick = now;                 /* 尚未装载过，从此刻起算 */
    }
    uint64_t delta = now - t->slice_tick;
    t->slice_tick = now;
    /*
     * 这里累加 CPU 时间：delta 是「自上次结账以来本任务真正在 RUNNING 的时长」，
     * 因为离开 CPU 时 slice_tick 会被推平。必须放在所有提前返回之前——
     * 切片刚好用尽那一次同样是一段真实的运行时间，漏掉就会少记。
     */
    if (!t->is_idle) {
        t->run_ticks += delta;
    }
    if (t->slice_left == 0U) {
        return true;
    }
    if (delta == 0U) {
        return false;
    }
    if (delta >= (uint64_t)t->slice_left) {
        t->slice_left = 0U;
        return true;
    }
    t->slice_left -= (uint32_t)delta;
    return false;
}

/*
 * 阻塞记账：按状态转变扫描全表。进入 SLEEPING 记起点，离开时结账。
 *
 * 不做在「每个阻塞入口 + 每个唤醒点」各埋一处，是因为阻塞入口有两个
 * （task_delay / task_wait_begin）、唤醒点有四个（tick 到期、队列放行、
 * 广播、外部退出），逐个埋既容易漏，也容易让两处口径不一致。
 * 代价是结账最多晚一个 tick，对「是不是 IO 型」这种粗判够用。
 */
static void wait_account(uint64_t now)
{
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        task_t *t = &s_tasks[i];
        if (!t->used || t->is_idle) {
            continue;
        }
        uint32_t c = st_code(i);           /* 一次读字：本 tick 内对同一槽只取一次快照 */
        if (c == code_of(TASK_SLEEPING)) {
            if (t->wait_start == 0U) {
                t->wait_start = now;
            }
        } else if (t->wait_start != 0U) {
            t->wait_ticks += now - t->wait_start;
            t->wait_start = 0U;
            if (c == code_of(TASK_READY)) {
                t->boost_pending = true;
            }
        }
    }
}

/*
 * 选择下一个任务：固定优先级抢占——在就绪普通任务中选生效优先级最高者；
 * 同优先级内从当前任务之后环形选第一个，实现同级时间片轮转。
 * 没有普通任务就绪则回退 idle（idle 永远可跑，保证调度器有对象）。
 *
 * 候选集合来自本核的状态字：一次 32 位读是本核全部槽的完整快照，不必再分别
 * 读 state 与 owner——1.21.0 那种「位到了、state 还没到」的半程在这里从结构上
 * 不存在，因为「就绪」与「归谁」本来就是同一段位。TCB 只剩 used 一处复核：
 * 防的是「字里留着刚回收的槽」这类漏清，让它表现为白扫一轮，而不是跑飞。
 */
static int pick_ready(void)
{
    uint32_t me = smp_cpu_index();
    uint32_t qd = __atomic_load_n(&s_qd[me], __ATOMIC_ACQUIRE);
    if (qd == 0U) {
        return s_idle_tid;
    }
    uint32_t ready = code_of(TASK_READY);
    int best_prio = -1;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (((qd >> QD_SHIFT(i)) & QD_MASK) != ready) {
            continue;
        }
        if (!slot_used(&s_tasks[i]) || s_tasks[i].is_idle) {
            continue;
        }
        if ((int)s_tasks[i].prio > best_prio) {
            best_prio = (int)s_tasks[i].prio;
        }
    }
    if (best_prio < 0) {
        return s_idle_tid;
    }

    size_t start = (s_current >= 0) ? (size_t)s_current : (TASK_TABLE_SIZE - 1U);
    for (size_t k = 1U; k <= TASK_TABLE_SIZE; k++) {
        size_t idx = (start + k) % TASK_TABLE_SIZE;
        if (((qd >> QD_SHIFT(idx)) & QD_MASK) != ready) {
            continue;
        }
        if (!slot_used(&s_tasks[idx]) || s_tasks[idx].is_idle) {
            continue;
        }
        if ((int)s_tasks[idx].prio == best_prio) {
            return (int)idx;
        }
    }
    return s_idle_tid;
}

/* 在任务栈上构造首次运行 frame：mret 后经 trampoline 进入 entry */
static void build_first_frame(task_t *t)
{
    extern char __global_pointer$;
    uint64_t top = (uint64_t)t->stack_base + STACK_BYTES;
    uint64_t *f = (uint64_t *)(top - TF_BYTES);
    for (size_t i = 0; i < TF_WORDS; i++) {
        f[i] = 0U;
    }
    f[TF_GP]   = (uint64_t)&__global_pointer$;  /* 保持 gp 相对寻址有效 */
    f[TF_MEPC] = (uint64_t)task_trampoline;
    f[TF_S0]   = (uint64_t)t->entry;
    f[TF_S1]   = (uint64_t)t->arg;
    f[TF_MSTATUS] = MSTATUS_MPP_M | MSTATUS_MPIE_BIT;
    t->frame_sp = (uint64_t)f;
}

/*
 * 从核自己的初始化：只复位本核的 current/idle 槽位，**不动任务表**。
 * 主核已经建好的任务不能被从核顺手清掉；这也是从核与主核唯一必须分开的初始化。
 */
void task_hart_init(void)
{
    s_current = TASK_INVALID;
    s_idle_tid = TASK_INVALID;
    for (size_t i = 0; i < 14U; i++) {
        s_idle_ctx[i] = 0U;
    }
}

/* 提前建好本核 idle：让「抢槽位」发生在放行从核之前，从结构上避免两核同时 alloc_slot */
void task_ensure_idle(void)
{
    create_idle();
}

/* 一个核就绪集的四项观测：个数、权重和、最高优先级、最高优先级上有几个 */
typedef struct {
    uint32_t count;
    uint32_t weight;
    uint32_t top_prio;
    uint32_t top_cnt;
} rq_stat_t;

/*
 * 一次读字 + 遍历八个 4 位段。这里刻意不查 s_tasks[i].owner：字非零的那一份
 * 就是「归这个核」，查 owner 反倒在搬移中间读到两个都没有的瞬时。
 */
static void rq_stat_of(uint32_t hart, rq_stat_t *out)
{
    uint32_t qd = (hart < SMP_MAX_HARTS)
                  ? __atomic_load_n(&s_qd[hart], __ATOMIC_ACQUIRE) : 0U;
    uint32_t ready = code_of(TASK_READY);
    out->count = 0U;
    out->weight = 0U;
    out->top_prio = 0U;
    out->top_cnt = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (((qd >> QD_SHIFT(i)) & QD_MASK) != ready) {
            continue;
        }
        if (!slot_used(&s_tasks[i]) || s_tasks[i].is_idle) {
            continue;
        }
        out->count++;
        out->weight += weight_of(&s_tasks[i]);
        if (s_tasks[i].prio > out->top_prio) {
            out->top_prio = s_tasks[i].prio;
            out->top_cnt = 1U;
        } else if (s_tasks[i].prio == out->top_prio) {
            out->top_cnt++;
        }
    }
}

static uint32_t ready_count_of(uint32_t hart)
{
    rq_stat_t st;
    rq_stat_of(hart, &st);
    return st.count;
}

static uint32_t ready_weight_of(uint32_t hart)
{
    rq_stat_t st;
    rq_stat_of(hart, &st);
    return st.weight;
}

/*
 * 把就绪任务从「活多的核」搬到「活少的核」，返回实际搬迁个数。
 *
 * 只搬 READY：RUNNING 的任务换核等于 mid-air 搬现场（frame_sp 只有一个值，
 * 搬到一半两边各存一份，回来的寄存器就是别人的）。要搬正在跑的，走
 * task_migrate_request（请求方发起、对方面在中断点自愿交出）。
 *
 * 1.22.0 把判据从两维扩成三维（第三维是 1.21.0 明写的边界「均衡不看优先级结构」）：
 *
 *   R1 个数差 > 1            —— 有人排队，搬；
 *   R2 权重和差 > 2          —— 个数看着平，但一边压着整堆重活，也搬；
 *   R3 本核最高优先级上有 ≥2 个就绪，而对面在那个级别上没有
 *                            —— 同级的两个人挤一核，各拿一半；对面却空着。
 *                               这不是均衡，是把高优先级的响应时间白白拉长一倍。
 *
 * R3 的阈值为什么用「≥2 且对面为 0」而不是比个数：高优先级任务的价值在响应，
 * 只要本核这一级不止一个、对面这一级一个都没有，搬走一个就立刻让留下的那个
 * 恢复全速。再多搬也不会有额外收益，所以只在「对面这一级为空」时触发一次。
 *
 * 挑谁走：R3 触发时只从最高优先级那批里挑；其余情况按「搬走之后两核权重差
 * 最小」挑，**gap 相同时优先搬优先级低的**——高优先级任务每搬一次都要付出
 * 一次迁移与重新装载的代价，而它对响应最敏感，最不该被搬来搬去。
 *
 * 这里仍然不自发 IPI：由调用者搬完批量叫一次——每搬一个就叫，对方会当场把刚
 * 搬过去的跑掉，分布就不可观测（1.20.0 踩过）。
 */
int task_balance(void)
{
    uint32_t me = smp_cpu_index();
    uint32_t other = (me + 1U) % SMP_MAX_HARTS;
    int moved = 0;

    for (uint32_t guard = 0; guard <= TASK_TABLE_SIZE; guard++) {
        rq_stat_t a;
        rq_stat_t b;
        rq_stat_of(me, &a);
        rq_stat_of(other, &b);

        bool by_count = (a.count > b.count + 1U);
        bool by_weight = (a.weight > b.weight + 2U);
        bool by_prio = (a.top_cnt >= 2U && b.top_prio < a.top_prio);
        if (!by_count && !by_weight && !by_prio) {
            break;                             /* 三维都够平 */
        }

        int pick = TASK_INVALID;
        uint32_t best_gap = 0xFFFFFFFFU;
        uint32_t best_prio = 0xFFFFFFFFU;
        for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
            if (!slot_used(&s_tasks[i]) || s_tasks[i].is_idle) {
                continue;
            }
            if (qd_at(me, i) != code_of(TASK_READY)) {
                continue;
            }
            if (by_prio && s_tasks[i].prio != a.top_prio) {
                continue;                      /* R3：只动最高优先级那批 */
            }
            uint32_t w = weight_of(&s_tasks[i]);
            uint32_t left  = (a.weight >= w) ? (a.weight - w) : 0U;
            uint32_t right = b.weight + w;
            uint32_t gap = (left > right) ? (left - right) : (right - left);
            if (gap < best_gap ||
                (gap == best_gap && s_tasks[i].prio < best_prio)) {
                best_gap = gap;
                best_prio = s_tasks[i].prio;
                pick = (int)i;
            }
        }
        if (pick < 0) {
            break;
        }

        uint64_t fl = tbl_lock();
        /* 复查：这期间它可能被 tick 改了状态、或被另一核搬走，别搬错 */
        if (slot_used(&s_tasks[pick]) && s_tasks[pick].owner == me &&
            qd_at(me, (size_t)pick) == code_of(TASK_READY)) {
            qd_put_at(me, (size_t)pick, 0U);               /* 先抹源段 */
            s_tasks[pick].owner = other;
            qd_put_at(other, (size_t)pick, code_of(TASK_READY));   /* 再落目标段 */
            __atomic_sub_fetch(&s_live[me], 1, __ATOMIC_RELAXED);
            __atomic_add_fetch(&s_live[other], 1, __ATOMIC_RELAXED);
            moved++;
        }
        tbl_unlock(fl);
    }
    return moved;
}

/*
 * 跨核移交：请求把某个「正在对面跑」的任务接过来。
 *
 * 为什么叫「移交」不叫「抢占式迁移」：M 模式下没有远程改对方面的手段，
 * 强行把 RUNNING 的 owner 改掉，等于让它在自己的 tick 里发现「我不归我了」，
 * 那一刻 frame 已经存好、任务却还挂在错的核上——不一致窗口太长。
 * 改成两段：请求方登记「我要这个任务」并发 IPI；对方面在最近的一次 trap 边界
 * （frame 已存进 TCB）里把 owner 改掉、位图转过去、自己让出。它是在中断点
 * 自愿交出的，交接是一次持锁完成的，没有中间态。
 *
 * 这也是 1.20.0「均衡只搬 READY」那条边界的正解：长任务占住一个核时，
 * 剩下的就绪任务搬不动它，但可以把它整个请走。
 */
bool task_migrate_request(int tid, uint32_t target)
{
    task_t *t;
    if (target >= SMP_MAX_HARTS) {
        return false;
    }
    if (!lookup(tid, &t) || t->is_idle) {
        return false;
    }
    if (t->owner != target) {
        return false;
    }
    uint32_t c = st_code((size_t)(t - s_tasks));
    if (c != code_of(TASK_RUNNING) && c != code_of(TASK_READY)) {
        return false;                          /* 睡着的任务没有可交接的现场 */
    }
    uint64_t fl = tbl_lock();
    s_mig_tid[target] = tid;                   /* 目标已坏就下次复查兜住 */
    s_mig_from[target] = smp_cpu_index();
    __atomic_store_n(&s_mig_req[target], 1U, __ATOMIC_RELEASE);
    tbl_unlock(fl);
    smp_ipi_send(target);
    return true;
}

/*
 * 在 trap 边界执行移交。调用点只有一个：task_schedule 开头、current 的 frame
 * 已经存进 TCB 之后。晚了会丢现场（frame 还在寄存器里，换成别人的核再恢复就错）；
 * 早了没有意义（此刻还没有可交接的现场）。
 */
static void task_mig_apply(void)
{
    uint32_t me = smp_cpu_index();
    if (__atomic_load_n(&s_mig_req[me], __ATOMIC_ACQUIRE) == 0U) {
        return;
    }
    uint64_t fl = tbl_lock();
    if (__atomic_exchange_n(&s_mig_req[me], 0U, __ATOMIC_ACQ_REL) == 0U) {
        tbl_unlock(fl);
        return;                                /* 已被同核的另一条 trap 处理掉了 */
    }
    int tid = s_mig_tid[me];
    uint32_t to = s_mig_from[me];
    s_mig_tid[me] = TASK_INVALID;
    s_mig_from[me] = 0U;

    if (tid >= 0 && (size_t)tid < TASK_TABLE_SIZE && slot_used(&s_tasks[tid]) &&
        s_tasks[tid].owner == me) {
        uint32_t c = qd_at(me, (size_t)tid);
        if (c == code_of(TASK_RUNNING) || c == code_of(TASK_READY)) {
            qd_put_at(me, (size_t)tid, 0U);        /* 先抹源段：此刻它不归任何人 */
            s_tasks[tid].owner = to;
            qd_put_at(to, (size_t)tid, code_of(TASK_READY));   /* 现场已在 frame_sp */
            __atomic_sub_fetch(&s_live[me], 1, __ATOMIC_RELAXED);
            __atomic_add_fetch(&s_live[to], 1, __ATOMIC_RELAXED);
            s_tasks[tid].slice_left = 0U;          /* 换核换一片：别人的剩余额度没有意义 */
            __atomic_add_fetch(&s_mig_done, 1U, __ATOMIC_RELAXED);
        }
    }
    tbl_unlock(fl);
    smp_ipi_send(to);                          /* 叫新主人来取，别等到它下一个 tick */
}

/*
 * 一致性自检：状态字与 TCB 必须互相印证。三条规则：
 *
 *   1. 每个活槽恰好在一份字里非零，且那份的核 = TCB 的 owner；
 *      空槽在两份里都必须为 0（漏抹就是「幽灵就绪」）。
 *   2. 每个核最多一个 RUNNING——这正是「一核一 CPU」的最直接表述，
 *      现在它是字的一条性质，不必再靠「谁被 s_current 指着」间接推。
 *   3. 字里的码就是该槽此刻的真实状态（TCB 没有 state 字段了，字是唯一真相）。
 *
 * 差别在哪：1.21.0 这份审计**只能在静止时刻**调用——位与 state 是两个字段，
 * 非原子更新，动态采样必读到半程。本项所有状态写都在同一把表锁内完成，审计
 * 自己也持锁，所以**任何时刻调用都必须是 0**，包括两核都在满负荷跑的时候。
 * 这条也从「使用说明」变成了可断言的性质（自检第 32 项在跑动中反复调它）。
 */
uint32_t task_rq_audit(void)
{
    uint32_t bad = 0U;
    uint64_t fl = tbl_lock();
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (!slot_used(&s_tasks[i])) {
            /* 空槽：两份字里都不该留痕 */
            if (qd_at(0U, i) != 0U || qd_at(1U, i) != 0U) {
                bad++;
            }
            continue;
        }
        uint32_t owner = s_tasks[i].owner;
        if (owner >= SMP_MAX_HARTS) {
            bad++;
            continue;
        }
        uint32_t mine = qd_at(owner, i);
        if (mine == 0U) {
            bad++;                                 /* 活槽在自己那份里却是空段：漏写 */
            continue;
        }
        for (uint32_t h = 0; h < SMP_MAX_HARTS; h++) {
            if (h != owner && qd_at(h, i) != 0U) {
                bad++;                             /* 同一个槽在两份字里都有码：漏抹 */
            }
        }
    }
    uint32_t run_code = code_of(TASK_RUNNING);
    for (uint32_t h = 0; h < SMP_MAX_HARTS; h++) {
        uint32_t v = __atomic_load_n(&s_qd[h], __ATOMIC_RELAXED);
        uint32_t nr = 0U;
        for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
            if (((v >> QD_SHIFT(i)) & QD_MASK) == run_code) {
                nr++;
            }
        }
        if (nr > 1U) {
            bad++;                                 /* 一核两个 RUNNING：字说自己同时跑两个 */
        }
    }
    tbl_unlock(fl);
    return bad;
}

uint32_t task_ready_count(uint32_t hart)
{
    return ready_count_of(hart);
}

uint32_t task_ready_weight(uint32_t hart)
{
    return ready_weight_of(hart);
}

uint32_t task_mig_done_count(void)
{
    return __atomic_load_n(&s_mig_done, __ATOMIC_ACQUIRE);
}

/* 把任务挂到指定核。只允许未运行的任务搬家：跑起来的任务换核等于 mid-air 搬现场。 */
bool task_set_owner(int tid, uint32_t hart)
{
    task_t *t;
    if (hart >= SMP_MAX_HARTS) {
        return false;
    }
    if (!lookup(tid, &t) || t->is_idle) {
        return false;
    }
    uint64_t fl = tbl_lock();
    uint32_t c = st_code((size_t)tid);
    if (c != code_of(TASK_NEW) && c != code_of(TASK_READY)) {
        tbl_unlock(fl);
        return false;
    }
    /* 状态码要跟着归属走：否则任务在新核的就绪集合里「看不见」，旧的份里却
       还挂着一个 READY——pick 会在旧份上读到它却搬不动，白扫一轮。 */
    if (c == code_of(TASK_READY)) {
        qd_put_at(t->owner, (size_t)tid, 0U);
        /* 计数成对搬：存活计数是「本核有几单活」，owner 一变它必须跟着变，
           否则两边的 idle 判断各错一头（一边永不退场、一边提前退场）。
           只在 READY 时搬：NEW 的槽还没被计入过，搬了会凭空欠账。 */
        __atomic_sub_fetch(&s_live[t->owner], 1, __ATOMIC_RELAXED);
        __atomic_add_fetch(&s_live[hart], 1, __ATOMIC_RELAXED);
    }
    t->owner = hart;                           /* 与并发 alloc/销毁互斥 */
    if (c == code_of(TASK_READY)) {
        qd_put_at(hart, (size_t)tid, code_of(TASK_READY));
    }
    tbl_unlock(fl);
    return true;
}

uint32_t task_owner_of(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return 0xFFFFFFFFU;
    }
    return t->owner;
}

void task_init(void)
{
    uint32_t me = smp_cpu_index();
    /* 上一轮可能还有已退出但未回收的栈页，先还干净再重置（否则这页永久丢失）。
       还页走 pmm 自己的锁，必须在拿表锁之前做。 */
    task_reclaim_pending();
    uint64_t fl = tbl_lock();
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        /*
         * 只清本核的槽位。从核常驻调度后它自己那份 idle 与任务必须原样留着——
         * 主核一清表就把从核 idle 的 frame_sp 写成 0，下次它进中断就跳到 0 去了。
         */
        if (s_tasks[i].used && s_tasks[i].owner != me) {
            continue;
        }
        if (s_tasks[i].used && !s_tasks[i].is_idle) {
            __atomic_sub_fetch(&s_used, 1U, __ATOMIC_RELAXED);
        }
        s_tasks[i].used = false;
        s_tasks[i].is_idle = false;
        s_tasks[i].entry = NULL;
        s_tasks[i].arg = NULL;
        s_tasks[i].base_prio = 0U;
        s_tasks[i].prio = 0U;
        s_tasks[i].cap = TASK_INVALID;
        s_tasks[i].stack_base = NULL;
        s_tasks[i].frame_sp = 0U;
        s_tasks[i].wake_tick = 0U;
        s_tasks[i].wait_chan = 0U;
        s_tasks[i].timeout_tick = 0U;
        s_tasks[i].timed_out = false;
        s_tasks[i].weight = 1U;
        s_tasks[i].slice_ticks = 0U;
        s_tasks[i].slice_left = 0U;
        s_tasks[i].slice_tick = 0U;
        s_tasks[i].run_ticks = 0U;
        s_tasks[i].slice_len = 0U;
        s_tasks[i].wait_start = 0U;
        s_tasks[i].wait_ticks = 0U;
        s_tasks[i].boost_pending = false;
        s_tasks[i].owner = 0U;
        s_tasks[i].q_next = TASK_INVALID;
        s_run_base[i] = 0U;
        s_wait_base[i] = 0U;
    }
    s_switches = 0U;
    s_preempts = 0U;
    s_slice_expire = 0U;
    s_boost_applied = 0U;
    s_run_base_total = 0U;
    s_current = TASK_INVALID;
    s_reclaim_n = 0U;
    s_idle_tid = TASK_INVALID;
    /* 只清本核的位图与存活计数：对面那一半还活着的任务不能因为本核重置而失联 */
    __atomic_store_n(&s_qd[me], 0U, __ATOMIC_RELEASE);   /* 只清本核：对面那一半还活着 */
    s_live[me] = 0U;
    __atomic_store_n(&s_mig_req[me], 0U, __ATOMIC_RELEASE);
    s_mig_tid[me] = TASK_INVALID;
    for (size_t i = 0; i < 14U; i++) {
        s_idle_ctx[i] = 0U;
    }
    for (size_t i = 0; i < TASK_LOCK_BIND_SIZE; i++) {
        s_binds[i].used = false;
        s_binds[i].chan = 0U;
        s_binds[i].owner = TASK_INVALID;
        s_binds[i].ceiling = 0U;
    }
    tbl_unlock(fl);
}

int task_create(task_entry_t entry, void *arg, uint32_t priority, int cap)
{
    if (entry == NULL) {
        return TASK_INVALID;
    }
    /* 取页在锁外：pmm 有自己的锁，持表锁再求它就把锁顺序绑成两级 */
    void *stack = pmm_alloc_page();
    if (stack == NULL) {
        return TASK_INVALID;
    }

    uint64_t fl = tbl_lock();
    int tid = alloc_slot();
    if (tid == TASK_INVALID) {
        tbl_unlock(fl);
        pmm_free_page(stack);
        return TASK_INVALID;
    }

    task_t *t = &s_tasks[tid];
    t->entry = entry;
    t->arg = arg;
    t->base_prio = priority;
    t->prio = priority;
    t->cap = cap;
    /* 默认归建的这一核：谁建的谁来管，需要跨核再显式 task_set_owner 搬。
       1.18.0 时写死 0 是因为只有主核建任务；1.19.0 之后从核也在建，写死 0 会让
       从核建出来的任务被主核抢去跑，而它自己的建造者还在 exit 它。 */
    t->owner = smp_cpu_index();
    t->stack_base = stack;
    t->wake_tick = 0U;
    t->wait_chan = 0U;
    t->timeout_tick = 0U;
    t->timed_out = false;
    t->weight = 1U;                          /* 权重默认 1：等同旧行为 */
    t->slice_ticks = 0U;                     /* 默认沿用全局；要改走 task_set_slice */
    t->slice_left = 0U;
    t->slice_tick = 0U;
    t->run_ticks = 0U;                       /* 槽位复用必须从 0 起，不能带着上一个任务的账 */
    t->slice_len = 0U;
    t->wait_start = 0U;
    t->wait_ticks = 0U;
    t->boost_pending = false;
    build_first_frame(t);

    /* 所有字段写完之后才发布 used；状态码最后写，它同时是「这个槽对新核可见」的
       发布锚点：另一核读到这一段非零时，TCB 与 frame_sp 都已经落地。
       反过来（先写状态码）会让对方 pick 到一个 frame_sp 还是 0 的半成品。 */
    __atomic_store_n(&t->used, true, __ATOMIC_RELEASE);
    __atomic_add_fetch(&s_used, 1U, __ATOMIC_RELAXED);   /* 两核都会建任务，计数必须原子 */
    qd_put_at(t->owner, (size_t)tid, code_of(TASK_READY));
    __atomic_add_fetch(&s_live[t->owner], 1, __ATOMIC_RELAXED);
    tbl_unlock(fl);
    return tid;
}

bool task_suspend(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return false;
    }
    uint64_t fl = tbl_lock();
    uint32_t c = st_code((size_t)tid);
    if (c != code_of(TASK_READY) && c != code_of(TASK_RUNNING)) {
        tbl_unlock(fl);
        return false;
    }
    st_put_locked((size_t)tid, code_of(TASK_SUSPENDED));   /* 离开就绪集合：整个状态段换掉 */
    tbl_unlock(fl);
    return true;
}

bool task_resume(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return false;
    }
    if (st_code((size_t)tid) != code_of(TASK_SUSPENDED)) {
        return false;
    }
    mark_ready((size_t)(t - s_tasks));
    return true;
}

bool task_exit(int tid)
{
    uint64_t fl = tbl_lock();
    task_t *t;
    if (!lookup(tid, &t) || !slot_used(t)) {
        tbl_unlock(fl);
        return false;
    }
    if (tid == s_current) {
        tbl_unlock(fl);
        return false;                         /* 运行中任务须走 task_exit_current */
    }
    if (t->wait_start != 0U) {                /* 被外部回收时补结阻塞账 */
        t->wait_ticks += hal_get_tick() - t->wait_start;
        t->wait_start = 0U;
    }
    void *stack = t->stack_base;
    if (stack == s_idle_stack) {
        stack = NULL;                          /* idle 的栈是内核设施，不能还 */
    }
    t->stack_base = NULL;
    task_lock_release_all(tid);
    qd_put_at(t->owner, (size_t)tid, 0U);      /* 先抹状态段，再把槽标成空 */
    __atomic_store_n(&t->used, false, __ATOMIC_RELEASE);
    __atomic_sub_fetch(&s_used, 1U, __ATOMIC_RELAXED);
    if (!t->is_idle) {
        __atomic_sub_fetch(&s_live[t->owner], 1, __ATOMIC_RELAXED);
    }
    tbl_unlock(fl);
    if (stack != NULL) {
        pmm_free_page(stack);                  /* 还页在锁外 */
    }
    return true;
}

/*
 * 回收所有已退出任务的栈页。单槽版本会被后一个退出者覆盖、也会在 task_init 时
 * 整块丢弃，两者都表现为"任务表干净但页没还"。改成位图后，一个槽位一位，
 * 退出只置位、回收只清位，任何时序都不会漏账。
 */
void task_reclaim_pending(void)
{
    for (size_t i = 0; i < s_reclaim_n; i++) {
        uintptr_t p = s_reclaim_pages[i];
        if (p != 0U && p != (uintptr_t)s_idle_stack) {
            pmm_free_page((void *)p);
        }
    }
    s_reclaim_n = 0U;
}

/* 已持锁版本：task_exit_current 在自己锁内调它，不能再套一层 */
static void tick_wake_locked(void)
{
    uint32_t me = smp_cpu_index();
    uint64_t now = hal_get_tick();
    uint32_t sleep = code_of(TASK_SLEEPING);
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (!s_tasks[i].used || s_tasks[i].owner != me) {
            continue;
        }
        if (qd_at(me, i) != sleep) {
            continue;
        }
        if (s_tasks[i].wait_chan == 0U) {
            /* 时间睡眠：wake_tick 到期即唤醒 */
            if (s_tasks[i].wake_tick <= now) {
                qd_put_at(me, i, code_of(TASK_READY));
            }
        } else if (s_tasks[i].timeout_tick != 0U &&
                   s_tasks[i].timeout_tick <= now) {
            /* 通道等待到期：撤销等待登记并标记超时，由调用者决定后续 */
            s_tasks[i].wait_chan = 0U;
            s_tasks[i].timeout_tick = 0U;
            s_tasks[i].timed_out = true;
            qd_put_at(me, i, code_of(TASK_READY));
        }
    }
}

void task_tick_wake(void)
{
    uint64_t fl = tbl_lock();
    tick_wake_locked();
    tbl_unlock(fl);
}

uint64_t task_schedule(uint64_t current_frame)
{
    if (s_current >= 0) {
        s_tasks[s_current].frame_sp = current_frame;
    }
    /* 现场已落地，此刻换归属才不会丢。放在 tick_wake 之前：先完成交接，
       再按新的归属去挑人，避免这一轮还按旧账排。 */
    task_mig_apply();
    task_tick_wake();

    int prev = s_current;
    uint64_t now = hal_get_tick();
    wait_account(now);       /* 必须在 tick_wake 之后：刚到期的任务当场结账 */
    int next = pick_ready();
    bool expired = false;

    /* prev 的码取一次就行：它归本核，mig_apply 已在函数开头跑过，
       之后不会再有别人改它。 */
    uint32_t me = smp_cpu_index();
    uint32_t run_code = code_of(TASK_RUNNING);
    uint32_t ready_code = code_of(TASK_READY);
    uint32_t prev_code = (prev >= 0) ? qd_at(me, (size_t)prev) : 0U;

    /*
     * pick_ready 只在就绪集合里挑人，正在运行的任务不在其中。
     * 若不把它算进来，任何一次 tick 都会让「优先级更高且正在运行」的任务
     * 被低优先级就绪任务顶掉，优先级调度被削成轮转。
     */
    if (prev >= 0 && (size_t)prev < TASK_TABLE_SIZE &&
        s_tasks[prev].used && prev_code == run_code) {
        uint32_t pp = s_tasks[prev].prio;
        expired = slice_consume(&s_tasks[prev], now);
        if (next == s_idle_tid || s_tasks[next].prio < pp) {
            next = prev;                     /* 只有更低优先级或 idle 可跑，一律不让 */
        }
        if (next != prev && s_tasks[next].prio == pp) {
            /*
             * 同级就绪：只在切片用尽时才换人。这一条把「每 tick 都换人」
             * 变成「跑满自己的一片再换人」；更高优先级抢占不走这条路径。
             */
            if (!expired) {
                next = prev;
            } else {
                s_slice_expire++;
            }
        }
    }

    if (next < 0 || next == prev) {
        /* 无人可换：若自己的片刚用尽，原地续满（同级没有可轮转的对象） */
        if (prev >= 0 && (size_t)prev < TASK_TABLE_SIZE && s_tasks[prev].used &&
            prev_code == run_code && s_tasks[prev].slice_left == 0U) {
            slice_load(&s_tasks[prev], now);
        }
        return (s_current >= 0) ? s_tasks[s_current].frame_sp : current_frame;
    }

    /*
     * 「让出 + 接管」这两次状态写合成一把锁：它们要么一起发生、要么都不发生，
     * 中间若被对面看见（prev 已经 READY、next 还是 READY），会短暂出现两个
     * READY 而没人 RUNNING——那种瞬时对 pick 无害，但没有必要留。
     */
    uint64_t fl = tbl_lock();
    /* 仅当 prev 是被时间片抢占（仍 RUNNING）才回退 READY；
       若它已主动进入 SLEEPING，则保持阻塞状态，不能覆盖。 */
    if (prev >= 0 && (size_t)prev < TASK_TABLE_SIZE && prev_code == run_code) {
        s_tasks[prev].slice_tick = now;      /* 离开 CPU：账已结清，离场期间不计费 */
        qd_put_at(me, (size_t)prev, ready_code);
    }
    qd_put_at(me, (size_t)next, run_code);   /* 接管：READY 段直接被 RUNNING 覆盖 */
    tbl_unlock(fl);

    if (prev >= 0 && (size_t)prev < TASK_TABLE_SIZE && s_tasks[prev].used &&
        !s_tasks[prev].is_idle && s_tasks[next].prio > s_tasks[prev].prio) {
        s_preempts++;                        /* 更高优先级就绪 → 抢占，不是轮转 */
    }
    if (s_tasks[next].slice_left == 0U) {
        slice_load(&s_tasks[next], now);     /* 首次运行，或主动让出后重新起算 */
    } else if (s_tasks[next].boost_pending && boost_applies(&s_tasks[next])) {
        /*
         * 刚脱离阻塞又带补贴标记：此时不能沿用剩余额度。任务在阻塞前剩下的那点
         * 额度是「被打断的旧片」，醒来的第一件事应该是快速响应，给它一个全新的
         * 剩余片才有意义——否则读写到的 slice_len 还停在阻塞前的值。
         */
        slice_load(&s_tasks[next], now);
    } else {
        s_tasks[next].slice_tick = now;      /* 保留剩余额度，但记账从此刻起算 */
    }
    s_current = next;
    s_switches++;
    return s_tasks[next].frame_sp;
}

void task_exit_current(void)
{
    /*
     * 全程关中断。任务一旦标记 EXITED、计数已减，调度器就再也看不到它；
     * 若此处被定时器中断打断，中断里的调度会把它永久丢弃，之后的栈页登记
     * 与上下文切换永远执行不到（表现为「任务表干净但页没还」）。
     * 任务入口返回时是从 trampoline 直接调进来的，当时中断是开的，
     * 所以这一句是必需的，不是冗余。
     */
    hal_irq_disable();
    int prev = s_current;
    if (prev < 0) {
        hal_irq_enable();
        return;
    }

    uint64_t fl = tbl_lock();

    /* 退出前结清本次运行的最后一段，否则「上次记账到退出」这段时间会丢账 */
    (void)slice_consume(&s_tasks[prev], hal_get_tick());

    qd_put_at(s_tasks[prev].owner, (size_t)prev, 0U);   /* 先抹状态段，再把槽标成空 */
    __atomic_store_n(&s_tasks[prev].used, false, __ATOMIC_RELEASE);
    __atomic_sub_fetch(&s_used, 1U, __ATOMIC_RELAXED);
    if (!s_tasks[prev].is_idle) {
        __atomic_sub_fetch(&s_live[s_tasks[prev].owner], 1, __ATOMIC_RELAXED);
    }
    task_lock_release_all(prev);

    tick_wake_locked();                        /* 已持锁：用内部版本，别套第二层 */
    int next = pick_ready();
    /* 先把自己的栈页摘下放进待回收表（此刻还跑在上面，不能就地释放），再回收旧账 */
    if (s_tasks[prev].stack_base != NULL && s_reclaim_n < TASK_TABLE_SIZE) {
        s_reclaim_pages[s_reclaim_n] = (uintptr_t)s_tasks[prev].stack_base;
        s_reclaim_n++;
    }
    s_tasks[prev].stack_base = NULL;
    tbl_unlock(fl);

    task_reclaim_pending();                    /* 还页走 pmm 的锁，在表锁外 */

    if (next < 0) {
        s_current = TASK_INVALID;
        hal_irq_enable();                      /* 内核侧继续跑，需要中断开着 */
        exit_to_kernel(s_tasks[prev].frame_sp, s_idle_ctx);
        return;                                /* 回到内核，不返回此处 */
    }

    uint64_t now = hal_get_tick();
    uint64_t f2 = tbl_lock();
    qd_put_at((uint32_t)smp_cpu_index(), (size_t)next, code_of(TASK_RUNNING));
    tbl_unlock(f2);
    if (s_tasks[next].slice_left == 0U) {
        slice_load(&s_tasks[next], now);       /* 退出让出来的人，同样从整片起算 */
    } else {
        s_tasks[next].slice_tick = now;
    }
    s_current = next;
    switch_to_frame(s_tasks[next].frame_sp);   /* 不返回；新任务由自己的 frame 恢复中断状态 */
}

void task_yield(void)
{
    /*
     * 主动让出：把剩余额度清零，下次获得 CPU 时重新起算整片。
     * 与「被更高优先级抢占」相反——那里要保留剩余，否则频繁插队会让低优先级
     * 永远凑不满一片，公平性失真。清零是单条存储，被 tick 打断也不会撕裂。
     */
    if (s_current >= 0) {
        s_tasks[s_current].slice_left = 0U;
    }
    __asm__ volatile("ecall");                /* mcause=11，走统一 trap 调度 */
}

void task_delay(uint32_t ticks)
{
    if (ticks == 0U) {
        return;
    }
    int cur = s_current;
    if (cur < 0) {
        return;
    }
    s_tasks[cur].wait_chan = 0U;
    s_tasks[cur].wake_tick = hal_get_tick() + ticks;
    s_tasks[cur].boost_pending = true;        /* 下次装载给短片（开关在装载处判） */
    uint64_t fl = tbl_lock();
    qd_put_at((uint32_t)smp_cpu_index(), (size_t)cur, code_of(TASK_SLEEPING));
    tbl_unlock(fl);
    __asm__ volatile("ecall");                /* 立即让出，到期唤醒后回到这里 */
}

/*
 * 两阶段阻塞：先用 task_wait_begin 登记为等待者（尚未让出），
 * 调用方可在此时机调整持有者优先级等状态，再 task_wait_end 真正让出。
 * 两阶段之间调用方须保持关中断，保证「登记→调优先级→让出」整体原子。
 */
void task_wait_begin(uint64_t chan, uint32_t ticks)
{
    int cur = s_current;
    if (cur < 0) {
        return;
    }
    s_tasks[cur].wait_chan = chan;
    s_tasks[cur].timeout_tick = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;
    s_tasks[cur].boost_pending = true;        /* 下次装载给短片（开关在装载处判） */
    s_tasks[cur].timed_out = false;
    uint64_t fl = tbl_lock();
    qd_put_at((uint32_t)smp_cpu_index(), (size_t)cur, code_of(TASK_SLEEPING));
    tbl_unlock(fl);
}

/* 让出并等待被唤醒；返回 true 表示因超时返回，false 表示被正常唤醒 */
bool task_wait_end(void)
{
    int cur = s_current;
    if (cur < 0) {
        return true;
    }
    s_tasks[cur].slice_left = 0U;             /* 阻塞让出与主动让出同义：醒来重新起算 */
    __asm__ volatile("ecall");
    bool timed_out = s_tasks[cur].timed_out;
    s_tasks[cur].wait_chan = 0U;
    s_tasks[cur].timeout_tick = 0U;
    s_tasks[cur].timed_out = false;
    return timed_out;
}

/* 无限等待的便捷封装：在等待通道上阻塞直到被唤醒 */
void task_block_on(uint64_t chan)
{
    task_wait_begin(chan, 0U);
    (void)task_wait_end();
}

/* 限时等待的便捷封装：返回 true 表示超时 */
bool task_block_on_timeout(uint64_t chan, uint32_t ticks)
{
    task_wait_begin(chan, ticks);
    return task_wait_end();
}

/* 唤醒同一等待通道上的所有阻塞任务（调用者在关中断临界区） */
void task_wake_channel(uint64_t chan)
{
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && st_code(i) == code_of(TASK_SLEEPING) &&
            s_tasks[i].wait_chan == chan) {
            s_tasks[i].wait_chan = 0U;
            s_tasks[i].timeout_tick = 0U;
            s_tasks[i].timed_out = false;              /* 正常唤醒，不算超时 */
            mark_ready(i);
        }
    }
}

/* 只唤醒等待者中生效优先级最高的一个（同级取表内最靠前者），返回是否唤醒成功 */
bool task_wake_channel_one(uint64_t chan)
{
    int best = TASK_INVALID;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (!s_tasks[i].used || st_code(i) != code_of(TASK_SLEEPING)) {
            continue;
        }
        if (s_tasks[i].wait_chan != chan) {
            continue;
        }
        if (best < 0 || s_tasks[i].prio >= s_tasks[(size_t)best].prio) {
            /* 用 >= 使同等优先级时后出现的覆盖前者，形成近似先来后到的轮换 */
            best = (int)i;
        }
    }
    if (best < 0) {
        return false;
    }
    s_tasks[best].wait_chan = 0U;
    s_tasks[best].timeout_tick = 0U;
    s_tasks[best].timed_out = false;
    mark_ready((size_t)best);
    return true;
}

/* ---------------- 显式等待队列（优先级降序 + 同级 FIFO） ---------------- */

void task_waitq_init(task_waitq_t *q)
{
    q->head = TASK_INVALID;
    q->tail = TASK_INVALID;
}

bool task_waitq_empty(const task_waitq_t *q)
{
    return q->head < 0;
}

/*
 * 所有对 s_tasks[] 的索引都从这里过一道：链上下标不合法即视为链尾。
 * 链表本身被写坏时宁可当队尾，也不能把下标带出数组（这是真实越界，不是误报）。
 */
static task_t *queue_at(int tid)
{
    if (tid < 0 || (size_t)tid >= TASK_TABLE_SIZE) {
        return NULL;
    }
    return &s_tasks[tid];
}

/* 队列里「真正还在这个通道上睡着」的节点才算有效，残留一律丢弃 */
static bool queue_node_alive(int tid, uint64_t chan)
{
    task_t *t = queue_at(tid);
    return t != NULL && t->used &&
           st_code((size_t)(t - s_tasks)) == code_of(TASK_SLEEPING) &&
           t->wait_chan == chan;
}

static int queue_link_of(int tid)
{
    task_t *t = queue_at(tid);
    return (t == NULL) ? TASK_INVALID : t->q_next;
}

static void queue_detach_head(task_waitq_t *q)
{
    task_t *t = queue_at(q->head);
    if (t == NULL) {
        q->head = TASK_INVALID;      /* 队头不合法：整条链作废，宁可空队 */
        q->tail = TASK_INVALID;
        return;
    }
    q->head = t->q_next;
    t->q_next = TASK_INVALID;
    if (q->head < 0) {
        q->tail = TASK_INVALID;
    }
}

uint32_t task_waitq_count(const task_waitq_t *q, uint64_t chan)
{
    uint32_t n = 0U;
    int t = q->head;
    while (t >= 0) {
        if (queue_node_alive(t, chan)) {
            n++;
        }
        t = queue_link_of(t);
    }
    return n;
}

/*
 * 入队并登记等待。插入位置：跳过所有 prio >= 自己的节点，插在其后。
 * 于是高优先级天然在前；同优先级都排在已有同级之后，形成严格先来后到。
 */
bool task_waitq_push(task_waitq_t *q, uint64_t chan, uint32_t ticks)
{
    task_t *cur = queue_at(s_current);
    if (cur == NULL || !cur->used) {
        return false;
    }
    cur->wait_chan = chan;
    cur->timeout_tick = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;
    cur->timed_out = false;
    cur->q_next = TASK_INVALID;
    uint64_t fl = tbl_lock();
    qd_put_at((uint32_t)smp_cpu_index(), (size_t)(cur - s_tasks), code_of(TASK_SLEEPING));
    tbl_unlock(fl);

    int prev = TASK_INVALID;
    int p = q->head;
    while (p >= 0) {
        task_t *pt = queue_at(p);
        if (pt == NULL || pt->prio < cur->prio) {
            break;
        }
        prev = p;
        p = (pt == NULL) ? TASK_INVALID : pt->q_next;
    }
    cur->q_next = p;
    if (prev < 0) {
        q->head = s_current;
    } else {
        task_t *pt = queue_at(prev);
        if (pt == NULL) {
            return false;
        }
        pt->q_next = s_current;
    }
    if (p < 0) {
        q->tail = s_current;
    }
    if (q->tail < 0) {
        q->tail = s_current;
    }
    return true;
}

/* 出队并置 READY；遇到已退出/已被别处唤醒的残留节点直接跳过 */
int task_waitq_pop(task_waitq_t *q, uint64_t chan)
{
    while (q->head >= 0) {
        int t = q->head;
        if (!queue_node_alive(t, chan)) {
            queue_detach_head(q);
            continue;
        }
        queue_detach_head(q);
        task_t *tt = queue_at(t);
        if (tt == NULL) {
            continue;
        }
        tt->wait_chan = 0U;
        tt->timeout_tick = 0U;
        tt->timed_out = false;
        mark_ready((size_t)(tt - s_tasks));
        return t;
    }
    return TASK_INVALID;
}

/*
 * 只读队列头部，不出队：跳过已失效的残留节点，返回第一个存活节点。
 * 读写锁需要在「授予前」判断队首是读者还是写者，但又不能先摘下来再看。
 */
int task_waitq_peek(const task_waitq_t *q, uint64_t chan)
{
    int t = q->head;
    while (t >= 0) {
        if (queue_node_alive(t, chan)) {
            return t;
        }
        task_t *tt = queue_at(t);
        if (tt == NULL) {
            return TASK_INVALID;
        }
        t = tt->q_next;
    }
    return TASK_INVALID;
}

bool task_waitq_remove(task_waitq_t *q, int tid, uint64_t chan)
{
    (void)chan;   /* 按槽位摘链：调用方刚 push 过自己，身份无需再校验 */
    int prev = TASK_INVALID;
    int t = q->head;
    while (t >= 0) {
        task_t *tt = queue_at(t);
        if (tt == NULL) {
            return false;
        }
        if (t == tid) {
            int nx = tt->q_next;
            if (prev < 0) {
                q->head = nx;
            } else {
                task_t *pt = queue_at(prev);
                if (pt == NULL) {
                    return false;
                }
                pt->q_next = nx;
            }
            if (q->tail == t) {
                q->tail = (nx < 0) ? prev : nx;
            }
            tt->q_next = TASK_INVALID;
            return true;
        }
        prev = t;
        t = tt->q_next;
    }
    return false;
}

uint32_t task_waitq_flush(task_waitq_t *q, uint64_t chan)
{
    uint32_t n = 0U;
    while (q->head >= 0) {
        int t = q->head;
        queue_detach_head(q);
        if (!queue_node_alive(t, chan)) {
            continue;
        }
        task_t *tt = queue_at(t);
        if (tt == NULL) {
            continue;
        }
        tt->wait_chan = 0U;
        tt->timeout_tick = 0U;
        tt->timed_out = false;
        mark_ready((size_t)(tt - s_tasks));
        n++;
    }
    q->tail = TASK_INVALID;
    return n;
}

/* 统计在指定通道上等待的任务数（供同步原语判断是否还有更高优先级等待者） */
uint32_t task_waiter_count(uint64_t chan)
{
    uint32_t n = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && st_code(i) == code_of(TASK_SLEEPING) &&
            s_tasks[i].wait_chan == chan) {
            n++;
        }
    }
    return n;
}

static lock_bind_t *bind_find(uint64_t chan);

/*
 * 运行期死锁探测。
 *
 * 等待图的两类边都已经现成：任务 TCB 的 wait_chan 记「我在等谁」（资源边），
 * 锁归属表 s_binds 记「这个资源被谁持有」（持有边）。两者一接，等待图就完整了：
 *   T --wait_chan--> R --owner--> T'
 * 从起点一路走，走到重复出现的任务即为环。走不动（不在等待、通道不是互斥锁、
 * 持有者无效）就说明链在此处断了——那是「等信号量/等条件变量」这类没有单一
 * 持有者的资源，本探测不覆盖（见文档「已知边界」）。
 *
 * 深度上界取任务表大小：环长不可能超过任务数，超过即视为链损坏而放弃。
 */
size_t task_deadlock_probe(int tid, int *path, size_t cap)
{
    if (tid < 0 || (size_t)tid >= TASK_TABLE_SIZE || !s_tasks[tid].used) {
        return 0U;
    }
    int   seq[TASK_TABLE_SIZE];
    size_t len = 0U;
    int   cur = tid;

    for (size_t step = 0; step < TASK_TABLE_SIZE; step++) {
        if (cur < 0 || (size_t)cur >= TASK_TABLE_SIZE || !s_tasks[cur].used) {
            return 0U;
        }
        if (st_code((size_t)cur) != code_of(TASK_SLEEPING) || s_tasks[cur].wait_chan == 0U) {
            return 0U;                       /* 不在等待：链到此为止 */
        }
        lock_bind_t *b = bind_find(s_tasks[cur].wait_chan);
        if (b == NULL || b->owner < 0) {
            return 0U;                       /* 等的是非互斥资源，无持有者可追 */
        }
        int owner = b->owner;
        if ((size_t)owner >= TASK_TABLE_SIZE || !s_tasks[owner].used) {
            return 0U;
        }
        /* 先看是否已走过这个任务：遇到重复即找到回路 */
        for (size_t i = 0U; i < len; i++) {
            if (seq[i] == cur) {
                size_t cycle = len - i;
                if (path != NULL) {
                    for (size_t k = 0U; k < cycle && k < cap; k++) {
                        path[k] = seq[i + k];
                    }
                }
                return cycle;
            }
        }
        if (len >= TASK_TABLE_SIZE) {
            return 0U;
        }
        seq[len++] = cur;
        cur = owner;
    }
    return 0U;
}

static lock_bind_t *bind_find(uint64_t chan)
{
    for (size_t i = 0; i < TASK_LOCK_BIND_SIZE; i++) {
        if (s_binds[i].used && s_binds[i].chan == chan) {
            return &s_binds[i];
        }
    }
    return NULL;
}

/* 登记锁已由 owner 持有，并记录该锁的优先级天花板（0 表示不启用天花板） */
bool task_lock_bind(uint64_t chan, int owner, uint32_t ceiling)
{
    lock_bind_t *b = bind_find(chan);
    if (b == NULL) {
        for (size_t i = 0; i < TASK_LOCK_BIND_SIZE; i++) {
            if (!s_binds[i].used) {
                b = &s_binds[i];
                b->used = true;
                break;
            }
        }
    }
    if (b == NULL) {
        return false;
    }
    b->chan = chan;
    b->owner = owner;
    b->ceiling = ceiling;
    return true;
}

/* 注销锁归属（释放锁时调用） */
void task_lock_unbind(uint64_t chan)
{
    lock_bind_t *b = bind_find(chan);
    if (b != NULL) {
        b->used = false;
        b->owner = TASK_INVALID;
        b->ceiling = 0U;
    }
}

/* 任务退出时清掉它名下所有锁归属，避免槽位被复用后仍指向残留记录 */
void task_lock_release_all(int tid)
{
    for (size_t i = 0; i < TASK_LOCK_BIND_SIZE; i++) {
        if (s_binds[i].used && s_binds[i].owner == tid) {
            s_binds[i].used = false;
            s_binds[i].owner = TASK_INVALID;
            s_binds[i].ceiling = 0U;
        }
    }
}

/*
 * 按「原始优先级、名下各锁的天花板、各锁上仍在等待者的优先级」三者取大，
 * 沿持有链逐级向上传播：若本任务自己也阻塞在某把锁上，则继续抬升那把锁的持有者。
 * 链长不会超过任务数，故以表大小作为上界，同时用「值未变化即止」提前收敛，
 * 天然避免互相等待造成死循环。
 */
void task_priority_propagate(int tid)
{
    int cur = tid;
    for (size_t depth = 0; depth < TASK_TABLE_SIZE; depth++) {
        if (cur < 0 || (size_t)cur >= TASK_TABLE_SIZE || !s_tasks[cur].used) {
            return;
        }
        uint32_t want = s_tasks[cur].base_prio;
        for (size_t i = 0; i < TASK_LOCK_BIND_SIZE; i++) {
            if (!s_binds[i].used || s_binds[i].owner != cur) {
                continue;
            }
            if (s_binds[i].ceiling > want) {
                want = s_binds[i].ceiling;          /* 天花板仿真：持锁期间不低于天花板 */
            }
            for (size_t k = 0; k < TASK_TABLE_SIZE; k++) {
                if (s_tasks[k].used && st_code(k) == code_of(TASK_SLEEPING) &&
                    s_tasks[k].wait_chan == s_binds[i].chan &&
                    s_tasks[k].prio > want) {
                    want = s_tasks[k].prio;         /* 基础继承：让位于在等待者 */
                }
            }
        }
        if (s_tasks[cur].prio == want) {
            return;                                 /* 本任务未变，上层也不会变 */
        }
        s_tasks[cur].prio = want;

        /* 沿链向上：本任务若正阻塞在另一把锁上，继续处理该锁持有者 */
        if (st_code((size_t)cur) != code_of(TASK_SLEEPING) || s_tasks[cur].wait_chan == 0U) {
            return;
        }
        lock_bind_t *up = bind_find(s_tasks[cur].wait_chan);
        if (up == NULL) {
            return;
        }
        cur = up->owner;
    }
}

/* 修改原始优先级，生效优先级同步取不低于原始值 */
bool task_set_priority(int tid, uint32_t prio)
{
    if (tid < 0 || (size_t)tid >= TASK_TABLE_SIZE || !s_tasks[tid].used) {
        return false;
    }
    s_tasks[tid].base_prio = prio;
    if (s_tasks[tid].prio < prio) {
        s_tasks[tid].prio = prio;
    }
    return true;
}

uint32_t task_priority_of(int tid)
{
    if (tid < 0 || (size_t)tid >= TASK_TABLE_SIZE || !s_tasks[tid].used) {
        return 0U;
    }
    return s_tasks[tid].prio;
}

/* ---- 时间片配置与观测 ---- */

uint32_t task_slice_default(void)
{
    return s_slice_default;
}

void task_slice_default_set(uint32_t ticks)
{
    if (ticks == 0U) {
        ticks = 1U;                          /* 0 不是「不限」，统一按最小片 1 处理 */
    }
    if (ticks > TASK_SLICE_MAX) {
        ticks = TASK_SLICE_MAX;
    }
    s_slice_default = ticks;
}

bool task_set_slice(int tid, uint32_t ticks)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return false;
    }
    if (ticks > TASK_SLICE_MAX) {
        return false;                        /* 越界一律拒绝，不给静默截断 */
    }
    t->slice_ticks = ticks;                  /* 0 = 回退全局默认 */
    if (st_code((size_t)(t - s_tasks)) == code_of(TASK_RUNNING)) {
        /* 正在跑的这段按新配置就地重装，避免旧额度继续拖一段 */
        slice_load(t, hal_get_tick());
    }
    return true;
}

bool task_set_weight(int tid, uint32_t weight)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return false;
    }
    if (weight == 0U || weight > TASK_WEIGHT_MAX) {
        return false;                        /* 越界一律拒绝：权重 0 会让任务饿死 */
    }
    t->weight = weight;
    if (st_code((size_t)(t - s_tasks)) == code_of(TASK_RUNNING)) {
        slice_load(t, hal_get_tick());       /* 正在跑的这段按新权重就地重装 */
    }
    return true;
}

uint32_t task_weight_of(int tid)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return 0U;
    }
    return weight_of(t);
}

uint32_t task_slice_of(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return 0U;
    }
    return eff_slice(t);
}

uint32_t task_slice_left(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return 0U;
    }
    return t->slice_left;
}

uint64_t task_switch_count(void)
{
    return s_switches;
}

uint64_t task_preempt_count(void)
{
    return s_preempts;
}

uint64_t task_slice_expire_count(void)
{
    return s_slice_expire;
}

/* ---- CPU 时间统计与采样窗口 ---- */

uint64_t task_run_ticks(int tid)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return 0U;
    }
    return t->run_ticks;
}

uint64_t task_run_ticks_since(int tid)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return 0U;
    }
    if (t->run_ticks <= s_run_base[tid]) {
        return 0U;
    }
    return t->run_ticks - s_run_base[tid];
}

uint64_t task_run_ticks_total(void)
{
    uint64_t sum = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && !s_tasks[i].is_idle) {
            sum += s_tasks[i].run_ticks;
        }
    }
    return sum;
}

uint64_t task_run_ticks_total_since(void)
{
    uint64_t sum = task_run_ticks_total();
    return (sum <= s_run_base_total) ? 0U : (sum - s_run_base_total);
}

/* ---- 阻塞时长统计 ---- */

uint64_t task_wait_ticks(int tid)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return 0U;
    }
    /* 正在阻塞的任务把「到现在为止」也算上，否则读到的总是上一次结账值 */
    uint64_t extra = (t->wait_start != 0U) ? (hal_get_tick() - t->wait_start) : 0U;
    return t->wait_ticks + extra;
}

uint64_t task_wait_ticks_since(int tid)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return 0U;
    }
    uint64_t cur = task_wait_ticks(tid);
    return (cur <= s_wait_base[tid]) ? 0U : (cur - s_wait_base[tid]);
}

uint64_t task_wait_ticks_total(void)
{
    uint64_t sum = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && !s_tasks[i].is_idle) {
            uint64_t extra = (s_tasks[i].wait_start != 0U)
                           ? (hal_get_tick() - s_tasks[i].wait_start) : 0U;
            sum += s_tasks[i].wait_ticks + extra;
        }
    }
    return sum;
}

uint64_t task_wait_ticks_total_since(void)
{
    uint64_t sum = task_wait_ticks_total();
    return (sum <= s_wait_base_total) ? 0U : (sum - s_wait_base_total);
}

bool task_is_io_bound(int tid)
{
    task_t *t;
    if (!lookup(tid, &t) || t->is_idle) {
        return false;
    }
    uint64_t w = task_wait_ticks(tid);
    return (w > 0U) && (w >= t->run_ticks);
}

/* ---- 唤醒补贴 ---- */

void task_boost_mode_set(task_boost_mode_t mode)
{
    if (mode != TASK_BOOST_OFF && mode != TASK_BOOST_ALWAYS && mode != TASK_BOOST_AUTO) {
        return;
    }
    hal_irq_disable();
    s_boost_mode = mode;
    if (mode == TASK_BOOST_OFF) {
        /* 关闭时把待补贴标记全部清掉，避免开关来回拨留下半片残留 */
        for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
            s_tasks[i].boost_pending = false;
        }
    }
    hal_irq_enable();
}

void task_wait_boost_set(bool on)
{
    task_boost_mode_set(on ? TASK_BOOST_ALWAYS : TASK_BOOST_OFF);
}

task_boost_mode_t task_boost_mode_get(void)
{
    return s_boost_mode;
}

bool task_wait_boost_get(void)
{
    return s_boost_mode != TASK_BOOST_OFF;
}

uint64_t task_wait_boost_count(void)
{
    return s_boost_applied;
}

void task_stats_snapshot(void)
{
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        s_run_base[i] = s_tasks[i].run_ticks;
        s_wait_base[i] = s_tasks[i].wait_ticks;
    }
    s_run_base_total = task_run_ticks_total();
    s_wait_base_total = task_wait_ticks_total();
}

void task_stats_reset(void)
{
    /* 关中断：正在跑的任务可能恰好被 tick 记账，逐字段清零不能被打断 */
    hal_irq_disable();
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        s_tasks[i].run_ticks = 0U;
        s_tasks[i].wait_ticks = 0U;
        if (s_tasks[i].wait_start != 0U) {
            s_tasks[i].wait_start = hal_get_tick();
        }
        s_run_base[i] = 0U;
        s_wait_base[i] = 0U;
    }
    s_run_base_total = 0U;
    s_wait_base_total = 0U;
    s_switches = 0U;
    s_preempts = 0U;
    s_slice_expire = 0U;
    hal_irq_enable();
}

/* ---- 自适应时间片 ---- */

void task_adaptive_slice_set(bool on)
{
    hal_irq_disable();
    s_adaptive_slice = on;
    hal_irq_enable();
}

bool task_adaptive_slice_get(void)
{
    return s_adaptive_slice;
}

uint32_t task_slice_len(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return 0U;
    }
    return t->slice_len;
}

/* 创建内部 idle 任务（静态栈，不计入普通任务计数 s_used）。
   已存在则复用槽位并重建首帧，支持多次 task_run（分阶段自检）。 */
static void create_idle(void)
{
    extern char __global_pointer$;
    int tid = s_idle_tid;
    if (tid < 0) {
        tid = alloc_slot();
        if (tid < 0) {
            return;
        }
        s_idle_tid = tid;
    }
    task_t *t = &s_tasks[tid];
    t->used = true;
    t->is_idle = true;
    t->entry = idle_entry;
    t->arg = NULL;
    t->base_prio = 0U;                          /* idle 最低优先级 */
    t->prio = 0U;
    t->cap = TASK_INVALID;
    t->owner = (uint32_t)smp_cpu_index();        /* 每核一个 idle，归属本核 */
    t->stack_base = s_idle_stack;
    t->weight = 1U;
    t->slice_ticks = 0U;
    t->slice_left = 0U;
    t->slice_tick = 0U;
    t->run_ticks = 0U;
    t->slice_len = 0U;
    t->wait_start = 0U;
    t->wait_ticks = 0U;
    t->boost_pending = false;

    uint64_t top = (uint64_t)s_idle_stack + STACK_BYTES;
    uint64_t *f = (uint64_t *)(top - TF_BYTES);
    for (size_t i = 0; i < TF_WORDS; i++) {
        f[i] = 0U;
    }
    f[TF_GP] = (uint64_t)&__global_pointer$;
    f[TF_MEPC] = (uint64_t)idle_entry;
    f[TF_MSTATUS] = MSTATUS_MPP_M | MSTATUS_MPIE_BIT;
    t->frame_sp = (uint64_t)f;
    uint64_t fl = tbl_lock();
    qd_put_at(t->owner, (size_t)tid, code_of(TASK_READY));   /* 状态码最后写：发布锚点 */
    tbl_unlock(fl);
}

void task_run(void)
{
    uint32_t me = smp_cpu_index();
    int first = TASK_INVALID;
    uint32_t qd = __atomic_load_n(&s_qd[me], __ATOMIC_ACQUIRE);
    uint32_t ready = code_of(TASK_READY);
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (((qd >> QD_SHIFT(i)) & QD_MASK) != ready) {
            continue;
        }
        if (slot_used(&s_tasks[i]) && !s_tasks[i].is_idle) {
            first = (int)i;
            break;
        }
    }
    if (first < 0) {
        return;
    }

    create_idle();
    if (s_idle_tid < 0) {
        return;
    }

    uint64_t fl = tbl_lock();
    qd_put_at(me, (size_t)first, code_of(TASK_RUNNING));
    tbl_unlock(fl);
    s_current = first;
    slice_load(&s_tasks[first], hal_get_tick());
    enter_first_task(s_idle_ctx, s_tasks[first].frame_sp);

    /* 全部普通任务退出、idle 经 exit_to_kernel 回到这里 */
    task_reclaim_pending();
}

task_state_t task_state_of(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return TASK_NEW;
    }
    uint32_t c = st_code((size_t)(t - s_tasks));
    return (c == 0U) ? TASK_EXITED : (task_state_t)(c - 1U);
}

int task_current(void)
{
    return s_current;
}

size_t task_count(void)
{
    return s_used;
}

bool task_is_clean(void)
{
    return s_used == 0U;
}
