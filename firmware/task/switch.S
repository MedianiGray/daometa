/*
 * switch.S —— 任务入口跳板、内核上下文与任务的进出切换
 * 平台：QEMU virt (rv64gc, lp64)
 *
 * 任务首次运行经 task_trampoline 进入；task_run 用 enter_first_task 保存
 * 内核 callee-saved 上下文后 mret 到首个任务；全部普通任务退出时由
 * exit_to_kernel 恢复内核上下文，回到 task_run 的调用点。
 */
    .option norvc
    .section .text
    .align 4

/*
 * task_trampoline —— 任务首次被 mret 进入的跳板
 * 构造 frame 时约定 s0=entry、s1=arg；入口返回则退出当前任务。
 */
    .global task_trampoline
    .type   task_trampoline, @function
task_trampoline:
    call    task_reclaim_pending
    mv      a0, s1
    jalr    s0
    call    task_exit_current
    .size task_trampoline, .-task_trampoline

/*
 * enter_first_task(uint64_t *idle_ctx, uint64_t frame)
 *   a0 = 内核上下文（14 字：ra, s0–s11, sp），a1 = 首任务 frame
 */
    .align 4
    .global enter_first_task
    .type   enter_first_task, @function
enter_first_task:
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

    mv      sp, a1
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
    .size enter_first_task, .-enter_first_task

/*
 * exit_to_kernel(uint64_t frame, uint64_t *idle_ctx)
 *   a0 = 当前任务 frame（忽略），a1 = 内核上下文
 */
    .align 4
    .global exit_to_kernel
    .type   exit_to_kernel, @function
exit_to_kernel:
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
    .size exit_to_kernel, .-exit_to_kernel

/*
 * switch_to_frame(uint64_t frame)
 *   a0 = 目标 frame；不保存当前上下文，直接恢复并 mret
 */
    .align 4
    .global switch_to_frame
    .type   switch_to_frame, @function
switch_to_frame:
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
    .size switch_to_frame, .-switch_to_frame
