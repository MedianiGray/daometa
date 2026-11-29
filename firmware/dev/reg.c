/*
 * reg.c —— 设备注册表实现
 */
#include "reg.h"

#define DEV_TABLE_SIZE   8U

static dev_entry_t s_devs[DEV_TABLE_SIZE];
static size_t      s_count;

static const dev_entry_t *find_by_id(uint32_t id)
{
    for (size_t i = 0; i < DEV_TABLE_SIZE; i++) {
        if (s_devs[i].used && s_devs[i].dev_id == id) {
            return &s_devs[i];
        }
    }
    return NULL;
}

static void copy_name(char *dst, const char *src)
{
    size_t i = 0U;
    while (i < DEV_NAME_LEN - 1U && src[i] != '\0') {
        dst[i] = src[i];
        i++;
    }
    dst[i] = '\0';
}

void dev_init(void)
{
    for (size_t i = 0; i < DEV_TABLE_SIZE; i++) {
        s_devs[i].used = false;
        s_devs[i].dev_id = 0U;
        s_devs[i].name[0] = '\0';
        s_devs[i].driver = NULL;
        s_devs[i].cap = DEV_INVALID_CAP;
        s_devs[i].active = false;
    }
    s_count = 0U;
}

bool dev_register(uint32_t id, const char *name, const driver_t *drv, int cap)
{
    if (name == NULL || name[0] == '\0') {
        return false;
    }
    if (find_by_id(id) != NULL) {
        return false;                     /* ID 重复 */
    }

    for (size_t i = 0; i < DEV_TABLE_SIZE; i++) {
        if (!s_devs[i].used) {
            s_devs[i].used   = true;
            s_devs[i].dev_id = id;
            copy_name(s_devs[i].name, name);
            s_devs[i].driver = drv;
            s_devs[i].cap    = cap;
            s_devs[i].active = true;
            s_count++;
            return true;
        }
    }
    return false;                         /* 表满 */
}

bool dev_unregister(uint32_t id)
{
    for (size_t i = 0; i < DEV_TABLE_SIZE; i++) {
        if (s_devs[i].used && s_devs[i].dev_id == id) {
            s_devs[i].used   = false;
            s_devs[i].active = false;
            s_devs[i].driver = NULL;
            s_devs[i].cap    = DEV_INVALID_CAP;
            s_devs[i].name[0] = '\0';
            s_count--;
            return true;
        }
    }
    return false;                         /* 幂等 */
}

const dev_entry_t *dev_lookup(uint32_t id)
{
    return find_by_id(id);
}

bool dev_accessible(uint32_t id, int cap)
{
    const dev_entry_t *e = find_by_id(id);
    if (e == NULL || !e->active) {
        return false;
    }
    if (e->cap == DEV_INVALID_CAP) {
        return true;                      /* 无能力要求的公开设备 */
    }
    return e->cap == cap;
}

size_t dev_count(void)
{
    return s_count;
}

bool dev_is_clean(void)
{
    return s_count == 0U;
}
