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
        s_devs[i].ctx = NULL;
        s_devs[i].cap = DEV_INVALID_CAP;
        s_devs[i].active = false;
    }
    s_count = 0U;
}

bool dev_register(uint32_t id, const char *name, const driver_t *drv, void *ctx, int cap)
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
            s_devs[i].ctx    = ctx;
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
            s_devs[i].ctx    = NULL;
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

/* 统一授权：查找 → 激活 → 能力门槛；失败时通过 *err 返回负码 */
static const dev_entry_t *authorize(uint32_t id, int cap, int *err)
{
    const dev_entry_t *e = find_by_id(id);
    if (e == NULL) {
        *err = DEV_ERR_NOENT;
        return NULL;
    }
    if (!e->active) {
        *err = DEV_ERR_INACTIVE;
        return NULL;
    }
    if (e->cap != DEV_INVALID_CAP && e->cap != cap) {
        *err = DEV_ERR_DENIED;
        return NULL;
    }
    return e;
}

int dev_open(uint32_t id, int cap, void *config)
{
    int err;
    const dev_entry_t *e = authorize(id, cap, &err);
    if (e == NULL) {
        return err;
    }
    if (e->driver == NULL || e->driver->probe == NULL) {
        return DEV_ERR_NOSUPPORT;
    }
    return e->driver->probe(e->ctx, config);
}

int dev_read(uint32_t id, int cap, uint32_t offset, void *buf, size_t len)
{
    int err;
    const dev_entry_t *e = authorize(id, cap, &err);
    if (e == NULL) {
        return err;
    }
    if (buf == NULL) {
        return DEV_ERR_PARAM;
    }
    if (e->driver == NULL || e->driver->read == NULL) {
        return DEV_ERR_NOSUPPORT;
    }
    return e->driver->read(e->ctx, offset, buf, len);
}

int dev_write(uint32_t id, int cap, uint32_t offset, const void *buf, size_t len)
{
    int err;
    const dev_entry_t *e = authorize(id, cap, &err);
    if (e == NULL) {
        return err;
    }
    if (buf == NULL) {
        return DEV_ERR_PARAM;
    }
    if (e->driver == NULL || e->driver->write == NULL) {
        return DEV_ERR_NOSUPPORT;
    }
    return e->driver->write(e->ctx, offset, buf, len);
}

int dev_ioctl(uint32_t id, int cap, int cmd, void *args)
{
    int err;
    const dev_entry_t *e = authorize(id, cap, &err);
    if (e == NULL) {
        return err;
    }
    if (e->driver == NULL || e->driver->ioctl == NULL) {
        return DEV_ERR_NOSUPPORT;
    }
    return e->driver->ioctl(e->ctx, cmd, args);
}
