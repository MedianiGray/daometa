/*
 * sync.c —— 互斥锁（重入/继承/天花板）、计数信号量与条件变量实现
 */
#include "sync.h"
#include "hal.h"
#include "task.h"

#define NO_OWNER (-1)

/* 「放锁即交接」累计次数：直接交给队首，省掉一次「唤醒后再抢」的往返 */
static uint32_t s_handoff_count;

uint32_t mutex_handoff_count(void)
{
    return s_handoff_count;
}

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
    m->handed = NO_OWNER;
    task_waitq_init(&m->wait);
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

    /* 只要锁还在别人手里（包括「已交接给我」之前的任何时刻）就排队 */
    while (m->locked && m->owner != cur) {
        /* 每次重试只用剩余时长，避免被虚假唤醒后把总时限越拖越长 */
        uint32_t remain = 0U;
        if (deadline != 0U) {
            uint64_t now = hal_get_tick();
            if (now >= deadline) {
                return false;
            }
            remain = (uint32_t)(deadline - now);
        }
        /* 先进队列再传播：队列里已有自己，持有者才会按「仍在等待者」被提升；
           同级排队靠插入位置保证先来后到，不再依赖扫描时的覆盖顺序 */
        (void)task_waitq_push(&m->wait, chan, remain);
        task_priority_propagate(m->owner);
        bool timed_out = task_wait_end();
        if (timed_out) {
            /* 超时离开队列：持有者不再需要为本次等待继承优先级 */
            (void)task_waitq_remove(&m->wait, cur, chan);
            task_priority_propagate(m->owner);
            return false;
        }
    }

    if (m->locked && m->owner == cur) {
        /* 交接路径：放锁者已把所有权直接转给我，锁始终没变「自由」，省掉一次抢锁 */
        m->handed = NO_OWNER;
        task_priority_propagate(cur);
        return true;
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
    if (m->owner != cur) {
        return;
    }
    if (m->depth > 1) {
        m->depth--;                               /* 重入尚未退完，仍是持有者 */
        return;
    }

    uint64_t chan = (uint64_t)(uintptr_t)m;
    int next = task_waitq_pop(&m->wait, chan);     /* 队首 = 优先级最高且等得最久者 */
    task_lock_unbind(chan);                        /* 先把旧归属摘掉，槽位可立即复用 */

    if (next >= 0) {
        /* 直接交接：锁一步没经过「自由」状态就换了主人，被唤醒者不必再抢一次 */
        m->locked = true;
        m->owner = next;
        m->depth = 1;
        m->handed = next;
        (void)task_lock_bind(chan, next, m->ceiling);
        s_handoff_count++;
        task_priority_propagate(next);             /* 新持有者按天花板/剩余等待者提级 */
    } else {
        m->locked = false;
        m->owner = NO_OWNER;
        m->depth = 0;
        m->handed = NO_OWNER;
        task_wake_channel(chan);                   /* 兜底：队列空但仍有通道等待者 */
    }
    task_priority_propagate(cur);                  /* 放锁方按剩余锁重算，回落基础优先级 */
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
    s->handed = NO_OWNER;
    task_waitq_init(&s->wait);
}

/* 尝试取一份资源；ticks==0 表示无限等待。返回 true=取到，false=超时。 */
static bool sem_acquire(sem_t *s, uint32_t ticks)
{
    hal_irq_disable();
    int cur = task_current();
    uint64_t chan = (uint64_t)(uintptr_t)s;
    uint64_t deadline = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;

    while (s->count <= 0 && s->handed != cur) {
        uint32_t remain = 0U;
        if (deadline != 0U) {
            uint64_t now = hal_get_tick();
            if (now >= deadline) {
                hal_irq_enable();
                return false;
            }
            remain = (uint32_t)(deadline - now);
        }
        (void)task_waitq_push(&s->wait, chan, remain);
        if (task_wait_end()) {
            (void)task_waitq_remove(&s->wait, cur, chan);
            hal_irq_enable();
            return false;
        }
    }

    if (s->handed == cur) {
        s->handed = NO_OWNER;      /* 资源单元已由 post 直接转交，不再从计数里扣 */
    } else {
        s->count--;
    }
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
    int next = task_waitq_pop(&s->wait, (uint64_t)(uintptr_t)s);
    if (next >= 0) {
        s->handed = next;          /* 有人等就直接转交这份资源，count 不虚增 */
    } else if (s->limit <= 0 || s->count < s->limit) {
        s->count++;
    }
    task_wake_channel((uint64_t)(uintptr_t)s);   /* 兜底：通道上还有非队列等待者 */
    hal_irq_enable();
}

/* ---------------- 条件变量 ---------------- */

void cond_init(cond_t *c)
{
    c->waiters = 0U;
    task_waitq_init(&c->wait);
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
    uint64_t chan = (uint64_t)(uintptr_t)c;
    c->waiters++;
    (void)task_waitq_push(&c->wait, chan, ticks);   /* 入队即登记，承担 begin 的职责 */
    mutex_release_core(m);                  /* 可能把锁直接交接给别的等待者 */
    bool woken = !task_wait_end();          /* 此处让出；恢复时中断仍为关断态 */
    /* 超时/虚假唤醒时节点还在队列里，自己摘掉并记账；被 signal 出队的不重复扣 */
    if (task_waitq_remove(&c->wait, cur, chan) && c->waiters > 0U) {
        c->waiters--;
    }
    (void)mutex_acquire_core(m, 0U);        /* 返回前重新持有，可能再次阻塞 */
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
    int next = task_waitq_pop(&c->wait, (uint64_t)(uintptr_t)c);
    if (next < 0) {
        hal_irq_enable();
        return false;
    }
    if (c->waiters > 0U) {
        c->waiters--;
    }
    hal_irq_enable();
    return true;                 /* 队列非空即成功，不再有「已唤醒未恢复」的假否定 */
}

uint32_t cond_broadcast(cond_t *c)
{
    hal_irq_disable();
    uint32_t n = task_waitq_flush(&c->wait, (uint64_t)(uintptr_t)c);
    c->waiters = 0U;
    task_wake_channel((uint64_t)(uintptr_t)c);
    hal_irq_enable();
    return n;
}
