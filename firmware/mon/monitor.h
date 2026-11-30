/*
 * monitor.h —— 元监控器（Meta Monitor）
 * 阶段 1 基础服务：系统对自身的可观测性。周期性采集各子系统的数值指标与健康状态，
 * 汇总成统一快照，回答「整个系统现在是否健康、各层资源处于什么水平」。
 *
 * 设计定位（参考嵌入式可观测性范式）：
 * - 监控器只读取各子系统既有的统计/干净态接口，不持有业务资源、不改变业务状态。
 * - 数值指标（metrics）与健康判定（health）分离；整体健康由各子系统健康合取。
 * - 无外部依赖、无动态分配，快照为静态结构，可在裸机直接使用。
 */
#ifndef DAOMETA_MONITOR_H
#define DAOMETA_MONITOR_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

/* 一次系统健康快照 */
typedef struct {
    /* 数值指标 */
    size_t   pmm_total;      /* 纳入管理的物理页总数 */
    size_t   pmm_free;       /* 当前空闲物理页 */
    size_t   cap_used;       /* 有效能力令牌数 */
    size_t   task_count;     /* 未退出任务数 */
    size_t   dev_count;      /* 已注册设备数 */
    size_t   bus_bound;      /* 总线已绑定设备数 */
    size_t   bus_arena;      /* 总线 ctx 内存池已用字节 */

    /* 各子系统健康（干净态） */
    bool     pmm_ok;
    bool     cap_ok;
    bool     task_ok;
    bool     dev_ok;
    bool     bus_ok;

    uint64_t tick;           /* 采样时刻的系统 tick */
    bool     healthy;        /* 整体健康：各子系统健康的合取 */
} mon_snapshot_t;

void mon_init(void);

/* 采集一次各子系统指标与健康，返回最新快照；采样计数累加，不健康则异常计数累加 */
const mon_snapshot_t *mon_sample(void);

bool mon_healthy(void);                 /* 最近一次采样的整体健康 */
void mon_report(void);                  /* 经 UART 打印一次人类可读健康报告 */

size_t mon_sample_count(void);          /* 累计采样次数 */
size_t mon_fault_count(void);           /* 采样到整体不健康的次数 */
bool   mon_is_clean(void);              /* 监控器自身是否处于初始（零采样）状态 */

#endif /* DAOMETA_MONITOR_H */
