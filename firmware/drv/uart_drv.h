/*
 * uart_drv.h —— 16550 UART 统一驱动实例声明
 */
#ifndef DAOMETA_UART_DRV_H
#define DAOMETA_UART_DRV_H

#include "driver.h"

/* 16550 轮询串口的统一驱动实例；probe/read/write 已实现，ioctl/irq 为空 */
extern const driver_t uart_driver;

#endif /* DAOMETA_UART_DRV_H */
