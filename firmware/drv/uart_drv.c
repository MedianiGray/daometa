/*
 * uart_drv.c —— 16550 UART 统一驱动适配
 * 把 HAL 的 16550 轮询原语包装成 driver_t 实例，纳入统一驱动接口分发。
 *
 * 阶段 1 裁剪说明：
 * - QEMU virt 当前仅单实例 UART0，ctx 暂未使用，保留参数以支持后续多实例。
 * - read 非阻塞：无数据立即返回已读字节数（0 表示当前无数据），避免在无输入时挂起。
 * - ioctl/irq_handler 不实现（指针为空），注册表分发时返回 DEV_ERR_NOSUPPORT。
 */
#include "hal.h"
#include "uart_drv.h"

static int uart_probe(void *ctx, void *config)
{
    (void)ctx;
    (void)config;
    hal_uart_init();
    return DEV_OK;
}

static int uart_read(void *ctx, uint32_t offset, void *buf, size_t len)
{
    (void)ctx;
    (void)offset;
    uint8_t *out = (uint8_t *)buf;
    size_t   got = 0U;

    while (got < len) {
        int ch = hal_uart_getc();
        if (ch < 0) {
            break;                          /* 无数据，非阻塞返回已读字节数 */
        }
        out[got++] = (uint8_t)ch;
    }
    return (int)got;
}

static int uart_write(void *ctx, uint32_t offset, const void *buf, size_t len)
{
    (void)ctx;
    (void)offset;
    const char *s = (const char *)buf;

    for (size_t i = 0U; i < len; i++) {
        hal_uart_putc(s[i]);
    }
    return DEV_OK;
}

const driver_t uart_driver = {
    .probe       = uart_probe,
    .read        = uart_read,
    .write       = uart_write,
    .ioctl       = NULL,
    .irq_handler = NULL
};
