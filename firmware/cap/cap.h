/*
 * cap.h —— 能力令牌安全模型（Capability Model）
 * 阶段 0 元内核层：每个资源访问必须持有能力令牌；令牌可创建、复制、委托、撤销、验证。
 *
 * 阶段 0 裁剪说明：
 * - 签名字段（Ed25519）与分布式签名验证待后续安全阶段接入；当前令牌在本地内核空间签发与校验。
 * - expiry 过期判定待接入单调时钟后启用；当前 expiry=0 表示永不过期。
 * - revoke 在当前实现中同时撤销令牌并归还槽位（阶段 0 不保留历史撤销列表）。
 */
#ifndef DAOMETA_CAP_H
#define DAOMETA_CAP_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

/* 权限位 */
#define CAP_RIGHT_READ    (1UL << 0)
#define CAP_RIGHT_WRITE   (1UL << 1)
#define CAP_RIGHT_EXEC    (1UL << 2)
#define CAP_RIGHT_DELEG   (1UL << 3)   /* 允许委托派生新令牌 */

/* 令牌句柄；-1 表示无效 */
typedef int cap_id_t;
#define CAP_INVALID   (-1)

/* 能力令牌结构（字段对应体系项目书 cap_token_t） */
typedef struct {
    uint8_t  version;
    uint64_t issuer_id;     /* 签发者能力空间标识 */
    uint64_t object_id;     /* 对象 ID：内存页、设备、服务等 */
    uint64_t rights;        /* 权限位掩码 */
    uint64_t expiry;        /* 过期时间戳，0 表示永不过期 */
    bool     revoked;       /* 撤销标志 */
} cap_token_t;

void     cap_init(void);

/* 签发新令牌；槽位不足或权限非法返回 CAP_INVALID */
cap_id_t cap_create(uint64_t issuer, uint64_t object, uint64_t rights, uint64_t expiry);

/* 完整复制一枚有效令牌（独立句柄，权限不变） */
cap_id_t cap_copy(cap_id_t src);

/* 委托派生：源令牌须持有 DELEGATE 权限；新令牌权限 = 源权限 & keep_mask */
cap_id_t cap_delegate(cap_id_t src, uint64_t keep_mask);

/* 撤销令牌并归还槽位；幂等 */
bool     cap_revoke(cap_id_t cap);

/* 校验令牌有效且持有所需权限；失效/越权返回 false */
bool     cap_validate(cap_id_t cap, uint64_t required_rights);

size_t   cap_used_count(void);     /* 当前有效令牌数 */
bool     cap_is_clean(void);       /* 是否全部回收、回到初始状态 */

#endif /* DAOMETA_CAP_H */
