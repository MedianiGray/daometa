/*
 * bus.c —— 平台总线框架实现
 */
#include "bus.h"
#include "reg.h"

static platform_device_t s_devices[BUS_MAX_DEVICES];
static size_t            s_device_count;

static platform_driver_t s_drivers[BUS_MAX_DRIVERS];
static size_t            s_driver_count;

static uint32_t          s_bound[BUS_MAX_DEVICES];   /* 已绑定注册的 dev_id */
static size_t            s_bound_count;

/* 实例上下文内存池：8 字节对齐的线性分配，无单独 free，destroy 时整体重置 */
static uint8_t           s_ctx_arena[BUS_CTX_ARENA_SIZE];
static size_t            s_arena_used;

static bool name_eq(const char *a, const char *b)
{
    if (a == NULL || b == NULL) {
        return false;
    }
    while (*a != '\0' && *b != '\0') {
        if (*a != *b) {
            return false;
        }
        a++;
        b++;
    }
    return *a == *b;
}

static void *arena_alloc(size_t size)
{
    size_t aligned = (size + 7U) & ~(size_t)7U;
    if (s_arena_used + aligned > BUS_CTX_ARENA_SIZE) {
        return NULL;                          /* 内存不足，调用方挂起该设备 */
    }
    void *p = &s_ctx_arena[s_arena_used];
    s_arena_used += aligned;
    return p;
}

static const platform_driver_t *find_driver(const char *name)
{
    for (size_t i = 0U; i < s_driver_count; i++) {
        if (name_eq(s_drivers[i].name, name)) {
            return &s_drivers[i];
        }
    }
    return NULL;
}

static bool device_id_exists(uint32_t dev_id)
{
    for (size_t i = 0U; i < s_device_count; i++) {
        if (s_devices[i].dev_id == dev_id) {
            return true;
        }
    }
    return false;
}

void bus_init(void)
{
    s_device_count = 0U;
    s_driver_count = 0U;
    s_bound_count  = 0U;
    s_arena_used   = 0U;
}

bool bus_add_device(const platform_device_t *dev)
{
    if (dev == NULL || dev->name == NULL || dev->name[0] == '\0') {
        return false;
    }
    if (device_id_exists(dev->dev_id)) {
        return false;                        /* dev_id 重复 */
    }
    if (s_device_count >= BUS_MAX_DEVICES) {
        return false;
    }
    s_devices[s_device_count++] = *dev;
    return true;
}

bool bus_register_driver(const platform_driver_t *drv)
{
    if (drv == NULL || drv->name == NULL || drv->name[0] == '\0' ||
        drv->driver == NULL) {
        return false;
    }
    if (find_driver(drv->name) != NULL) {
        return false;                        /* 同名驱动重复 */
    }
    if (s_driver_count >= BUS_MAX_DRIVERS) {
        return false;
    }
    s_drivers[s_driver_count++] = *drv;
    return true;
}

int bus_probe(void)
{
    int bound = 0;

    for (size_t i = 0U; i < s_device_count; i++) {
        const platform_device_t *dev = &s_devices[i];
        const platform_driver_t *drv = find_driver(dev->name);
        if (drv == NULL) {
            continue;                        /* 无驱动：挂起跳过 */
        }

        void *ctx = NULL;
        if (drv->ctx_size > 0U) {
            ctx = arena_alloc(drv->ctx_size);
            if (ctx == NULL) {
                continue;                    /* ctx 不足：挂起跳过 */
            }
        }

        if (drv->driver->probe != NULL) {
            int rc = drv->driver->probe(ctx, dev->config);
            if (rc != DEV_OK) {
                continue;                    /* probe 失败：不注册 */
            }
        }

        if (dev_register(dev->dev_id, dev->name, drv->driver, ctx, dev->cap)) {
            s_bound[s_bound_count++] = dev->dev_id;
            bound++;
        }
    }
    return bound;
}

void bus_destroy(void)
{
    for (size_t i = 0U; i < s_bound_count; i++) {
        dev_unregister(s_bound[i]);
    }
    s_device_count = 0U;
    s_driver_count = 0U;
    s_bound_count  = 0U;
    s_arena_used   = 0U;
}

size_t bus_bound_count(void)
{
    return s_bound_count;
}

size_t bus_arena_used(void)
{
    return s_arena_used;
}

bool bus_is_clean(void)
{
    return s_bound_count == 0U && s_arena_used == 0U;
}
