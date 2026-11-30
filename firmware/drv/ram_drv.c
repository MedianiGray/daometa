/*
 * ram_drv.c —— RAM 回环块设备统一驱动适配
 * 以实例上下文 ctx 持有私有缓冲区，支持按 offset 读写、越界拒绝与容量查询。
 *
 * 意义：
 * - 端到端使用 P1-1 引入的实例上下文：注册方分配 ram_ctx_t，注册表分发时回传。
 * - 不依赖外部输入，write 后 read 可确定性比对，是后续文件系统/块设备层的最小原型。
 */
#include <stdbool.h>
#include "ram_drv.h"

static int ram_probe(void *ctx, void *config)
{
    (void)config;
    ram_ctx_t *r = (ram_ctx_t *)ctx;
    if (r == NULL) {
        return DEV_ERR_PARAM;
    }
    for (size_t i = 0U; i < RAM_DEV_SIZE; i++) {
        r->buffer[i] = 0U;
    }
    return DEV_OK;
}

/* 检查 [off, off+len) 是否落在缓冲区内，同时避免 off+len 整数溢出 */
static bool in_range(uint32_t off, size_t len)
{
    if (off >= RAM_DEV_SIZE) {
        return false;
    }
    return len <= (size_t)(RAM_DEV_SIZE - off);
}

static int ram_write(void *ctx, uint32_t offset, const void *buf, size_t len)
{
    ram_ctx_t *r = (ram_ctx_t *)ctx;
    if (r == NULL || buf == NULL) {
        return DEV_ERR_PARAM;
    }
    if (!in_range(offset, len)) {
        return DEV_ERR_PARAM;
    }
    const uint8_t *b = (const uint8_t *)buf;
    for (size_t i = 0U; i < len; i++) {
        r->buffer[offset + i] = b[i];
    }
    return DEV_OK;
}

static int ram_read(void *ctx, uint32_t offset, void *buf, size_t len)
{
    ram_ctx_t *r = (ram_ctx_t *)ctx;
    if (r == NULL || buf == NULL) {
        return DEV_ERR_PARAM;
    }
    if (!in_range(offset, len)) {
        return DEV_ERR_PARAM;
    }
    uint8_t *b = (uint8_t *)buf;
    for (size_t i = 0U; i < len; i++) {
        b[i] = r->buffer[offset + i];
    }
    return DEV_OK;
}

static int ram_ioctl(void *ctx, int cmd, void *args)
{
    if (ctx == NULL || args == NULL) {
        return DEV_ERR_PARAM;
    }
    if (cmd == RAM_IOCTL_GET_CAPACITY) {
        *(uint32_t *)args = RAM_DEV_SIZE;
        return DEV_OK;
    }
    return DEV_ERR_NOSUPPORT;
}

const driver_t ram_driver = {
    .probe       = ram_probe,
    .read        = ram_read,
    .write       = ram_write,
    .ioctl       = ram_ioctl,
    .irq_handler = NULL
};
