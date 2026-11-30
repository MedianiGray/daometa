/*
 * clint_drv.h —— CLINT 定时器统一驱动声明
 */
#ifndef DAOMETA_CLINT_DRV_H
#define DAOMETA_CLINT_DRV_H

#include "driver.h"

/* probe 配置：定时周期（毫秒），为空时使用默认 100 ms */
typedef struct {
    uint32_t interval_ms;
} clint_config_t;

/* ioctl 命令 */
#define CLINT_IOCTL_GET_TICK     1   /* 读当前 tick，args 为 uint64_t* */
#define CLINT_IOCTL_GET_INTERVAL 2   /* 读定时周期，args 为 uint32_t* */

/* CLINT 驱动：probe/ioctl 已实现，read/write/irq 为空 */
extern const driver_t clint_driver;

#endif /* DAOMETA_CLINT_DRV_H */
