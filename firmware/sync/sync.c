/*
 * sync.c —— 互斥锁与计数信号量实现
 */
#include "sync.h"
#include "hal.h"
#include "task.h"

#define NO_OWNER (-1)

void mutex_init(mutex_t *m)
{
    m->locked = false;
    m->owner = NO_OWNER;
}

void mutex_lock(mutex_t *m)
{
    hal_irq_disable();
    int cur = task_current();
    while (m->locked) {
        /* 优先级继承：阻塞前把持有者提升到等待者的优先级，避免无界优先级反转 */
        task_priority_boost(m->owner, task_priority_of(cur));
        /* 已被持有：在锁自身地址上阻塞，释放后被唤醒，while 复检 */
        task_block_on((uint64_t)(uintptr_t)m);
    }
    m->locked = true;
    m->owner = cur;
    hal_irq_enable();
}

void mutex_unlock(mutex_t *m)
{
    hal_irq_disable();
    int cur = task_current();
    if (m->owner == cur) {
        m->locked = false;
        m->owner = NO_OWNER;
        task_priority_restore(cur);                    /* 释放后恢复原始优先级 */
        task_wake_channel((uint64_t)(uintptr_t)m);    /* 唤醒等待者 */
    }
    hal_irq_enable();
}

void sem_init(sem_t *s, int initial, int limit)
{
    s->count = initial;
    s->limit = limit;
}

void sem_wait(sem_t *s)
{
    hal_irq_disable();
    while (s->count <= 0) {
        task_block_on((uint64_t)(uintptr_t)s);
    }
    s->count--;
    hal_irq_enable();
}

void sem_post(sem_t *s)
{
    hal_irq_disable();
    if (s->limit <= 0 || s->count < s->limit) {
        s->count++;
    }
    task_wake_channel((uint64_t)(uintptr_t)s);
    hal_irq_enable();
}
