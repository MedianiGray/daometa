/*
 * main.c —— 固件入口：启动自检（串口 / 定时器 / 内存 / 能力 / 调度 / IPC）+ 心跳主循环
 */
#include "hal.h"
#include "smp.h"
#include "pmm.h"
#include "cap.h"
#include "task.h"
#include "mq.h"
#include "reg.h"
#include "uart_drv.h"
#include "clint_drv.h"
#include "ram_drv.h"
#include "bus.h"
#include "monitor.h"
#include "sync.h"

#define DAOMETA_VERSION     "1.22.0"
#define TICK_INTERVAL_MS    100U
#define SELFTEST_PAGES      4U

/*
 * 自检里 task_create 的 arg 只是"区分标记"，从不解引用；显式经 uintptr_t 转一次，
 * 免得静态分析把它当成跨平台指针问题（cppcheck intToPointerCast）。
 */
static void *arg_tag(uintptr_t tag)
{
    return (void *)tag;
}

static void banner(void)
{
    hal_uart_puts("============================================\n");
    hal_uart_puts("  DaoMeta (SiliconMeta) bare-metal firmware\n");
    hal_uart_puts("  version: ");
    hal_uart_puts(DAOMETA_VERSION);
    hal_uart_puts("  platform: QEMU virt / RV64 M-mode\n");
    hal_uart_puts("============================================\n");
}

/* P0-2 自检：分配若干页、写入标记、全部释放，校验回到初始状态（有无相生） */
static void selftest_pmm(void)
{
    void *pages[SELFTEST_PAGES];

    pmm_init();
    hal_uart_puts("pmm: total ");
    hal_hex(pmm_total_pages());
    hal_uart_puts(" pages, free ");
    hal_hex(pmm_free_pages());
    hal_uart_putc('\n');

    for (size_t i = 0; i < SELFTEST_PAGES; i++) {
        pages[i] = pmm_alloc_page();
        if (pages[i] == NULL) {
            hal_uart_puts("pmm: alloc failed at index ");
            hal_hex(i);
            hal_uart_putc('\n');
            return;
        }
        *(volatile uint64_t *)pages[i] = 0xDA000000UL + i;
    }
    hal_uart_puts("pmm: allocated ");
    hal_hex(SELFTEST_PAGES);
    hal_uart_puts(" pages, free ");
    hal_hex(pmm_free_pages());
    hal_uart_putc('\n');

    for (size_t i = 0; i < SELFTEST_PAGES; i++) {
        pmm_free_page(pages[i]);
    }
    hal_uart_puts("pmm: released all, free ");
    hal_hex(pmm_free_pages());
    hal_uart_putc('\n');

    if (pmm_is_clean()) {
        hal_uart_puts("pmm clean\n");
    } else {
        hal_uart_puts("pmm LEAK\n");
    }
}

static void q_print_dec(uint32_t v);

static void print_check(const char *label, bool ok)
{
    hal_uart_puts(label);
    hal_uart_puts(ok ? "ok" : "deny");
    hal_uart_putc('\n');
}

/* P0-3 自检：签发/复制/委托/撤销能力令牌，绑定一页帧，校验权限与撤销回收 */
static void selftest_cap(void)
{
    cap_init();
    hal_uart_puts("cap: initialized, used ");
    hal_hex(cap_used_count());
    hal_uart_putc('\n');

    void *page = pmm_alloc_page();
    if (page == NULL) {
        hal_uart_puts("cap: page alloc failed\n");
        return;
    }

    cap_id_t a = cap_create(0, (uint64_t)page,
                             CAP_RIGHT_READ | CAP_RIGHT_WRITE | CAP_RIGHT_DELEG, 0);
    if (a == CAP_INVALID) {
        hal_uart_puts("cap: create A failed\n");
        pmm_free_page(page);
        return;
    }

    print_check("cap A read+write: ",
                cap_validate(a, CAP_RIGHT_READ | CAP_RIGHT_WRITE));

    cap_id_t b = cap_copy(a);
    cap_id_t c = cap_delegate(a, CAP_RIGHT_READ);   /* 剥离写与委托权 */

    print_check("cap C write (expect deny): ", cap_validate(c, CAP_RIGHT_WRITE));
    print_check("cap C read  (expect ok):  ", cap_validate(c, CAP_RIGHT_READ));

    cap_revoke(a);
    print_check("cap A after revoke (expect deny): ", cap_validate(a, CAP_RIGHT_READ));

    cap_revoke(b);
    cap_revoke(c);
    pmm_free_page(page);

    hal_uart_puts("cap: released all, used ");
    hal_hex(cap_used_count());
    hal_uart_putc('\n');

    if (cap_is_clean() && pmm_is_clean()) {
        hal_uart_puts("cap clean\n");
    } else {
        hal_uart_puts("cap LEAK\n");
    }
}

static void dummy_entry(void *arg)
{
    (void)arg;                          /* 阶段 0 占位入口，实际执行体后续接入 */
}

/* P0-4 自检：任务状态流转 + 消息队列收发，消息携带能力句柄并回验 */
static void selftest_task_ipc(void)
{
    task_init();
    mq_init();

    void *page = pmm_alloc_page();
    if (page == NULL) {
        hal_uart_puts("task/ipc: page alloc failed\n");
        return;
    }
    cap_id_t cap = cap_create(0, (uint64_t)page, CAP_RIGHT_READ, 0);

    int t1 = task_create(dummy_entry, NULL, 1U, cap);
    int t2 = task_create(dummy_entry, NULL, 2U, MQ_INVALID);

    print_check("task t1 created (ready): ", task_state_of(t1) == TASK_READY);
    print_check("task t1 suspend: ", task_suspend(t1));
    print_check("task t1 suspended: ", task_state_of(t1) == TASK_SUSPENDED);
    print_check("task t1 resume: ", task_resume(t1));
    print_check("task t1 ready again: ", task_state_of(t1) == TASK_READY);

    int q = mq_create();
    hal_uart_puts("mq: created queue ");
    hal_hex((uint64_t)q);
    hal_uart_putc('\n');

    const char *hello = "hello";
    mq_msg_t msg;
    msg.type = 1U;
    msg.length = 5U;
    msg.sender_cap = cap;
    for (size_t i = 0; i < msg.length; i++) {
        msg.payload[i] = (uint8_t)hello[i];
    }
    print_check("mq send: ", mq_send(q, &msg));

    mq_msg_t out;
    bool recv_ok = mq_recv(q, &out);
    bool payload_ok = recv_ok && out.length == 5U;
    for (size_t i = 0; payload_ok && i < out.length; i++) {
        if (out.payload[i] != (uint8_t)hello[i]) {
            payload_ok = false;
        }
    }
    print_check("mq recv payload: ", payload_ok);
    print_check("mq carried cap valid: ", cap_validate(out.sender_cap, CAP_RIGHT_READ));

    task_exit(t1);
    task_exit(t2);
    mq_destroy(q);
    cap_revoke(cap);
    pmm_free_page(page);

    hal_uart_puts("task: used ");
    hal_hex(task_count());
    hal_uart_puts(", mq pending ");
    hal_hex(mq_pending(q));
    hal_uart_putc('\n');

    if (task_is_clean() && mq_is_clean() && cap_is_clean() && pmm_is_clean()) {
        hal_uart_puts("sched clean\n");
    } else {
        hal_uart_puts("sched LEAK\n");
    }
}

/* 阶段 0 占位驱动：函数指针均为空，真实驱动第 2 层接入 */
static const driver_t null_driver = {0};

/*
 * 名字比较按 C 串语义走：任一方到 '\0' 即停，双零才算相等。
 * 曾经写成「固定比较 DEV_NAME_LEN 字节」，当第二个参数是短字面量（如 "uart0"）
 * 时会读到字面量之外的内存——静态分析抓到的真实越界读，不是误报。
 */
static bool name_eq(const char *a, const char *b)
{
    if (a == NULL || b == NULL) {
        return false;
    }
    while (*a != '\0' && *b != '\0') {
        if (*a != *b) {
            return false;
        }
        a++;
        b++;
    }
    return *a == '\0' && *b == '\0';
}

/* P0-5 自检：注册/查找/访问校验/注销设备，对接能力令牌 */
static void selftest_dev(void)
{
    dev_init();

    void *page = pmm_alloc_page();
    if (page == NULL) {
        hal_uart_puts("dev: page alloc failed\n");
        return;
    }
    cap_id_t cap = cap_create(0, (uint64_t)page, CAP_RIGHT_READ, 0);

    const uint32_t UART0  = 1U;
    const uint32_t TIMER0 = 2U;
    dev_register(UART0,  "uart0",  &null_driver, NULL, cap);
    dev_register(TIMER0, "timer0", NULL,         NULL, DEV_INVALID_CAP);

    const dev_entry_t *u = dev_lookup(UART0);
    print_check("dev uart0 registered: ", u != NULL && name_eq(u->name, "uart0"));
    print_check("dev uart0 accessible (own cap): ", dev_accessible(UART0, cap));
    print_check("dev uart0 accessible (wrong cap): ", dev_accessible(UART0, 99));
    print_check("dev timer0 public: ", dev_accessible(TIMER0, DEV_INVALID_CAP));

    dev_unregister(UART0);
    dev_unregister(TIMER0);
    cap_revoke(cap);
    pmm_free_page(page);

    hal_uart_puts("dev: registered ");
    hal_hex(dev_count());
    hal_uart_putc('\n');

    if (dev_is_clean() && task_is_clean() && mq_is_clean() &&
        cap_is_clean() && pmm_is_clean()) {
        hal_uart_puts("dev clean\n");
    } else {
        hal_uart_puts("dev LEAK\n");
    }
}

/* P1-1 自检：统一驱动接口分发——真实 UART 驱动纳管、能力门槛、统一错误码 */
static void selftest_driver(void)
{
    dev_init();

    void *page = pmm_alloc_page();
    if (page == NULL) {
        hal_uart_puts("drv: page alloc failed\n");
        return;
    }
    cap_id_t cap = cap_create(0, (uint64_t)page,
                              CAP_RIGHT_READ | CAP_RIGHT_WRITE, 0);

    const uint32_t CON_ID = 3U;          /* 注册表已 dev_init，重置无残留 */
    const char mark[] = "drv: unified write path\n";
    const size_t mark_len = sizeof(mark) - 1U;

    print_check("drv register real device: ",
                dev_register(CON_ID, "console", &uart_driver, NULL, cap));
    print_check("drv open (probe): ",
                dev_open(CON_ID, cap, NULL) == DEV_OK);
    print_check("drv open wrong cap (expect deny): ",
                dev_open(CON_ID, 99, NULL) == DEV_ERR_DENIED);
    print_check("drv write via interface: ",
                dev_write(CON_ID, cap, 0U, mark, mark_len) == DEV_OK);
    print_check("drv write wrong cap (expect deny): ",
                dev_write(CON_ID, 99, 0U, mark, mark_len) == DEV_ERR_DENIED);
    print_check("drv ioctl unsupported: ",
                dev_ioctl(CON_ID, cap, 1, NULL) == DEV_ERR_NOSUPPORT);
    print_check("drv missing device noent: ",
                dev_write(404U, cap, 0U, mark, 1U) == DEV_ERR_NOENT);

    dev_unregister(CON_ID);
    print_check("drv after unregister noent: ",
                dev_open(CON_ID, cap, NULL) == DEV_ERR_NOENT);

    cap_revoke(cap);
    pmm_free_page(page);

    if (dev_is_clean() && cap_is_clean() && pmm_is_clean()) {
        hal_uart_puts("drv clean\n");
    } else {
        hal_uart_puts("drv LEAK\n");
    }
}

/* P1-2 自检：CLINT 定时器驱动 + RAM 回环驱动（实例上下文端到端使用） */
static void selftest_basic_drivers(void)
{
    dev_init();

    void *page = pmm_alloc_page();
    if (page == NULL) {
        hal_uart_puts("p12: page alloc failed\n");
        return;
    }
    cap_id_t cap = cap_create(0, (uint64_t)page,
                              CAP_RIGHT_READ | CAP_RIGHT_WRITE, 0);

    /* ---- CLINT 定时器驱动 ---- */
    const uint32_t CLINT_ID = 4U;
    clint_config_t clint_cfg = { .interval_ms = 100U };

    print_check("p12 clint register: ",
                dev_register(CLINT_ID, "clint", &clint_driver, NULL, cap));
    print_check("p12 clint probe: ",
                dev_open(CLINT_ID, cap, &clint_cfg) == DEV_OK);
    uint64_t tick = 0U;
    print_check("p12 clint get tick: ",
                dev_ioctl(CLINT_ID, cap, CLINT_IOCTL_GET_TICK, &tick) == DEV_OK);
    uint32_t interval = 0U;
    print_check("p12 clint get interval: ",
                dev_ioctl(CLINT_ID, cap, CLINT_IOCTL_GET_INTERVAL, &interval) == DEV_OK
                && interval == 100U);
    print_check("p12 clint write nosupport: ",
                dev_write(CLINT_ID, cap, 0U, &tick, 1U) == DEV_ERR_NOSUPPORT);
    print_check("p12 clint wrong cap deny: ",
                dev_open(CLINT_ID, 99, NULL) == DEV_ERR_DENIED);

    /* ---- RAM 回环驱动 ---- */
    static ram_ctx_t ram;
    const uint32_t RAM_ID = 5U;
    const char payload[] = "ram-loop-1234";
    const size_t plen = sizeof(payload) - 1U;
    uint8_t back[16];

    print_check("p12 ram register with ctx: ",
                dev_register(RAM_ID, "ramdisk", &ram_driver, &ram, cap));
    print_check("p12 ram probe: ",
                dev_open(RAM_ID, cap, NULL) == DEV_OK);
    print_check("p12 ram write: ",
                dev_write(RAM_ID, cap, 0U, payload, plen) == DEV_OK);
    print_check("p12 ram read: ",
                dev_read(RAM_ID, cap, 0U, back, plen) == DEV_OK);

    bool match = true;
    for (size_t i = 0U; i < plen; i++) {
        if (back[i] != (uint8_t)payload[i]) {
            match = false;
        }
    }
    print_check("p12 ram data match: ", match);

    const char at20[] = "AB";
    print_check("p12 ram offset write: ",
                dev_write(RAM_ID, cap, 20U, at20, sizeof(at20) - 1U) == DEV_OK);
    print_check("p12 ram offset read: ",
                dev_read(RAM_ID, cap, 20U, back, 2U) == DEV_OK
                && back[0] == 'A' && back[1] == 'B');

    print_check("p12 ram overflow reject: ",
                dev_write(RAM_ID, cap, RAM_DEV_SIZE, payload, 1U) == DEV_ERR_PARAM);

    uint32_t capacity = 0U;
    print_check("p12 ram capacity: ",
                dev_ioctl(RAM_ID, cap, RAM_IOCTL_GET_CAPACITY, &capacity) == DEV_OK
                && capacity == RAM_DEV_SIZE);
    print_check("p12 ram wrong cap deny: ",
                dev_read(RAM_ID, 99, 0U, back, 1U) == DEV_ERR_DENIED);

    dev_unregister(CLINT_ID);
    dev_unregister(RAM_ID);
    cap_revoke(cap);
    pmm_free_page(page);

    if (dev_is_clean() && cap_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p12 clean\n");
    } else {
        hal_uart_puts("p12 LEAK\n");
    }
}

/* P1-3 自检：平台总线枚举——驱动匹配、ctx 自动分配、无驱动挂起、统一销毁回收 */
static void selftest_bus(void)
{
    dev_init();
    bus_init();

    /* 平台驱动：uart/clint 无 ctx，ram 需 ram_ctx_t 大小的实例上下文 */
    const platform_driver_t drv_uart  = { "uart",    &uart_driver, 0U };
    const platform_driver_t drv_clint = { "clint",   &clint_driver, 0U };
    const platform_driver_t drv_ram   = { "ramdisk", &ram_driver, sizeof(ram_ctx_t) };

    print_check("bus register uart drv: ", bus_register_driver(&drv_uart));
    print_check("bus register clint drv: ", bus_register_driver(&drv_clint));
    print_check("bus register ram drv: ", bus_register_driver(&drv_ram));
    print_check("bus duplicate drv reject: ", !bus_register_driver(&drv_uart));

    /* 板级设备：3 个可匹配 + 1 个无驱动设备（应被挂起） */
    clint_config_t clint_cfg = { .interval_ms = 100U };
    const platform_device_t dev_uart = {
        "uart", 1U, VIRT_UART0_BASE, 0U, NULL, DEV_INVALID_CAP };
    const platform_device_t dev_clint = {
        "clint", 4U, 0U, 7U, &clint_cfg, DEV_INVALID_CAP };
    const platform_device_t dev_ram = {
        "ramdisk", 5U, 0U, 0U, NULL, DEV_INVALID_CAP };
    const platform_device_t dev_unknown = {
        "phantom", 6U, 0U, 0U, NULL, DEV_INVALID_CAP };

    print_check("bus add uart dev: ", bus_add_device(&dev_uart));
    print_check("bus add clint dev: ", bus_add_device(&dev_clint));
    print_check("bus add ram dev: ", bus_add_device(&dev_ram));
    print_check("bus add unknown dev: ", bus_add_device(&dev_unknown));
    print_check("bus duplicate dev reject: ", !bus_add_device(&dev_uart));

    /* 枚举：3 个绑定，unknown 无驱动被挂起 */
    int bound = bus_probe();
    print_check("bus probe bound 3: ", bound == 3);
    print_check("bus bound count: ", bus_bound_count() == 3U);
    print_check("bus uart auto-registered: ", dev_lookup(1U) != NULL);
    print_check("bus ram auto-registered: ", dev_lookup(5U) != NULL);
    print_check("bus unknown not registered: ", dev_lookup(6U) == NULL);

    /* 总线为 ram 分配的 ctx 真正可工作：写后读回 */
    const char payload[] = "bus-ctx-ok";
    const size_t plen = sizeof(payload) - 1U;
    uint8_t back[16];
    bool ctx_ok = dev_write(5U, DEV_INVALID_CAP, 0U, payload, plen) == DEV_OK
               && dev_read(5U, DEV_INVALID_CAP, 0U, back, plen) == DEV_OK;
    for (size_t i = 0U; ctx_ok && i < plen; i++) {
        if (back[i] != (uint8_t)payload[i]) {
            ctx_ok = false;
        }
    }
    print_check("bus ram ctx works: ", ctx_ok);
    print_check("bus arena used: ", bus_arena_used() == sizeof(ram_ctx_t));

    /* 销毁：全部注销、arena 重置、回到干净态 */
    bus_destroy();
    print_check("bus clean after destroy: ", bus_is_clean());
    print_check("bus all devices gone: ",
                dev_lookup(1U) == NULL && dev_lookup(5U) == NULL);
    print_check("bus registry clean: ", dev_is_clean());

    if (bus_is_clean() && dev_is_clean()) {
        hal_uart_puts("p13 clean\n");
    } else {
        hal_uart_puts("p13 LEAK\n");
    }
}

