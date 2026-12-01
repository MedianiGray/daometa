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

/* ---------------- 运行期死锁检测 ---------------- */

static uint32_t s_dl_count;                        /* 累计检测到的环 */
static uint32_t s_dl_refuse;                       /* guard 拒掉的环 */
static bool     s_dl_guard;                        /* 成环即拒？ */
static size_t   s_dl_len;                          /* 最近一次环长 */
static size_t   s_dl_max;                          /* 见过的最长环（多任务环最有诊断价值） */
static int      s_dl_path[TASK_TABLE_SIZE];        /* 最近一次环的任务槽位 */

uint32_t sync_deadlock_count(void)
{
    return s_dl_count;
}

uint32_t sync_deadlock_refuse_count(void)
{
    return s_dl_refuse;
}

size_t sync_deadlock_max_len(void)
{
    return s_dl_max;
}

size_t sync_deadlock_last(int *out, size_t cap)
{
    for (size_t i = 0U; i < s_dl_len && i < cap && out != NULL; i++) {
        out[i] = s_dl_path[i];
    }
    return s_dl_len;
}

void sync_deadlock_guard(bool on)
{
    s_dl_guard = on;
}

bool sync_deadlock_guard_of(void)
{
    return s_dl_guard;
}

/*
 * 阻塞前探环。返回 true 表示「成环且 guard 已开启，应当放弃本次等待」。
 * 未开 guard 时只记账（照常阻塞），环由限时等待打破；
 * 这样检测与预防是同一套判定、两种处置，无需两套代码。
 */
static bool deadlock_would_block(void)
{
    int path[TASK_TABLE_SIZE];
    size_t len = task_deadlock_probe(task_current(), path, TASK_TABLE_SIZE);
    if (len == 0U) {
        return false;
    }
    s_dl_count++;
    s_dl_len = len;
    if (len > s_dl_max) {
        s_dl_max = len;
    }
    for (size_t i = 0U; i < len; i++) {
        s_dl_path[i] = path[i];
    }
    if (s_dl_guard) {
        s_dl_refuse++;
        return true;
    }
    return false;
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
static bool mutex_acquire_core(mutex_t *m, uint32_t ticks, bool may_refuse)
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
        if (may_refuse && deadlock_would_block()) {
            /* 环形等待被拒：把自己从队列里摘下，别让持有者继续为我背负优先级 */
            (void)task_waitq_remove(&m->wait, cur, chan);
            task_priority_propagate(m->owner);
            return false;
        }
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
    (void)mutex_acquire_core(m, 0U, false);
    hal_irq_enable();
}

