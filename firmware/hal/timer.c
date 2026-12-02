/*
 * timer.c —— CLINT 定时器、M 模式异常处理与抢占调度入口
 */
#include "hal.h"
#include "task.h"
#include "smp.h"

#define MTIME       (*(volatile uint64_t *)CLINT_MTIME)

/*
 * mtimecmp 在 CLINT 里是「按核排布」的：基址 0x4000 + hart*8，每个核一份。
 * 只写 0x4000 等于只给 0 号核上了闹钟——从核永远收不到 tick，
 * 它的 task_delay 也就永远醒不过来。这一步是「从核参与调度」的硬门槛。
 */
static inline volatile uint64_t *mtimecmp_of(uint32_t hart)
{
    return (volatile uint64_t *)(CLINT_MTIMECMP + (uint64_t)hart * 8U);
}
#define MTIMECMP    (*mtimecmp_of(smp_cpu_index()))
#define MTIMECMP_LO (*(volatile uint32_t *)mtimecmp_of(smp_cpu_index()))
#define MTIMECMP_HI (*(volatile uint32_t *)((volatile uint32_t *)mtimecmp_of(smp_cpu_index()) + 1))

/* CSR 编号 */
#define CSR_MSTATUS  0x300
#define CSR_MIE      0x304
#define CSR_MTVEC    0x305
#define CSR_MEPC     0x341
#define CSR_MCAUSE   0x342
#define CSR_MIP      0x344

#define MSTATUS_MIE  (1UL << 3)
#define MIE_MTIE     (1UL << 7)
#define MIE_MSIE     (1UL << 3)      /* 软中断（IPI）使能 */
#define MCAUSE_IRQ   (1UL << 63)
#define IRQ_M_TIMER  7
#define IRQ_M_SOFTWARE 3
#define MCAUSE_M_ECALL 11

extern void _trap_entry(void);

/* tick 计数器必须每核一份：两核都往同一个变量上累加，时间就是双倍速，
   task_delay(N) 会变成「睡 N/2」。各核时间轴独立但同频、同起点。 */
static volatile uint64_t s_ticks[SMP_MAX_HARTS];
#define s_tick (s_ticks[smp_cpu_index()])

static volatile uint64_t s_interval;      /* 主核设定，从核只读 */
static bool s_active;

static inline uint64_t csr_read(int csr)
{
    uint64_t v;
    __asm__ volatile("csrr %0, %1" : "=r"(v) : "i"(csr));
    return v;
}

static inline void csr_write(int csr, uint64_t v)
{
    __asm__ volatile("csrw %0, %1" : : "i"(csr), "r"(v));
}

static inline void csr_set(int csr, uint64_t mask)
{
    __asm__ volatile("csrrs zero, %0, %1" : : "i"(csr), "r"(mask));
}

static inline void csr_clear(int csr, uint64_t mask)
{
    __asm__ volatile("csrrc zero, %0, %1" : : "i"(csr), "r"(mask));
}

void hal_timer_init(uint32_t interval_ms)
{
    s_interval = (uint64_t)interval_ms * CLINT_TIMEBASE_HZ / 1000U;
    s_tick = 0;
    s_active = true;

    /* 按规范顺序写 mtimecmp，避免写入瞬间产生虚假中断 */
    MTIMECMP_LO = 0xFFFFFFFFU;
    MTIMECMP_HI = (uint32_t)((MTIME + s_interval) >> 32);
    MTIMECMP_LO = (uint32_t)(MTIME + s_interval);

    csr_write(CSR_MTVEC, (uint64_t)_trap_entry);
    csr_set(CSR_MIE, MIE_MTIE | MIE_MSIE);
    csr_set(CSR_MSTATUS, MSTATUS_MIE);
}

/*
 * 从核挂上定时器：配本核 mtimecmp、把 mtvec 换成真正的 trap 入口、开 MTIE 与 MIE。
 * start.S 给从核装的是 _smp_trap_park（什么都不做的死循环），只适合「还没参与」
 * 的阶段；一旦要跑任务，必须换成 _trap_entry，否则 tick 中断落进死循环。
 */
