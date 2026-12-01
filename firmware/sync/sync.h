/*
 * sync.h —— 同步原语：互斥锁（重入 + 优先级继承 + 天花板）、计数信号量与条件变量
 *
 * 单 CPU、M 模式下，临界区用关中断保证原子（HAL 的中断开关可嵌套，因此原语
 * 之间可以互相嵌入而不担心提前开中断）；任务抢不到资源时在等待通道（以同步
 * 对象自身地址标识）上阻塞，由持有者释放后唤醒。等待始终在 while 循环中复检
 * 条件，以容忍虚假唤醒与单唤醒的竞争。
 */
#ifndef DAOMETA_SYNC_H
#define DAOMETA_SYNC_H

#include <stdbool.h>
#include <stdint.h>

#include "task.h"      /* task_waitq_t：同步对象的等待者按优先级有序排队 */

/* 互斥锁：带所有权与重入计数；ceiling 为优先级天花板（0=不启用） */
typedef struct {
    bool        locked;
    int         owner;          /* 持有者任务句柄；无主为 -1 */
    int         depth;          /* 重入层数：1 表示首次持有 */
    uint32_t    ceiling;        /* 持锁期间持有者生效优先级不低于此值 */
    task_waitq_t wait;          /* 等待者队列：优先级降序、同级先来后到 */
    int         handed;         /* 已直接交接给谁（-1 无）：交接后新持有者无需重抢 */
} mutex_t;

/* 计数信号量：count 为当前可用资源数，limit 为上限（<=0 表示不限） */
typedef struct {
    int          count;
    int          limit;
    task_waitq_t wait;          /* 等待者队列 */
    int          handed;        /* 已把一份资源直接交接给谁（-1 无） */
} sem_t;

/* 条件变量：本身不保存状态，只登记等待者数量，判定条件由调用方在锁内维护 */
typedef struct {
    uint32_t     waiters;       /* 队列长度，便于观测 */
    task_waitq_t wait;          /* 等待者队列 */
} cond_t;

void mutex_init(mutex_t *m);                                  /* 仅继承，不设天花板 */
void mutex_init_ceiling(mutex_t *m, uint32_t ceiling);         /* 启用天花板仿真 */
void mutex_lock(mutex_t *m);
bool mutex_lock_timeout(mutex_t *m, uint32_t ticks);           /* true=拿到锁，false=超时 */
void mutex_unlock(mutex_t *m);
int  mutex_depth(mutex_t *m);                                  /* 当前重入层数，便于观测 */
uint32_t mutex_handoff_count(void);                            /* 累计「放锁即交接」次数 */

/* 非阻塞尝试：拿不到立刻返回 false，不登记等待、不改优先级、不睡眠 */
bool mutex_try_lock(mutex_t *m);

void sem_init(sem_t *s, int initial, int limit);
void sem_wait(sem_t *s);
bool sem_wait_timeout(sem_t *s, uint32_t ticks);               /* true=取到，false=超时 */
void sem_post(sem_t *s);
bool sem_try_wait(sem_t *s);                                   /* 非阻塞取一份 */

void cond_init(cond_t *c);
/* 原子地释放 m 并等待；被唤醒后重新持有 m 再返回。调用者必须持有 m */
bool cond_wait(cond_t *c, mutex_t *m);                         /* true=被唤醒，false=未持锁 */
bool cond_wait_timeout(cond_t *c, mutex_t *m, uint32_t ticks); /* true=被唤醒，false=超时/未持锁 */
bool cond_signal(cond_t *c);                                   /* 唤醒一个，返回是否有等待者 */
uint32_t cond_broadcast(cond_t *c);                            /* 唤醒全部，返回唤醒数 */
uint32_t cond_waiters(cond_t *c);

/*
 * 读写锁：读者并发、写者独占，写者优先（有写者在排队时新读者一律排到它后面，
 * 否则持续到达的读者会把写者饿死）。所有权不唯一（读者可以有多个），因此不接入
 * 死锁检测的等待图——那里需要「资源 → 单一持有者」的边。
 */
typedef struct {
    uint32_t     readers;       /* 当前持有读锁的任务数 */
    int          writer;        /* 当前写者任务句柄，-1 无 */
    uint32_t     rd_wait;       /* 排队等读的任务数 */
    uint32_t     wr_wait;       /* 排队等写的任务数（写者优先的判据） */
    task_waitq_t wait;          /* 统一队列：队首类型决定授予谁 */
    uint8_t      kind[TASK_TABLE_SIZE];  /* 每个槽位在等什么：1 读 2 写 3 已授予 */
} rwlock_t;

void     rwlock_init(rwlock_t *r);
void     rw_read_lock(rwlock_t *r);
bool     rw_read_lock_timeout(rwlock_t *r, uint32_t ticks);
void     rw_write_lock(rwlock_t *r);
bool     rw_write_lock_timeout(rwlock_t *r, uint32_t ticks);
bool     rw_read_try_lock(rwlock_t *r);
bool     rw_write_try_lock(rwlock_t *r);
void     rw_unlock(rwlock_t *r);        /* 读解锁/写解锁共用，按当前身份自动分辨 */
uint32_t rw_readers(rwlock_t *r);
int      rw_writer(rwlock_t *r);

/*
 * 屏障：若干任务在固定点集合，最后一个到达者把全部放行，然后可再次使用。
 * 用代次计数区分「本轮放行」与「上一轮残留」，因此同一屏障可以反复跨越。
 */
typedef struct {
    uint32_t     parties;       /* 参与数 */
    uint32_t     arrived;       /* 本轮已到达数 */
    uint32_t     generation;    /* 已放行的轮次，等待者以它判断自己是否被放行 */
    task_waitq_t wait;
} barrier_t;

void barrier_init(barrier_t *b, uint32_t parties);
void barrier_wait(barrier_t *b);
uint32_t barrier_generation(barrier_t *b);

/*
 * 运行期死锁检测。等待图由「任务等哪个通道」+「通道被谁持有」两类边直接构成，
 * 无需额外注册。阻塞前先探一次环：默认只记账并照常阻塞（靠限时等待兜底），
 * 开启 guard 后则拒绝进入环形等待、立刻返回失败（仅对可返回失败的接口生效）。
 */
uint32_t sync_deadlock_count(void);                            /* 累计检测到的环数 */
size_t   sync_deadlock_last(int *out, size_t cap);             /* 最近一次环的任务槽位与长度 */
size_t   sync_deadlock_max_len(void);                          /* 至今见过的最长环长 */
void     sync_deadlock_guard(bool on);                         /* 开/关「成环即拒」 */
bool     sync_deadlock_guard_of(void);
uint32_t sync_deadlock_refuse_count(void);                     /* guard 拒掉的次数 */

#endif /* DAOMETA_SYNC_H */
