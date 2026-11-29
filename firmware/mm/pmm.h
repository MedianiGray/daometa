/*
 * pmm.h —— 物理内存管理（Physical Memory Manager）
 * 阶段 0 最底层：4 KiB 页帧的位图分配器。
 * 机制与策略分离：本层只负责页帧的分配/回收/统计，不做虚拟地址映射。
 */
#ifndef DAOMETA_PMM_H
#define DAOMETA_PMM_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

#define PMM_PAGE_SIZE   4096U          /* 标准 4 KiB 页 */

/* 初始化位图，标记固件映像与栈占用之外的页为空闲 */
void     pmm_init(void);

/* 分配一个空闲页，返回页首物理地址；无空闲页返回 NULL */
void    *pmm_alloc_page(void);

/* 释放页帧；非法地址与重复释放被安全忽略（幂等） */
void     pmm_free_page(void *page);

size_t   pmm_total_pages(void);         /* 纳入管理的总页数 */
size_t   pmm_free_pages(void);          /* 当前空闲页数 */
bool     pmm_is_clean(void);            /* 是否全部页已释放、回到初始状态 */

#endif /* DAOMETA_PMM_H */