/* P1-4 自检：元监控器——快照指标一致性、健康/异常判定、报告输出、重置 */
static void selftest_monitor(void)
{
    /* 把各子系统置于已知干净基线 */
    pmm_init();
    cap_init();
    task_init();
    dev_init();
    bus_init();
    mon_init();

    /* 干净态采样：指标与子系统计数一致，整体健康 */
    const mon_snapshot_t *s = mon_sample();
    bool base_ok = s->pmm_free == pmm_free_pages() &&
                   s->pmm_total == pmm_total_pages() &&
                   s->cap_used == 0U && s->task_count == 0U &&
                   s->dev_count == 0U && s->bus_bound == 0U &&
                   s->bus_arena == 0U;
    print_check("mon clean snapshot matches: ", base_ok);
    print_check("mon healthy at clean baseline: ", mon_healthy());
    print_check("mon sample count 1: ", mon_sample_count() == 1U);

    /* 制造非干净态：签发一枚令牌，cap 不再干净，整体应转不健康 */
    cap_id_t c = cap_create(1UL, 0x10UL, CAP_RIGHT_READ, 0U);
    s = mon_sample();
    print_check("mon sees cap used: ", s->cap_used == 1U);
    print_check("mon detects fault: ", !mon_healthy());
    print_check("mon fault count: ", mon_fault_count() == 1U);

    /* 回收令牌后采样，整体恢复健康，异常计数保持不变 */
    cap_revoke(c);
    mon_sample();
    print_check("mon recovers healthy: ", mon_healthy());
    print_check("mon fault count stays 1: ", mon_fault_count() == 1U);

    /* 报告可正常输出 */
    mon_report();
    print_check("mon report emitted: ", true);

    /* 重置：监控器回到零采样干净态 */
    mon_init();
    print_check("mon clean after reset: ", mon_is_clean());

    if (mon_is_clean() && cap_is_clean() && bus_is_clean() && dev_is_clean()) {
        hal_uart_puts("p14 clean\n");
    } else {
        hal_uart_puts("p14 LEAK\n");
    }
}

/* P1-6 抢占式多任务：任务不主动 yield，靠定时器中断抢占交替；并验证阻塞延时 */
static volatile int s_preempt_a;
static volatile int s_preempt_b;
static volatile uint64_t s_delay_elapsed;

static void preempt_a(void *arg)
{
    int local = (int)(int64_t)arg;             /* 位于本任务独立栈 */
    for (int i = 0; i < 3; i++) {
        local += 10;
        s_preempt_a = local;
        hal_uart_puts("preempt A=");
        hal_hex((uint64_t)local);
        hal_uart_putc('\n');
        hal_delay_ms(150);                     /* 忙等，不 yield，期间被抢占 */
    }
}

static void preempt_b(void *arg)
{
    int local = (int)(int64_t)arg;
    uint64_t start = hal_get_tick();
    for (int i = 0; i < 3; i++) {
        local += 1;
        s_preempt_b = local;
        hal_uart_puts("preempt B=");
        hal_hex((uint64_t)local);
        hal_uart_putc('\n');
        if (i == 1) {
            hal_uart_puts("B delay 3 ticks\n");
            task_delay(3);                      /* 阻塞，期间 A 继续运行 */
            s_delay_elapsed = hal_get_tick() - start;
        } else {
            hal_delay_ms(150);
        }
    }
}

static void selftest_scheduling(void)
{
    task_init();
    s_preempt_a = 0;
    s_preempt_b = 0;
    s_delay_elapsed = 0;

    int a = task_create(preempt_a, arg_tag(100), 1U, -1);
    int b = task_create(preempt_b, arg_tag(200), 1U, -1);
    print_check("sched two tasks created: ", a >= 0 && b >= 0);

    task_run();

    /* A: 100 + 3*10 = 130；B: 200 + 3*1 = 203，证明独立栈与抢占切换完好 */
    print_check("sched preempt A own stack: ", s_preempt_a == 130);
    print_check("sched preempt B own stack: ", s_preempt_b == 203);
    print_check("sched blocking delay honored: ", s_delay_elapsed >= 3);
    print_check("sched all exited: ", task_is_clean());
    print_check("sched stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p16 clean\n");
    } else {
        hal_uart_puts("p16 LEAK\n");
    }
}

/* P1-7 同步原语：互斥锁消除抢占竞态、计数信号量做任务间同步 */
static mutex_t s_mtx;
static sem_t   s_sem;
static volatile int s_locked_counter;
static volatile int s_sem_steps;

#define MUTEX_ROUNDS 5
#define SEM_STEPS    3

static void mutex_worker(void *arg)
{
    int rounds = (int)(int64_t)arg;
    for (int i = 0; i < rounds; i++) {
        mutex_lock(&s_mtx);
        int v = s_locked_counter;
        hal_delay_ms(20);                     /* 持锁忙等，制造被抢占窗口 */
        s_locked_counter = v + 1;
        mutex_unlock(&s_mtx);
    }
}

static void sem_sender(void *arg)
{
    (void)arg;
    for (int i = 0; i < SEM_STEPS; i++) {
        hal_delay_ms(150);
        sem_post(&s_sem);
    }
}

static void sem_receiver(void *arg)
{
    (void)arg;
    for (int i = 0; i < SEM_STEPS; i++) {
        sem_wait(&s_sem);                     /* 无资源则阻塞，post 后唤醒 */
        s_sem_steps++;
    }
}

static void selftest_sync(void)
{
    task_init();
    mutex_init(&s_mtx);
    sem_init(&s_sem, 0, 0);
    s_locked_counter = 0;
    s_sem_steps = 0;

    int t1 = task_create(mutex_worker, (void *)(int64_t)MUTEX_ROUNDS, 1U, -1);
    int t2 = task_create(mutex_worker, (void *)(int64_t)MUTEX_ROUNDS, 1U, -1);
    int t3 = task_create(sem_sender, NULL, 1U, -1);
    int t4 = task_create(sem_receiver, NULL, 1U, -1);
    print_check("sync four tasks created: ",
                t1 >= 0 && t2 >= 0 && t3 >= 0 && t4 >= 0);

    task_run();

    /* 两任务各加 5 次，锁保护下无丢失更新，最终恰为 10 */
    print_check("mutex no lost update: ", s_locked_counter == (2 * MUTEX_ROUNDS));
    print_check("sem wait/post sync: ", s_sem_steps == SEM_STEPS);
    print_check("sync all exited: ", task_is_clean());
    print_check("sync stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p17 clean\n");
    } else {
        hal_uart_puts("p17 LEAK\n");
    }
}

/* P1-8 优先级调度：高优先级先执行、互斥锁优先级继承防反转、释放后恢复 */
static mutex_t s_pi_mtx;
static volatile uint32_t s_order[4];
static volatile uint32_t s_order_idx;
static volatile uint32_t s_inherited_prio;
static volatile uint32_t s_restored_prio;
static volatile bool     s_pi_high_ran;

static void order_high(void *arg)
{
    (void)arg;
    s_order[s_order_idx++] = 5U;            /* 高优先级应最先执行 */
}

static void order_low(void *arg)
{
    (void)arg;
    s_order[s_order_idx++] = 4U;
}

static void pi_high(void *arg)
{
    (void)arg;
    task_delay(2);                          /* 先睡，让低优先级拿到锁 */
    mutex_lock(&s_pi_mtx);                  /* 锁被持有：阻塞并触发继承 */
    s_pi_high_ran = true;
    mutex_unlock(&s_pi_mtx);
}

static void pi_low(void *arg)
{
    (void)arg;
    mutex_lock(&s_pi_mtx);
    hal_delay_ms(400);                      /* 持锁忙等，等高优先级到期抢占并阻塞 */
    s_inherited_prio = task_priority_of(task_current());  /* 此时应被继承提升到 3 */
    mutex_unlock(&s_pi_mtx);
    hal_delay_ms(5);
    s_restored_prio = task_priority_of(task_current());   /* 释放后应恢复为 1 */
}

static void selftest_priority(void)
{
    task_init();
    mutex_init(&s_pi_mtx);
    s_order_idx = 0U;
    s_inherited_prio = 0U;
    s_restored_prio = 0U;
    s_pi_high_ran = false;

    int o_hi = task_create(order_high, NULL, 5U, -1);
    int o_lo = task_create(order_low,  NULL, 4U, -1);
    int p_hi = task_create(pi_high,    NULL, 3U, -1);
    int p_lo = task_create(pi_low,     NULL, 1U, -1);
    print_check("prio four tasks created: ",
                o_hi >= 0 && o_lo >= 0 && p_hi >= 0 && p_lo >= 0);

    task_run();

    print_check("prio higher runs first: ",
                s_order[0] == 5U && s_order[1] == 4U);
    print_check("prio inheritance boosted: ", s_inherited_prio == 3U);
    print_check("prio restored on unlock: ", s_restored_prio == 1U);
    print_check("prio high task eventually ran: ", s_pi_high_ran);
    print_check("prio all exited: ", task_is_clean());
    print_check("prio stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p18 clean\n");
    } else {
        hal_uart_puts("p18 LEAK\n");
    }
}

/* P1-9 超时等待：等锁/等信号量可设时限，到期返回失败而不永久睡死 */
static mutex_t s_to_mtx;
static int     s_owner_tid = -1;
static volatile bool     s_mtx_timeout_seen;
static volatile uint64_t s_mtx_wait_ticks;
static volatile uint32_t s_owner_prio_after;
static volatile bool     s_mtx_retry_ok;
static volatile bool     s_sem_timeout_seen;
static volatile bool     s_sem_normal_ok;

/* 持锁 6 tick 后释放，制造一段锁被长期占用的窗口 */
static void to_owner(void *arg)
{
    (void)arg;
    mutex_lock(&s_to_mtx);
    s_owner_tid = task_current();
    task_delay(6);
    mutex_unlock(&s_to_mtx);
}

/* 先以 2 tick 限时抢锁（必超时），再以 12 tick 限时抢锁（应成功） */
static void to_waiter(void *arg)
{
    (void)arg;
    task_delay(1);                                        /* 先让持有者拿到锁 */
    uint64_t start = hal_get_tick();
    bool got = mutex_lock_timeout(&s_to_mtx, 2U);
    s_mtx_wait_ticks = hal_get_tick() - start;
    s_mtx_timeout_seen = !got;
    s_owner_prio_after = task_priority_of(s_owner_tid);   /* 等待者离开后应回落到原始值 1 */
    if (got) {
        mutex_unlock(&s_to_mtx);
        return;
    }
    bool retry = mutex_lock_timeout(&s_to_mtx, 12U);      /* 持有者 6 tick 后放锁，够用 */
    s_mtx_retry_ok = retry;
    if (retry) {
        mutex_unlock(&s_to_mtx);
    }
}

/* 无人投递时空等必超时；投递后再等应立刻成功 */
static void to_sem(void *arg)
{
    (void)arg;
    s_sem_timeout_seen = !sem_wait_timeout(&s_sem, 3U);   /* 无资源，返回 false → 超时成立 */
    sem_post(&s_sem);
    s_sem_normal_ok = sem_wait_timeout(&s_sem, 5U);       /* 已有资源，立即取到 */
}

static void selftest_timeout(void)
{
    /* 阶段一：互斥锁超时 */
    task_init();
    mutex_init(&s_to_mtx);
    s_owner_tid = -1;
    s_mtx_timeout_seen = false;
    s_mtx_wait_ticks = 0U;
    s_owner_prio_after = 0U;
    s_mtx_retry_ok = false;

    int owner = task_create(to_owner, NULL, 1U, -1);
    int waiter = task_create(to_waiter, NULL, 3U, -1);
    print_check("timeout lock tasks created: ", owner >= 0 && waiter >= 0);
    task_run();

    print_check("timeout lock wait bounded: ",
                s_mtx_timeout_seen && s_mtx_wait_ticks >= 2U && s_mtx_wait_ticks <= 4U);
    print_check("timeout lock prio rolled back: ", s_owner_prio_after == 1U);
    print_check("timeout lock retry acquired: ", s_mtx_retry_ok);

    /* 阶段二：信号量超时 */
    task_init();
    sem_init(&s_sem, 0, 0);
    s_sem_timeout_seen = false;
    s_sem_normal_ok = false;

    int probe = task_create(to_sem, NULL, 1U, -1);
    print_check("timeout sem task created: ", probe >= 0);
    task_run();

    print_check("timeout sem wait bounded: ", s_sem_timeout_seen);
    print_check("timeout sem normal path: ", s_sem_normal_ok);
    print_check("timeout all exited: ", task_is_clean());
    print_check("timeout stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p19 clean\n");
    } else {
        hal_uart_puts("p19 LEAK\n");
    }
}

/* P1-10 优先级天花板与链式继承：持锁不低于天花板、嵌套锁优先级逐级上溯 */
static mutex_t  s_ceil_mtx;
static mutex_t  s_chain_l1;
static mutex_t  s_chain_l2;

static volatile uint32_t s_a_held_prio;
static volatile uint32_t s_a_after_prio;
static volatile uint64_t s_a_release_tick;
static volatile uint64_t s_b_start_tick;

static volatile uint32_t s_chain_a_max;
static volatile uint32_t s_chain_a_after;
static volatile uint32_t s_chain_b_resumed;
static volatile uint32_t s_chain_b_after;
static volatile bool     s_chain_h_got;

/* 阶段一：低优先级任务持天花板锁忙等，中优先级任务应被挡在临界区之外 */
static void ceil_low(void *arg)
{
    (void)arg;
    mutex_lock(&s_ceil_mtx);
    s_a_held_prio = task_priority_of(task_current());   /* 天花板 4，应被抬到 4 */
    hal_delay_ms(450);                                 /* 忙等不 yield，制造抢占窗口 */
    s_a_release_tick = hal_get_tick();
    mutex_unlock(&s_ceil_mtx);
    s_a_after_prio = task_priority_of(task_current());  /* 放锁后应回落到 1 */
}

static void ceil_mid(void *arg)
{
    (void)arg;
    task_delay(1);                                     /* 1 tick 后就绪，正撞上临界区 */
    s_b_start_tick = hal_get_tick();                   /* 真正拿到 CPU 的 tick */
}

/* 阶段二：H 等 L2、B 持 L2 却等 L1、A 持 L1——优先级应逐级传到 A */
static void chain_low(void *arg)
{
    (void)arg;
    mutex_lock(&s_chain_l1);
    uint32_t top = 0U;
    for (int i = 0; i < 7; i++) {
        hal_delay_ms(100);
        uint32_t now = task_priority_of(task_current());
        if (now > top) {
            top = now;
        }
    }
    s_chain_a_max = top;
    mutex_unlock(&s_chain_l1);
    s_chain_a_after = task_priority_of(task_current());
}

static void chain_mid(void *arg)
{
    (void)arg;
    task_delay(1);
    mutex_lock(&s_chain_l2);
    mutex_lock(&s_chain_l1);                           /* 阻塞在 L1 上，成为链的中间环节 */
    s_chain_b_resumed = task_priority_of(task_current());
    mutex_unlock(&s_chain_l2);
    s_chain_b_after = task_priority_of(task_current());
}

static void chain_high(void *arg)
{
    (void)arg;
    task_delay(3);
    mutex_lock(&s_chain_l2);                           /* 阻塞在 L2 上，把优先级传上去 */
    s_chain_h_got = true;
    mutex_unlock(&s_chain_l2);
}

