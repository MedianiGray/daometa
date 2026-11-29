/*
 * reg.h —— 设备注册表（Device Registry）
 * 阶段 0 元内核层：维护设备 ID 到驱动接口与服务能力的映射，支持动态注册/注销。
 *
 * 阶段 0 裁剪说明：
 * - driver_t 五函数指针骨架保留；真实驱动加载、总线枚举与热插拔属第 2 层驱动框架，后续实现。
 * - 访问校验当前比对能力句柄；完整的权限/签名校验待能力安全阶段接入。
 */
#ifndef DAOMETA_REG_H
#define DAOMETA_REG_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

#define DEV_NAME_LEN    16U
#define DEV_INVALID_CAP (-1)

/* 统一驱动接口（对应项目书 driver_t）；阶段 0 函数指针可空 */
typedef struct driver {
    int  (*init)(void *config);
    int  (*read)(uint32_t offset, void *buf, size_t len);
    int  (*write)(uint32_t offset, const void *buf, size_t len);
    int  (*ioctl)(int cmd, void *args);
    void (*irq_handler)(void);
} driver_t;

/* 注册表条目（不透明由 reg.c 管理，自检可只读访问字段） */
typedef struct {
    bool           used;
    uint32_t       dev_id;
    char           name[DEV_NAME_LEN];
    const driver_t *driver;
    int            cap;          /* 访问该设备所需能力令牌句柄 */
    bool           active;
} dev_entry_t;

void     dev_init(void);

/* 注册设备；ID 重复、空名称或表满返回 false */
bool     dev_register(uint32_t id, const char *name, const driver_t *drv, int cap);
bool     dev_unregister(uint32_t id);                 /* 注销并回收槽位，幂等 */
const dev_entry_t *dev_lookup(uint32_t id);          /* 未找到返回 NULL */
bool     dev_accessible(uint32_t id, int cap);       /* 设备存在且能力句柄匹配 */

size_t   dev_count(void);
bool     dev_is_clean(void);

#endif /* DAOMETA_REG_H */
