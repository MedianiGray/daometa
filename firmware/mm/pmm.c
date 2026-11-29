/*
 * pmm.c —— 位图物理页帧分配器（QEMU virt / RV64 M 模式）
 *
 * 管理区间：链接脚本给出的 [_heap_start, _heap_end)，位于固件映像与内核栈之上。
 * 位约定：1 = 已占用，0 = 空闲。首次适配（first-fit）扫描。
 * 设计原则：极简而用、有无相生——页可分配、可释放，全部释放后回到初始状态。
 */
#include "pmm.h"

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
}

void *pmm_alloc_page(void)
{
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
                return (void *)(s_start + i * PMM_PAGE_SIZE);
            }
        }
    }
    return NULL;                      /* 无空闲页 */
}

void pmm_free_page(void *page)
{
    uintptr_t addr = (uintptr_t)page;
    size_t i;
    if (!addr_to_index(addr, &i)) {
        return;                       /* 非法地址：安全忽略 */
    }
    if (!bit_test(i)) {
        return;                       /* 重复释放：幂等，不重复计数 */
    }
    bit_clear(i);
    s_used--;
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