static void selftest_ceiling(void)
{
    /* 阶段一：天花板仿真 */
    task_init();
    mutex_init_ceiling(&s_ceil_mtx, 4U);
    s_a_held_prio = 0U;
    s_a_after_prio = 0U;
    s_a_release_tick = 0U;
    s_b_start_tick = 0U;

    int low = task_create(ceil_low, NULL, 1U, -1);
    int mid = task_create(ceil_mid, NULL, 3U, -1);
    print_check("ceiling tasks created: ", low >= 0 && mid >= 0);
    task_run();

    print_check("ceiling lifts holder to ceiling: ", s_a_held_prio == 4U);
    print_check("ceiling holder back to base: ", s_a_after_prio == 1U);
    print_check("ceiling blocks mid task: ",
                s_b_start_tick >= s_a_release_tick && s_a_release_tick > 0U);

    /* 阶段二：嵌套锁链式继承 */
    task_init();
    mutex_init(&s_chain_l1);
    mutex_init(&s_chain_l2);
    s_chain_a_max = 0U;
    s_chain_a_after = 0U;
    s_chain_b_resumed = 0U;
    s_chain_b_after = 0U;
    s_chain_h_got = false;

    int a = task_create(chain_low,  NULL, 1U, -1);
    int b = task_create(chain_mid,  NULL, 2U, -1);
    int h = task_create(chain_high, NULL, 5U, -1);
    print_check("chain tasks created: ", a >= 0 && b >= 0 && h >= 0);
    task_run();

    print_check("chain reached lock bottom: ", s_chain_a_max == 5U);
    print_check("chain middle inherited too: ", s_chain_b_resumed == 5U);
    print_check("chain middle back to base: ", s_chain_b_after == 2U);
    print_check("chain high finally acquired: ", s_chain_h_got);
    print_check("chain bottom back to base: ", s_chain_a_after == 1U);
    print_check("ceiling all exited: ", task_is_clean());
    print_check("ceiling stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p110 clean\n");
    } else {
        hal_uart_puts("p110 LEAK\n");
    }
}

/* P1-11 条件变量与重入锁：原子释放等待、单唤醒/广播、同任务重入 */
static mutex_t s_cv_mtx;
static cond_t  s_cv;
static volatile int  s_cv_slot;          /* 1=有货 0=无货 */
static volatile int  s_cv_consumed;
static volatile int  s_cv_gen;           /* 广播用的代次标记 */
static volatile int  s_cv_woken;
static volatile bool s_cv_timeout_seen;
static mutex_t s_rec_mtx;
static volatile int  s_rec_depth;
static volatile bool s_rec_second_got;

#define CV_ITEMS 3

/* 消费者：无货则在条件变量上等待，被唤醒后重持锁再返回 */
static void cv_consumer(void *arg)
{
    (void)arg;
    for (int i = 0; i < CV_ITEMS; i++) {
        mutex_lock(&s_cv_mtx);
        while (s_cv_slot == 0) {
            (void)cond_wait(&s_cv, &s_cv_mtx);   /* 原子放锁并等待 */
        }
        s_cv_slot = 0;
        mutex_unlock(&s_cv_mtx);
        s_cv_consumed++;
    }
}

/* 生产者：放货后单唤醒一个等待者 */
static void cv_producer(void *arg)
{
    (void)arg;
    for (int i = 0; i < CV_ITEMS; i++) {
        task_delay(1);
        mutex_lock(&s_cv_mtx);
        s_cv_slot = 1;
        (void)cond_signal(&s_cv);
        mutex_unlock(&s_cv_mtx);
    }
}

/* 广播等待者：代次未推进就等，被广播唤醒后计数 */
static void cv_waiter_b(void *arg)
{
    (void)arg;
    mutex_lock(&s_cv_mtx);
    if (s_cv_gen == 0) {
        (void)cond_wait(&s_cv, &s_cv_mtx);
    }
    s_cv_woken++;
    mutex_unlock(&s_cv_mtx);
}

static void cv_broadcaster(void *arg)
{
    (void)arg;
    task_delay(3);
    mutex_lock(&s_cv_mtx);
    s_cv_gen = 1;
    (void)cond_broadcast(&s_cv);
    mutex_unlock(&s_cv_mtx);
}

/* 限时等待：无人通知时到期返回 false */
static void cv_timeout_probe(void *arg)
{
    (void)arg;
    mutex_lock(&s_cv_mtx);
    bool woken = cond_wait_timeout(&s_cv, &s_cv_mtx, 3U);
    s_cv_timeout_seen = !woken;
    mutex_unlock(&s_cv_mtx);
}

/* 重入：同一任务连续加锁三次，必须不自阻塞；退出后他人可获取 */
static void rec_reenter(void *arg)
{
    (void)arg;
    mutex_lock(&s_rec_mtx);
    mutex_lock(&s_rec_mtx);
    mutex_lock(&s_rec_mtx);
    s_rec_depth = mutex_depth(&s_rec_mtx);
    mutex_unlock(&s_rec_mtx);
    mutex_unlock(&s_rec_mtx);
    mutex_unlock(&s_rec_mtx);
}

static void rec_second(void *arg)
{
    (void)arg;
    mutex_lock(&s_rec_mtx);
    s_rec_second_got = (mutex_depth(&s_rec_mtx) == 1);
    mutex_unlock(&s_rec_mtx);
}

/* ---------------- P1-12 显式等待队列与锁交接 ---------------- */

static mutex_t s_q_mtx;
static cond_t  s_q_cv;
static sem_t   s_q_sem;
static int     s_q_order[8];
static int     s_q_n;
static int     s_q_got;
static int     s_q_gen;
static bool    s_q_sig_a;
static bool    s_q_sig_b;
static uint32_t s_q_delay[8];
static int     s_q_tag[8];

/* 十进制打印：让等待队列的顺序、交接次数这类证据直接落进日志 */
static void q_print_dec(uint32_t v)
{
    char buf[12];
    int i = 0;
    if (v == 0U) {
        hal_uart_putc('0');
        return;
    }
    while (v > 0U && i < 12) {
        buf[i++] = (char)('0' + (v % 10U));
        v /= 10U;
    }
    while (i > 0) {
        i--;
        hal_uart_putc(buf[i]);
    }
}

static void q_print_order(const char *label)
{
    hal_uart_puts(label);
    for (int i = 0; i < s_q_n; i++) {
        q_print_dec((uint32_t)s_q_order[i]);
        hal_uart_putc(' ');
    }
    hal_uart_putc('\n');
}

/* 阶段级体检：任务表是否干净、当前已占页数（定位泄漏发生在哪一段） */
static void q_report(const char *label)
{
    hal_uart_puts(label);
    hal_uart_puts(" tasks_clean=");
    hal_uart_puts(task_is_clean() ? "1" : "0");
    hal_uart_puts(" pages_used=");
    q_print_dec((uint32_t)(pmm_total_pages() - pmm_free_pages()));
    hal_uart_putc('\n');
}

static void q_record(int v)
{
    if (s_q_n < 8) {
        s_q_order[s_q_n++] = v;
    }
}

/* 持锁者：先拿锁，再阻塞若干 tick，让争锁者全部排到队上，最后放锁 */
static void q_holder(void *arg)
{
    uint32_t hold = (uint32_t)(uintptr_t)arg;
    mutex_lock(&s_q_mtx);
    task_delay(hold);
    mutex_unlock(&s_q_mtx);
}

/* 争锁者：延迟一小段后加锁，拿到即记录自己的标签再放锁 */
static void q_contender(void *arg)
{
    int idx = (int)(uintptr_t)arg;
    task_delay(s_q_delay[idx]);
    mutex_lock(&s_q_mtx);
    q_record(s_q_tag[idx]);
    mutex_unlock(&s_q_mtx);
}

/* 条件变量等待者：代次未推进就等，醒来后记录标签 */
static void q_cv_waiter(void *arg)
{
    int tag = (int)(uintptr_t)arg;
    mutex_lock(&s_q_mtx);
    if (s_q_gen == 0) {
        (void)cond_wait(&s_q_cv, &s_q_mtx);
    }
    q_record(tag);
    mutex_unlock(&s_q_mtx);
}

/* 通知者：两次单唤醒，中间留一个 tick，让第一次唤醒者充分跑完拿锁流程 */
static void q_notifier(void *arg)
{
    (void)arg;
    task_delay(4);
    mutex_lock(&s_q_mtx);
    s_q_gen = 1;
    s_q_sig_a = cond_signal(&s_q_cv);
    mutex_unlock(&s_q_mtx);

    task_delay(1);
    mutex_lock(&s_q_mtx);
    s_q_sig_b = cond_signal(&s_q_cv);
    mutex_unlock(&s_q_mtx);
}

/* 信号量等待者：取到就记账 */
static void q_sem_waiter(void *arg)
{
    int tag = (int)(uintptr_t)arg;
    sem_wait(&s_q_sem);
    s_q_got++;
    q_record(tag);
}

/* 信号量投递者：先让等待者排好队，再连续投两份 */
static void q_sem_poster(void *arg)
{
    (void)arg;
    task_delay(3);
    sem_post(&s_q_sem);
    sem_post(&s_q_sem);
}

static bool q_order_is(const int *want, int n)
{
    if (s_q_n != n) {
        return false;
    }
    for (int i = 0; i < n; i++) {
        if (s_q_order[i] != want[i]) {
            return false;
        }
    }
    return true;
}

static void selftest_waitq(void)
{
    /* 阶段一：不同优先级排队，必须是 3 → 2 → 1 */
    task_init();
    mutex_init(&s_q_mtx);
    s_q_n = 0;
    s_q_delay[0] = 1U; s_q_tag[0] = 1;
    s_q_delay[1] = 2U; s_q_tag[1] = 2;
    s_q_delay[2] = 3U; s_q_tag[2] = 3;

    int h  = task_create(q_holder, (void *)(uintptr_t)6, 1U, -1);
    int c1 = task_create(q_contender, (void *)(uintptr_t)0, 1U, -1);
    int c2 = task_create(q_contender, (void *)(uintptr_t)1, 2U, -1);
    int c3 = task_create(q_contender, (void *)(uintptr_t)2, 3U, -1);
    print_check("waitq tasks created (priority order): ",
                h >= 0 && c1 >= 0 && c2 >= 0 && c3 >= 0);
    task_run();
    {
        const int want[3] = {3, 2, 1};
        q_print_order("waitq priority order: ");
        print_check("waitq hands lock in priority order: ", q_order_is(want, 3));
    q_report("waitq stage1 ");
    }

    /* 阶段二：同优先级排队，必须严格先来后到 0 → 1 → 2 */
    task_init();
    mutex_init(&s_q_mtx);
    s_q_n = 0;
    s_q_delay[0] = 1U; s_q_tag[0] = 0;
    s_q_delay[1] = 2U; s_q_tag[1] = 1;
    s_q_delay[2] = 3U; s_q_tag[2] = 2;

    int h2 = task_create(q_holder, (void *)(uintptr_t)6, 1U, -1);
    int f0 = task_create(q_contender, (void *)(uintptr_t)0, 2U, -1);
    int f1 = task_create(q_contender, (void *)(uintptr_t)1, 2U, -1);
    int f2 = task_create(q_contender, (void *)(uintptr_t)2, 2U, -1);
    print_check("waitq tasks created (same priority): ",
                h2 >= 0 && f0 >= 0 && f1 >= 0 && f2 >= 0);
    task_run();
    {
        const int want[3] = {0, 1, 2};
        q_print_order("waitq fifo order: ");
        print_check("waitq keeps FIFO within same priority: ", q_order_is(want, 3));
    q_report("waitq stage2 ");
    }

    /* 阶段三：条件变量单唤醒也走队列，返回值必须为真 */
    task_init();
    mutex_init(&s_q_mtx);
    cond_init(&s_q_cv);
    s_q_n = 0;
    s_q_gen = 0;
    s_q_sig_a = false;
    s_q_sig_b = false;

    int w_hi = task_create(q_cv_waiter, (void *)(uintptr_t)3, 3U, -1);
    int w_lo = task_create(q_cv_waiter, (void *)(uintptr_t)1, 1U, -1);
    int noti = task_create(q_notifier, NULL, 2U, -1);
    print_check("cond waitq tasks created: ", w_hi >= 0 && w_lo >= 0 && noti >= 0);
    task_run();
    {
        const int want[2] = {3, 1};
        q_print_order("cond wake order: ");
        print_check("cond signal wakes by priority: ", q_order_is(want, 2));
    }
    print_check("cond signal reports success: ", s_q_sig_a && s_q_sig_b);
    print_check("cond waitq drained: ", cond_waiters(&s_q_cv) == 0U);
    q_report("waitq stage3 ");

    /* 阶段四：信号量直接转交，计数不得虚增 */
    task_init();
    sem_init(&s_q_sem, 0, 4);
    s_q_n = 0;
    s_q_got = 0;

    int s_lo = task_create(q_sem_waiter, (void *)(uintptr_t)1, 1U, -1);
    int s_hi = task_create(q_sem_waiter, (void *)(uintptr_t)2, 2U, -1);
    int sp   = task_create(q_sem_poster, NULL, 3U, -1);
    print_check("sem waitq tasks created: ", s_lo >= 0 && s_hi >= 0 && sp >= 0);
    task_run();
    print_check("sem hands resource to both waiters: ", s_q_got == 2);
    print_check("sem count not inflated by handoff: ", s_q_sem.count == 0);
    q_report("waitq stage4 ");

    /* 阶段五：交接计数累积（前四阶段的直接交接次数） */
    hal_uart_puts("mutex handoff count: ");
    q_print_dec(mutex_handoff_count());
    hal_uart_putc('\n');
    print_check("mutex handoff happened repeatedly: ", mutex_handoff_count() >= 6U);

    print_check("waitq all exited: ", task_is_clean());
    print_check("waitq stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p112 clean\n");
    } else {
        hal_uart_puts("p112 LEAK\n");
    }
}

/* ---------------- P1-13 运行期死锁检测 ---------------- */

static mutex_t  s_d_m1, s_d_m2, s_d_m3;
static bool     s_d_a_got, s_d_b_got, s_d_c_got;
static bool     s_d_guard_a, s_d_guard_b;
static uint32_t s_d_gap;
static bool     s_d_try_free, s_d_try_reenter, s_d_try_held;

/* 阶段一（ABBA）：A 先持 m1 睡 1 tick 再去等 m2；B 持 m2 睡 2 tick 再去等 m1。
   后进入等待的一方必能看到环：A 等 m2 时 B 还在 delay（链断），B 等 m1 时 A 已睡在 m2。 */
static void d_abba_a(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m1);
    task_delay(1U);
    bool got = mutex_lock_timeout(&s_d_m2, 8U);
    s_d_a_got = got;
    if (got) {
        mutex_unlock(&s_d_m2);
    }
    mutex_unlock(&s_d_m1);
}

static void d_abba_b(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m2);
    task_delay(2U);
    bool got = mutex_lock_timeout(&s_d_m1, 8U);
    s_d_b_got = got;
    if (got) {
        mutex_unlock(&s_d_m1);
    }
    mutex_unlock(&s_d_m2);
}

/* 阶段二：三任务三角环。C 最先醒（等 m1）、B 次之（等 m3，链被 A 的 delay 截断）、
   A 最后醒（等 m2），此时三方都在等，从 A 出发正好走回 A，环长 3。 */
static void d_tri_a(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m1);
    task_delay(3U);
    bool got = mutex_lock_timeout(&s_d_m2, 10U);
    s_d_a_got = got;
    if (got) {
        mutex_unlock(&s_d_m2);
    }
    mutex_unlock(&s_d_m1);
}

static void d_tri_b(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m2);
    task_delay(2U);
    bool got = mutex_lock_timeout(&s_d_m3, 10U);
    s_d_b_got = got;
    if (got) {
        mutex_unlock(&s_d_m3);
    }
    mutex_unlock(&s_d_m2);
}

static void d_tri_c(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m3);
    task_delay(1U);
    bool got = mutex_lock_timeout(&s_d_m1, 10U);
    s_d_c_got = got;
    if (got) {
        mutex_unlock(&s_d_m1);
    }
    mutex_unlock(&s_d_m3);
}

/* 阶段三：普通排队等同一把锁——大家都是等「同一个持有者」，不构成环，不该报 */
static void d_hold(void *arg)
{
    uint32_t hold = (uint32_t)(uintptr_t)arg;
    mutex_lock(&s_d_m1);
    task_delay(hold);
    mutex_unlock(&s_d_m1);
}

static void d_chase(void *arg)
{
    uint32_t wait = (uint32_t)(uintptr_t)arg;
    task_delay(wait);
    bool got = mutex_lock_timeout(&s_d_m1, 8U);
    if (got) {
        mutex_unlock(&s_d_m1);
    }
}

/* 阶段四：guard 开启后，成环的一方拒绝入环。A 后进入，B 已经在等 m1。 */
static void d_guard_a(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m1);
    task_delay(2U);
    s_d_guard_a = mutex_lock_timeout(&s_d_m2, 6U);
    if (s_d_guard_a) {
        mutex_unlock(&s_d_m2);
    }
    mutex_unlock(&s_d_m1);
}

static void d_guard_b(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m2);
    task_delay(1U);
    s_d_guard_b = mutex_lock_timeout(&s_d_m1, 6U);
    if (s_d_guard_b) {
        mutex_unlock(&s_d_m1);
    }
    mutex_unlock(&s_d_m2);
}

/* 阶段五：try_lock 三种情形——空闲可拿、自己持有时可重入、别人持有时立即失败 */
static void d_try_self(void *arg)
{
    (void)arg;
    s_d_try_free = mutex_try_lock(&s_d_m1) && mutex_depth(&s_d_m1) == 1;
    mutex_unlock(&s_d_m1);
    mutex_lock(&s_d_m1);
    s_d_try_reenter = mutex_try_lock(&s_d_m1) && mutex_depth(&s_d_m1) == 2;
    mutex_unlock(&s_d_m1);
    mutex_unlock(&s_d_m1);
}

