/*
 * sync.h —— 同步原语：互斥锁与计数信号量
 *
 * 单 CPU、M 模式下，临界区用关中断保证原子；任务抢不到资源时在等待通道
 * （以同步对象自身地址标识）上阻塞，由持有者释放后唤醒。等待始终在 while
 * 循环中复检条件，以容忍虚假唤醒。
 *
 * 机制与策略分离：本层只做最小可用的互斥与计数，优先级继承/天花板、
 * 递归加锁、阻塞超时等待后续子项扩展。
 */
#ifndef DAOMETA_SYNC_H
#define DAOMETA_SYNC_H

#include <stdbool.h>

/* 互斥锁：带所有权，只有持有者能解锁 */
typedef struct {
    bool locked;
    int  owner;                 /* 持有者任务句柄；无主为 -1 */
} mutex_t;

/* 计数信号量：count 为当前可用资源数，limit 为上限（<=0 表示不限） */
typedef struct {
    int count;
    int limit;
} sem_t;

void mutex_init(mutex_t *m);
void mutex_lock(mutex_t *m);
void mutex_unlock(mutex_t *m);

void sem_init(sem_t *s, int initial, int limit);
void sem_wait(sem_t *s);
void sem_post(sem_t *s);

#endif /* DAOMETA_SYNC_H */
