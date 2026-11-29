/*
 * main.c —— P0-1 最小固件入口：验证启动、串口、定时器
 */
#include "hal.h"

#define DAOMETA_VERSION     "0.1.0"
#define TICK_INTERVAL_MS    100U

static void banner(void)
{
    hal_uart_puts("============================================\n");
    hal_uart_puts("  DaoMeta (SiliconMeta) bare-metal firmware\n");
    hal_uart_puts("  version: ");
    hal_uart_puts(DAOMETA_VERSION);
    hal_uart_puts("  platform: QEMU virt / RV64 M-mode\n");
    hal_uart_puts("============================================\n");
}

void main(void)
{
    hal_uart_init();
    banner();
    hal_uart_puts("DAOMETA boot ok\n");

    hal_timer_init(TICK_INTERVAL_MS);
    hal_uart_puts("timer started, interval 100 ms\n");

    uint64_t last_second = 0;

    for (;;) {
        uint64_t tick = hal_get_tick();

        /* 每 10 个 tick（1 秒）输出一次心跳 */
        if (tick != last_second && (tick % 10U) == 0U) {
            last_second = tick;
            hal_uart_puts("tick: ");
            hal_hex(tick);
            hal_uart_putc('\n');
        }

        /* 串口轮询：回显输入；'q' 演示定时器关闭/重启（有无相生） */
        int ch = hal_uart_getc();
        if (ch >= 0) {
            hal_uart_puts("rx: ");
            hal_uart_putc((char)ch);
            hal_uart_putc('\n');
            if (ch == 'q') {
                hal_timer_deinit();
                hal_uart_puts("timer stopped (empty mode)\n");
                hal_delay_ms(500);
                hal_timer_init(TICK_INTERVAL_MS);
                hal_uart_puts("timer restarted\n");
            }
        }

        __asm__ volatile("wfi");
    }
}
