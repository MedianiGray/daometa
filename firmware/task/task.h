/*
 * task.h —— 任务控制块（TCB）、trap frame 与抢占式调度器
 *
 * 任务的可恢复状态统一为保存在自身独立栈上的 trap frame：含 30 个通用
 * 寄存器（x0 无需保存）与 mepc、mstatus。定时器中断（抢占）与 ecall
 * （主动让出）都汇聚到同一调度逻辑，切换 sp 后经 mret 恢复目标任务。
 *
 * 机制与策略分离：本层提供 frame 切换与轮转原语，具体优先级算法可替换。
 */
#ifndef DAOMETA_TASK_H
#define DAOMETA_TASK_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

/* 任务状态机 */
typedef enum {
    TASK_NEW = 0,
    TASK_READY,        /* 就绪，可被调度 */
    TASK_RUNNING,      /* 运行中 */
    TASK_SUSPENDED,    /* 挂起，等待恢复 */
    TASK_SLEEPING,     /* 阻塞：延时等待，到期唤醒 */
    TASK_EXITED        /* 已退出，槽位待回收 */
} task_state_t;

/* 任务表容量：等待队列、锁归属表与各同步原语的环检测缓冲区都以此为上界 */
#define TASK_TABLE_SIZE 8U

typedef void (*task_entry_t)(void *arg);

/*
 * trap frame 布局（32 个 64 位字 = 256 字节，16 字节对齐）
 * 0..29 为通用寄存器，顺序与 _trap_entry 保存顺序一致；30=mepc、31=mstatus
 */
#define TF_RA        0U
#define TF_GP        1U
#define TF_TP        2U
#define TF_T0        3U
#define TF_T1        4U
#define TF_T2        5U
#define TF_S0        6U
#define TF_S1        7U
#define TF_A0        8U
#define TF_A1        9U
#define TF_A2       10U
#define TF_A3       11U
#define TF_A4       12U
#define TF_A5       13U
#define TF_A6       14U
#define TF_A7       15U
#define TF_S2       16U
#define TF_S3       17U
#define TF_S4       18U
#define TF_S5       19U
#define TF_S6       20U
#define TF_S7       21U
#define TF_S8       22U
#define TF_S9       23U
#define TF_S10      24U
#define TF_S11      25U
#define TF_T3       26U
#define TF_T4       27U
#define TF_T5       28U
#define TF_T6       29U
#define TF_MEPC     30U
#define TF_MSTATUS  31U
#define TF_WORDS    32U
#define TF_BYTES    (TF_WORDS * 8U)

void     task_init(void);

/* 创建任务：返回句柄，失败 -1。arg 入口参数，cap 携带能力句柄，无则 -1 */
int      task_create(task_entry_t entry, void *arg, uint32_t priority, int cap);

bool     task_suspend(int tid);    /* READY/RUNNING → SUSPENDED */
bool     task_resume(int tid);     /* SUSPENDED → READY */
bool     task_exit(int tid);       /* 外部回收非运行任务 */

/* 调度器 */
void     task_run(void);           /* 从内核上下文启动；全部普通任务退出后返回主流程 */
void     task_hart_init(void);     /* 从核调用：只复位本核 current/idle，不动任务表 */
void     task_ensure_idle(void);   /* 提前建好本核 idle，避免两核并发抢槽位 */
bool     task_set_owner(int tid, uint32_t hart);  /* 把任务挂到指定核，仅 NEW/READY 可搬 */
uint32_t task_owner_of(int tid);   /* 查询归属核，无效 tid 返回 0xFFFFFFFF */
void     task_yield(void);         /* 主动让出（ecall 触发统一调度） */
void     task_delay(uint32_t ticks);/* 阻塞延时若干系统 tick，到期自动唤醒 */
void     task_exit_current(void);  /* 当前任务退出并重新调度（不返回） */
void     task_reclaim_pending(void);

/* 由 trap 处理调用：当前 frame 指针传入，返回应恢复的目标 frame 指针 */
uint64_t task_schedule(uint64_t current_frame);
void     task_tick_wake(void);     /* 检查并唤醒到期的时间睡眠任务 */

