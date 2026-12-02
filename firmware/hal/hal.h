/*
 * hal.h —— 硬件抽象层接口（QEMU virt / RV64 M 模式）
 * 机制与策略分离：本层只提供原语，不含上层策略
 */
#ifndef DAOMETA_HAL_H
#define DAOMETA_HAL_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

/* ---- QEMU virt 内存映射 ---- */
#define VIRT_UART0_BASE     0x10000000UL   /* 16550 UART */
#define VIRT_CLINT_BASE     0x02000000UL
#define CLINT_MTIMECMP      (VIRT_CLINT_BASE + 0x4000UL)
#define CLINT_MTIME         (VIRT_CLINT_BASE + 0xBFF8UL)
/*
 * msip 的步长是 4 字节（mtimecmp 是 8 字节）——这是 CLINT 布局里最容易写错的一处。
 * 写成 +hart*8 会在 1 号核上落到 mtimecmp 的低半字，症状是「发 IPI 把别人的定时器改了」。
 */
#define CLINT_MSIP(hart)    (VIRT_CLINT_BASE + (uint64_t)(hart) * 4UL)
#define CLINT_TIMEBASE_HZ   10000000UL     /* QEMU virt 时间基准 10 MHz */

/* ---- 串口（16550） ---- */
void     hal_uart_init(void);
void     hal_uart_putc(char c);
int      hal_uart_getc(void);             /* 无字符返回 -1 */
void     hal_uart_puts(const char *s);

/* ---- 内核定时器（CLINT mtime） ---- */
void     hal_timer_init(uint32_t interval_ms);
void     hal_timer_deinit(void);          /* 空模式：可关闭（有无相生） */
void     hal_timer_attach(void);          /* 从核挂定时器：本核 mtimecmp + trap 入口 + 开中断 */
uint64_t hal_get_tick(void);
void     hal_delay_ms(uint32_t ms);
uint64_t hal_get_mtime(void);         /* 原始 CLINT mtime（10 MHz，跨核同源，可测微秒级间隔） */

/* ---- 中断 ---- */
void     hal_irq_enable(void);
void     hal_irq_disable(void);
uint64_t trap_handler(uint64_t frame_sp);  /* 返回目标 frame 指针，见 task.h */

/* ---- 控制台基础输出（供内核早期使用） ---- */
void     hal_hex(uint64_t v);

#endif /* DAOMETA_HAL_H */
