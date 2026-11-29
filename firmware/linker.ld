/*
 * 链接脚本 —— QEMU virt (RV64)
 * DRAM 基址 0x80000000，固件加载于 0x80000000
 */
OUTPUT_ARCH(riscv)
ENTRY(_start)

RAM_BASE = 0x80000000;
RAM_SIZE = 0x00100000;          /* 固件自身可用 1 MiB */
STACK_SIZE = 0x4000;            /* 16 KiB 内核栈 */

SECTIONS
{
    . = RAM_BASE;
    _text_start = .;

    .text : {
        KEEP(*(.text.boot))
        *(.text .text.*)
    }
    _text_end = .;

    . = ALIGN(8);
    _rodata_start = .;
    .rodata : {
        *(.rodata .rodata.*)
        *(.srodata .srodata.*)
    }
    _rodata_end = .;

    . = ALIGN(8);
    _data_start = .;
    __global_pointer$ = . + 0x800;   /* GP 相对寻址（±2 KiB）锚点 */
    .data : {
        *(.data .data.*)
        *(.sdata .sdata.*)
    }
    _data_end = .;

    . = ALIGN(8);
    _bss_start = .;
    .bss : {
        *(.bss .bss.*)
        *(.sbss .sbss.*)
        *(COMMON)
    }
    _bss_end = .;

    . = ALIGN(16);
    _stack_top = . + STACK_SIZE;

    /* 物理页分配器管理区间：栈顶之上按页对齐，到固件安全 RAM 边界 */
    _heap_start = ALIGN(_stack_top, 0x1000);
    _heap_end   = RAM_BASE + RAM_SIZE;

    /DISCARD/ : {
        *(.comment)
        *(.note .note.*)
        *(.eh_frame .eh_frame.*)
    }
}
