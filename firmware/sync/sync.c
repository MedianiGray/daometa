/*
 * sync.c —— 互斥锁与计数信号量实现（含限时等待与优先级重算）
 */
#include "sync.h"
#include "hal.h"
#include "task.h"

#define NO_OWNER (-1)

void mutex_init(mutex_t *m)
{
    mutex_init_ceiling(m, 0U);
}

void mutex_init_ceiling(mutex_t *m, uint32_t ceiling)
{
    m->locked = false;
    m->owner = NO_OWNER;
    m->ceiling = ceiling;
}

/*
 * 尝试获取锁；ticks==0 表示无限等待。
 * 返回 true 表示成功持有，false 表示超时放弃。
 * 阻塞前把持有者生效优先级重算为「原始优先级与仍在等待者优先级之较大者」，
 * 避免无界优先级反转，也避免等待者超时离开后提升残留。
 */
static bool mutex_acquire(mutex_t *m, uint32_t ticks)
{
    hal_irq_disable();
    int cur = task_current();
    uint64_t chan = (uint64_t)(uintptr_t)m;
    uint64_t deadline = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;

    while (m->locked) {
        /* 每次重试只用剩余时长，避免被虚假唤醒后把总时限越拖越长 */
        uint32_t remain = 0U;
        if (deadline != 0U) {
            uint64_t now = hal_get_tick();
            if (now >= deadline) {
                hal_irq_enable();
                return false;
            }
            remain = (uint32_t)(deadline - now);
        }
        /* 先登记为等待者，持有者的优先级才按「仍在等待者」体现出来；
           传播会沿持有链继续向上，嵌套加锁时也能把优先级传到链底 */
        task_wait_begin(chan, remain);
        task_priority_propagate(m->owner);
        bool timed_out = task_wait_end();
        if (timed_out) {
            /* 超时离开等待队列：持有者不再需要为本次等待继承优先级 */
            task_priority_propagate(m->owner);
            hal_irq_enable();
            return false;
        }
    }

    m->locked = true;
    m->owner = cur;
    /* 登记锁归属并传播：持锁期间生效优先级不低于天花板（天花板仿真） */
    (void)task_lock_bind(chan, cur, m->ceiling);
    task_priority_propagate(cur);
    hal_irq_enable();
    return true;
}

void mutex_lock(mutex_t *m)
{
    (void)mutex_acquire(m, 0U);
}

bool mutex_lock_timeout(mutex_t *m, uint32_t ticks)
{
    return mutex_acquire(m, ticks);
}

void mutex_unlock(mutex_t *m)
{
    hal_irq_disable();
    int cur = task_current();
    if (m->owner == cur) {
        m->locked = false;
        m->owner = NO_OWNER;
        task_lock_unbind((uint64_t)(uintptr_t)m);                 /* 先撤归属 */
        task_wake_channel((uint64_t)(uintptr_t)m);                /* 再唤醒，登记随之清空 */
        task_priority_propagate(cur);                             /* 最后按剩余锁重算 */
    }
    hal_irq_enable();
}

void sem_init(sem_t *s, int initial, int limit)
{
    s->count = initial;
    s->limit = limit;
}

/* 尝试取一份资源；ticks==0 表示无限等待。返回 true=取到，false=超时。 */
static bool sem_acquire(sem_t *s, uint32_t ticks)
{
    hal_irq_disable();
    uint64_t chan = (uint64_t)(uintptr_t)s;
    uint64_t deadline = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;
    while (s->count <= 0) {
        uint32_t remain = 0U;
        if (deadline != 0U) {
            uint64_t now = hal_get_tick();
            if (now >= deadline) {
                hal_irq_enable();
                return false;
            }
            remain = (uint32_t)(deadline - now);
        }
        task_wait_begin(chan, remain);
        if (task_wait_end()) {
            hal_irq_enable();
            return false;
        }
    }
    s->count--;
    hal_irq_enable();
    return true;
}

void sem_wait(sem_t *s)
{
    (void)sem_acquire(s, 0U);
}

bool sem_wait_timeout(sem_t *s, uint32_t ticks)
{
    return sem_acquire(s, ticks);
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
