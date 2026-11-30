/*
 * monitor.c —— 元监控器实现
 */
#include "monitor.h"

#include "hal.h"
#include "pmm.h"
#include "cap.h"
#include "task.h"
#include "reg.h"
#include "bus.h"

static mon_snapshot_t s_snapshot;
static size_t         s_sample_count;
static size_t         s_fault_count;

void mon_init(void)
{
    s_sample_count = 0U;
    s_fault_count  = 0U;
}

const mon_snapshot_t *mon_sample(void)
{
    mon_snapshot_t *s = &s_snapshot;

    s->pmm_total   = pmm_total_pages();
    s->pmm_free    = pmm_free_pages();
    s->cap_used    = cap_used_count();
    s->task_count  = task_count();
    s->dev_count   = dev_count();
    s->bus_bound   = bus_bound_count();
    s->bus_arena   = bus_arena_used();

    s->pmm_ok      = pmm_is_clean();
    s->cap_ok      = cap_is_clean();
    s->task_ok     = task_is_clean();
    s->dev_ok      = dev_is_clean();
    s->bus_ok      = bus_is_clean();

    s->tick        = hal_get_tick();
    s->healthy     = s->pmm_ok && s->cap_ok && s->task_ok &&
                     s->dev_ok && s->bus_ok;

    s_sample_count++;
    if (!s->healthy) {
        s_fault_count++;
    }
    return s;
}

bool mon_healthy(void)
{
    return s_snapshot.healthy;
}

void mon_report(void)
{
    const mon_snapshot_t *s = &s_snapshot;

    hal_uart_puts("--- meta monitor report ---\n");

    hal_uart_puts("pmm free/total: ");
    hal_hex((uint64_t)s->pmm_free);
    hal_uart_puts("/");
    hal_hex((uint64_t)s->pmm_total);
    hal_uart_putc('\n');

    hal_uart_puts("cap used: ");
    hal_hex((uint64_t)s->cap_used);
    hal_uart_putc('\n');

    hal_uart_puts("task count: ");
    hal_hex((uint64_t)s->task_count);
    hal_uart_putc('\n');

    hal_uart_puts("dev count: ");
    hal_hex((uint64_t)s->dev_count);
    hal_uart_putc('\n');

    hal_uart_puts("bus bound: ");
    hal_hex((uint64_t)s->bus_bound);
    hal_uart_puts("  arena: ");
    hal_hex((uint64_t)s->bus_arena);
    hal_uart_putc('\n');

    hal_uart_puts("tick: ");
    hal_hex(s->tick);
    hal_uart_putc('\n');

    hal_uart_puts("overall: ");
    hal_uart_puts(s->healthy ? "healthy\n" : "FAULT\n");
    hal_uart_puts("---------------------------\n");
}

size_t mon_sample_count(void)
{
    return s_sample_count;
}

size_t mon_fault_count(void)
{
    return s_fault_count;
}

bool mon_is_clean(void)
{
    return s_sample_count == 0U && s_fault_count == 0U;
}
