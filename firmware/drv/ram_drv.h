/*
 * ram_drv.h —— RAM 回环块设备统一驱动声明
 */
#ifndef DAOMETA_RAM_DRV_H
#define DAOMETA_RAM_DRV_H

#include "driver.h"

#define RAM_DEV_SIZE 256U

/* 实例上下文：驱动私有缓冲区，由注册方分配并经 dev_register 的 ctx 传入 */
typedef struct {
    uint8_t buffer[RAM_DEV_SIZE];
} ram_ctx_t;

/* ioctl 命令：读容量，args 为 uint32_t* */
#define RAM_IOCTL_GET_CAPACITY 1

/* RAM 回环驱动：probe/read/write/ioctl 已实现，irq 为空 */
extern const driver_t ram_driver;

#endif /* DAOMETA_RAM_DRV_H */