static void d_try_holder(void *arg)
{
    (void)arg;
    mutex_lock(&s_d_m1);
    task_delay(4U);
    mutex_unlock(&s_d_m1);
}

static void d_try_other(void *arg)
{
    (void)arg;
    task_delay(1U);
    uint64_t t0 = hal_get_tick();
    s_d_try_held = !mutex_try_lock(&s_d_m1);
    uint64_t t1 = hal_get_tick();
    s_d_gap = (uint32_t)(t1 - t0);
}

static void d_print_cycle(void)
{
    int path[TASK_TABLE_SIZE];
    size_t len = sync_deadlock_last(path, TASK_TABLE_SIZE);
    hal_uart_puts("deadlock last cycle: len ");
    q_print_dec((uint32_t)len);
    hal_uart_puts(" path");
    for (size_t i = 0U; i < len; i++) {
        hal_uart_putc(' ');
        q_print_dec((uint32_t)path[i]);
    }
    hal_uart_putc('\n');
}

static void selftest_deadlock(void)
{
    uint32_t base;

    /* 阶段一：两任务交叉等锁 */
    task_init();
    mutex_init(&s_d_m1);
    mutex_init(&s_d_m2);
    s_d_a_got = false;
    s_d_b_got = false;
    base = sync_deadlock_count();
    int a = task_create(d_abba_a, NULL, 2U, -1);
    int b = task_create(d_abba_b, NULL, 1U, -1);
    print_check("deadlock abba tasks created: ", a >= 0 && b >= 0);
    task_run();
    print_check("deadlock detected in two-task cycle: ", sync_deadlock_count() > base);
    print_check("deadlock cycle length is two: ", sync_deadlock_last(NULL, 0U) == 2U);
    print_check("deadlock timeout hands lock over: ", s_d_a_got || s_d_b_got);

    /* 阶段二：三任务三角环 */
    task_init();
    mutex_init(&s_d_m1);
    mutex_init(&s_d_m2);
    mutex_init(&s_d_m3);
    s_d_a_got = false;
    s_d_b_got = false;
    s_d_c_got = false;
    base = sync_deadlock_count();
    int ta = task_create(d_tri_a, NULL, 3U, -1);
    int tb = task_create(d_tri_b, NULL, 2U, -1);
    int tc = task_create(d_tri_c, NULL, 1U, -1);
    print_check("deadlock tri tasks created: ", ta >= 0 && tb >= 0 && tc >= 0);
    task_run();
    print_check("deadlock detected in three-task cycle: ", sync_deadlock_count() > base);
    print_check("deadlock cycle length is three: ", sync_deadlock_max_len() >= 3U);

    /* 阶段三：普通竞争不得误报 */
    task_init();
    mutex_init(&s_d_m1);
    base = sync_deadlock_count();
    int h  = task_create(d_hold, (void *)(uintptr_t)6, 1U, -1);
    int c1 = task_create(d_chase, (void *)(uintptr_t)1, 2U, -1);
    int c2 = task_create(d_chase, (void *)(uintptr_t)2, 3U, -1);
    print_check("deadlock plain tasks created: ", h >= 0 && c1 >= 0 && c2 >= 0);
    task_run();
    print_check("deadlock not reported for plain contention: ", sync_deadlock_count() == base);

    /* 阶段四：guard 拒环 */
    task_init();
    mutex_init(&s_d_m1);
    mutex_init(&s_d_m2);
    s_d_guard_a = true;
    s_d_guard_b = false;
    base = sync_deadlock_refuse_count();
    sync_deadlock_guard(true);
    int ga = task_create(d_guard_a, NULL, 2U, -1);
    int gb = task_create(d_guard_b, NULL, 1U, -1);
    print_check("deadlock guard tasks created: ", ga >= 0 && gb >= 0);
    task_run();
    sync_deadlock_guard(false);
    print_check("deadlock guard refuses circular wait: ",
                !s_d_guard_a && sync_deadlock_refuse_count() > base);
    print_check("deadlock guard unblocks peer: ", s_d_guard_b);

    /* 阶段五 a：空闲 try 与重入 try */
    task_init();
    mutex_init(&s_d_m1);
    s_d_try_free = false;
    s_d_try_reenter = false;
    int t = task_create(d_try_self, NULL, 1U, -1);
    print_check("deadlock trylock task created: ", t >= 0);
    task_run();
    print_check("try lock succeeds when free: ", s_d_try_free);
    print_check("try lock reenters on own lock: ", s_d_try_reenter);

    /* 阶段五 b：别人持锁时 try 立即失败且不睡眠 */
    task_init();
    mutex_init(&s_d_m1);
    s_d_try_held = false;
    s_d_gap = 1U;
    int th = task_create(d_try_holder, NULL, 3U, -1);
    int to = task_create(d_try_other,  NULL, 1U, -1);
    print_check("deadlock trylock pair created: ", th >= 0 && to >= 0);
    task_run();
    print_check("try lock fails when held without blocking: ", s_d_try_held && s_d_gap == 0U);

    /* 收尾 */
    hal_uart_puts("deadlock detect count: ");
    q_print_dec(sync_deadlock_count());
    hal_uart_puts("  guard refuse: ");
    q_print_dec(sync_deadlock_refuse_count());
    hal_uart_puts("  max cycle: ");
    q_print_dec((uint32_t)sync_deadlock_max_len());
    hal_uart_putc('\n');
    d_print_cycle();
    print_check("deadlock all exited: ", task_is_clean());
    print_check("deadlock stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p113 clean\n");
    } else {
        hal_uart_puts("p113 LEAK\n");
    }
}

/* ---------------- P1-14 读写锁与屏障 ---------------- */

static rwlock_t  s_rb_rw;
static barrier_t s_rb_bar;
static uint32_t  s_rb_max_readers;
static bool      s_rb_writer_failed;
static bool      s_rb_writer_ok;
static uint32_t  s_rb_reader_blocked;
static uint32_t  s_rb_seq[4];
static uint32_t  s_rb_seq_n;
static uint32_t  s_rb_passed;
static uint64_t  s_rb_before_tick[4];   /* 各任务进入屏障前的时刻 */
static uint64_t  s_rb_after_tick[4];    /* 各任务被放行后的时刻 */

/* 阶段一：读者并发持锁，并记录同时持有的最大人数 */
static void rb_reader(void *arg)
{
    uint32_t hold = (uint32_t)(uintptr_t)arg;
    rw_read_lock(&s_rb_rw);
    uint32_t n = rw_readers(&s_rb_rw);
    if (n > s_rb_max_readers) {
        s_rb_max_readers = n;
    }
    task_delay(hold);
    rw_unlock(&s_rb_rw);
}

/* 阶段一：读者占据期间写者限时抢锁，必然失败 */
static void rb_writer_probe(void *arg)
{
    uint32_t wait = (uint32_t)(uintptr_t)arg;
    task_delay(1U);
    s_rb_writer_ok = rw_write_lock_timeout(&s_rb_rw, wait);
    if (s_rb_writer_ok) {
        rw_unlock(&s_rb_rw);
    } else {
        s_rb_writer_failed = true;
    }
}

/* 阶段二：写者持锁，读者限时抢读必然失败 */
static void rb_writer_hold(void *arg)
{
    uint32_t hold = (uint32_t)(uintptr_t)arg;
    rw_write_lock(&s_rb_rw);
    task_delay(hold);
    rw_unlock(&s_rb_rw);
}

static void rb_reader_probe(void *arg)
{
    uint32_t wait = (uint32_t)(uintptr_t)arg;
    task_delay(1U);
    if (rw_read_lock_timeout(&s_rb_rw, wait)) {
        rw_unlock(&s_rb_rw);
    } else {
        s_rb_reader_blocked++;
    }
}

/* 阶段三：读→写→读的次序。写者在排队期间，后来的读者不得越过它。 */
static void rb_r_hold(void *arg)
{
    uint32_t hold = (uint32_t)(uintptr_t)arg;
    rw_read_lock(&s_rb_rw);
    task_delay(hold);
    rw_unlock(&s_rb_rw);
}

static void rb_w_queue(void *arg)
{
    (void)arg;
    task_delay(1U);
    rw_write_lock(&s_rb_rw);
    s_rb_seq[s_rb_seq_n++] = 1U;          /* 1 = 写者先拿到 */
    task_delay(1U);
    rw_unlock(&s_rb_rw);
}

static void rb_r_late(void *arg)
{
    (void)arg;
    task_delay(2U);
    if (rw_read_lock_timeout(&s_rb_rw, 4U)) {
        s_rb_seq[s_rb_seq_n++] = 2U;      /* 2 = 后到的读者后拿到 */
        rw_unlock(&s_rb_rw);
    }
}

/* 阶段四：四个任务在屏障集合，错开到达；先到者必须等最后一个 */
static void rb_bar_task(void *arg)
{
    uint32_t idx = (uint32_t)(uintptr_t)arg;
    task_delay(idx);
    s_rb_before_tick[idx] = hal_get_tick();
    barrier_wait(&s_rb_bar);
    s_rb_after_tick[idx] = hal_get_tick();
    barrier_wait(&s_rb_bar);              /* 第二轮：验证屏障可重复使用 */
    s_rb_passed++;
}

static void selftest_rwbarrier(void)
{
    /* 阶段一：三读一写 */
    task_init();
    rwlock_init(&s_rb_rw);
    s_rb_max_readers = 0U;
    s_rb_writer_failed = false;
    s_rb_writer_ok = true;
    int r1 = task_create(rb_reader, (void *)(uintptr_t)4, 4U, -1);
    int r2 = task_create(rb_reader, (void *)(uintptr_t)4, 3U, -1);
    int r3 = task_create(rb_reader, (void *)(uintptr_t)4, 2U, -1);
    int w1 = task_create(rb_writer_probe, (void *)(uintptr_t)2, 1U, -1);
    print_check("rw reader tasks created: ", r1 >= 0 && r2 >= 0 && r3 >= 0 && w1 >= 0);
    task_run();
    hal_uart_puts("rw max readers: ");
    q_print_dec(s_rb_max_readers);
    hal_uart_putc('\n');
    print_check("rw concurrent readers share lock: ", s_rb_max_readers == 3U);
    print_check("rw writer blocked while readers hold: ", s_rb_writer_failed && !s_rb_writer_ok);

    /* 阶段二：写者独占 */
    task_init();
    rwlock_init(&s_rb_rw);
    s_rb_reader_blocked = 0U;
    int wh = task_create(rb_writer_hold, (void *)(uintptr_t)4, 3U, -1);
    int p1 = task_create(rb_reader_probe, (void *)(uintptr_t)2, 2U, -1);
    int p2 = task_create(rb_reader_probe, (void *)(uintptr_t)2, 1U, -1);
    print_check("rw excl tasks created: ", wh >= 0 && p1 >= 0 && p2 >= 0);
    task_run();
    print_check("rw writer excludes readers: ", s_rb_reader_blocked == 2U);

    /* 阶段三：写者优先 */
    task_init();
    rwlock_init(&s_rb_rw);
    s_rb_seq_n = 0U;
    int rh = task_create(rb_r_hold,  (void *)(uintptr_t)3, 3U, -1);
    int wq = task_create(rb_w_queue, NULL, 2U, -1);
    int rl = task_create(rb_r_late,  NULL, 1U, -1);
    print_check("rw priority tasks created: ", rh >= 0 && wq >= 0 && rl >= 0);
    task_run();
    {
        const bool ordered = (s_rb_seq_n == 2U) && s_rb_seq[0] == 1U && s_rb_seq[1] == 2U;
        hal_uart_puts("rw handoff order: ");
        q_print_dec(s_rb_seq_n >= 1U ? s_rb_seq[0] : 0U);
        hal_uart_putc(' ');
        q_print_dec(s_rb_seq_n >= 2U ? s_rb_seq[1] : 0U);
        hal_uart_putc('\n');
        print_check("rw writer priority orders late reader after writer: ", ordered);
    }

    /* 阶段四：屏障 */
    task_init();
    barrier_init(&s_rb_bar, 4U);
    s_rb_passed = 0U;
    int b0 = task_create(rb_bar_task, (void *)(uintptr_t)0, 1U, -1);
    int b1 = task_create(rb_bar_task, (void *)(uintptr_t)1, 2U, -1);
    int b2 = task_create(rb_bar_task, (void *)(uintptr_t)2, 3U, -1);
    int b3 = task_create(rb_bar_task, (void *)(uintptr_t)3, 4U, -1);
    print_check("rw barrier tasks created: ", b0 >= 0 && b1 >= 0 && b2 >= 0 && b3 >= 0);
    task_run();
    {
        /* 最早到的（idx 0）应该至少等到最后一个（idx 3）到达，即 >= 3 tick */
        uint64_t waited = s_rb_after_tick[0] - s_rb_before_tick[0];
        hal_uart_puts("rw barrier first arrival waited: ");
        q_print_dec((uint32_t)waited);
        hal_uart_putc('\n');
        print_check("rw barrier holds early arrivals: ", waited >= 3U);
        /* 四个任务必须在同一刻被放行，这才是「一起通过」 */
        print_check("rw barrier releases all at once: ",
                    s_rb_after_tick[0] == s_rb_after_tick[1] &&
                    s_rb_after_tick[1] == s_rb_after_tick[2] &&
                    s_rb_after_tick[2] == s_rb_after_tick[3]);
    }
    print_check("rw barrier both rounds completed: ", s_rb_passed == 4U);
    hal_uart_puts("rw barrier generation: ");
    q_print_dec(barrier_generation(&s_rb_bar));
    hal_uart_putc('\n');
    print_check("rw barrier reusable across rounds: ", barrier_generation(&s_rb_bar) == 2U);

    print_check("rw all exited: ", task_is_clean());
    print_check("rw stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p114 clean\n");
    } else {
        hal_uart_puts("p114 LEAK\n");
    }
}

/* ============ 第 20 项：可配置时间片与调度统计 ============ */

static uint32_t s_sl_init[2];
static uint32_t s_sl_seq[2][4];
static uint32_t s_sl_seq_n[2];
static uint32_t s_sl_target[2];

static uint32_t s_sl_keep[12];
static uint32_t s_sl_keep_n;
static bool     s_sl_keep_regress;
static uint32_t s_sl_keep_min;

static uint32_t s_sl_yield_before;
static uint32_t s_sl_yield_after;

static void sl_noop(void *arg)
{
    (void)arg;
}

/* 段一：观察自己这一片剩余额度的下降序列，首值在刚获得 CPU 时取 */
static void sl_observer(void *arg)
{
    int idx = (int)(uintptr_t)arg;
    s_sl_init[idx] = task_slice_left(task_current());
    s_sl_seq_n[idx] = 0U;
    uint64_t last = hal_get_tick();
    while (s_sl_seq_n[idx] < s_sl_target[idx]) {
        uint64_t now = hal_get_tick();
        if (now != last) {
            last = now;
            s_sl_seq[idx][s_sl_seq_n[idx]] = task_slice_left(task_current());
            s_sl_seq_n[idx]++;
        }
    }
}

/* 段二：长时间运行，被更高优先级任务反复抢占，记录额度是否被重置 */
static void sl_long_run(void *arg)
{
    (void)arg;
    s_sl_keep_n = 0U;
    s_sl_keep_regress = false;
    s_sl_keep_min = 0xFFFFFFFFU;
    uint32_t prev = 0xFFFFFFFFU;
    uint64_t last = hal_get_tick();
    bool done = false;
    while (!done && s_sl_keep_n < 12U) {
        uint64_t now = hal_get_tick();
        if (now != last) {
            last = now;
            uint32_t l = task_slice_left(task_current());
            if (l > prev) {
                s_sl_keep_regress = true;      /* 额度回升 = 被重置过 */
            }
            if (l < s_sl_keep_min) {
                s_sl_keep_min = l;
            }
            prev = l;
            s_sl_keep[s_sl_keep_n++] = l;
            if (l <= 1U) {
                done = true;                   /* 采到片尾即止，避免续满后回升误判 */
            }
        }
    }
}

/* 段二陪跑：反复睡短觉醒来抢占 */
static void sl_grabber(void *arg)
{
    (void)arg;
    for (uint32_t i = 0; i < 2U; i++) {
        task_delay(2U);
    }
}

/* 段三：跑掉半个片后主动让出，检查是否重新起算整片 */
static void sl_yielder(void *arg)
{
    (void)arg;
    uint64_t last = hal_get_tick();
    uint32_t seen = 0U;
    while (seen < 2U) {
        uint64_t now = hal_get_tick();
        if (now != last) {
            last = now;
            seen++;
        }
    }
    s_sl_yield_before = task_slice_left(task_current());
    task_yield();
    s_sl_yield_after = task_slice_left(task_current());
}

static bool sl_desc_321(const uint32_t *v)
{
    return v[0] == 3U && v[1] == 2U && v[2] == 1U;
}

