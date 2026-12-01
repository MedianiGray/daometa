/*
 * sync.c —— 互斥锁（重入/继承/天花板）、计数信号量与条件变量实现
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
    m->depth = 0;
    m->ceiling = ceiling;
}

int mutex_depth(mutex_t *m)
{
    return m->depth;
}

/*
 * 尝试获取锁；ticks==0 表示无限等待。返回 true 表示成功持有，false 表示超时。
 * 同任务重复加锁只增加重入层数，不阻塞自己。
 * 阻塞前把持有者优先级按「天花板 + 仍在等待者」重算并沿持有链传播，
 * 避免无界优先级反转，也避免等待者超时离开后提升残留。
 */
static bool mutex_acquire_core(mutex_t *m, uint32_t ticks)
{
    int cur = task_current();
    uint64_t chan = (uint64_t)(uintptr_t)m;
    uint64_t deadline = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;

    /* 重入：同一任务再次加锁直接放行，只记层数 */
    if (m->locked && m->owner == cur) {
        m->depth++;
        return true;
    }

    while (m->locked) {
        /* 每次重试只用剩余时长，避免被虚假唤醒后把总时限越拖越长 */
        uint32_t remain = 0U;
        if (deadline != 0U) {
            uint64_t now = hal_get_tick();
            if (now >= deadline) {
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
            return false;
        }
    }

    m->locked = true;
    m->owner = cur;
    m->depth = 1;
    /* 登记锁归属并传播：持锁期间生效优先级不低于天花板（天花板仿真） */
    (void)task_lock_bind(chan, cur, m->ceiling);
    task_priority_propagate(cur);
    return true;
}

void mutex_lock(mutex_t *m)
{
    hal_irq_disable();
    (void)mutex_acquire_core(m, 0U);
    hal_irq_enable();
}

bool mutex_lock_timeout(mutex_t *m, uint32_t ticks)
{
    hal_irq_disable();
    bool ok = mutex_acquire_core(m, ticks);
    hal_irq_enable();
    return ok;
}

static void mutex_release_core(mutex_t *m)
{
    int cur = task_current();
    if (m->owner == cur) {
        if (m->depth > 1) {
            m->depth--;                               /* 重入尚未退完，仍是持有者 */
            return;
        }
        m->locked = false;
        m->owner = NO_OWNER;
        m->depth = 0;
        task_lock_unbind((uint64_t)(uintptr_t)m);                 /* 先撤归属 */
        task_wake_channel((uint64_t)(uintptr_t)m);                /* 再唤醒，登记随之清空 */
        task_priority_propagate(cur);                             /* 最后按剩余锁重算 */
    }
}

void mutex_unlock(mutex_t *m)
{
    hal_irq_disable();
    mutex_release_core(m);
    hal_irq_enable();
}

/* ---------------- 计数信号量 ---------------- */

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

/* ---------------- 条件变量 ---------------- */

void cond_init(cond_t *c)
{
    c->waiters = 0U;
}

uint32_t cond_waiters(cond_t *c)
{
    return c->waiters;
}

/*
 * 原子地「登记等待 + 释放锁 + 让出」，被唤醒后再重新持有锁返回。
 * 全程在同一段关中断内完成：HAL 的中断开关可嵌套，内部的 mutex_unlock /
 * mutex_lock 不会在中途提前打开中断，因此不存在「锁已放但还没睡下」的空窗。
 */
static bool cond_wait_core(cond_t *c, mutex_t *m, uint32_t ticks)
{
    hal_irq_disable();
    int cur = task_current();
    if (m->owner != cur) {                  /* 未持有该锁，属调用方错误 */
        hal_irq_enable();
        return false;
    }
    c->waiters++;
    task_wait_begin((uint64_t)(uintptr_t)c, ticks);
    mutex_release_core(m);                  /* 已关中断，不会再开中断，故原子 */
    bool woken = !task_wait_end();          /* 此处让出；恢复时中断仍为关断态 */
    (void)mutex_acquire_core(m, 0U);        /* 返回前重新持有，可能再次阻塞 */
    c->waiters--;
    hal_irq_enable();
    return woken;
}

bool cond_wait(cond_t *c, mutex_t *m)
{
    return cond_wait_core(c, m, 0U);
}

bool cond_wait_timeout(cond_t *c, mutex_t *m, uint32_t ticks)
{
    return cond_wait_core(c, m, ticks);
}

bool cond_signal(cond_t *c)
{
    hal_irq_disable();
    uint32_t n = c->waiters;
    if (n == 0U) {
        hal_irq_enable();
        return false;
    }
    bool woke = task_wake_channel_one((uint64_t)(uintptr_t)c);
    hal_irq_enable();
    return woke;
}

uint32_t cond_broadcast(cond_t *c)
{
    hal_irq_disable();
    uint32_t n = c->waiters;
    task_wake_channel((uint64_t)(uintptr_t)c);
    hal_irq_enable();
    return n;
}
