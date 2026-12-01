/*
 * task.c —— 任务控制块、独立栈与协作式调度器实现
 */
#include "task.h"
#include "hal.h"
#include "pmm.h"

#define TASK_TABLE_SIZE   8U
#define TASK_INVALID      (-1)
#define STACK_BYTES       4096U          /* 每个任务一个 4 KiB 页帧作为栈 */

typedef struct {
    bool          used;
    task_entry_t  entry;
    void         *arg;
    uint32_t      priority;
    int           cap;
    task_state_t  state;
    uint64_t      ctx[CTX_WORDS];
    void         *stack_base;            /* pmm 页帧，NULL 表示未持有/已回收 */
} task_t;

static task_t   s_tasks[TASK_TABLE_SIZE];
static size_t   s_used;
static int      s_current = TASK_INVALID;   /* 当前运行任务，-1 为内核空闲上下文 */
static int      s_reclaim = TASK_INVALID;   /* 待回收栈页的已退出槽位 */
static uint64_t s_idle_ctx[CTX_WORDS];      /* 内核空闲上下文（启动调度器时的栈） */

extern void ctx_switch(uint64_t *from, uint64_t *to);
extern void task_trampoline(void);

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

/* 从当前任务之后环形扫描下一个就绪任务，实现轮转 */
static int pick_ready(void)
{
    size_t start = (s_current >= 0) ? (size_t)s_current : (TASK_TABLE_SIZE - 1U);
    for (size_t k = 1U; k <= TASK_TABLE_SIZE; k++) {
        size_t idx = (start + k) % TASK_TABLE_SIZE;
        if (s_tasks[idx].used && s_tasks[idx].state == TASK_READY) {
            return (int)idx;
        }
    }
    return TASK_INVALID;
}

void task_init(void)
{
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        s_tasks[i].used = false;
        s_tasks[i].entry = NULL;
        s_tasks[i].arg = NULL;
        s_tasks[i].priority = 0U;
        s_tasks[i].cap = TASK_INVALID;
        s_tasks[i].state = TASK_NEW;
        s_tasks[i].stack_base = NULL;
        for (size_t r = 0; r < CTX_WORDS; r++) {
            s_tasks[i].ctx[r] = 0U;
        }
    }
    s_used = 0U;
    s_current = TASK_INVALID;
    s_reclaim = TASK_INVALID;
    for (size_t r = 0; r < CTX_WORDS; r++) {
        s_idle_ctx[r] = 0U;
    }
}

int task_create(task_entry_t entry, void *arg, uint32_t priority, int cap)
{
    if (entry == NULL) {
        return TASK_INVALID;
    }
    void *stack = pmm_alloc_page();
    if (stack == NULL) {
        return TASK_INVALID;
    }
    int tid = alloc_slot();
    if (tid == TASK_INVALID) {
        pmm_free_page(stack);
        return TASK_INVALID;
    }

    task_t *t = &s_tasks[tid];
    t->used = true;
    t->entry = entry;
    t->arg = arg;
    t->priority = priority;
    t->cap = cap;
    t->state = TASK_READY;
    t->stack_base = stack;

    for (size_t r = 0; r < CTX_WORDS; r++) {
        t->ctx[r] = 0U;
    }
    /* 首次切换：经 trampoline 进入 entry；s0=entry、s1=arg、sp=栈顶 */
    t->ctx[CTX_RA] = (uint64_t)task_trampoline;
    t->ctx[CTX_S0] = (uint64_t)entry;
    t->ctx[CTX_S1] = (uint64_t)arg;
    t->ctx[CTX_SP] = (uint64_t)stack + STACK_BYTES;

    s_used++;
    return tid;
}

bool task_suspend(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return false;
    }
    if (t->state != TASK_READY && t->state != TASK_RUNNING) {
        return false;
    }
    t->state = TASK_SUSPENDED;
    return true;
}

bool task_resume(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return false;
    }
    if (t->state != TASK_SUSPENDED) {
        return false;
    }
    t->state = TASK_READY;
    return true;
}

bool task_exit(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return false;                         /* 幂等 */
    }
    if (tid == s_current) {
        return false;                         /* 运行中任务须走 task_exit_current */
    }
    if (t->stack_base != NULL) {
        pmm_free_page(t->stack_base);
        t->stack_base = NULL;
    }
    t->state = TASK_EXITED;
    t->used = false;
    s_used--;
    return true;
}

void task_reclaim_pending(void)
{
    if (s_reclaim < 0) {
        return;
    }
    int tid = s_reclaim;
    s_reclaim = TASK_INVALID;
    if (s_tasks[tid].stack_base != NULL) {
        pmm_free_page(s_tasks[tid].stack_base);
        s_tasks[tid].stack_base = NULL;
    }
}

void task_yield(void)
{
    hal_irq_disable();

    int prev = s_current;
    int next = pick_ready();
    if (next < 0 || next == prev) {
        hal_irq_enable();
        return;
    }

    if (prev >= 0) {
        s_tasks[prev].state = TASK_READY;
    }
    s_tasks[next].state = TASK_RUNNING;
    s_current = next;

    uint64_t *from = (prev >= 0) ? s_tasks[prev].ctx : s_idle_ctx;
    ctx_switch(from, s_tasks[next].ctx);

    /* 当本任务再次被切回时继续：先回收遗留栈，再恢复中断 */
    task_reclaim_pending();
    hal_irq_enable();
}

void task_exit_current(void)
{
    hal_irq_disable();

    int prev = s_current;
    if (prev < 0) {
        hal_irq_enable();
        return;
    }

    s_tasks[prev].state = TASK_EXITED;
    s_tasks[prev].used = false;
    s_used--;
    s_reclaim = prev;                         /* 栈页交由下一个上下文回收 */

    int next = pick_ready();
    if (next < 0) {
        s_current = TASK_INVALID;
        ctx_switch(s_tasks[prev].ctx, s_idle_ctx);
        /* 切回内核空闲上下文：scheduler_start 的切换点继续 */
        task_reclaim_pending();
        hal_irq_enable();
        return;
    }

    s_tasks[next].state = TASK_RUNNING;
    s_current = next;
    ctx_switch(s_tasks[prev].ctx, s_tasks[next].ctx);
    /* 已退出任务不会再被切回，此处不可达 */
}

void task_scheduler_start(void)
{
    hal_irq_disable();

    int next = TASK_INVALID;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        if (s_tasks[i].used && s_tasks[i].state == TASK_READY) {
            next = (int)i;
            break;
        }
    }
    if (next < 0) {
        hal_irq_enable();
        return;
    }

    s_current = next;
    s_tasks[next].state = TASK_RUNNING;
    ctx_switch(s_idle_ctx, s_tasks[next].ctx);

    /* 全部任务退出、切回空闲上下文后回到这里 */
    task_reclaim_pending();
    hal_irq_enable();
}

task_state_t task_state_of(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return TASK_NEW;
    }
    return t->state;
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
