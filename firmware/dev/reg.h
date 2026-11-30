/*
 * reg.h —— 设备注册表（Device Registry）
 * 阶段 0 元内核层：维护设备 ID 到驱动接口与服务能力的映射，支持动态注册/注销。
 * 阶段 1 演进：统一驱动接口移至 drv/driver.h（带实例上下文 ctx），
 * 本层在能力校验之上提供统一对外分发入口（open/read/write/ioctl）。
 */
#ifndef DAOMETA_REG_H
#define DAOMETA_REG_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

#include "driver.h"

#define DEV_NAME_LEN    16U
#define DEV_INVALID_CAP (-1)

/* 注册表条目（不透明由 reg.c 管理，自检可只读访问字段） */
typedef struct {
    bool           used;
    uint32_t       dev_id;
    char           name[DEV_NAME_LEN];
    const driver_t *driver;
    void          *ctx;          /* 驱动私有实例上下文，分发时回传给 driver 操作 */
    int            cap;          /* 访问该设备所需能力令牌句柄 */
    bool           active;
} dev_entry_t;

void     dev_init(void);

/* 注册设备；ID 重复、空名称或表满返回 false；ctx 为驱动实例上下文，可空 */
bool     dev_register(uint32_t id, const char *name, const driver_t *drv,
                      void *ctx, int cap);
bool     dev_unregister(uint32_t id);                 /* 注销并回收槽位，幂等 */
const dev_entry_t *dev_lookup(uint32_t id);          /* 未找到返回 NULL */
bool     dev_accessible(uint32_t id, int cap);       /* 设备存在且能力句柄匹配 */

/*
 * 统一对外分发：内部依次做 查找 → 激活校验 → 能力校验 → 空操作检查 → 驱动调用。
 * 成功返回 DEV_OK(0) 或驱动返回值；失败返回 dev_status_t 负码。
 */
int      dev_open(uint32_t id, int cap, void *config);
int      dev_read(uint32_t id, int cap, uint32_t offset, void *buf, size_t len);
int      dev_write(uint32_t id, int cap, uint32_t offset, const void *buf, size_t len);
int      dev_ioctl(uint32_t id, int cap, int cmd, void *args);

size_t   dev_count(void);
bool     dev_is_clean(void);

#endif /* DAOMETA_REG_H */
