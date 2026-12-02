/*
 * smp.c —— 双核地基：hart 识别、从核挂起、跨核自旋锁
 *
 * 放行暗号 s_smp_ready 必须放在 .data：它若落在 BSS，主核清 BSS 会把它清零，
 * 而从核又靠它判断「BSS 是否已清完」，等于用要保护的东西去保护自己。
 * 放在 .data 且带非零初值，ELF 加载时就落地为 0xDEAD，语义是「还没就绪」。
 */
#include "smp.h"
#include "hal.h"
#include "task.h"

static uint32_t s_hart_id;
static volatile uint32_t s_secondary_started;
static volatile uint32_t s_secondary_online;
static smp_job_t s_job;
static volatile uint32_t s_dispatch_go;
static volatile uint32_t s_dispatch_done;


/* 放行暗号：非零初值 → 进 .data 而非 .bss */
volatile uint32_t s_smp_ready __attribute__((section(".data"))) = SMP_IDLE_MAGIC;

static inline uint64_t read_mhartid(void)
{
    uint64_t v;
    __asm__ volatile("csrr %0, mhartid" : "=r"(v));
    return v;
}

static inline void fence_rw(void)
{
    __asm__ volatile("fence rw, rw" ::: "memory");
}

/* ---------- 自旋锁 ---------- */

void smp_spin_init(smp_spin_t *l)
{
    l->locked = 0U;
    fence_rw();
}

void smp_spin_lock(smp_spin_t *l)
{
    /* 先拿后判：amoswap 一次原子交换拿到锁再检查旧值是否为空 */
    while (__atomic_exchange_n(&l->locked, 1U, __ATOMIC_ACQUIRE) != 0U) {
        while (__atomic_load_n(&l->locked, __ATOMIC_RELAXED) != 0U) {
            __asm__ volatile("nop");        /* 持锁方在别的核上跑，本核只读不抢总线写 */
        }
    }
}

bool smp_spin_trylock(smp_spin_t *l)
{
    return __atomic_exchange_n(&l->locked, 1U, __ATOMIC_ACQUIRE) == 0U;
}

void smp_spin_unlock(smp_spin_t *l)
{
    __atomic_store_n(&l->locked, 0U, __ATOMIC_RELEASE);
}

/* ---------- hart 状态 ---------- */

uint32_t smp_hart_id(void)
{
    return s_hart_id;
}

uint32_t smp_cpu_index(void)
{
    uint64_t id = read_mhartid();
    return (id < (uint64_t)SMP_MAX_HARTS) ? (uint32_t)id : 0U;
}

void smp_ipi_send(uint32_t hart)
{
    if (hart >= SMP_MAX_HARTS) {
        return;
    }
    /*
     * 顺序不能反：先把「谁该跑」的状态写进内存，再叫对方来看。
     * fence 放在写 msip 之前——若对方被叫醒时还看不到状态，它会白醒一次
     * 然后接着睡，而这边以为已经叫过了。
     */
    __asm__ volatile("fence rw, rw" ::: "memory");
    *(volatile uint32_t *)CLINT_MSIP(hart) = 1U;
}

void smp_ipi_clear(void)
{
    *(volatile uint32_t *)CLINT_MSIP(smp_cpu_index()) = 0U;
}

void smp_dispatch_go(void)
{
    __atomic_store_n(&s_dispatch_go, 1U, __ATOMIC_RELEASE);
}

bool smp_dispatch_done(void)
{
    return __atomic_load_n(&s_dispatch_done, __ATOMIC_ACQUIRE) != 0U;
}

bool smp_wait_dispatch(uint64_t ticks)
{
    uint64_t start = hal_get_tick();
    while (!smp_dispatch_done()) {
        if (hal_get_tick() - start >= ticks) {
            return false;
        }
    }
    return true;
}

uint32_t smp_secondary_started(void)
{
    return __atomic_load_n(&s_secondary_started, __ATOMIC_ACQUIRE);
}

uint32_t smp_secondary_online(void)
{
    return __atomic_load_n(&s_secondary_online, __ATOMIC_ACQUIRE);
}

bool smp_wait_secondary(uint64_t ticks)
{
    uint64_t t0 = hal_get_tick();
    while (smp_secondary_online() == 0U) {
        if ((hal_get_tick() - t0) >= ticks) {
            return false;
        }
        __asm__ volatile("nop");
    }
    return true;
}