static void selftest_slice(void)
{
    /* 段一：同优先级两任务各配 4 tick，都应连跑满 4 tick 才被换下 */
    task_init();
    int a = task_create(sl_observer, (void *)(uintptr_t)0, 3U, -1);
    int b = task_create(sl_observer, (void *)(uintptr_t)1, 3U, -1);
    print_check("slice observer tasks created: ", a >= 0 && b >= 0);
    task_set_slice(a, 4U);
    task_set_slice(b, 4U);
    s_sl_target[0] = 4U;      /* A 多采一格，用来观察用尽轮转后重新装载 */
    s_sl_target[1] = 3U;
    task_run();
    hal_uart_puts("slice quantum: ");
    q_print_dec(s_sl_init[0]);
    hal_uart_putc('/');
    q_print_dec(s_sl_init[1]);
    hal_uart_puts("  seq: ");
    for (size_t i = 0; i < 4U; i++) {
        q_print_dec(s_sl_seq[0][i]);
        hal_uart_putc(' ');
        if (i < 3U) {
            q_print_dec(s_sl_seq[1][i]);
        }
        hal_uart_putc(' ');
    }
    hal_uart_putc('\n');
    print_check("slice configured per task: ", s_sl_init[0] == 4U && s_sl_init[1] == 4U);
    print_check("slice runs full quantum before rotation: ",
                s_sl_seq_n[0] == 4U && s_sl_seq_n[1] == 3U &&
                sl_desc_321(s_sl_seq[0]) && s_sl_seq[0][3] == 4U &&
                sl_desc_321(s_sl_seq[1]));
    print_check("slice expire triggers rotation: ", task_slice_expire_count() >= 1U);

    /* 段二：被更高优先级反复抢占，剩余额度应保留而不是每醒一次就重装 */
    task_init();
    int lr = task_create(sl_long_run, NULL, 2U, -1);
    int gb = task_create(sl_grabber, NULL, 3U, -1);
    print_check("slice preempt tasks created: ", lr >= 0 && gb >= 0);
    task_set_slice(lr, 6U);
    task_run();
    hal_uart_puts("slice kept: min ");
    q_print_dec(s_sl_keep_min);
    hal_uart_puts("  samples ");
    q_print_dec(s_sl_keep_n);
    hal_uart_puts("  preempts ");
    q_print_dec((uint32_t)task_preempt_count());
    hal_uart_putc('\n');
    print_check("slice kept across preemption: ",
                !s_sl_keep_regress && s_sl_keep_min <= 1U &&
                task_preempt_count() >= 1U);

    /* 段三：跑掉半个片后主动让出，应重新起算整片 */
    task_init();
    int y = task_create(sl_yielder, NULL, 3U, -1);
    print_check("slice yield task created: ", y >= 0);
    task_set_slice(y, 4U);
    task_run();
    hal_uart_puts("slice yield: ");
    q_print_dec(s_sl_yield_before);
    hal_uart_puts(" -> ");
    q_print_dec(s_sl_yield_after);
    hal_uart_putc('\n');
    print_check("slice reload on voluntary yield: ",
                s_sl_yield_before >= 1U && s_sl_yield_before <= 3U &&
                s_sl_yield_after == 4U);

    /* 段四：默认值、0 回退与越界拒绝（不跑任务，纯接口边界） */
    task_init();
    task_slice_default_set(3U);
    int t = task_create(sl_noop, NULL, 2U, -1);
    bool c1 = (t >= 0) && task_slice_of(t) == 3U;
    bool c2 = task_set_slice(t, 0U) && task_slice_of(t) == 3U;
    bool c3 = task_set_slice(t, TASK_SLICE_MAX + 1U) == false;
    bool c4 = task_set_slice(t, 5U) && task_slice_of(t) == 5U;
    bool c5 = task_slice_left(t) == 0U;        /* 从未运行，不做装载 */
    task_slice_default_set(0U);
    bool c6 = task_slice_default() == 1U;
    if (t >= 0) {
        task_exit(t);
    }
    task_init();
    print_check("slice config and bounds: ", c1 && c2 && c3 && c4 && c5 && c6);

    print_check("slice all exited: ", task_is_clean());
    print_check("slice stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p115 clean\n");
    } else {
        hal_uart_puts("p115 LEAK\n");
    }
}

/* ============ 第 21 项：CPU 时间统计与采样窗口 ============ */

static uint64_t s_st_sleeper_delta;
static uint64_t s_st_busy_val;
static uint64_t s_st_win_self;
static uint64_t s_st_win_total;
static uint64_t s_st_reset_before;
static uint64_t s_st_reset_after;
static uint64_t s_st_rebase;

/* 空转 n 个 tick，期间只做无副作用的指令，保证时间真的花在本任务上 */
static void st_busy(uint32_t n)
{
    uint64_t t0 = hal_get_tick();
    while ((hal_get_tick() - t0) < (uint64_t)n) {
        __asm__ volatile("nop");
    }
}

/* 段一：睡 4 tick 的任务，其 CPU 时间不应跟着墙钟涨 */
static void st_sleeper(void *arg)
{
    (void)arg;
    uint64_t before = task_run_ticks(task_current());
    task_delay(4U);
    s_st_sleeper_delta = task_run_ticks(task_current()) - before;
}

/* 段一陪跑：整段都在跑，CPU 时间应接近墙钟 */
static void st_busy_task(void *arg)
{
    (void)arg;
    st_busy(5U);
    s_st_busy_val = task_run_ticks(task_current());
}

/* 段二：快照之后的窗口应覆盖这一段的 CPU 时间，且不含 idle */
static void st_window(void *arg)
{
    (void)arg;
    st_busy(5U);
    s_st_win_self = task_run_ticks_since(task_current());
    s_st_win_total = task_run_ticks_total_since();
}

/* 段三：清零应把累计归零 */
static void st_reset_demo(void *arg)
{
    (void)arg;
    st_busy(3U);
    s_st_reset_before = task_run_ticks(task_current());
    task_stats_reset();
    s_st_reset_after = task_run_ticks(task_current());
}

/* 段四：中途再快照一次，增量只覆盖后半段 */
static void st_double(void *arg)
{
    (void)arg;
    st_busy(3U);
    task_stats_snapshot();
    st_busy(3U);
    s_st_rebase = task_run_ticks_since(task_current());
}

static void selftest_stats(void)
{
    /* 段一：睡眠不计 CPU 时间 */
    task_init();
    int sl = task_create(st_sleeper, NULL, 3U, -1);
    int bu = task_create(st_busy_task, NULL, 2U, -1);
    print_check("stats tasks created: ", sl >= 0 && bu >= 0);
    task_run();
    hal_uart_puts("stats sleeper delta: ");
    q_print_dec((uint32_t)s_st_sleeper_delta);
    hal_uart_puts("  busy cpu: ");
    q_print_dec((uint32_t)s_st_busy_val);
    hal_uart_putc('\n');
    print_check("stats sleep not charged: ", s_st_sleeper_delta <= 1U);
    print_check("stats busy time counted: ", s_st_busy_val >= 3U);

    /* 段二：采样窗口 */
    task_init();
    int w = task_create(st_window, NULL, 3U, -1);
    print_check("stats window task created: ", w >= 0);
    task_stats_snapshot();                      /* 起点：全为 0 */
    task_run();
    hal_uart_puts("stats window self/total: ");
    q_print_dec((uint32_t)s_st_win_self);
    hal_uart_putc('/');
    q_print_dec((uint32_t)s_st_win_total);
    hal_uart_putc('\n');
    print_check("stats window tracks cpu: ",
                s_st_win_self >= 4U && s_st_win_self <= 6U &&
                s_st_win_total >= 4U && s_st_win_total <= 6U);

    /* 段三：清零 */
    task_init();
    int rs = task_create(st_reset_demo, NULL, 3U, -1);
    print_check("stats reset task created: ", rs >= 0);
    task_run();
    hal_uart_puts("stats reset: ");
    q_print_dec((uint32_t)s_st_reset_before);
    hal_uart_puts(" -> ");
    q_print_dec((uint32_t)s_st_reset_after);
    hal_uart_putc('\n');
    print_check("stats reset clears counters: ",
                s_st_reset_before >= 2U && s_st_reset_after == 0U);

    /* 段四：中途重新快照，增量只看后半段 */
    task_init();
    int d = task_create(st_double, NULL, 3U, -1);
    print_check("stats rebase task created: ", d >= 0);
    task_run();
    hal_uart_puts("stats rebase: ");
    q_print_dec((uint32_t)s_st_rebase);
    hal_uart_putc('\n');
    print_check("stats snapshot re-based: ", s_st_rebase >= 2U && s_st_rebase <= 4U);

    print_check("stats all exited: ", task_is_clean());
    print_check("stats stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p116 clean\n");
    } else {
        hal_uart_puts("p116 LEAK\n");
    }
}

/* ============ 第 22 项：自适应时间片（同级补差） ============ */

typedef struct {
    uint64_t run;
    uint32_t minlen;
    uint32_t maxlen;
} ad_res_t;

static ad_res_t   s_ad_off[2];
static ad_res_t   s_ad_on[2];
static ad_res_t  *s_ad_target;
static uint32_t   s_ad_single_len;
static uint64_t   s_ad_t0;

/* 跑满 24 tick，全程采样自己实际拿到的片长，退出时记下 CPU 时间 */
static void ad_worker(void *arg)
{
    int idx = (int)(uintptr_t)arg;
    uint32_t maxlen = 0U;
    uint32_t minlen = 0xFFFFFFFFU;
    while ((hal_get_tick() - s_ad_t0) < 24U) {
        uint32_t l = task_slice_len(task_current());
        if (l > maxlen) {
            maxlen = l;
        }
        if (l < minlen) {
            minlen = l;
        }
    }
    s_ad_target[idx].run = task_run_ticks(task_current());
    s_ad_target[idx].minlen = minlen;
    s_ad_target[idx].maxlen = maxlen;
}

/* 单任务场景：同级没有比较对象，片长应保持配置值 */
static void ad_short(void *arg)
{
    (void)arg;
    st_busy(2U);
    s_ad_single_len = task_slice_len(task_current());
}

/* 同一组参数跑一轮，供开关关闭/开启两次对照 */
static void ad_round(bool adaptive, ad_res_t *out)
{
    task_init();
    task_adaptive_slice_set(adaptive);
    s_ad_target = out;
    int a = task_create(ad_worker, (void *)(uintptr_t)0, 3U, -1);
    int b = task_create(ad_worker, (void *)(uintptr_t)1, 3U, -1);
    if (a >= 0) {
        task_set_slice(a, 8U);
    }
    if (b >= 0) {
        task_set_slice(b, 1U);
    }
    s_ad_t0 = hal_get_tick();   /* 两任务共用同一绝对起点，否则晚起的那个窗口错位 */
    task_run();
}

static void selftest_adaptive(void)
{
    /* 段一：关闭补差，片长就是配置值，8:1 垄断照旧 */
    ad_round(false, s_ad_off);
    hal_uart_puts("adaptive off: A run ");
    q_print_dec((uint32_t)s_ad_off[0].run);
    hal_uart_puts(" len ");
    q_print_dec(s_ad_off[0].minlen);
    hal_uart_putc('-');
    q_print_dec(s_ad_off[0].maxlen);
    hal_uart_puts(" | B run ");
    q_print_dec((uint32_t)s_ad_off[1].run);
    hal_uart_puts(" len ");
    q_print_dec(s_ad_off[1].minlen);
    hal_uart_putc('-');
    q_print_dec(s_ad_off[1].maxlen);
    hal_uart_putc('\n');
    print_check("adaptive off keeps configured slice: ",
                s_ad_off[0].minlen == 8U && s_ad_off[0].maxlen == 8U &&
                s_ad_off[1].minlen == 1U && s_ad_off[1].maxlen == 1U);

    /* 段二：开启补差，超的一方片被压、欠的一方被抬 */
    ad_round(true, s_ad_on);
    hal_uart_puts("adaptive on:  A run ");
    q_print_dec((uint32_t)s_ad_on[0].run);
    hal_uart_puts(" len ");
    q_print_dec(s_ad_on[0].minlen);
    hal_uart_putc('-');
    q_print_dec(s_ad_on[0].maxlen);
    hal_uart_puts(" | B run ");
    q_print_dec((uint32_t)s_ad_on[1].run);
    hal_uart_puts(" len ");
    q_print_dec(s_ad_on[1].minlen);
    hal_uart_putc('-');
    q_print_dec(s_ad_on[1].maxlen);
    hal_uart_putc('\n');
    print_check("adaptive shortens hog: ", s_ad_on[0].minlen <= 6U);
    print_check("adaptive lengthens laggard: ", s_ad_on[1].maxlen >= 3U);
    print_check("adaptive raises laggard cpu: ",
                s_ad_on[1].run >= s_ad_off[1].run + 3U);

    /* 段三：单任务时补差没有比较对象，不该改变配置值 */
    task_init();
    task_adaptive_slice_set(true);
    int one = task_create(ad_short, NULL, 3U, -1);
    print_check("adaptive single task created: ", one >= 0);
    if (one >= 0) {
        task_set_slice(one, 8U);
    }
    task_run();
    hal_uart_puts("adaptive single len: ");
    q_print_dec(s_ad_single_len);
    hal_uart_putc('\n');
    print_check("adaptive single task untouched: ", s_ad_single_len == 8U);

    task_adaptive_slice_set(false);          /* 收尾恢复默认，避免影响后续 */

    print_check("adaptive all exited: ", task_is_clean());
    print_check("adaptive stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p117 clean\n");
    } else {
        hal_uart_puts("p117 LEAK\n");
    }
}

/* ============ 第 23 项：阻塞时长统计与任务类型判定 ============ */

static uint64_t s_wt_io_wait;
static uint64_t s_wt_io_run;
static bool     s_wt_io_flag;

static uint64_t s_wt_busy_wait;
static uint64_t s_wt_busy_run;
static bool     s_wt_busy_flag;

static uint64_t s_wt_mix_wait;
static uint64_t s_wt_mix_run;
static bool     s_wt_mix_flag;

/* 段一：整段都在等，应被判定为 IO 型 */
static void wt_sleeper(void *arg)
{
    (void)arg;
    task_delay(6U);
    int me = task_current();
    s_wt_io_wait = task_wait_ticks_since(me);
    s_wt_io_run = task_run_ticks(me);
    s_wt_io_flag = task_is_io_bound(me);
}

/* 段二：整段都在跑，阻塞时长应为 0 */
static void wt_busy(void *arg)
{
    (void)arg;
    st_busy(4U);
    int me = task_current();
    s_wt_busy_wait = task_wait_ticks(me);
    s_wt_busy_run = task_run_ticks(me);
    s_wt_busy_flag = task_is_io_bound(me);
}

/* 段三：先跑再等，等的时间超过跑的时间，仍算 IO 型 */
static void wt_mixed(void *arg)
{
    (void)arg;
    st_busy(3U);
    task_delay(5U);
    int me = task_current();
    s_wt_mix_wait = task_wait_ticks(me);
    s_wt_mix_run = task_run_ticks(me);
    s_wt_mix_flag = task_is_io_bound(me);
}

static void selftest_waitstats(void)
{
    /* 段一：全阻塞 */
    task_init();
    task_stats_snapshot();
    int sl = task_create(wt_sleeper, NULL, 3U, -1);
    print_check("wait sleeper task created: ", sl >= 0);
    task_run();
    hal_uart_puts("wait sleeper: wait ");
    q_print_dec((uint32_t)s_wt_io_wait);
    hal_uart_puts(" cpu ");
    q_print_dec((uint32_t)s_wt_io_run);
    hal_uart_putc('\n');
    print_check("wait sleep counted: ", s_wt_io_wait >= 4U && s_wt_io_wait <= 6U);
    print_check("wait io bound detected: ", s_wt_io_flag && s_wt_io_run <= 1U);

    /* 段二：全 CPU */
    task_init();
    int bu = task_create(wt_busy, NULL, 3U, -1);
    print_check("wait busy task created: ", bu >= 0);
    task_run();
    hal_uart_puts("wait busy: wait ");
    q_print_dec((uint32_t)s_wt_busy_wait);
    hal_uart_puts(" cpu ");
    q_print_dec((uint32_t)s_wt_busy_run);
    hal_uart_putc('\n');
    print_check("wait busy has no wait: ", s_wt_busy_wait == 0U);
    print_check("wait cpu bound not flagged: ", !s_wt_busy_flag && s_wt_busy_run >= 3U);

    /* 段三：混合 */
    task_init();
    int mx = task_create(wt_mixed, NULL, 3U, -1);
    print_check("wait mixed task created: ", mx >= 0);
    task_run();
    hal_uart_puts("wait mixed: wait ");
    q_print_dec((uint32_t)s_wt_mix_wait);
    hal_uart_puts(" cpu ");
    q_print_dec((uint32_t)s_wt_mix_run);
    hal_uart_putc('\n');
    print_check("wait mixed classified io: ", s_wt_mix_wait >= 4U && s_wt_mix_flag);

    /* 段四：无效句柄不该被误判成 IO 型 */
    print_check("wait invalid handle not io: ", !task_is_io_bound(-1) && !task_is_io_bound(99));

    print_check("wait all exited: ", task_is_clean());
    print_check("wait stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p118 clean\n");
    } else {
        hal_uart_puts("p118 LEAK\n");
    }
}

/* ============ 第 24 项：唤醒补贴（醒后首片减半） ============ */

static uint32_t s_bs_off_len;
static uint32_t s_bs_on_first;
static uint32_t s_bs_on_second;
static uint32_t s_bs_busy_len;

/* 睡一次就醒，然后读自己这一片有多长 */
static void bs_sleeper(void *arg)
{
    (void)arg;
    task_delay(3U);
    s_bs_off_len = task_slice_len(task_current());
}

/* 醒两次，看每次醒来是否都重新给短片 */
static void bs_wake_twice(void *arg)
{
    (void)arg;
    task_delay(3U);
    s_bs_on_first = task_slice_len(task_current());
    task_delay(3U);
    s_bs_on_second = task_slice_len(task_current());
}

/* 从不阻塞，补贴不该找上它 */
static void bs_busy(void *arg)
{
    (void)arg;
    st_busy(4U);
    s_bs_busy_len = task_slice_len(task_current());
}

