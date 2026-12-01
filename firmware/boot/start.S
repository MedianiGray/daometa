/*
 * start.S —— RISC-V M 模式启动与异常入口
 * 平台：QEMU virt (rv64gc)
 */
    .section .text.boot, "ax"
    .option norvc            /* 禁用压缩指令，保证函数入口 4 字节对齐 */
    .global _start
_start:
    /* 1. 先设置全局指针 gp（后续被 relax 的 la 指令依赖它） */
.option push
.option norelax
    la      gp, __global_pointer$
.option pop

    /* 1.5 多 hart 分流：QEMU 每个 hart 都从复位向量进来，只有 0 号走主核路径。
       其余 hart 必须立刻分走，否则会与主核争同一块栈、重复清 BSS。 */
    csrr    t0, mhartid
    bnez    t0, _secondary_start

    /* 2. 清 BSS */
    la      t0, _bss_start
    la      t1, _bss_end
1:  bgeu    t0, t1, 2f
    sd      zero, (t0)
    addi    t0, t0, 8
    j       1b
2:
    /* 3. 设置内核栈 */
    la      sp, _stack_top

    /* 4. 进入 C 世界 */
    call    main

    /* main 不应返回；兜底停核 */
3:  wfi
    j       3b

/*
 * 异常 / 中断入口：在当前任务栈上保存完整 trap frame（32 字），
 * 把 frame 指针交给 C 处理；C 返回目标 frame 指针，切换 sp 后恢复，
 * 从而可在中断内完成任务切换。
 */
    .align 4
    .global _trap_entry
_trap_entry:
    addi    sp, sp, -256
    sd      ra,   0*8(sp)
    sd      gp,   1*8(sp)
    sd      tp,   2*8(sp)
    sd      t0,   3*8(sp)
    sd      t1,   4*8(sp)
    sd      t2,   5*8(sp)
    sd      s0,   6*8(sp)
    sd      s1,   7*8(sp)
    sd      a0,   8*8(sp)
    sd      a1,   9*8(sp)
    sd      a2,  10*8(sp)
    sd      a3,  11*8(sp)
    sd      a4,  12*8(sp)
    sd      a5,  13*8(sp)
    sd      a6,  14*8(sp)
    sd      a7,  15*8(sp)
    sd      s2,  16*8(sp)
    sd      s3,  17*8(sp)
    sd      s4,  18*8(sp)
    sd      s5,  19*8(sp)
    sd      s6,  20*8(sp)
    sd      s7,  21*8(sp)
    sd      s8,  22*8(sp)
    sd      s9,  23*8(sp)
    sd      s10, 24*8(sp)
    sd      s11, 25*8(sp)
    sd      t3,  26*8(sp)
    sd      t4,  27*8(sp)
    sd      t5,  28*8(sp)
    sd      t6,  29*8(sp)
    csrr    t0, mepc
    sd      t0, 30*8(sp)
    csrr    t0, mstatus
    sd      t0, 31*8(sp)

    mv      a0, sp
    call    trap_handler            /* 返回目标 frame 指针 */
    mv      sp, a0

    ld      ra,   0*8(sp)
    ld      gp,   1*8(sp)
    ld      tp,   2*8(sp)
    ld      t0,   3*8(sp)
    ld      t1,   4*8(sp)
    ld      t2,   5*8(sp)
    ld      s0,   6*8(sp)
    ld      s1,   7*8(sp)
    ld      a0,   8*8(sp)
    ld      a1,   9*8(sp)
    ld      a2,  10*8(sp)
    ld      a3,  11*8(sp)
    ld      a4,  12*8(sp)
    ld      a5,  13*8(sp)
    ld      a6,  14*8(sp)
    ld      a7,  15*8(sp)
    ld      s2,  16*8(sp)
    ld      s3,  17*8(sp)
    ld      s4,  18*8(sp)
    ld      s5,  19*8(sp)
    ld      s6,  20*8(sp)
    ld      s7,  21*8(sp)
    ld      s8,  22*8(sp)
    ld      s9,  23*8(sp)
    ld      s10, 24*8(sp)
    ld      s11, 25*8(sp)
    ld      t3,  26*8(sp)
    ld      t4,  27*8(sp)
    ld      t5,  28*8(sp)
    ld      t6,  29*8(sp)
    ld      t0, 30*8(sp)
    csrw    mepc, t0
    ld      t0, 31*8(sp)
    csrw    mstatus, t0
    addi    sp, sp, 256
    mret

/*
 * 从核启动：本项只支持双核。
 *   1 号核 → 换到专属栈、装一副只停不走的 trap 入口，进入 C 世界等主核放行；
 *   >=2 号核 → 直接停住，避免多核抢同一块栈。
 */
    .align 4
    .global _secondary_start
_secondary_start:
    li      t1, 1
    bne     t0, t1, 6f
    la      sp, _smp_stack_top
    la      t1, _smp_trap_park
    csrw    mtvec, t1
    mv      a0, t0
    call    smp_secondary_main
6:  wfi
    j       6b

/* 从核若发生异常，停在这里而不是跳到 0 —— 便于串口日志定位 */
    .align 4
_smp_trap_park:
    j       _smp_trap_park
