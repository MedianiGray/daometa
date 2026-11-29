/*
 * uart.c —— 16550 轮询串口驱动
 */
#include "hal.h"

#define UART_REG(off)   (*(volatile uint8_t *)(VIRT_UART0_BASE + (off)))

#define UART_RBR        0x00    /* 接收缓冲 */
#define UART_THR        0x00    /* 发送保持 */
#define UART_IER        0x01
#define UART_FCR        0x02
#define UART_LCR        0x03
#define UART_MCR        0x04
#define UART_LSR        0x05

#define LSR_DR          0x01    /* 数据就绪 */
#define LSR_THRE        0x20    /* 发送保持寄存器空 */
#define LCR_DLAB        0x80

void hal_uart_init(void)
{
    UART_REG(UART_LCR) = LCR_DLAB;
    UART_REG(0x00)     = 0x03; /* divisor 低字节（38400，QEMU 仅作约定） */
    UART_REG(0x01)     = 0x00; /* divisor 高字节 */
    UART_REG(UART_LCR) = 0x03; /* 8 数据位、无校验、1 停止位 */
    UART_REG(UART_FCR) = 0x07; /* 使能并清空收发 FIFO */
    UART_REG(UART_MCR) = 0x0B; /* DTR/RTS/OUT2 */
    UART_REG(UART_IER) = 0x00; /* 轮询模式，不使用串口中断 */
}

void hal_uart_putc(char c)
{
    while ((UART_REG(UART_LSR) & LSR_THRE) == 0) { }
    UART_REG(UART_THR) = (uint8_t)c;
    if (c == '\n') {
        while ((UART_REG(UART_LSR) & LSR_THRE) == 0) { }
        UART_REG(UART_THR) = '\r';
    }
}

int hal_uart_getc(void)
{
    return (UART_REG(UART_LSR) & LSR_DR) ? (int)UART_REG(UART_RBR) : -1;
}

void hal_uart_puts(const char *s)
{
    while (*s)
        hal_uart_putc(*s++);
}

void hal_hex(uint64_t v)
{
    static const char digits[] = "0123456789abcdef";
    char buf[19];
    int i = 18;
    buf[i--] = 0;
    do {
        buf[i--] = digits[v & 0xF];
        v >>= 4;
    } while (v && i >= 0);
    hal_uart_puts("0x");
    hal_uart_puts(&buf[i + 1]);
}
