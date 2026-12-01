/*
 * task.h —— 任务控制块（TCB）、可切换上下文与协作式调度器
 *
 * 任务拥有独立内核栈（pmm 分配的 4 KiB 页帧）与保存的寄存器上下文，
 * 经 task_yield / 调度器在多个执行流之间切换；机制与策略分离，本层只
 * 提供上下文切换与轮转原语，具体优先级/时间片策略由上层决定。
 *
 * 演进位：抢占式（定时器中断驱动）上下文切换、阻塞等待语义待后续强化。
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
    TASK_EXITED        /* 已退出，槽位待回收 */
} task_state_t;

typedef void (*task_entry_t)(void *arg);

/* 保存的上下文布局：ra、s0–s11、sp，共 14 个 64 位字 */
#define CTX_RA       0U
#define CTX_S0       1U
#define CTX_S1       2U
#define CTX_S2       3U
#define CTX_S3       4U
#define CTX_S4       5U
#define CTX_S5       6U
#define CTX_S6       7U
#define CTX_S7       8U
#define CTX_S8       9U
#define CTX_S9      10U
#define CTX_S10     11U
#define CTX_S11     12U
#define CTX_SP      13U
#define CTX_WORDS   14U

void     task_init(void);

/* 创建任务：返回任务句柄，失败返回 -1。arg 为入口参数，cap 为携带能力句柄，无则传 -1 */
int      task_create(task_entry_t entry, void *arg, uint32_t priority, int cap);

bool     task_suspend(int tid);    /* READY/RUNNING → SUSPENDED */
bool     task_resume(int tid);     /* SUSPENDED → READY */
bool     task_exit(int tid);       /* 外部回收非运行任务：释放栈并回到 EXITED */

/* 调度器原语 */
void     task_yield(void);                 /* 当前任务主动让出，轮转选择下一个就绪任务 */
void     task_scheduler_start(void);       /* 从内核空闲上下文启动，全部任务退出后返回 */
void     task_exit_current(void);          /* 当前任务退出并立即重新调度（不返回） */
void     task_reclaim_pending(void);       /* 回收已退出任务遗留的栈页 */

task_state_t task_state_of(int tid);
int      task_current(void);         /* 当前运行任务句柄，空闲上下文为 -1 */
size_t   task_count(void);          /* 未退出任务数 */
bool     task_is_clean(void);       /* 是否全部回收、回到初始状态 */

#endif /* DAOMETA_TASK_H */