/* 等待通道阻塞/唤醒（供同步原语使用，调用者在关中断临界区） */
void     task_wait_begin(uint64_t chan, uint32_t ticks); /* 登记等待，尚未让出 */
bool     task_wait_end(void);                            /* 让出并返回是否超时 */
void     task_block_on(uint64_t chan);
bool     task_block_on_timeout(uint64_t chan, uint32_t ticks);  /* true=超时返回 */
void     task_wake_channel(uint64_t chan);
bool     task_wake_channel_one(uint64_t chan);   /* 只唤醒最高优先级的一个 */

/*
 * 显式等待队列：按「生效优先级降序、同优先级先来后到」有序，节点存在任务表里
 * （一个任务同一时刻只会在一个通道上等待，所以复用 TCB 的一个链接字段即可，
 *  0.6 阶段没有通用堆，也不需要额外内存）。
 * 语义对齐 Zephyr：多等待者时「优先级最高且等得最久」者先得。
 */
typedef struct {
    int head;                 /* 队首任务槽位，-1 为空 */
    int tail;                 /* 队尾任务槽位，-1 为空 */
} task_waitq_t;

void task_waitq_init(task_waitq_t *q);
/* 登记等待并入队（承担 task_wait_begin 的职责：置 SLEEPING、记通道与到期 tick）。
   调用方须在关中断下先 push、再重算优先级、最后 task_wait_end 让出。 */
bool task_waitq_push(task_waitq_t *q, uint64_t chan, uint32_t ticks);
/* 摘队首并置 READY（已校验 used/SLEEPING/通道一致，残留节点自动丢弃）；返回任务槽位或 -1 */
int  task_waitq_pop(task_waitq_t *q, uint64_t chan);
/* 把指定任务从队列摘除（超时离开时用）；返回是否确实摘到 */
bool task_waitq_remove(task_waitq_t *q, int tid, uint64_t chan);
/* 全部出队并置 READY（广播用），返回唤醒数 */
uint32_t task_waitq_flush(task_waitq_t *q, uint64_t chan);
/* 只查看队首、不出队：返回存活节点槽位，无则 -1（读写锁据此判断队首类型再决定授予谁） */
int  task_waitq_peek(const task_waitq_t *q, uint64_t chan);
bool task_waitq_empty(const task_waitq_t *q);
uint32_t task_waitq_count(const task_waitq_t *q, uint64_t chan);
uint32_t task_waiter_count(uint64_t chan);

/*
 * 运行期死锁探测：从 tid 出发沿「本任务在等的通道 → 该通道的持有者」逐跳前进，
 * 若回到已走过的任务即成环（等待图里的回路）。返回环长，0 表示不在环上。
 * path 输出环上任务槽位（环起点在前），最多 cap 个；传 NULL 只查长度。
 */
size_t   task_deadlock_probe(int tid, int *path, size_t cap);

/* 优先级：数值越大优先级越高。锁归属 + 链式传播同时承载基础继承与天花板仿真 */
bool     task_lock_bind(uint64_t chan, int owner, uint32_t ceiling);
void     task_lock_unbind(uint64_t chan);
void     task_lock_release_all(int tid);
void     task_priority_propagate(int tid);   /* 按天花板/等待者重算并沿持有链传播 */
bool     task_set_priority(int tid, uint32_t prio);
uint32_t task_priority_of(int tid);

/*
 * 时间片（单位：系统 tick）
 *
 * 只作用于「同优先级之间」的轮转节奏，不参与跨优先级抢占：更高优先级任务
 * 一就绪立刻抢走 CPU，要等切片用尽才被顶掉的只有同级。
 *
 * 切片按「实际占用 CPU 的时间」扣减，不是按墙上时间：被抢占或阻塞离开时
 * 把记账时刻推到离开那一刻，回来再从那一刻起算，所以别人的运行时间不会被
 * 算到本任务头上。被更高优先级抢占时剩余额度保留（频繁插队不应让低优先级
 * 永远凑不满一片）；主动让出（task_yield / 阻塞等待）则清零，下次获得 CPU
 * 重新起算整片。
 *
 * slice_ticks == 0 表示沿用全局默认；默认默认值为 1（与旧行为一致：每 tick 轮转）。
 */
