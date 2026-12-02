#ifndef SMP_H
#define SMP_H

#include <stdint.h>
#include <stdbool.h>

/*
 * SMP 地基（双核最小版）
 *
 * 本模块只做三件事：识别 hart、让 1 号核进入 C 世界并挂住、提供跨核自旋锁。
 * 1 号核不参与任务调度——它只跑一次跨核互斥自检，然后停在自己的 wfi 里。
 * 任务表、就绪队列、per-hart 的 current 都是后续版本的事，这一版先把
 * 「多 hart 能同时活着」「原子锁真能互斥」两个前提立住。
 */

#define SMP_MAX_HARTS    2U
#define SMP_READY_MAGIC  0xC0DEu   /* 主核放行暗号：BSS 清零且初始化就绪 */
#define SMP_IDLE_MAGIC   0xDEADu

typedef struct {
    volatile uint32_t locked;
} smp_spin_t;

void     smp_spin_init(smp_spin_t *l);
void     smp_spin_lock(smp_spin_t *l);
bool     smp_spin_trylock(smp_spin_t *l);
void     smp_spin_unlock(smp_spin_t *l);

uint32_t smp_hart_id(void);
/* 本核索引：直接读 mhartid 并钳制到 [0, SMP_MAX_HARTS)，不用全局缓存
   （全局缓存会被从核写坏，主核读到的就不是自己的号了） */
uint32_t smp_cpu_index(void);

/* 第二次放行：主核准备好 owner=1 的任务后置位，从核据此进入调度循环 */
/* 核间中断（IPI）：写目标核的 msip 触发一次软中断 */
void     smp_ipi_send(uint32_t hart);
void     smp_ipi_clear(void);               /* 清本核 msip（软中断入口第一件事） */

void     smp_dispatch_go(void);
bool     smp_dispatch_done(void);
bool     smp_wait_dispatch(uint64_t ticks);   /* 主核等从核跑完，超时返回 false */              /* 当前 hart 的 mhartid */
uint32_t smp_secondary_started(void);    /* 1 号核已进入 C 世界（可能是脏标记） */
uint32_t smp_secondary_online(void);     /* 1 号核已通过放行门（BSS 干净之后） */
bool     smp_wait_secondary(uint64_t ticks);   /* 主核等 1 号核上线，按 tick 超时 */

void smp_boot(void);                     /* 主核调用：放行 1 号核 */
void smp_secondary_main(uint32_t hartid);/* 从核入口，由 start.S 调用 */

/* 跨核互斥自检的共享作业块 */
typedef struct {
    smp_spin_t      lock;
    volatile uint64_t counter;      /* 两边各进临界区一次加一 */
    volatile uint32_t inside;       /* 当前临界区内的人数，互斥成立时恒 <= 1 */
    volatile uint32_t overlap;      /* 检出并发进入的次数 */
    volatile uint32_t rounds;       /* 每边轮次 */
    volatile uint32_t kicked;       /* 主核放从核进场 */
    volatile uint32_t done_primary;
    volatile uint32_t done_secondary;
} smp_job_t;

smp_job_t *smp_job(void);
void       smp_job_reset(uint32_t rounds);
void       smp_job_run_side(uint32_t side);   /* 0=主核 1=从核 */
void       smp_job_kick(void);                /* 主核放行从核并等它跑完 */

#endif
