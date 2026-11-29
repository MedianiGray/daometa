/*
 * task.c —— 任务控制块与状态机实现
 */
#include "task.h"

#define TASK_TABLE_SIZE   8U
#define TASK_INVALID      (-1)

typedef struct {
    bool          used;
    task_entry_t  entry;
    uint32_t      priority;
    int           cap;
    task_state_t  state;
} task_t;

static task_t s_tasks[TASK_TABLE_SIZE];
static size_t s_used;

static bool lookup(int tid, task_t **out)
{
    if (tid < 0 || (size_t)tid >= TASK_TABLE_SIZE) {
        return false;
    }
    if (!s_tasks[tid].used) {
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

void task_init(void)
{
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        s_tasks[i].used = false;
        s_tasks[i].entry = NULL;
        s_tasks[i].priority = 0U;
        s_tasks[i].cap = TASK_INVALID;
        s_tasks[i].state = TASK_NEW;
    }
    s_used = 0U;
}

int task_create(task_entry_t entry, uint32_t priority, int cap)
{
    if (entry == NULL) {
        return TASK_INVALID;
    }
    int tid = alloc_slot();
    if (tid == TASK_INVALID) {
        return TASK_INVALID;
    }

    s_tasks[tid].entry    = entry;
    s_tasks[tid].priority = priority;
    s_tasks[tid].cap      = cap;
    s_tasks[tid].state    = TASK_READY;
    s_tasks[tid].used     = true;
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
        return false;                     /* 幂等 */
    }
    t->state = TASK_EXITED;
    t->used = false;
    s_used--;
    return true;
}

task_state_t task_state_of(int tid)
{
    task_t *t;
    if (!lookup(tid, &t)) {
        return TASK_NEW;
    }
    return t->state;
}

size_t task_count(void)
{
    return s_used;
}

bool task_is_clean(void)
{
    return s_used == 0U;
}