static void selftest_boost(void)
{
    /* 段一：关闭对照——醒来照旧拿全片 */
    task_init();
    task_wait_boost_set(false);
    int a = task_create(bs_sleeper, NULL, 3U, -1);
    print_check("boost sleeper task created: ", a >= 0);
    task_set_slice(a, 8U);
    task_run();
    hal_uart_puts("boost off: slice ");
    q_print_dec(s_bs_off_len);
    hal_uart_puts(" count ");
    q_print_dec((uint32_t)task_wait_boost_count());
    hal_uart_putc('\n');
    print_check("boost off keeps full slice: ",
                s_bs_off_len == 8U && task_wait_boost_count() == 0U);

    /* 段二：开启——每次醒来首片取半 */
    task_init();
    task_wait_boost_set(true);
    int b = task_create(bs_wake_twice, NULL, 3U, -1);
    print_check("boost wake task created: ", b >= 0);
    task_set_slice(b, 8U);
    task_run();
    hal_uart_puts("boost on: first ");
    q_print_dec(s_bs_on_first);
    hal_uart_puts(" second ");
    q_print_dec(s_bs_on_second);
    hal_uart_puts(" count ");
    q_print_dec((uint32_t)task_wait_boost_count());
    hal_uart_putc('\n');
    print_check("boost on halves after wake: ", s_bs_on_first == 4U);
    print_check("boost re-arms each wake: ",
                s_bs_on_second == 4U && task_wait_boost_count() == 2U);

    /* 段三：纯 CPU 任务——先由一个阻塞任务触发一次，再比忙任务是否增计数 */
    task_init();
    task_wait_boost_set(true);
    int c = task_create(bs_sleeper, NULL, 3U, -1);
    print_check("boost control task created: ", c >= 0);
    task_set_slice(c, 8U);
    task_run();
    uint64_t before = task_wait_boost_count();
    int d = task_create(bs_busy, NULL, 3U, -1);
    print_check("boost busy task created: ", d >= 0);
    task_set_slice(d, 8U);
    task_run();
    uint64_t after = task_wait_boost_count();
    hal_uart_puts("boost busy: slice ");
    q_print_dec(s_bs_busy_len);
    hal_uart_puts(" count ");
    q_print_dec((uint32_t)before);
    hal_uart_puts("->");
    q_print_dec((uint32_t)after);
    hal_uart_putc('\n');
    print_check("boost busy task untouched: ",
                s_bs_busy_len == 8U && before == 1U && after == before);

    task_wait_boost_set(false);
    print_check("boost all exited: ", task_is_clean());
    print_check("boost stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p119 clean\n");
    } else {
        hal_uart_puts("p119 LEAK\n");
    }
}

/* ============ 第 25 项：自动补贴——判据与竞争门 ============ */

static uint32_t s_ba_alone;
static uint32_t s_ba_io;
static uint32_t s_ba_cpu;
static uint32_t s_ba_always;

static void ba_sleep_once(void *arg)
{
    (void)arg;
    task_delay(3U);
    s_ba_alone = task_slice_len(task_current());
}

static void ba_io_peer(void *arg)
{
    (void)arg;
    task_delay(3U);
    s_ba_io = task_slice_len(task_current());
}

static void ba_cpu_peer(void *arg)
{
    (void)arg;
    st_busy(10U);                            /* 撑到 IO 任务醒来之后才退 */
    s_ba_cpu = task_slice_len(task_current());
}

static void ba_always_alone(void *arg)
{
    (void)arg;
    task_delay(3U);
    s_ba_always = task_slice_len(task_current());
}

static void selftest_boost_auto(void)
{
    /* 段一：自动档 + 单任务——没有竞争者，不该给短片 */
    task_init();
    task_boost_mode_set(TASK_BOOST_AUTO);
    int a = task_create(ba_sleep_once, NULL, 3U, -1);
    print_check("auto alone task created: ", a >= 0);
    task_set_slice(a, 8U);
    task_run();
    hal_uart_puts("boost auto alone: slice ");
    q_print_dec(s_ba_alone);
    hal_uart_putc('\n');
    print_check("auto quiet when alone: ", s_ba_alone == 8U);

    /* 段二：自动档 + 两个同级——IO 的给短片，纯 CPU 的不给 */
    task_init();
    task_boost_mode_set(TASK_BOOST_AUTO);
    int io = task_create(ba_io_peer, NULL, 3U, -1);
    int cp = task_create(ba_cpu_peer, NULL, 3U, -1);
    print_check("auto peer tasks created: ", io >= 0 && cp >= 0);
    if (io >= 0) {
        task_set_slice(io, 8U);
    }
    if (cp >= 0) {
        task_set_slice(cp, 8U);
    }
    task_run();
    hal_uart_puts("boost auto peers: io ");
    q_print_dec(s_ba_io);
    hal_uart_puts(" cpu ");
    q_print_dec(s_ba_cpu);
    hal_uart_putc('\n');
    print_check("auto boosts io under contention: ", s_ba_io == 4U);
    print_check("auto leaves cpu peer alone: ", s_ba_cpu == 8U);

    /* 段三：同一场景换常开档——单任务也给，证明段一的抑制确实来自竞争门 */
    task_init();
    task_boost_mode_set(TASK_BOOST_ALWAYS);
    int b = task_create(ba_always_alone, NULL, 3U, -1);
    print_check("always alone task created: ", b >= 0);
    task_set_slice(b, 8U);
    task_run();
    hal_uart_puts("boost always alone: slice ");
    q_print_dec(s_ba_always);
    hal_uart_putc('\n');
    print_check("always boosts even alone: ", s_ba_always == 4U);

    task_boost_mode_set(TASK_BOOST_OFF);
    print_check("auto boost all exited: ", task_is_clean());
    print_check("auto boost stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p120 clean\n");
    } else {
        hal_uart_puts("p120 LEAK\n");
    }
}

/* ============ 第 26 项：任务权重——同级分配比例 ============ */

static volatile uint32_t s_wt_stop;
static int      s_wt_a_tid;
static int      s_wt_b_tid;
static uint64_t s_wt_snap_a;
static uint64_t s_wt_snap_b;
static uint32_t s_wt_len_a;
static uint32_t s_wt_len_b;
static uint32_t s_wt_clamp;
static uint32_t s_wt_adapt_a;
static uint32_t s_wt_adapt_b;

static void wt_probe(void *arg)
{
    uint32_t which = (uint32_t)(uintptr_t)arg;
    st_busy(2U);
    uint32_t len = task_slice_len(task_current());
    if (which == 0U) {
        s_wt_len_a = len;
    } else {
        s_wt_len_b = len;
    }
}

static void wt_busy_loop(void *arg)
{
    (void)arg;
    while (s_wt_stop == 0U) {
        st_busy(3U);
    }
}

static void wt_watch(void *arg)
{
    (void)arg;
    task_delay(24U);
    s_wt_snap_a = task_run_ticks(s_wt_a_tid);
    s_wt_snap_b = task_run_ticks(s_wt_b_tid);
    s_wt_stop = 1U;
}

static void wt_clamp_probe(void *arg)
{
    (void)arg;
    st_busy(2U);
    s_wt_clamp = task_slice_len(task_current());
}

static void wt_adapt_probe(void *arg)
{
    uint32_t which = (uint32_t)(uintptr_t)arg;
    st_busy(6U);
    uint32_t len = task_slice_len(task_current());
    if (which == 0U) {
        s_wt_adapt_a = len;
    } else {
        s_wt_adapt_b = len;
    }
}

static void selftest_weight(void)
{
    /* 段一：权重是基准片长的乘数 */
    task_init();
    task_adaptive_slice_set(false);
    task_boost_mode_set(TASK_BOOST_OFF);
    int a1 = task_create(wt_probe, NULL, 2U, -1);
    int b1 = task_create(wt_probe, arg_tag(1), 2U, -1);
    print_check("weight probe tasks created: ", a1 >= 0 && b1 >= 0);
    task_set_slice(a1, 4U);
    task_set_slice(b1, 4U);
    task_set_weight(a1, 1U);
    task_set_weight(b1, 2U);
    task_run();
    hal_uart_puts("weight base slice: w1 ");
    q_print_dec(s_wt_len_a);
    hal_uart_puts(" w2 ");
    q_print_dec(s_wt_len_b);
    hal_uart_putc('\n');
    print_check("weight multiplies base slice: ",
                s_wt_len_a == 4U && s_wt_len_b == 8U);

    /* 段二：实际 CPU 时间按权重 1:2 分配（同片配置，只差权重） */
    task_init();
    task_adaptive_slice_set(false);
    s_wt_stop = 0U;
    int a2 = task_create(wt_busy_loop, NULL, 2U, -1);
    int b2 = task_create(wt_busy_loop, NULL, 2U, -1);
    print_check("weight ratio tasks created: ", a2 >= 0 && b2 >= 0);
    s_wt_a_tid = a2;
    s_wt_b_tid = b2;
    task_set_slice(a2, 4U);
    task_set_slice(b2, 4U);
    task_set_weight(a2, 1U);
    task_set_weight(b2, 2U);
    int w = task_create(wt_watch, NULL, 3U, -1);
    print_check("weight watcher created: ", w >= 0);
    task_run();
    hal_uart_puts("weight cpu ratio: w1 ");
    q_print_dec((uint32_t)s_wt_snap_a);
    hal_uart_puts(" w2 ");
    q_print_dec((uint32_t)s_wt_snap_b);
    hal_uart_putc('\n');
    print_check("weight gives 1:2 cpu: ",
                s_wt_snap_a >= 6U && s_wt_snap_a <= 10U &&
                s_wt_snap_b >= 13U && s_wt_snap_b <= 19U &&
                s_wt_snap_b >= (s_wt_snap_a * 2U - 2U));

    /* 段三：越界拒绝，边界值生效 */
    task_init();
    int t3 = task_create(wt_probe, NULL, 2U, -1);
    print_check("weight guard task created: ", t3 >= 0);
    bool ok0 = task_set_weight(t3, 0U);
    uint32_t after0 = task_weight_of(t3);
    bool ok9 = task_set_weight(t3, 9U);
    bool ok5 = task_set_weight(t3, 5U);
    uint32_t after5 = task_weight_of(t3);
    print_check("weight rejects zero: ", !ok0 && after0 == 1U);
    print_check("weight rejects oversize: ", !ok9 && after5 == 5U);
    print_check("weight accepts in range: ", ok5 && after5 == 5U);
    task_run();

    /* 段四：权重乘出来的片长仍受上限约束 */
    task_init();
    int t4 = task_create(wt_clamp_probe, NULL, 2U, -1);
    print_check("weight clamp task created: ", t4 >= 0);
    task_set_slice(t4, 16U);
    task_set_weight(t4, 8U);
    task_run();
    hal_uart_puts("weight clamp slice: ");
    q_print_dec(s_wt_clamp);
    hal_uart_putc('\n');
    print_check("weight clamps to slice max: ", s_wt_clamp == 64U);

    /* 段五：自适应按配置片长求均值，不把权重比例拉平 */
    task_init();
    task_adaptive_slice_set(true);
    int a5 = task_create(wt_adapt_probe, NULL, 2U, -1);
    int b5 = task_create(wt_adapt_probe, arg_tag(1), 2U, -1);
    print_check("weight adapt tasks created: ", a5 >= 0 && b5 >= 0);
    task_set_slice(a5, 4U);
    task_set_slice(b5, 4U);
    task_set_weight(a5, 1U);
    task_set_weight(b5, 2U);
    task_run();
    task_adaptive_slice_set(false);
    hal_uart_puts("weight adapt slice: w1 ");
    q_print_dec(s_wt_adapt_a);
    hal_uart_puts(" w2 ");
    q_print_dec(s_wt_adapt_b);
    hal_uart_putc('\n');
    print_check("adaptive keeps weight ratio: ",
                s_wt_adapt_a == 4U && s_wt_adapt_b == 8U);

    print_check("weight all exited: ", task_is_clean());
    print_check("weight stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p121 clean\n");
    } else {
        hal_uart_puts("p121 LEAK\n");
    }
}

/* ============ 第 27 项：SMP 双核地基——hart 启动 + 跨核自旋锁 ============ */

static void selftest_smp(void)
{
    /* 段一：1 号核是否真的从复位向量进来、通过放行门 */
    bool up = smp_wait_secondary(20U);
    hal_uart_puts("smp secondary started/online: ");
    q_print_dec(smp_secondary_started());
    hal_uart_putc('/');
    q_print_dec(smp_secondary_online());
    hal_uart_putc('\n');
    print_check("smp secondary hart started: ", smp_secondary_started() == 1U);
    print_check("smp secondary hart online: ", up);

    /* 段二：两边各进临界区 200 次，看计数有没有丢、有没有并发进门 */
    smp_job_t *job = smp_job();
    smp_job_reset(200U);
    if (up) {
        hal_irq_disable();                  /* 主核这段不被打断，免得中断切走让对手干等 */
        smp_job_kick();
        smp_job_run_side(0U);
        hal_irq_enable();
        uint64_t t0 = hal_get_tick();
        while (job->done_secondary == 0U) {
            if ((hal_get_tick() - t0) >= 20U) {
                break;
            }
            __asm__ volatile("nop");
        }
    }
    hal_uart_puts("smp counter/overlap: ");
    q_print_dec((uint32_t)job->counter);
    hal_uart_putc('/');
    q_print_dec(job->overlap);
    hal_uart_putc('\n');
    print_check("smp counter no loss: ", job->counter == 400U);
    print_check("smp critical exclusive: ", job->overlap == 0U);
    print_check("smp secondary finished rounds: ", job->done_secondary == 1U);

    print_check("smp resources clean: ", task_is_clean() && pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p122 clean\n");
    } else {
        hal_uart_puts("p122 LEAK\n");
    }
}

/* 轮询等待一个计数变量到达目标值，超时用 mtime（10 MHz，全局同源） */
static bool wait_until_volatile(volatile uint32_t *flag, uint32_t want, uint64_t us_limit)
{
    uint64_t t0 = hal_get_mtime();
    while (__atomic_load_n(flag, __ATOMIC_ACQUIRE) < want) {
        if ((hal_get_mtime() - t0) > us_limit) {
            return false;
        }
    }
    return true;
}

/* ============ 第 28 项：从核参与调度（任务按核分区） ============ */

static volatile uint32_t s_p23_cpu_by_owner[2];
static volatile uint32_t s_p23_done[2];
static volatile uint32_t s_p23_short_sleep[2];
static uint32_t s_p23_want[4] = { 0U, 0U, 1U, 1U };

/*
 * 同一个任务体跑在两核上：want 是「期望的核号」，cpu 是「实际跑在哪」。
 * 两者一致才证明 owner 过滤真的生效——不是碰巧谁先抢到谁跑。
 * task_delay 是第二重证据：它靠本核 tick 中断把自己唤醒；
 * 从核若没有自己的 mtimecmp，这个 delay 会永远睡下去。
 */
static void p23_worker(void *arg)
{
    uint32_t want = *(uint32_t *)arg;
    uint32_t slot = want & 1U;
    __atomic_store_n(&s_p23_cpu_by_owner[slot], smp_cpu_index(), __ATOMIC_RELEASE);

    uint64_t t0 = hal_get_tick();
    task_delay(5U);
    uint64_t t1 = hal_get_tick();
    if ((t1 - t0) < 5U) {
        __atomic_store_n(&s_p23_short_sleep[slot], 1U, __ATOMIC_RELEASE);
    }
    __atomic_add_fetch(&s_p23_done[slot], 1U, __ATOMIC_RELAXED);
}

static void selftest_smp_sched(void)
{
    hal_uart_puts("\n[p23] secondary hart joins scheduling\n");

    task_init();
    s_p23_cpu_by_owner[0] = 0xFFFFFFFFU;
    s_p23_cpu_by_owner[1] = 0xFFFFFFFFU;
    s_p23_done[0] = 0U;
    s_p23_done[1] = 0U;
    s_p23_short_sleep[0] = 0U;
    s_p23_short_sleep[1] = 0U;

    /* 先占住主核 idle 槽：两核同时 alloc_slot 会抢到同一个槽位 */
    task_ensure_idle();

    int ta = task_create(p23_worker, &s_p23_want[0], 1U, -1);
    int tb = task_create(p23_worker, &s_p23_want[1], 1U, -1);
    int tc = task_create(p23_worker, &s_p23_want[2], 1U, -1);
    int td = task_create(p23_worker, &s_p23_want[3], 1U, -1);
    print_check("p23 create four jobs: ",
                ta >= 0 && tb >= 0 && tc >= 0 && td >= 0);

    bool own = task_set_owner(ta, 0U) && task_set_owner(tb, 0U) &&
               task_set_owner(tc, 1U) && task_set_owner(td, 1U);
    print_check("p23 owner assigned: ", own);
    print_check("p23 owner readable: ",
                task_owner_of(tc) == 1U && task_owner_of(td) == 1U &&
                task_owner_of(ta) == 0U);
    print_check("p23 owner hart bounded: ",
                !task_set_owner(ta, (uint32_t)SMP_MAX_HARTS));

    smp_dispatch_go();                 /* 放从核进调度：此刻任务表已建完 */
    task_run();                        /* 主核只挑 owner==0 的两单 */

    bool sec = smp_wait_dispatch(100U);       /* 从核已接管调度 */
    /* 从核此后常驻，主核 task_run 返回不代表它跑完了——单独等它那两单落地 */
    bool both_ran = wait_until_volatile(&s_p23_done[1], 2U, 10000000ULL);

    hal_uart_puts("p23 job cpu by owner: ");
    q_print_dec(s_p23_cpu_by_owner[0]);
    hal_uart_putc('/');
    q_print_dec(s_p23_cpu_by_owner[1]);
    hal_uart_puts("  done: ");
    q_print_dec(s_p23_done[0]);
    hal_uart_putc('/');
    q_print_dec(s_p23_done[1]);
    hal_uart_putc('\n');

    print_check("p23 jobs ran on own hart: ",
                s_p23_cpu_by_owner[0] == 0U && s_p23_cpu_by_owner[1] == 1U);
    print_check("p23 both harts finished jobs: ",
                s_p23_done[0] == 2U && s_p23_done[1] == 2U && both_ran);
    print_check("p23 delay woke on both harts: ",
                s_p23_short_sleep[0] == 0U && s_p23_short_sleep[1] == 0U);
    print_check("p23 secondary dispatch done: ", sec);
    print_check("p23 resources clean: ", task_is_clean() && pmm_is_clean());

    if (task_is_clean() && pmm_is_clean() && sec && both_ran) {
        hal_uart_puts("p123 clean\n");
    } else {
        hal_uart_puts("p123 LEAK\n");
    }
}

