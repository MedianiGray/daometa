/*
 * 链接脚本 —— QEMU virt (RV64)
 * DRAM 基址 0x80000000，固件加载于 0x80000000
 * 显式 PHDRS 权限：text=RX(5)、rodata=R(4)、data/bss=RW(6)，避免 RWX LOAD 段
 */
OUTPUT_ARCH(riscv)
ENTRY(_start)

RAM_BASE = 0x80000000;
RAM_SIZE = 0x00100000;          /* 固件自身可用 1 MiB */
STACK_SIZE = 0x4000;            /* 16 KiB 内核栈 */
SMP_STACK_SIZE = 0x4000;        /* 16 KiB 从核栈（紧随主栈之上，不重叠） */

PHDRS
{
    text   PT_LOAD FLAGS(5);     /* PF_R=4 | PF_X=1 */
    rodata PT_LOAD FLAGS(4);     /* PF_R=4 */
    data   PT_LOAD FLAGS(6);     /* PF_R=4 | PF_W=2 */
}

SECTIONS
{
    . = RAM_BASE;
    _text_start = .;

    .text : {
        KEEP(*(.text.boot))
        *(.text .text.*)
    } :text
    _text_end = .;

    . = ALIGN(0x1000);
    _rodata_start = .;
    .rodata : {
        *(.rodata .rodata.*)
        *(.srodata .srodata.*)
    } :rodata
    _rodata_end = .;

    . = ALIGN(0x1000);
    _data_start = .;
    __global_pointer$ = . + 0x800;   /* GP 相对寻址（±2 KiB）锚点 */
    .data : {
        *(.data .data.*)
        *(.sdata .sdata.*)
    } :data
    _data_end = .;

    . = ALIGN(8);
    _bss_start = .;
    .bss : {
        *(.bss .bss.*)
        *(.sbss .sbss.*)
        *(COMMON)
    } :data
    _bss_end = .;

    /*
     * 两副栈必须真正占地址：只写 `_x = . + N` 是「纯符号赋值」，. 并不前进，
     * 主核栈顶与从核栈顶会落在同一地址，两块栈完全重叠——从核一进中断压 frame
     * 就踩穿主核的内核栈。1.17.0 只让从核跑锁测试（栈用得浅、又不并发调度），
     * 所以一直没暴露；一旦两核同时跑任务就会乱跳。
     */
    .stack (NOLOAD) : {
        . = ALIGN(16);
        . += STACK_SIZE;
        _stack_top = .;
        . += SMP_STACK_SIZE;
        _smp_stack_top = .;
    }

    /* 物理页分配器管理区间：两副栈之上按页对齐，到固件安全 RAM 边界 */
    _heap_start = ALIGN(_smp_stack_top, 0x1000);
    _heap_end   = RAM_BASE + RAM_SIZE;

    /DISCARD/ : {
        *(.comment)
        *(.note .note.*)
        *(.eh_frame .eh_frame.*)
    }
}
