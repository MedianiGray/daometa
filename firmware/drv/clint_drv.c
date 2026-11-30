/*
 * clint_drv.c —— CLINT 定时器统一驱动适配
 * 把 HAL 的 CLINT 定时器包装成 driver_t：probe 初始化周期，ioctl 读取 tick 与周期。
 *
 * 裁剪说明：
 * - 定时器不是字符设备，read/write 不实现（指针为空），分发返回 DEV_ERR_NOSUPPORT。
 * - 中断仍由 HAL trap_handler 处理；驱动自身不挂 irq_handler。
 */
#include "hal.h"
#include "clint_drv.h"

static uint32_t s_interval_ms;

static int clint_probe(void *ctx, void *config)
{
    (void)ctx;
    uint32_t interval = 100U;

    if (config != NULL) {
        interval = ((const clint_config_t *)config)->interval_ms;
        if (interval == 0U) {
            return DEV_ERR_PARAM;
        }
    }
    s_interval_ms = interval;
    hal_timer_init(interval);
    return DEV_OK;
}

static int clint_ioctl(void *ctx, int cmd, void *args)
{
    (void)ctx;
    if (args == NULL) {
        return DEV_ERR_PARAM;
    }
    switch (cmd) {
    case CLINT_IOCTL_GET_TICK:
        *(uint64_t *)args = hal_get_tick();
        return DEV_OK;
    case CLINT_IOCTL_GET_INTERVAL:
        *(uint32_t *)args = s_interval_ms;
        return DEV_OK;
    default:
        return DEV_ERR_NOSUPPORT;
    }
}

const driver_t clint_driver = {
    .probe       = clint_probe,
    .read        = NULL,
    .write       = NULL,
    .ioctl       = clint_ioctl,
    .irq_handler = NULL
};