/* ============ 第 29 项：核间中断与跨核唤醒 ============ */

#define P24_CHAN      0x20241202ULL
#define P24_ROUNDS    3U
#define P24_GIVE_UP_US 200000ULL       /* 等唤醒 20 ms 就认输：tick 是 100 ms，差一个量级 */

static volatile uint32_t s_p24_done;        /* 已被唤醒的次数 */
static volatile uint32_t s_p24_seen_cpu;    /* 任务体回读到的核号 */

static void p24_sleeper(void *arg)
{
    (void)arg;
    __atomic_store_n(&s_p24_seen_cpu, smp_cpu_index(), __ATOMIC_RELEASE);
    for (uint32_t r = 0; r < P24_ROUNDS; r++) {
        task_block_on(P24_CHAN);            /* 谁叫醒我，由对面那核的 IPI 决定 */
        __atomic_add_fetch(&s_p24_done, 1U, __ATOMIC_RELAXED);
    }
}

/* 等「登记等待者」出现，而不是等某个自设标志：wait_chan 置位的时刻才算真睡着 */
static bool p24_wait_waiter(uint64_t us_limit)
{
    uint64_t t0 = hal_get_mtime();
    while (task_waiter_count(P24_CHAN) < 1U) {
        if ((hal_get_mtime() - t0) > us_limit) {
            return false;
        }
    }
    return true;
}

static bool p24_wait_clean(uint64_t us_limit)
{
    uint64_t t0 = hal_get_mtime();
    while (!(task_is_clean() && pmm_is_clean())) {
        if ((hal_get_mtime() - t0) > us_limit) {
            return false;
        }
    }
    return true;
}

static void selftest_ipi(void)
{
    hal_uart_puts("\n[p24] cross-hart wakeup by IPI\n");

    s_p24_done = 0U;
    s_p24_seen_cpu = 0xFFFFFFFFU;

    int tid = task_create(p24_sleeper, NULL, 1U, -1);
    print_check("p24 sleeper created: ", tid >= 0);
    print_check("p24 sleeper pinned to hart1: ", tid >= 0 && task_set_owner(tid, 1U));

    /* 从核此刻在 wfi：新任务只是 READY，不会自己跑起来，得有人叫它 */
    smp_ipi_send(1U);

    bool armed = p24_wait_waiter(2000000ULL);       /* 200 ms 内睡着 */
    print_check("p24 sleeper armed on hart1: ", armed && s_p24_seen_cpu == 1U);

    uint64_t worst = 0U;
    uint32_t woke = 0U;
    for (uint32_t r = 1U; r <= P24_ROUNDS && armed; r++) {
        if (!p24_wait_waiter(2000000ULL)) {
            break;
        }
        uint64_t t0 = hal_get_mtime();
        task_wake_channel(P24_CHAN);                /* 目标在 1 号核 → mark_ready 发 IPI */
        bool ok = wait_until_volatile(&s_p24_done, r, P24_GIVE_UP_US);
        uint64_t dt = hal_get_mtime() - t0;
        if (dt > worst) {
            worst = dt;
        }
        if (!ok) {
            break;
        }
        woke = r;
    }

    hal_uart_puts("p24 wake latency: ");
    q_print_dec((uint32_t)(worst / 10U));           /* mtime 10 MHz：1 µs = 10 */
    hal_uart_puts(" us worst of ");
    q_print_dec(P24_ROUNDS);
    hal_uart_puts("\n");

    print_check("p24 woke all rounds: ", woke == P24_ROUNDS);
    print_check("p24 latency below tick: ", worst < P24_GIVE_UP_US);
    print_check("p24 resources clean: ", p24_wait_clean(100000ULL));

    if (woke == P24_ROUNDS && worst < P24_GIVE_UP_US &&
        task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p124 clean\n");
    } else {
        hal_uart_puts("p124 LEAK\n");
    }
}

/* ============ 第 30 项：任务表跨核安全与就绪任务迁移 ============ */

#define P25_JOBS 6U

static volatile uint32_t s_p25_done;
static volatile uint32_t s_p25_cpu_mask;          /* 位图：哪些核跑过任务 */
static volatile uint32_t s_p25_ran[TASK_TABLE_SIZE];

static void p25_job(void *arg)
{
    uintptr_t id = (uintptr_t)arg;
    uint32_t me = smp_cpu_index();
    __atomic_or_fetch(&s_p25_cpu_mask, 1U << me, __ATOMIC_RELEASE);
    if (id < TASK_TABLE_SIZE) {
        __atomic_add_fetch(&s_p25_ran[id], 1U, __ATOMIC_RELAXED);
    }
    __atomic_add_fetch(&s_p25_done, 1U, __ATOMIC_RELEASE);
}

/* 空任务：建完立刻被外部回收，用来验证「从核上建/销任务」这条路 */
static void p25_empty(void *arg)
{
    (void)arg;
}

static volatile int      s_p25_b_ok;
static volatile uint32_t s_p25_b_done;

static void p25_builder(void *arg)
{
    (void)arg;
    int a = task_create(p25_empty, NULL, 1U, -1);
    int b = task_create(p25_empty, NULL, 1U, -1);
    /* 先归到本核，主核就不会抢先去跑它们；再在这里回收，走的正是表锁路径 */
    if (a >= 0) { (void)task_set_owner(a, 1U); }
    if (b >= 0) { (void)task_set_owner(b, 1U); }
    bool good = (a >= 0) && (b >= 0) && (a != b);
    if (a >= 0) { (void)task_exit(a); }
    if (b >= 0) { (void)task_exit(b); }
    __atomic_store_n(&s_p25_b_ok, good ? 1 : 0, __ATOMIC_RELEASE);
    __atomic_store_n(&s_p25_b_done, 1U, __ATOMIC_RELEASE);
}

#define P25_STRESS_ROUNDS 30U

static volatile uint32_t s_p25_err;
static volatile uint32_t s_p25_rounds;
static volatile uint64_t s_p25_t0;                /* 两核共同的起跑时刻（mtime） */

/*
 * 两核各跑一份：同时 create/create/exit，把锁没生效的形状（抢同槽）显出来。
 * 关键在「同时」——不从同一个时刻起跑，两核的时间差远大于一轮循环的耗时，
 * 永远不会重叠（第一版就是这样：overlap 恒 0，看着像锁生效，其实只是错开）。
 * 所以先约定一个共同的起跑时刻，两边忙等到点再冲。
 */
static void p25_stress(void *arg)
{
    (void)arg;
    uint64_t t0 = __atomic_load_n(&s_p25_t0, __ATOMIC_ACQUIRE);
    while (hal_get_mtime() < t0) {
        /* 对齐到同一时刻 */
    }
    for (uint32_t r = 0; r < P25_STRESS_ROUNDS; r++) {
        int a = task_create(p25_empty, NULL, 1U, -1);
        int b = task_create(p25_empty, NULL, 1U, -1);
        if (a < 0 || b < 0 || a == b ||
            a >= (int)TASK_TABLE_SIZE || b >= (int)TASK_TABLE_SIZE) {
            __atomic_add_fetch(&s_p25_err, 1U, __ATOMIC_RELAXED);
        }
        if (a >= 0) { (void)task_exit(a); }
        if (b >= 0) { (void)task_exit(b); }
        __atomic_add_fetch(&s_p25_rounds, 1U, __ATOMIC_RELEASE);
    }
}

static volatile uint32_t s_p25_hold_done;

/* 在从核上把表锁占住一段时间，留给主核去探查 */
static void p25_holder(void *arg)
{
    (void)arg;
    (void)task_tbl_hold(200000ULL);
    __atomic_store_n(&s_p25_hold_done, 1U, __ATOMIC_RELEASE);
}

static uint32_t p25_ready_count(uint32_t hart)
{
    uint32_t n = 0U;
    for (int i = 0; i < (int)TASK_TABLE_SIZE; i++) {
        if (task_owner_of(i) == hart && task_state_of(i) == TASK_READY) {
            n++;
        }
    }
    return n;
}

static void selftest_balance(void)
{
    hal_uart_puts("\n[p25] shared task table + ready-task migration\n");

    s_p25_done = 0U;
    s_p25_cpu_mask = 0U;
    for (size_t i = 0; i < TASK_TABLE_SIZE; i++) {
        s_p25_ran[i] = 0U;
    }

    int tids[P25_JOBS];
    bool created = true;
    for (uint32_t i = 0; i < P25_JOBS; i++) {
        tids[i] = task_create(p25_job, (void *)(uintptr_t)i, 1U, -1);
        if (tids[i] < 0) {
            created = false;
        }
    }
    print_check("p25 six jobs created: ", created);

    bool distinct = created;
    for (uint32_t i = 0; i < P25_JOBS && distinct; i++) {
        for (uint32_t j = i + 1U; j < P25_JOBS; j++) {
            if (tids[i] == tids[j]) {
                distinct = false;
            }
        }
    }
    print_check("p25 slots distinct: ", distinct);

    int moved = task_balance();
    hal_uart_puts("p25 balance moved: ");
    q_print_dec((uint32_t)moved);
    hal_uart_puts("\n");
    print_check("p25 balance moved jobs: ", moved >= 1);

    /* 先清点再叫醒：叫早了从核会当场把它们跑掉，分布就不可观测 */
    uint32_t c0 = p25_ready_count(0U);
    uint32_t c1 = p25_ready_count(1U);
    uint32_t diff = (c0 > c1) ? (c0 - c1) : (c1 - c0);
    hal_uart_puts("p25 ready split 0/1: ");
    q_print_dec(c0);
    hal_uart_puts("/");
    q_print_dec(c1);
    hal_uart_puts("\n");
    print_check("p25 owner split even: ", diff <= 1U && c1 >= 1U);

    if (moved > 0) {
        smp_ipi_send(1U);             /* 搬完再叫：从核此刻还睡在 wfi 里 */
    }
    task_run();
    bool all = wait_until_volatile(&s_p25_done, P25_JOBS, 10000000ULL);
    print_check("p25 all jobs completed: ", all);
    print_check("p25 jobs ran on both harts: ",
                __atomic_load_n(&s_p25_cpu_mask, __ATOMIC_ACQUIRE) == 0x3U);

    s_p25_b_ok = 0;
    s_p25_b_done = 0U;
    int bid = task_create(p25_builder, NULL, 1U, -1);
    bool pinned = (bid >= 0) && task_set_owner(bid, 1U);
    smp_ipi_send(1U);
    task_run();                       /* 主核此刻没有本核任务，直接返回 */
    bool bdone = wait_until_volatile(&s_p25_b_done, 1U, 5000000ULL);
    print_check("p25 builder on hart1 built two: ",
                bdone && pinned &&
                __atomic_load_n(&s_p25_b_ok, __ATOMIC_ACQUIRE) == 1);

    /* 两核同时建/销：有锁时每个槽位只属于一个建造者，没有「两核拿到同一空槽」 */
    s_p25_err = 0U;
    s_p25_rounds = 0U;
    task_tbl_overlap_reset();
    task_tbl_slow_set(true);          /* 压测期把临界区拉长：重叠要能被看见 */
    __atomic_store_n(&s_p25_t0, hal_get_mtime() + 500000ULL, __ATOMIC_RELEASE);  /* 50 ms 后同时起跑 */
    int sid0 = task_create(p25_stress, NULL, 1U, -1);
    int sid1 = task_create(p25_stress, NULL, 1U, -1);
    bool two = (sid0 >= 0) && (sid1 >= 0) && (sid0 != sid1) &&
               task_set_owner(sid1, 1U);
    smp_ipi_send(1U);
    task_run();
    bool stressed = wait_until_volatile(&s_p25_rounds, 2U * P25_STRESS_ROUNDS, 10000000ULL);
    uint32_t err = __atomic_load_n(&s_p25_err, __ATOMIC_ACQUIRE);
    hal_uart_puts("p25 stress rounds/errors: ");
    q_print_dec(__atomic_load_n(&s_p25_rounds, __ATOMIC_ACQUIRE));
    hal_uart_puts("/");
    q_print_dec(err);
    hal_uart_puts("\n");
    task_tbl_slow_set(false);
    uint32_t ovl = task_tbl_overlap();
    hal_uart_puts("p25 table-lock overlap: ");
    q_print_dec(ovl);
    hal_uart_puts("\n");
    print_check("p25 stress both harts ran: ", two && stressed);
    print_check("p25 stress no slot clash: ", stressed && err == 0U);
    print_check("p25 critical section exclusive: ", stressed && ovl == 0U);

    /* 确定的互斥验证：从核持锁停 200 ms，主核去 trylock 必须被挡住 */
    s_p25_hold_done = 0U;
    int hid = task_create(p25_holder, NULL, 1U, -1);
    bool hp = (hid >= 0) && task_set_owner(hid, 1U);
    smp_ipi_send(1U);
    uint64_t w0 = hal_get_mtime();
    while ((hal_get_mtime() - w0) < 30000ULL) {      /* 给从核 30 ms 进临界区 */
        /* 等它进去 */
    }
    bool blocked = task_tbl_probe();
    print_check("p25 table lock blocks other hart: ", hp && blocked);
    bool held = wait_until_volatile(&s_p25_hold_done, 1U, 1000000ULL);

    bool clean = p24_wait_clean(200000ULL);
    print_check("p25 resources clean: ", clean);

    if (created && distinct && moved >= 1 && diff <= 1U && c1 >= 1U && all &&
        __atomic_load_n(&s_p25_cpu_mask, __ATOMIC_ACQUIRE) == 0x3U &&
        bdone && two && stressed && err == 0U && ovl == 0U &&
        hp && blocked && held &&
        clean && task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p125 clean\n");
    } else {
        hal_uart_puts("p125 LEAK\n");
    }
}

/* ============ 第 31 项：就绪位图 / 加权均衡 / 跨核移交 ============ */

#define P26_JOBS 5U
#define P26_LONG_ROUNDS 12U

static volatile uint32_t s_p26_done;
static volatile uint32_t s_p26_mask;

static void p26_job(void *arg)
{
    (void)arg;
    uint32_t me = smp_cpu_index();
    __atomic_or_fetch(&s_p26_mask, 1U << me, __ATOMIC_RELEASE);
    __atomic_add_fetch(&s_p26_done, 1U, __ATOMIC_RELEASE);
}

static volatile uint32_t s_p26_long_mask;
static volatile uint32_t s_p26_long_rounds;
static volatile uint32_t s_p26_long_done;

/*
 * 长任务：占住一个核跑十几片。
 * 每片先忙等 2 ms（真的占一会儿 CPU，主核才来得及发起移交），再主动让出——
 * 让出而不是睡眠，是因为移交只接受 RUNNING/READY 的任务：睡着的任务没有可
 * 交接的现场，硬搬等于把它的唤醒时机带走。
 */
static void p26_long(void *arg)
{
    (void)arg;
    for (uint32_t r = 0; r < P26_LONG_ROUNDS; r++) {
        uint32_t me = smp_cpu_index();
        __atomic_or_fetch(&s_p26_long_mask, 1U << me, __ATOMIC_RELEASE);
        __atomic_add_fetch(&s_p26_long_rounds, 1U, __ATOMIC_RELEASE);
        hal_delay_ms(2U);
        task_yield();
    }
    __atomic_add_fetch(&s_p26_long_done, 1U, __ATOMIC_RELEASE);
}

static volatile uint32_t s_p26_helper_done;

/* 陪跑任务：证明「长任务被压在一个核上」时，同核的别的任务并没有被饿死 */
static void p26_helper(void *arg)
{
    (void)arg;
    for (uint32_t i = 0; i < 3U; i++) {
        hal_delay_ms(1U);
        task_yield();
    }
    __atomic_add_fetch(&s_p26_helper_done, 1U, __ATOMIC_RELEASE);
}

