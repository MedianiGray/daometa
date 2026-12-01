/*
 * sync.h —— 同步原语：互斥锁与计数信号量
 *
 * 单 CPU、M 模式下，临界区用关中断保证原子；任务抢不到资源时在等待通道
 * （以同步对象自身地址标识）上阻塞，由持有者释放后唤醒。等待始终在 while
 * 循环中复检条件，以容忍虚假唤醒。
 *
 * 机制与策略分离：本层做最小可用的互斥与计数，并支持限时等待（超时返回
 * 让调用者自行决定重试或放弃）；优先级天花板、递归加锁留待后续子项。
 */
#ifndef DAOMETA_SYNC_H
#define DAOMETA_SYNC_H

#include <stdbool.h>
#include <stdint.h>

/* 互斥锁：带所有权，只有持有者能解锁；ceiling 为优先级天花板（0=不启用） */
typedef struct {
    bool     locked;
    int      owner;             /* 持有者任务句柄；无主为 -1 */
    uint32_t ceiling;           /* 持锁期间持有者生效优先级不低于此值 */
} mutex_t;

/* 计数信号量：count 为当前可用资源数，limit 为上限（<=0 表示不限） */
typedef struct {
    int count;
    int limit;
} sem_t;

void mutex_init(mutex_t *m);                                  /* 仅继承，不设天花板 */
void mutex_init_ceiling(mutex_t *m, uint32_t ceiling);         /* 启用天花板仿真 */
void mutex_lock(mutex_t *m);
bool mutex_lock_timeout(mutex_t *m, uint32_t ticks);   /* true=拿到锁，false=超时 */
void mutex_unlock(mutex_t *m);

void sem_init(sem_t *s, int initial, int limit);
void sem_wait(sem_t *s);
bool sem_wait_timeout(sem_t *s, uint32_t ticks);       /* true=取到，false=超时 */
void sem_post(sem_t *s);

#endif /* DAOMETA_SYNC_H */