void smp_boot(void)
{
    s_hart_id = (uint32_t)read_mhartid();
    __atomic_store_n(&s_smp_ready, SMP_READY_MAGIC, __ATOMIC_RELEASE);
}

/* ---------- 共享作业块 ---------- */

smp_job_t *smp_job(void)
{
    return &s_job;
}

void smp_job_reset(uint32_t rounds)
{
    smp_spin_init(&s_job.lock);
    s_job.counter = 0U;
    s_job.inside = 0U;
    s_job.overlap = 0U;
    s_job.rounds = rounds;
    s_job.kicked = 0U;
    s_job.done_primary = 0U;
    s_job.done_secondary = 0U;
    fence_rw();
}

void smp_job_run_side(uint32_t side)
{
    uint32_t rounds = s_job.rounds;
    for (uint32_t i = 0; i < rounds; i++) {
        smp_spin_lock(&s_job.lock);
        if (__atomic_add_fetch(&s_job.inside, 1U, __ATOMIC_RELAXED) != 1U) {
            __atomic_add_fetch(&s_job.overlap, 1U, __ATOMIC_RELAXED);
        }
        __atomic_add_fetch(&s_job.counter, 1U, __ATOMIC_RELAXED);
        __atomic_sub_fetch(&s_job.inside, 1U, __ATOMIC_RELAXED);
        smp_spin_unlock(&s_job.lock);
        /* 故意离开一会儿，把抢锁的窗口留给对手，避免一边长期垄断 */
        for (volatile uint32_t k = 0U; k < 8U; k++) {
            __asm__ volatile("nop");
        }
    }
    if (side == 0U) {
        __atomic_store_n(&s_job.done_primary, 1U, __ATOMIC_RELEASE);
    } else {
        __atomic_store_n(&s_job.done_secondary, 1U, __ATOMIC_RELEASE);
    }
}

void smp_job_kick(void)
{
    fence_rw();
    __atomic_store_n(&s_job.kicked, 1U, __ATOMIC_RELEASE);
}

/* ---------- 从核入口 ---------- */

void smp_secondary_main(uint32_t hartid)
{
    /* 先只读不写：此刻主核可能还在清 BSS，写任何 BSS 变量都会被清掉 */
    while (__atomic_load_n(&s_smp_ready, __ATOMIC_ACQUIRE) != SMP_READY_MAGIC) {
        __asm__ volatile("nop");
    }
    fence_rw();                             /* 确保看到主核清零后的全局面貌 */

    s_hart_id = hartid;
    __atomic_store_n(&s_secondary_started, 1U, __ATOMIC_RELEASE);
    __atomic_store_n(&s_secondary_online, 1U, __ATOMIC_RELEASE);

    /* 等主核放行，只跑这一件事 */
    while (__atomic_load_n(&s_job.kicked, __ATOMIC_ACQUIRE) == 0U) {
        __asm__ volatile("nop");
    }
    fence_rw();
    smp_job_run_side(1U);

    /*
     * 第二次放行：这次才是「参与调度」。
     * 必须等主核把 owner=1 的任务建完再进来——任务表是全局单份且没有锁，
     * 两核同时 alloc_slot / pmm_alloc_page 会撞同一槽位、同一页。
     * 从核自己要做三件事：复位本核 current/idle、起本核定时器、进调度循环。
     */
    while (__atomic_load_n(&s_dispatch_go, __ATOMIC_ACQUIRE) == 0U) {
        __asm__ volatile("nop");
    }
    fence_rw();

    task_hart_init();
    hal_timer_attach();                     /* 本核 mtimecmp + trap 入口 + 开中断 */
    __atomic_store_n(&s_dispatch_done, 1U, __ATOMIC_RELEASE);

    /*
     * 从核此后常驻调度：有活就跑到没活，没活就 wfi 等下一次中断。
     * 「等下一次中断」有两个来源——自己的 tick（100 ms 一次）和别的核发来的 IPI。
     * 这也是跨核唤醒能成立的结构前提：从核必须随时能被叫醒、且叫醒后会重新看任务表。
     */
    for (;;) {
        task_run();
        __asm__ volatile("wfi");
    }
}
