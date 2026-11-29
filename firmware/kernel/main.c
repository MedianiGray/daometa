/*
 * main.c —— 固件入口：启动自检（串口 / 定时器 / 物理内存 / 能力令牌）+ 心跳主循环
 */
#include "hal.h"
#include "pmm.h"
#include "cap.h"

#define DAOMETA_VERSION     "0.3.0"
#define TICK_INTERVAL_MS    100U
#define SELFTEST_PAGES      4U

static void banner(void)
{
    hal_uart_puts("============================================\n");
    hal_uart_puts("  DaoMeta (SiliconMeta) bare-metal firmware\n");
    hal_uart_puts("  version: ");
    hal_uart_puts(DAOMETA_VERSION);
    hal_uart_puts("  platform: QEMU virt / RV64 M-mode\n");
    hal_uart_puts("============================================\n");
}

/* P0-2 自检：分配若干页、写入标记、全部释放，校验回到初始状态（有无相生） */
static void selftest_pmm(void)
{
    void *pages[SELFTEST_PAGES];

    pmm_init();
    hal_uart_puts("pmm: total ");
    hal_hex(pmm_total_pages());
    hal_uart_puts(" pages, free ");
    hal_hex(pmm_free_pages());
    hal_uart_putc('\n');

    for (size_t i = 0; i < SELFTEST_PAGES; i++) {
        pages[i] = pmm_alloc_page();
        if (pages[i] == NULL) {
            hal_uart_puts("pmm: alloc failed at index ");
            hal_hex(i);
            hal_uart_putc('\n');
            return;
        }
        *(volatile uint64_t *)pages[i] = 0xDA000000UL + i;
    }
    hal_uart_puts("pmm: allocated ");
    hal_hex(SELFTEST_PAGES);
    hal_uart_puts(" pages, free ");
    hal_hex(pmm_free_pages());
    hal_uart_putc('\n');

    for (size_t i = 0; i < SELFTEST_PAGES; i++) {
        pmm_free_page(pages[i]);
    }
    hal_uart_puts("pmm: released all, free ");
    hal_hex(pmm_free_pages());
    hal_uart_putc('\n');

    if (pmm_is_clean()) {
        hal_uart_puts("pmm clean\n");
    } else {
        hal_uart_puts("pmm LEAK\n");
    }
}

static void print_check(const char *label, bool ok)
{
    hal_uart_puts(label);
    hal_uart_puts(ok ? "ok" : "deny");
    hal_uart_putc('\n');
}

/* P0-3 自检：签发/复制/委托/撤销能力令牌，绑定一页帧，校验权限与撤销回收 */
static void selftest_cap(void)
{
    cap_init();
    hal_uart_puts("cap: initialized, used ");
    hal_hex(cap_used_count());
    hal_uart_putc('\n');

    void *page = pmm_alloc_page();
    if (page == NULL) {
        hal_uart_puts("cap: page alloc failed\n");
        return;
    }

    cap_id_t a = cap_create(0, (uint64_t)page,
                             CAP_RIGHT_READ | CAP_RIGHT_WRITE | CAP_RIGHT_DELEG, 0);
    if (a == CAP_INVALID) {
        hal_uart_puts("cap: create A failed\n");
        pmm_free_page(page);
        return;
    }

    print_check("cap A read+write: ",
                cap_validate(a, CAP_RIGHT_READ | CAP_RIGHT_WRITE));

    cap_id_t b = cap_copy(a);
    cap_id_t c = cap_delegate(a, CAP_RIGHT_READ);   /* 剥离写与委托权 */

    print_check("cap C write (expect deny): ", cap_validate(c, CAP_RIGHT_WRITE));
    print_check("cap C read  (expect ok):  ", cap_validate(c, CAP_RIGHT_READ));

    cap_revoke(a);
    print_check("cap A after revoke (expect deny): ", cap_validate(a, CAP_RIGHT_READ));

    cap_revoke(b);
    cap_revoke(c);
    pmm_free_page(page);

    hal_uart_puts("cap: released all, used ");
    hal_hex(cap_used_count());
    hal_uart_putc('\n');

    if (cap_is_clean() && pmm_is_clean()) {
        hal_uart_puts("cap clean\n");
    } else {
        hal_uart_puts("cap LEAK\n");
    }
}

void main(void)
{
    hal_uart_init();
    banner();
    hal_uart_puts("DAOMETA boot ok\n");

    selftest_pmm();
    selftest_cap();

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
