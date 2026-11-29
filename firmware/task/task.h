/*
 * task.h —— 任务控制块（TCB）与调度骨架
 * 阶段 0 元内核层：描述可调度执行体的身份、状态、优先级与携带能力。
 *
 * 阶段 0 裁剪说明：
 * - 当前实现任务控制块与状态机、就绪队列管理；独立栈切换与抢占式上下文切换
 *   待后续调度内核强化（保留栈指针与优先级字段作为演进位）。
 * - 调度策略（按优先级/时间片选取下一个任务）由上层策略决定，本层只提供原语。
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
    TASK_RUNNING,      /* 运行中（阶段 0 预留） */
    TASK_SUSPENDED,    /* 挂起，等待恢复 */
    TASK_EXITED        /* 已退出，槽位待回收 */
} task_state_t;

typedef void (*task_entry_t)(void *arg);

void     task_init(void);

/* 创建任务，返回任务句柄；失败返回 -1。cap 为携带的能力令牌句柄，无则传 CAP_INVALID 等价的 -1 */
int      task_create(task_entry_t entry, uint32_t priority, int cap);

bool     task_suspend(int tid);    /* READY/RUNNING → SUSPENDED */
bool     task_resume(int tid);     /* SUSPENDED → READY */
bool     task_exit(int tid);       /* 任意状态 → EXITED 并回收槽位 */

task_state_t task_state_of(int tid);
size_t   task_count(void);         /* 未退出任务数 */
bool     task_is_clean(void);      /* 是否全部回收、回到初始状态 */

#endif /* DAOMETA_TASK_H */
