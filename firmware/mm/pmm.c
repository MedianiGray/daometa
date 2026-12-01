/*
 * pmm.c —— 位图物理页帧分配器（QEMU virt / RV64 M 模式）
 *
 * 管理区间：链接脚本给出的 [_heap_start, _heap_end)，位于固件映像与内核栈之上。
 * 位约定：1 = 已占用，0 = 空闲。首次适配（first-fit）扫描。
 * 设计原则：极简而用、有无相生——页可分配、可释放，全部释放后回到初始状态。
 */
#include "pmm.h"
#include "smp.h"

/* 与 linker.ld 中 RAM_BASE / RAM_SIZE 对应，作为位图上界的编译期约束 */
#define RAM_BASE_ADDR   0x80000000UL
#define RAM_SIZE_BYTES  0x00100000UL
#define MAX_PAGES       (RAM_SIZE_BYTES / PMM_PAGE_SIZE)
#define BMAP_WORDS      ((MAX_PAGES + 63U) / 64U)
#define PAGE_MASK       (PMM_PAGE_SIZE - 1U)

/* 链接脚本导出的区间符号（地址，不取内容） */
extern char _heap_start[];
extern char _heap_end[];

static uint64_t s_bitmap[BMAP_WORDS];
static uintptr_t s_start;
static uintptr_t s_end;
static size_t    s_total;
static size_t    s_used;
/* 位图两核共享：分配与释放必须互斥，否则两核会同时看到同一个 0 位、各分同一页 */
static smp_spin_t s_lock;

/*
 * 位图临界区必须「关中断 + 自旋锁」双保险。
 * 只上自旋锁会死锁：本核持锁时若被 tick 打断，中断里的调度切到另一个任务，
 * 那个任务一退出也要释放栈页 → 再次求同一把锁 → 自己等自己，整机静止。
 * 所以进临界区前先把自己的 MIE 存进局部变量并关掉，出来再按原值恢复。
 * 存的是「本次调用栈上的值」，不是全局嵌套计数——1.6.0 的教训正是全局计数
 * 在任务切换后会永远对不上账。
 */
#define MIE_BIT 8UL

static inline uint64_t irq_save(void)
{
    uint64_t m;
    __asm__ volatile("csrrc %0, mstatus, %1" : "=r"(m) : "r"(MIE_BIT));
    return m;
}

static inline void irq_restore(uint64_t m)
{
    if ((m & MIE_BIT) != 0U) {
        __asm__ volatile("csrs mstatus, %0" : : "r"(MIE_BIT));
    }
}

static inline bool page_aligned(uintptr_t addr)
{
    return (addr & PAGE_MASK) == 0U;
}

/* 校验地址落在管理区间且页对齐，返回页索引；非法返回 false */
static bool addr_to_index(uintptr_t addr, size_t *idx)
{
    if (addr < s_start || addr >= s_end) {
        return false;
    }
    if (!page_aligned(addr)) {
        return false;
    }
    size_t i = (addr - s_start) / PMM_PAGE_SIZE;
    if (i >= s_total) {
        return false;
    }
    *idx = i;
    return true;
}

static inline bool bit_test(size_t i)
{
    return (s_bitmap[i / 64U] >> (i % 64U)) & 1UL;
}

static inline void bit_set(size_t i)
{
    s_bitmap[i / 64U] |= (1UL << (i % 64U));
}

static inline void bit_clear(size_t i)
{
    s_bitmap[i / 64U] &= ~(1UL << (i % 64U));
}

void pmm_init(void)
{
    s_start = (uintptr_t)_heap_start;
    s_end   = (uintptr_t)_heap_end;

    /* 防御：保证起点页对齐 */
    s_start = (s_start + PAGE_MASK) & ~(uintptr_t)PAGE_MASK;

    s_total = (s_end - s_start) / PMM_PAGE_SIZE;
    if (s_total > MAX_PAGES) {
        s_total = MAX_PAGES;
    }

    for (size_t w = 0; w < BMAP_WORDS; w++) {
        s_bitmap[w] = 0UL;
    }
    s_used = 0U;
    smp_spin_init(&s_lock);
}

void *pmm_alloc_page(void)
{
    uint64_t irq = irq_save();
    smp_spin_lock(&s_lock);
    for (size_t w = 0; w < BMAP_WORDS; w++) {
        if (s_bitmap[w] == ~0UL) {
            continue;                 /* 该字全部占用 */
        }
        for (unsigned b = 0; b < 64U; b++) {
            size_t i = w * 64U + b;
            if (i >= s_total) {
                break;
            }
            if (!bit_test(i)) {
                bit_set(i);
                s_used++;
                smp_spin_unlock(&s_lock);
                irq_restore(irq);
                return (void *)(s_start + i * PMM_PAGE_SIZE);
            }
        }
    }
    smp_spin_unlock(&s_lock);
    irq_restore(irq);
    return NULL;                      /* 无空闲页 */
}

void pmm_free_page(void *page)
{
    uint64_t irq = irq_save();
    smp_spin_lock(&s_lock);
    uintptr_t addr = (uintptr_t)page;
    size_t i;
    if (!addr_to_index(addr, &i)) {
        smp_spin_unlock(&s_lock);
        irq_restore(irq);
        return;                       /* 非法地址：安全忽略 */
    }
    if (!bit_test(i)) {
        smp_spin_unlock(&s_lock);
        irq_restore(irq);
        return;                       /* 重复释放：幂等，不重复计数 */
    }
    bit_clear(i);
    s_used--;
    smp_spin_unlock(&s_lock);
    irq_restore(irq);
}

size_t pmm_total_pages(void)
{
    return s_total;
}

size_t pmm_free_pages(void)
{
    return s_total - s_used;
}

bool pmm_is_clean(void)
{
    return s_used == 0U;
}
