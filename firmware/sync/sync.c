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
    while (m->locked) {
        /* 已被持有：在锁自身地址上阻塞，释放后被唤醒，while 复检 */
        task_block_on((uint64_t)(uintptr_t)m);
    }
    m->locked = true;
    m->owner = task_current();
    hal_irq_enable();
}

void mutex_unlock(mutex_t *m)
{
    hal_irq_disable();
    if (m->owner == task_current()) {
        m->locked = false;
        m->owner = NO_OWNER;
        task_wake_channel((uint64_t)(uintptr_t)m);   /* 唤醒等待者 */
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
