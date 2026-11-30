/*
 * bus.h —— 平台总线框架（Platform Bus）
 * 阶段 1 驱动框架：把"设备描述 → 驱动匹配 → 上下文分配 → probe → 注册"串成枚举流程。
 *
 * 设计定位：
 * - 板级设备以静态平台设备表描述（platform_device_t），等价于最小硬编码设备树；
 *   完整 DTB/ACPI 解析留待后续。
 * - 平台驱动在统一 driver_t 之外增加匹配名与实例上下文大小。
 * - 总线自带静态 ctx 内存池（arena），不依赖通用动态分配器；销毁时统一回收。
 */
#ifndef DAOMETA_BUS_H
#define DAOMETA_BUS_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

#include "driver.h"

#define BUS_MAX_DEVICES 8U
#define BUS_MAX_DRIVERS 8U
#define BUS_CTX_ARENA_SIZE 1024U

/* 平台设备：总线上的一个设备节点（静态描述） */
typedef struct {
    const char *name;        /* 匹配名（等价 compatible 的最小形态） */
    uint32_t    dev_id;      /* 枚举成功后注册到设备表的 ID */
    uintptr_t   mmio_base;   /* MMIO 基址；无内存映射时为 0 */
    uint32_t    irq;         /* 中断号；无中断时为 0 */
    void       *config;      /* 驱动私有配置，可空 */
    int         cap;         /* 注册所需能力句柄；DEV_INVALID_CAP 表示公开设备 */
} platform_device_t;

/* 平台驱动：统一驱动操作 + 匹配名 + 每实例上下文大小 */
typedef struct {
    const char    *name;
    const driver_t *driver;
    size_t         ctx_size;   /* 总线为每个实例分配的上下文大小；0 表示不需要 */
} platform_driver_t;

void bus_init(void);

/* 登记设备/驱动；重复、空名或表满返回 false */
bool bus_add_device(const platform_device_t *dev);
bool bus_register_driver(const platform_driver_t *drv);

/* 枚举：对每个设备按名匹配驱动，分配 ctx、调用 probe、注册到设备表。
 * 无驱动、ctx 内存不足或 probe 失败的设备被跳过（挂起），不影响其余设备。
 * 返回成功绑定并注册的设备数。 */
int  bus_probe(void);

/* 销毁：注销全部已绑定设备并重置 ctx 内存池 */
void bus_destroy(void);

size_t bus_bound_count(void);
size_t bus_arena_used(void);
bool   bus_is_clean(void);

#endif /* DAOMETA_BUS_H */