#define TASK_SLICE_MAX 64U
/*
 * 任务权重
 *
 * 权重是片长的乘数，不是优先级：它只决定同级之间谁多分一点 CPU，不改变
 * 谁先上 CPU。生效片长 = 配置片长 × 权重（仍受 TASK_SLICE_MAX 约束），所以
 * 「配 4 + 权 2」与「配 8 + 权 1」等效，但前者能被统一基准管理。
 *
 * 与另两套改片长的机制的次序：自适应按「配置片长」求同级均值再乘自身权重，
 * 因此权重不会被补差拉平；补贴在最终片长上取半，是乘法关系，不覆盖权重。
 */
#define TASK_WEIGHT_MAX 8U
bool     task_set_weight(int tid, uint32_t weight);  /* 1..TASK_WEIGHT_MAX，越界拒绝 */
uint32_t task_weight_of(int tid);                    /* 生效权重；无效句柄返回 0 */

bool     task_set_slice(int tid, uint32_t ticks);   /* 0=回默认；> TASK_SLICE_MAX 拒绝 */
uint32_t task_slice_of(int tid);                    /* 生效值（含默认回退） */
uint32_t task_slice_left(int tid);                  /* 当前剩余；未装载或已用尽为 0 */
void     task_slice_default_set(uint32_t ticks);    /* 0 按 1 处理；超上限按上限 */
uint32_t task_slice_default(void);

/* 调度统计：task_init 时清零，便于自检分段断言 */
uint64_t task_switch_count(void);          /* 真正发生上下文切换的次数 */
uint64_t task_preempt_count(void);         /* 被更高优先级就绪任务顶掉的次数 */
uint64_t task_slice_expire_count(void);    /* 切片用尽导致同级轮转的次数 */

/*
 * CPU 时间统计
 *
 * run_ticks 只累计「任务实际处于 RUNNING 并被 tick 记账」的时长：睡眠、阻塞、
 * 被抢占的时间都不计入，因此它量的是 CPU 时间而不是墙钟时间。idle 不参与
 * （它只在无普通任务可跑时占 CPU，计入会污染总量）。
 *
 * 采样窗口用「快照 + 增量」表达：snapshot 把当前累计存为基线，since 取相对
 * 基线的差值。重复 snapshot 即重新起算窗口，不需要额外的清零动作。
 */
uint64_t task_run_ticks(int tid);           /* 该任务累计 CPU tick；无效句柄为 0 */
uint64_t task_run_ticks_since(int tid);     /* 自最近一次快照以来的增量 */
uint64_t task_run_ticks_total(void);        /* 所有普通任务累计之和 */
uint64_t task_run_ticks_total_since(void);  /* 总量自最近一次快照以来的增量 */
void     task_stats_snapshot(void);         /* 把当前累计设为基线 */
void     task_stats_reset(void);            /* 清零全部累计与基线 */

/*
 * 阻塞时长统计
 *
 * wait_ticks 累计任务处于 SLEEPING 的时长（延时睡眠、等锁、等信号量、等条件变量
 * 都算），与 run_ticks 互补：一个量「在 CPU 上花了多久」，一个量「在等多久」。
 *
 * 记账方式是状态转变的扫描：每次调度时看一遍任务表，进入 SLEEPING 的记起点，
 * 离开 SLEEPING 的结账。这样不需要在每个阻塞入口与每个唤醒点各埋一处，代价是
 * 结账延迟最多一个 tick。
 *
 * task_is_io_bound 给一个粗判据：等的时间不短于跑的时间，就按 IO 型看待。
 */
uint64_t task_wait_ticks(int tid);          /* 累计阻塞 tick；无效句柄为 0 */
uint64_t task_wait_ticks_since(int tid);    /* 自最近一次快照以来的增量 */
uint64_t task_wait_ticks_total(void);       /* 所有普通任务累计之和 */
uint64_t task_wait_ticks_total_since(void); /* 总量自最近一次快照以来的增量 */
bool     task_is_io_bound(int tid);         /* 阻塞时长 >= CPU 时长且确实等过 */

/*
 * 自适应时间片（同级补差）
 *
 * 固定优先级下同级靠轮转分享 CPU，但片长固定时「片长 8 与片长 1」的两个任务
 * 会按 8:1 分走 CPU，配置一旦设歪就会长期垄断。开启补差后，每次装载新片时
 * 拿自己的累计 CPU 时间与同级平均比较：明显欠（≤ 平均一半）的片翻倍、明显
 * 超（≥ 平均两倍）的片减半，其余维持原片长。这是负反馈，不是重新分配优先级。
 *
 * 默认关闭：它改变的是「片有多长」，而不是「谁先跑」，开启前请确认同级任务
 * 确实存在 CPU 需求不均的情况，否则只会让行为更难解释。
 */