static void selftest_rq(void)
{
    hal_uart_puts("\n[p26] ready bitmap + weighted balance + cross-hart handover\n");

    /*
     * 先测「就绪任务被外部销毁」这一条。
     * 这是位图唯一会出错的形状：位挂在一个已经不存在的槽上。任务自己在跑时位
     * 早就被摘掉了（进入 RUNNING 那一刻清的），所以「跑完退出」根本测不出来——
     * 第一版反证（删 exit_current 的清位）照过，原因就在这里。
     */
    int x1 = task_create(p26_job, NULL, 1U, -1);
    int x2 = task_create(p26_job, NULL, 1U, -1);
    bool xok = (x1 >= 0) && (x2 >= 0) && (x1 != x2) &&
               task_set_owner(x1, 1U) && task_set_owner(x2, 1U);
    bool xexit = xok && task_exit(x1) && task_exit(x2);
    print_check("p26 ready slot exit keeps bitmap clean: ",
                xexit && task_rq_audit() == 0U);

    /* ---- 第一段：加权均衡 ---- */
    s_p26_done = 0U;
    s_p26_mask = 0U;
    int tids[P26_JOBS];
    bool created = true;
    for (uint32_t i = 0; i < P26_JOBS; i++) {
        tids[i] = task_create(p26_job, NULL, 1U, -1);
        if (tids[i] < 0) {
            created = false;
        }
    }
    print_check("p26 five jobs created: ", created);

    /* 两个重活（权重 4）混在三个轻活里：只看个数的均衡会把它们一起压到一边 */
    bool staged = created;
    if (created) {
        staged = task_set_weight(tids[0], 4U) && task_set_weight(tids[1], 4U);
    }
    print_check("p26 weights staged: ", staged);

    int moved = task_balance();
    hal_uart_puts("p26 balance moved: ");
    q_print_dec((uint32_t)moved);
    hal_uart_puts("\n");

    uint32_t n0 = task_ready_count(0U);
    uint32_t n1 = task_ready_count(1U);
    uint32_t w0 = task_ready_weight(0U);
    uint32_t w1 = task_ready_weight(1U);
    hal_uart_puts("p26 split 0/1 (n/w): ");
    q_print_dec(n0);
    hal_uart_puts("/");
    q_print_dec(w0);
    hal_uart_puts("  ");
    q_print_dec(n1);
    hal_uart_puts("/");
    q_print_dec(w1);
    hal_uart_puts("\n");

    uint32_t nd = (n0 > n1) ? (n0 - n1) : (n1 - n0);
    uint32_t wd = (w0 > w1) ? (w0 - w1) : (w1 - w0);
    print_check("p26 weighted split even: ", moved >= 1 && nd <= 1U && wd <= 2U);
    print_check("p26 ready bitmap consistent: ", task_rq_audit() == 0U);

    if (moved > 0) {
        smp_ipi_send(1U);
    }
    task_run();
    bool ran = wait_until_volatile(&s_p26_done, P26_JOBS, 5000000ULL);
    print_check("p26 weighted jobs all ran: ",
                ran &&
                __atomic_load_n(&s_p26_mask, __ATOMIC_ACQUIRE) == 0x3U &&
                task_rq_audit() == 0U);

    /* ---- 第二段：跨核移交 ---- */
    s_p26_long_mask = 0U;
    s_p26_long_rounds = 0U;
    s_p26_long_done = 0U;
    s_p26_helper_done = 0U;

    int lid = task_create(p26_long, NULL, 1U, -1);
    int h1 = task_create(p26_helper, NULL, 1U, -1);
    int h2 = task_create(p26_helper, NULL, 1U, -1);
    bool pinned = (lid >= 0) && (h1 >= 0) && (h2 >= 0) &&
                  task_set_owner(lid, 1U) &&
                  task_set_owner(h1, 1U) && task_set_owner(h2, 1U);
    print_check("p26 handover prepared: ", pinned);
    smp_ipi_send(1U);
    task_run();                       /* 主核此刻没有本核任务：直接返回 */

    bool started = wait_until_volatile(&s_p26_long_rounds, 2U, 3000000ULL);
    print_check("p26 long job started on hart1: ",
                started &&
                __atomic_load_n(&s_p26_long_mask, __ATOMIC_ACQUIRE) == 0x2U);

    /* 参数是「任务此刻在哪个核」（被请求方），不是「我要搬到哪个核」 */
    bool req = task_migrate_request(lid, 1U);
    bool swapped = false;
    uint64_t sw0 = hal_get_mtime();
    while ((hal_get_mtime() - sw0) < 5000ULL) {   /* 5 ms 上限：apply 在 IPI 后微秒级完成 */
        if (task_owner_of(lid) == 0U) {
            swapped = true;
            break;
        }
    }
    print_check("p26 handover requested: ", req);
    print_check("p26 handover switched owner: ", swapped);
    hal_uart_puts("p26 handover count: ");
    q_print_dec(task_mig_done_count());
    hal_uart_puts("\n");

    task_run();                       /* 把接过来的长任务跑到收尾 */
    bool ldone = wait_until_volatile(&s_p26_long_done, 1U, 5000000ULL);
    uint32_t lmask = __atomic_load_n(&s_p26_long_mask, __ATOMIC_ACQUIRE);
    print_check("p26 long job ran on both harts: ", ldone && lmask == 0x3U);

    bool hdone = wait_until_volatile(&s_p26_helper_done, 2U, 3000000ULL);
    print_check("p26 peer not starved: ",
                hdone && __atomic_load_n(&s_p26_helper_done, __ATOMIC_ACQUIRE) == 2U);

    bool clean = p24_wait_clean(300000ULL);
    print_check("p26 final bitmap clean: ", task_rq_audit() == 0U);
    print_check("p26 resources clean: ", clean);

    if (created && staged && moved >= 1 && nd <= 1U && wd <= 2U && ran &&
        ldone && lmask == 0x3U && req && swapped &&
        task_mig_done_count() >= 1U && hdone &&
        clean && task_rq_audit() == 0U && task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p126 clean\n");
    } else {
        hal_uart_puts("p126 LEAK\n");
    }
}

/* ============ 第 32 项：状态即编码 / 任意时刻审计 / 优先级感知均衡 ============ */

#define P27_WORK_ROUNDS   24U
#define P27_AUDIT_SAMPLES 48U

static volatile uint32_t s_p27_work_done;
static volatile uint32_t s_p27_audit_bad;
static volatile uint32_t s_p27_audit_samples;
static volatile uint32_t s_p27_running_seen;

/* 陪跑任务：靠 task_yield 制造大量「RUNNING→READY→RUNNING」的状态变迁。
   每次让出都要走一遍 pick + 两次状态写，是给审计制造窗口的最好办法。 */
static void p27_worker(void *arg)
{
    (void)arg;
    for (uint32_t r = 0; r < P27_WORK_ROUNDS; r++) {
        task_yield();
    }
    __atomic_add_fetch(&s_p27_work_done, 1U, __ATOMIC_RELEASE);
}

/*
 * 监工：自己在 RUNNING 的时候反复调审计。
 * 这是 1.21.0 做不到的事——那时审计只能在静止时刻调，因为 state 与位是两个
 * 字段，动态采样必读到半程。本项两者同一段位，审计持锁、写也持锁，所以
 * 两核都在满负荷跑的时候它也必须返回 0。
 */
static void p27_auditor(void *arg)
{
    (void)arg;
    int self = task_current();
    for (uint32_t r = 0; r < P27_AUDIT_SAMPLES; r++) {
        if (task_rq_audit() != 0U) {
            __atomic_add_fetch(&s_p27_audit_bad, 1U, __ATOMIC_RELAXED);
        }
        if (task_state_of(self) == TASK_RUNNING) {
            __atomic_add_fetch(&s_p27_running_seen, 1U, __ATOMIC_RELAXED);
        }
        __atomic_add_fetch(&s_p27_audit_samples, 1U, __ATOMIC_RELEASE);
        task_yield();
    }
}

/* 立即完成的小任务：只用来占就绪集（本项关心的是状态码，不是它干了什么） */
static void p27_idle_job(void *arg)
{
    (void)arg;
}

static void selftest_qd(void)
{
    hal_uart_puts("\n[p27] state-as-code + audit at any time + priority-aware balance\n");

    /* ---- 段 0：静止基线，状态码与对外查询对上 ---- */
    bool at_rest = (task_rq_audit() == 0U);
    print_check("p27 audit clean at rest: ", at_rest);

    int q1 = task_create(p27_idle_job, NULL, 3U, -1);
    print_check("p27 code matches ready: ",
                q1 >= 0 && task_state_of(q1) == TASK_READY);
    if (q1 >= 0) {
        (void)task_exit(q1);
    }
    print_check("p27 exit leaves code clean: ", task_rq_audit() == 0U);

    /* ---- 段 1：两核都在跑的时候审计 ---- */
    s_p27_work_done = 0U;
    s_p27_audit_bad = 0U;
    s_p27_audit_samples = 0U;
    s_p27_running_seen = 0U;

    int w0 = task_create(p27_worker, NULL, 2U, -1);
    int w1 = task_create(p27_worker, NULL, 2U, -1);
    int w2 = task_create(p27_worker, NULL, 2U, -1);
    int w3 = task_create(p27_worker, NULL, 2U, -1);
    int au = task_create(p27_auditor, NULL, 2U, -1);
    bool made = (w0 >= 0) && (w1 >= 0) && (w2 >= 0) && (w3 >= 0) && (au >= 0);
    bool pinned = made && task_set_owner(w3, 1U) && task_set_owner(w2, 1U);
    print_check("p27 workers staged on both harts: ", pinned);

    smp_ipi_send(1U);
    task_run();
    bool done = wait_until_volatile(&s_p27_work_done, 4U, 8000000ULL) &&
                wait_until_volatile(&s_p27_audit_samples, P27_AUDIT_SAMPLES, 8000000ULL);
    uint32_t bad = __atomic_load_n(&s_p27_audit_bad, __ATOMIC_ACQUIRE);
    uint32_t samples = __atomic_load_n(&s_p27_audit_samples, __ATOMIC_ACQUIRE);
    uint32_t seen = __atomic_load_n(&s_p27_running_seen, __ATOMIC_ACQUIRE);
    hal_uart_puts("p27 audit samples/bad/running: ");
    q_print_dec(samples);
    hal_uart_puts("/");
    q_print_dec(bad);
    hal_uart_puts("/");
    q_print_dec(seen);
    hal_uart_puts("\n");
    print_check("p27 audit clean while both harts run: ", done && bad == 0U);
    print_check("p27 state code says running while running: ",
                samples >= P27_AUDIT_SAMPLES && seen >= P27_AUDIT_SAMPLES);

    /* ---- 段 2：优先级感知均衡（R1/R2 都平，只有第三维能触发） ---- */
    int a1 = task_create(p27_idle_job, NULL, 6U, -1);
    int a2 = task_create(p27_idle_job, NULL, 6U, -1);
    int c1 = task_create(p27_idle_job, NULL, 2U, -1);   /* 同核的轻活：诱饵 */
    int b1 = task_create(p27_idle_job, NULL, 2U, -1);
    int b2 = task_create(p27_idle_job, NULL, 2U, -1);
    bool staged = (a1 >= 0) && (a2 >= 0) && (c1 >= 0) && (b1 >= 0) && (b2 >= 0) &&
                  task_set_owner(b1, 1U) && task_set_owner(b2, 1U);
    /* 此刻核 0 = {P6,P6,P2}，核 1 = {P2,P2}：个数 3:2（差 1，不到阈）、
       权重 3:2（差 1，不到阈）——两维都不动，只有第三维看得见「两个 P6 挤一核」。
       c1 是诱饵：按「搬完 gap 最小」挑，它比 P6 更划算，但搬它不解决任何问题，
       所以 R3 触发时必须限定在最高优先级那批里挑。 */
    print_check("p27 prio case staged: ", staged);
    int moved = task_balance();
    hal_uart_puts("p27 prio-aware balance moved: ");
    q_print_dec((uint32_t)moved);
    hal_uart_puts("\n");
    print_check("p27 prio-aware balance moved one: ", moved == 1);

    bool spread = (a1 >= 0) && (a2 >= 0) &&
                  (task_owner_of(a1) != task_owner_of(a2)) &&
                  (task_owner_of(a1) <= 1U) && (task_owner_of(a2) <= 1U);
    print_check("p27 high prio spread across harts: ", spread);
    bool kept = (b1 >= 0) && (b2 >= 0) && (c1 >= 0) &&
                (task_owner_of(b1) == 1U) && (task_owner_of(b2) == 1U) &&
                (task_owner_of(c1) == 0U);
    print_check("p27 low prio kept in place: ", kept);

    bool all_exit = staged && task_exit(a1) && task_exit(a2) && task_exit(c1) &&
                    task_exit(b1) && task_exit(b2);
    bool clean = p24_wait_clean(200000ULL);
    print_check("p27 all staged jobs reclaimed: ", all_exit);
    print_check("p27 final audit clean: ", task_rq_audit() == 0U);
    print_check("p27 resources clean: ", clean);

    if (at_rest && pinned && done && bad == 0U &&
        samples >= P27_AUDIT_SAMPLES && seen >= P27_AUDIT_SAMPLES &&
        moved == 1 && spread && kept && all_exit && clean &&
        task_rq_audit() == 0U && task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p127 clean\n");
    } else {
        hal_uart_puts("p127 LEAK\n");
    }
}

static void selftest_condvar(void)
{
    /* 阶段一：生产者消费者 */
    task_init();
    mutex_init(&s_cv_mtx);
    cond_init(&s_cv);
    s_cv_slot = 0;
    s_cv_consumed = 0;

    int cons = task_create(cv_consumer, NULL, 1U, -1);
    int prod = task_create(cv_producer, NULL, 2U, -1);
    print_check("cond tasks created: ", cons >= 0 && prod >= 0);
    task_run();
    print_check("cond wakeup delivers items: ", s_cv_consumed == CV_ITEMS);
    print_check("cond no leftover waiter: ", cond_waiters(&s_cv) == 0U);

    /* 阶段二：广播唤醒全部等待者 */
    task_init();
    mutex_init(&s_cv_mtx);
    cond_init(&s_cv);
    s_cv_gen = 0;
    s_cv_woken = 0;

    int w1 = task_create(cv_waiter_b, NULL, 1U, -1);
    int w2 = task_create(cv_waiter_b, NULL, 1U, -1);
    int bc = task_create(cv_broadcaster, NULL, 2U, -1);
    print_check("cond broadcast tasks created: ", w1 >= 0 && w2 >= 0 && bc >= 0);
    task_run();
    print_check("cond broadcast wakes all: ", s_cv_woken == 2);
    print_check("cond broadcast cleared waiters: ", cond_waiters(&s_cv) == 0U);

    /* 阶段三：限时等待到期 */
    task_init();
    mutex_init(&s_cv_mtx);
    cond_init(&s_cv);
    s_cv_timeout_seen = false;

    int to = task_create(cv_timeout_probe, NULL, 1U, -1);
    print_check("cond timeout task created: ", to >= 0);
    task_run();
    print_check("cond wait timeout honored: ", s_cv_timeout_seen);

    /* 阶段四：重入锁 */
    task_init();
    mutex_init(&s_rec_mtx);
    s_rec_depth = 0;
    s_rec_second_got = false;

    int r1 = task_create(rec_reenter, NULL, 1U, -1);
    int r2 = task_create(rec_second,  NULL, 1U, -1);
    print_check("recursive tasks created: ", r1 >= 0 && r2 >= 0);
    task_run();
    print_check("recursive depth counted: ", s_rec_depth == 3);
    print_check("recursive fully released: ", s_rec_second_got);
    print_check("cond all exited: ", task_is_clean());
    print_check("cond stacks reclaimed: ", pmm_is_clean());

    if (task_is_clean() && pmm_is_clean()) {
        hal_uart_puts("p111 clean\n");
    } else {
        hal_uart_puts("p111 LEAK\n");
    }
}

void main(void)
{
    hal_uart_init();
    smp_boot();
    banner();
    hal_uart_puts("DAOMETA boot ok\n");

    selftest_pmm();
    selftest_cap();
    selftest_task_ipc();
    selftest_dev();
    selftest_driver();
    selftest_basic_drivers();
    selftest_bus();
    selftest_monitor();
    selftest_scheduling();
    selftest_sync();
    selftest_priority();
    selftest_timeout();
    selftest_ceiling();
    selftest_condvar();
    selftest_waitq();
    selftest_deadlock();
    selftest_rwbarrier();
    selftest_slice();
    selftest_stats();
    selftest_adaptive();
    selftest_waitstats();
    selftest_boost();
    selftest_boost_auto();
    selftest_weight();
    selftest_smp();

    hal_timer_init(TICK_INTERVAL_MS);
    hal_uart_puts("timer started, interval 100 ms\n");

    /* 必须放在定时器起来之后：从核要跑任务、要延时，两核都得有自己的 tick */
    selftest_smp_sched();
    selftest_ipi();
    selftest_balance();
    selftest_rq();
    selftest_qd();

    uint64_t last_second = 0;

    for (;;) {
        uint64_t tick = hal_get_tick();

        /* 每 10 个 tick（1 秒）输出一次心跳 */
        if (tick != last_second && (tick % 10U) == 0U) {
            last_second = tick;
            hal_uart_puts("tick: ");
            hal_hex(tick);
            hal_uart_putc('\n');
        }

        /* 串口轮询：回显输入；'q' 演示定时器关闭/重启（有无相生） */
        int ch = hal_uart_getc();
        if (ch >= 0) {
            hal_uart_puts("rx: ");
            hal_uart_putc((char)ch);
            hal_uart_putc('\n');
            if (ch == 'q') {
                hal_timer_deinit();
                hal_uart_puts("timer stopped (empty mode)\n");
                hal_delay_ms(500);
                hal_timer_init(TICK_INTERVAL_MS);
                hal_uart_puts("timer restarted\n");
            }
        }

        __asm__ volatile("wfi");
    }
}
