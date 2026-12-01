/*
 * cap.c —— 能力令牌安全模型实现（本地内核空间）
 *
 * 令牌存放在固定槽位表中，句柄即槽位索引。机制与策略分离：本模块只做令牌的
 * 签发、复制、委托、撤销与校验，不决定资源如何使用。
 */
#include "cap.h"

#define CAP_TABLE_SIZE   8U
#define CAP_VERSION      1U

/* 已知权限位掩码（用于拒绝非法权限位） */
#define CAP_RIGHTS_KNOWN  (CAP_RIGHT_READ | CAP_RIGHT_WRITE | \
                           CAP_RIGHT_EXEC | CAP_RIGHT_DELEG)

static cap_token_t s_table[CAP_TABLE_SIZE];
static bool        s_slot_used[CAP_TABLE_SIZE];
static size_t      s_used;

/* 取有效槽位的令牌指针；槽位不存在或未占用返回 false */
static bool slot_lookup(cap_id_t cap, cap_token_t **out)
{
    if (cap < 0 || (size_t)cap >= CAP_TABLE_SIZE) {
        return false;
    }
    if (!s_slot_used[(size_t)cap]) {
        return false;
    }
    *out = &s_table[cap];
    return true;
}

static cap_id_t slot_alloc(void)
{
    for (size_t i = 0; i < CAP_TABLE_SIZE; i++) {
        if (!s_slot_used[i]) {
            return (cap_id_t)i;
        }
    }
    return CAP_INVALID;
}

void cap_init(void)
{
    for (size_t i = 0; i < CAP_TABLE_SIZE; i++) {
        s_slot_used[i] = false;
        s_table[i] = (cap_token_t){0};
    }
    s_used = 0U;
}

cap_id_t cap_create(uint64_t issuer, uint64_t object, uint64_t rights, uint64_t expiry)
{
    if ((rights & ~CAP_RIGHTS_KNOWN) != 0U) {
        return CAP_INVALID;               /* 含未知权限位，拒绝签发 */
    }
    cap_id_t id = slot_alloc();
    if (id == CAP_INVALID) {
        return CAP_INVALID;
    }

    s_table[id].version  = CAP_VERSION;
    s_table[id].issuer_id = issuer;
    s_table[id].object_id = object;
    s_table[id].rights    = rights;
    s_table[id].expiry    = expiry;
    s_table[id].revoked   = false;
    s_slot_used[id] = true;
    s_used++;
    return id;
}

cap_id_t cap_copy(cap_id_t src)
{
    cap_token_t *src_tok;
    if (!slot_lookup(src, &src_tok) || src_tok->revoked) {
        return CAP_INVALID;
    }

    cap_id_t id = slot_alloc();
    if (id == CAP_INVALID) {
        return CAP_INVALID;
    }

    s_table[id] = *src_tok;
    s_table[id].revoked = false;          /* 副本独立有效 */
    s_slot_used[id] = true;
    s_used++;
    return id;
}

cap_id_t cap_delegate(cap_id_t src, uint64_t keep_mask)
{
    cap_token_t *src_tok;
    if (!slot_lookup(src, &src_tok) || src_tok->revoked) {
        return CAP_INVALID;
    }
    if ((src_tok->rights & CAP_RIGHT_DELEG) == 0U) {
        return CAP_INVALID;               /* 源令牌无委托权 */
    }

    uint64_t new_rights = src_tok->rights & keep_mask;
    if (new_rights == 0U) {
        return CAP_INVALID;               /* 剥离后无任何权限，不派生空令牌 */
    }

    cap_id_t id = slot_alloc();
    if (id == CAP_INVALID) {
        return CAP_INVALID;
    }

    s_table[id].version   = CAP_VERSION;
    s_table[id].issuer_id = (uint64_t)src;   /* 追溯委托链 */
    s_table[id].object_id = src_tok->object_id;
    s_table[id].rights    = new_rights;
    s_table[id].expiry    = src_tok->expiry;
    s_table[id].revoked   = false;
    s_slot_used[id] = true;
    s_used++;
    return id;
}

bool cap_revoke(cap_id_t cap)
{
    cap_token_t *tok;
    if (!slot_lookup(cap, &tok)) {
        return false;                     /* 幂等：已归还/无效 */
    }
    tok->revoked = true;
    s_slot_used[cap] = false;
    s_used--;
    return true;
}

bool cap_validate(cap_id_t cap, uint64_t required_rights)
{
    cap_token_t *tok;
    if (!slot_lookup(cap, &tok) || tok->revoked) {
        return false;
    }
    if ((tok->rights & required_rights) != required_rights) {
        return false;                     /* 权限不足 */
    }
    /* 过期判定待接入单调时钟后启用（expiry != 0 时比对当前时刻） */
    return true;
}

size_t cap_used_count(void)
{
    return s_used;
}

bool cap_is_clean(void)
{
    return s_used == 0U;
}