bool mutex_lock_timeout(mutex_t *m, uint32_t ticks)
{
    hal_irq_disable();
    bool ok = mutex_acquire_core(m, ticks, true);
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

/*
 * 非阻塞尝试。三个可成功的情形：锁自由、自己是持有者（重入）、锁已直接交接给自己。
 * 其余一律立即失败——不入队、不传播优先级、不睡眠。这让「探测一下再决定」这种
 * 用法不必付出睡下再被唤醒的代价，也是 guard 之外另一种避免死等的入口。
 */
bool mutex_try_lock(mutex_t *m)
{
    hal_irq_disable();
    int cur = task_current();
    bool ok = false;
    if (m->locked && m->owner == cur) {
        m->depth++;
        ok = true;
    } else if (!m->locked) {
        m->locked = true;
        m->owner = cur;
        m->depth = 1;
        (void)task_lock_bind((uint64_t)(uintptr_t)m, cur, m->ceiling);
        task_priority_propagate(cur);
        ok = true;
    } else if (m->locked && m->handed == cur) {
        m->handed = NO_OWNER;              /* 已交接给我，收下即可 */
        ok = true;
    }
    hal_irq_enable();
    return ok;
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

bool sem_try_wait(sem_t *s)
{
    hal_irq_disable();
    int cur = task_current();
    bool ok = false;
    if (s->handed == cur) {
        s->handed = NO_OWNER;
        ok = true;
    } else if (s->count > 0) {
        s->count--;
        ok = true;
    }
    hal_irq_enable();
    return ok;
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


/* ---------------- 读写锁 ---------------- */

#define RW_NONE   0U
#define RW_READ   1U
#define RW_WRITE  2U
#define RW_HELD   3U     /* 已在解锁时被直接授予，醒来不必再判条件 */

void rwlock_init(rwlock_t *r)
{
    r->readers = 0U;
    r->writer = NO_OWNER;
    r->rd_wait = 0U;
    r->wr_wait = 0U;
    task_waitq_init(&r->wait);
    for (size_t i = 0U; i < TASK_TABLE_SIZE; i++) {
        r->kind[i] = RW_NONE;
    }
}

uint32_t rw_readers(rwlock_t *r)
{
    hal_irq_disable();
    uint32_t n = r->readers;
    hal_irq_enable();
    return n;
}

int rw_writer(rwlock_t *r)
{
    hal_irq_disable();
    int w = r->writer;
    hal_irq_enable();
    return w;
}

/* 「现在能不能进」：写者要求无人读且无写；读者要求无写者且没有写者在排队 */
static bool rw_can(const rwlock_t *r, bool want_write)
{
    if (want_write) {
        return r->readers == 0U && r->writer == NO_OWNER;
    }
    return r->writer == NO_OWNER && r->wr_wait == 0U;
}

/*
 * 解锁时决定授予谁。规则只有两条：
 *   - 队首是写者：只有「无人读」时才放它，且一次只放一个（写者独占）
 *   - 队首是读者：只有「无写者持锁、也无写者在排队」时才放，且可以连续放一批
 * 授予时顺手把状态改好（读者 readers++、写者 writer=该任务），并给获授者打
 * RW_HELD 标记——它醒来看到标记就直接持有，不必再判条件、也不会重复计数。
 */
static void rw_grant(rwlock_t *r, uint64_t chan)
{
    while (true) {
        int next = task_waitq_peek(&r->wait, chan);
        if (next < 0) {
            return;
        }
        uint8_t k = r->kind[next];
        if (k == RW_WRITE) {
            if (r->readers > 0U || r->writer != NO_OWNER) {
                return;                        /* 还有读者在读，写者必须等 */
            }
            (void)task_waitq_pop(&r->wait, chan);
            if (r->wr_wait > 0U) {
                r->wr_wait--;
            }
            r->kind[next] = RW_HELD;
            r->writer = next;
            return;                            /* 一次只放一个写者 */
        }
        if (k == RW_READ) {
            if (r->writer != NO_OWNER || r->wr_wait > 0U) {
                return;                        /* 有写者持锁或在排队：读者不许越过 */
            }
            (void)task_waitq_pop(&r->wait, chan);
            if (r->rd_wait > 0U) {
                r->rd_wait--;
            }
            r->kind[next] = RW_HELD;
            r->readers++;                      /* 预置，醒来即成持有者 */
            continue;                          /* 同一批读者可以一起放行 */
        }
        (void)task_waitq_pop(&r->wait, chan);  /* 残留节点：摘掉 */
    }
}

static bool rw_acquire(rwlock_t *r, bool want_write, uint32_t ticks)
{
    hal_irq_disable();
    int cur = task_current();
    uint64_t chan = (uint64_t)(uintptr_t)r;
    uint64_t deadline = (ticks == 0U) ? 0U : hal_get_tick() + (uint64_t)ticks;

    /* 快路径：条件当场满足，直接登记，不进队列 */
    if (rw_can(r, want_write)) {
        if (want_write) {
            r->writer = cur;
        } else {
            r->readers++;
        }
        hal_irq_enable();
        return true;
    }

    while (true) {
        uint32_t remain = 0U;
        if (deadline != 0U) {
            uint64_t now = hal_get_tick();
            if (now >= deadline) {
                hal_irq_enable();
                return false;
            }
            remain = (uint32_t)(deadline - now);
        }
        (void)task_waitq_push(&r->wait, chan, remain);
        r->kind[cur] = want_write ? RW_WRITE : RW_READ;
        if (want_write) {
            r->wr_wait++;
        } else {
            r->rd_wait++;
        }
        if (task_wait_end()) {                 /* 超时：自己摘队并撤回计数 */
            (void)task_waitq_remove(&r->wait, cur, chan);
            if (r->kind[cur] == RW_WRITE && r->wr_wait > 0U) {
                r->wr_wait--;
            } else if (r->kind[cur] == RW_READ && r->rd_wait > 0U) {
                r->rd_wait--;
            }
            r->kind[cur] = RW_NONE;
            hal_irq_enable();
            return false;
        }
        /* 醒来先看是不是解锁时直接授予的 */
        if (r->kind[cur] == RW_HELD) {
            r->kind[cur] = RW_NONE;
            hal_irq_enable();
            return true;
        }
        /* 普通唤醒（非授予）：条件若已满足就自行登记，否则回到循环重新排队 */
        if (rw_can(r, want_write)) {
            if (want_write) {
                r->writer = cur;
            } else {
                r->readers++;
            }
            r->kind[cur] = RW_NONE;
            hal_irq_enable();
            return true;
        }
    }
}

void rw_read_lock(rwlock_t *r)
{
    (void)rw_acquire(r, false, 0U);
}

bool rw_read_lock_timeout(rwlock_t *r, uint32_t ticks)
{
    return rw_acquire(r, false, ticks);
}

void rw_write_lock(rwlock_t *r)
{
    (void)rw_acquire(r, true, 0U);
}

bool rw_write_lock_timeout(rwlock_t *r, uint32_t ticks)
{
    return rw_acquire(r, true, ticks);
}

bool rw_read_try_lock(rwlock_t *r)
{
    hal_irq_disable();
    bool ok = rw_can(r, false);
    if (ok) {
        r->readers++;
    }
    hal_irq_enable();
    return ok;
}

bool rw_write_try_lock(rwlock_t *r)
{
    hal_irq_disable();
    bool ok = rw_can(r, true);
    if (ok) {
        r->writer = task_current();
    }
    hal_irq_enable();
    return ok;
}

void rw_unlock(rwlock_t *r)
{
    hal_irq_disable();
    int cur = task_current();
    uint64_t chan = (uint64_t)(uintptr_t)r;
    if (r->writer == cur) {
        r->writer = NO_OWNER;
    } else if (r->readers > 0U) {
        r->readers--;
    } else {
        hal_irq_enable();
        return;                               /* 未持有：忽略 */
    }
    rw_grant(r, chan);
    hal_irq_enable();
}

/* ---------------- 屏障 ---------------- */

void barrier_init(barrier_t *b, uint32_t parties)
{
    b->parties = parties;
    b->arrived = 0U;
    b->generation = 0U;
    task_waitq_init(&b->wait);
}

uint32_t barrier_generation(barrier_t *b)
{
    hal_irq_disable();
    uint32_t g = b->generation;
    hal_irq_enable();
    return g;
}

/*
 * 最后一个到达者不睡：把本轮已等的人全部放行、代次加一，自己直接返回。
 * 等待者以「代次是否变化」判断自己是否被放行，所以屏障天然可重复使用。
 */
void barrier_wait(barrier_t *b)
{
    hal_irq_disable();
    int cur = task_current();
    uint64_t chan = (uint64_t)(uintptr_t)b;

    b->arrived++;
    if (b->arrived >= b->parties) {
        b->arrived = 0U;
        b->generation++;
        (void)task_waitq_flush(&b->wait, chan);
        hal_irq_enable();
        return;
    }

    uint32_t gen = b->generation;
    (void)task_waitq_push(&b->wait, chan, 0U);
    while (b->generation == gen) {
        (void)task_wait_end();
        if (b->generation == gen) {
            (void)task_waitq_push(&b->wait, chan, 0U);   /* 未被放行：重新登记再等 */
        }
    }
    (void)task_waitq_remove(&b->wait, cur, chan);       /* 已被 flush 摘掉则返回 false，无害 */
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
    (void)mutex_acquire_core(m, 0U, false);  /* 返回前重新持有，可能再次阻塞 */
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
