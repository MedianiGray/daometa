/*
 * switch.S —— 协作式上下文切换与任务入口跳板
 * 平台：QEMU virt (rv64gc, lp64)
 *
 * 依据 RISC-V 标准调用约定：被调用方保存寄存器为 s0–s11 与 sp；
 * 切换点的返回地址 ra 也需保存。调用方保存寄存器（a/t 系列）由各任务
 * 自身的 C 栈帧负责，故上下文只需保存 ra、s0–s11、sp 共 14 个字。
 */
    .option norvc
    .section .text
    .align 4

/*
 * void ctx_switch(uint64_t *from, uint64_t *to)
 *   a0 = 源上下文数组地址，a1 = 目标上下文数组地址
 */
    .global ctx_switch
    .type   ctx_switch, @function
ctx_switch:
    sd      ra,   0*8(a0)
    sd      s0,   1*8(a0)
    sd      s1,   2*8(a0)
    sd      s2,   3*8(a0)
    sd      s3,   4*8(a0)
    sd      s4,   5*8(a0)
    sd      s5,   6*8(a0)
    sd      s6,   7*8(a0)
    sd      s7,   8*8(a0)
    sd      s8,   9*8(a0)
    sd      s9,  10*8(a0)
    sd      s10, 11*8(a0)
    sd      s11, 12*8(a0)
    sd      sp,  13*8(a0)

    ld      ra,   0*8(a1)
    ld      s0,   1*8(a1)
    ld      s1,   2*8(a1)
    ld      s2,   3*8(a1)
    ld      s3,   4*8(a1)
    ld      s4,   5*8(a1)
    ld      s5,   6*8(a1)
    ld      s6,   7*8(a1)
    ld      s7,   8*8(a1)
    ld      s8,   9*8(a1)
    ld      s9,  10*8(a1)
    ld      s10, 11*8(a1)
    ld      s11, 12*8(a1)
    ld      sp,  13*8(a1)
    ret
    .size ctx_switch, .-ctx_switch

/*
 * task_trampoline —— 任务首次被切换进入时的跳板
 * 初始化上下文时约定：s0 = 任务入口 entry，s1 = 入口参数 arg。
 * 入口函数正常不应返回；若返回则退出当前任务并重新调度。
 */
    .align 4
    .global task_trampoline
    .type   task_trampoline, @function
task_trampoline:
    call    task_reclaim_pending     /* 回收上一个已退出任务的栈 */
    mv      a0, s1                  /* 入口参数 */
    jalr    s0                      /* 调用 entry(arg) */
    call    task_exit_current       /* entry 返回：退出当前任务 */
    .size task_trampoline, .-task_trampoline
