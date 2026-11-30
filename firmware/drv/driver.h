/*
 * driver.h —— 统一驱动接口（Unified Driver Interface）
 * 阶段 1 驱动框架层：所有设备驱动实现同一组带实例上下文的操作，
 * 由设备注册表（dev/reg）统一纳管并对外分发。
 *
 * 设计要点：
 * - 每个操作首参为 ctx（驱动私有实例上下文），同一驱动可服务多个设备实例。
 * - 函数指针允许为空；注册表分发时对空操作返回 DEV_ERR_NOSUPPORT。
 * - 机制与策略分离：本头文件只定接口与错误码，不含具体硬件操作。
 */
#ifndef DAOMETA_DRIVER_H
#define DAOMETA_DRIVER_H

#include <stddef.h>
#include <stdint.h>

/* 统一返回码（驱动操作与注册表分发共用） */
typedef enum {
    DEV_OK            = 0,
    DEV_ERR_NOENT     = -1,   /* 设备不存在或已注销 */
    DEV_ERR_DENIED    = -2,   /* 能力句柄不匹配，访问被拒 */
    DEV_ERR_NOSUPPORT = -3,   /* 驱动未实现该操作（空函数指针） */
    DEV_ERR_INACTIVE  = -4,   /* 设备未激活 */
    DEV_ERR_PARAM     = -5,   /* 非法参数 */
    DEV_ERR_HW        = -6    /* 驱动内部硬件错误 */
} dev_status_t;

/*
 * 统一驱动接口：所有函数首参为实例上下文 ctx。
 * 约定驱动成功返回 DEV_OK(0)，失败返回负的 dev_status_t 或驱动自定义负值。
 */
typedef struct driver {
    int  (*probe)(void *ctx, void *config);                              /* 绑定实例并初始化 */
    int  (*read)(void *ctx, uint32_t offset, void *buf, size_t len);
    int  (*write)(void *ctx, uint32_t offset, const void *buf, size_t len);
    int  (*ioctl)(void *ctx, int cmd, void *args);
    void (*irq_handler)(void *ctx);
} driver_t;

#endif /* DAOMETA_DRIVER_H */