void     task_adaptive_slice_set(bool on);
bool     task_adaptive_slice_get(void);
uint32_t task_slice_len(int tid);           /* 本次装载的实际片长（含补差调整） */

/*
 * 唤醒补贴（wake-up boost）
 *
 * 交互型任务的典型形状是「睡很久、醒来干一点、马上又去等」。它不需要长片，
 * 需要的是醒来后尽快拿到 CPU。开启补贴后，任务每次脱离阻塞、下一次装载片长
 * 时只拿正常片长的一半，跑完这点时间就回去等；下一次醒来再给一次。
 *
 * 补贴不改变自适应的收敛语义：先由自适应算出正常片长，再在这一趟装载上取半，
 * 两者是叠加关系而不是竞争关系——自适应管「同级怎么分」，补贴管「刚醒的先跑」。
 *
 * 默认关闭：它缩短的是片长，如果任务其实不阻塞也不会触发，但一旦触发就会让
 * 片长序列变成 4/8/4/8 这种交替，排查调度问题时必须先知道它在开。
 */
typedef enum {
    TASK_BOOST_OFF = 0,      /* 关闭 */
    TASK_BOOST_ALWAYS = 1,   /* 只要醒来就给 */
    TASK_BOOST_AUTO = 2      /* 只在「确实在等、且同级有竞争」时给 */
} task_boost_mode_t;

/*
 * 自动档的判据（两版合成一条策略）
 *
 * 1.13.0 能判「这个任务主要在等」，1.14.0 能给「醒来首片减半」，但中间缺一个
 * 决断：谁该被补贴。自动档把两条接起来——**任务被判为 IO 型（等不短于跑）
 * 且同级存在竞争者**，才在醒来首片减半。
 *
 * 为什么要加「同级有竞争」这道门：单任务场景下没人跟它抢 CPU，减半只是让它
 * 多切一次片、多一次上下文切换，纯属噪声。补贴的价值只在有人排队时才成立。
 */
void     task_boost_mode_set(task_boost_mode_t mode);
task_boost_mode_t task_boost_mode_get(void);
void     task_wait_boost_set(bool on);      /* 兼容写法：true=ALWAYS，false=OFF */
bool     task_wait_boost_get(void);         /* 任一非关档开启即为真 */
uint64_t task_wait_boost_count(void);       /* 补贴实际生效的次数 */

/* 把本核多余的就绪任务搬到另一核（只搬 READY），返回搬迁个数。
   1.21.0 起判据看「个数 + 权重和」两笔账，不再只看个数。 */
int      task_balance(void);

/* 就绪集合的对外观测：个数与权重和（都按核，来源是就绪位图） */
uint32_t task_ready_count(uint32_t hart);
uint32_t task_ready_weight(uint32_t hart);

/* 跨核移交：请求把 target 核上某个 RUNNING/READY 任务接过来。
   对方面在最近一次 trap 边界自愿交出（frame 已存好），交接一次持锁完成。
   返回 false 表示参数不成立（tid 无效/idle/不在 target 核/不在可搬状态）。 */
bool     task_migrate_request(int tid, uint32_t target);
uint32_t task_mig_done_count(void);         /* 成功移交的次数（自检用） */

/* 就绪位图与 TCB 的一致性审计：返回不一致条目数，0 为干净。
   只在静止时刻（无任务在跑）调用——动态窗口里 state 与位非原子更新。 */
uint32_t task_rq_audit(void);

/* 任务表锁的观测面（自检用）：overlap>0 说明两核同时进过临界区 */
void     task_tbl_slow_set(bool on);        /* 拉长临界区，把重叠从偶发变必然 */
uint32_t task_tbl_overlap(void);
bool     task_tbl_hold(uint64_t us);        /* 在表锁里停 us 微秒（自检用） */
bool     task_tbl_probe(void);              /* 试拿表锁：true=被挡住（锁生效） */
void     task_tbl_overlap_reset(void);

task_state_t task_state_of(int tid);
int      task_current(void);
size_t   task_count(void);
bool     task_is_clean(void);

#endif /* DAOMETA_TASK_H */