void hal_timer_attach(void)
{
    s_active = true;
    if (s_interval == 0U) {
        s_interval = 100U * CLINT_TIMEBASE_HZ / 1000U;   /* 兜底：主核没设就按 100ms */
    }
    MTIMECMP_LO = 0xFFFFFFFFU;
    MTIMECMP_HI = (uint32_t)((MTIME + s_interval) >> 32);
    MTIMECMP_LO = (uint32_t)(MTIME + s_interval);

    csr_write(CSR_MTVEC, (uint64_t)_trap_entry);
    csr_set(CSR_MIE, MIE_MTIE | MIE_MSIE);
    csr_set(CSR_MSTATUS, MSTATUS_MIE);
}

void hal_timer_deinit(void)
{
    csr_clear(CSR_MIE, MIE_MTIE);
    MTIMECMP = 0xFFFFFFFFFFFFFFFFULL;   /* 空模式：定时器不再触发 */
    s_active = false;
}

uint64_t hal_get_tick(void)
{
    return s_tick;
}

uint64_t hal_get_mtime(void)
{
    return MTIME;
}

void hal_delay_ms(uint32_t ms)
{
    uint64_t target = MTIME + (uint64_t)ms * CLINT_TIMEBASE_HZ / 1000U;
    while (MTIME < target) { }
}

/*
 * 中断开关保持最简：不维护全局嵌套计数。
 * 原因在于中断状态是「每任务」的——切换后目标任务的 mstatus 来自它自己的
 * trap frame；而嵌套计数是内核全局变量，任务一换就对不上账，会出现
 * 「计数永不归零、中断永久关断」的死锁。需要嵌套的地方改为在同步层提供
 * 「假定已关中断」的核函数（见 sync.c），由最外层原语统一开关一次。
 */
void hal_irq_enable(void)
{
    csr_set(CSR_MSTATUS, MSTATUS_MIE);
}

void hal_irq_disable(void)
{
    csr_clear(CSR_MSTATUS, MSTATUS_MIE);
}

/* 返回应恢复的目标 frame 指针；frame 布局见 task.h */
uint64_t trap_handler(uint64_t frame_sp)
{
    uint64_t cause = csr_read(CSR_MCAUSE);
    uint64_t *f = (uint64_t *)frame_sp;

    /*
     * 软中断（IPI）：别人叫我「去看看自己的就绪集」。
     * msip 必须由本核写 0 清掉——mip 只读，清不掉；不清就会一直挂着中断风暴。
     * 这里不涨 s_tick：tick 的语义是「时间过去了」，IPI 不是时间。
     */
    if ((cause & MCAUSE_IRQ) && ((cause & ~MCAUSE_IRQ) == IRQ_M_SOFTWARE)) {
        smp_ipi_clear();
        task_tick_wake();
        return task_schedule(frame_sp);
    }

    if ((cause & MCAUSE_IRQ) && ((cause & ~MCAUSE_IRQ) == IRQ_M_TIMER)) {
        MTIMECMP = MTIME + s_interval;
        s_tick++;
        return task_schedule(frame_sp);          /* 时间片到，抢占调度 */
    }

    if (cause == MCAUSE_M_ECALL) {
        f[TF_MEPC] += 4U;                        /* 跳过 ecall：改 frame 而非 CSR */
        return task_schedule(frame_sp);          /* 主动让出 */
    }

    /* 非预期异常：记录现场，在 frame 上跳过出错指令，避免死循环 */
    hal_uart_puts("\n[HAL] unexpected trap, cause=");
    hal_hex(cause);
    hal_uart_puts(" mepc=");
    hal_hex(f[TF_MEPC]);
    hal_uart_putc('\n');
    f[TF_MEPC] += 4U;
    return frame_sp;
}
