# 大道元灵 · DaoMeta（SiliconMeta）裸机工程

> 硅基为骨，道元为魂。从一行启动代码开始，构建可自反、可演化的底层系统。

本仓库是「大道元灵」体系的工程化落地，阶段 0 裸机核心五子项（P0-1～P0-5）骨架已全部落地，阶段 1 已落地 P1-1 统一驱动接口（16550 UART 真实纳管）、P1-2 基础驱动集（CLINT 定时器 + RAM 回环块设备）、P1-3 平台总线框架（设备描述→驱动匹配→ctx 分配→probe→自动注册的枚举闭环）、P1-4 元监控器（系统级指标采集与健康快照）、P1-5 调度内核强化（独立栈 + 真实上下文切换 + 协作式轮转调度）、P1-6 抢占式调度（完整 trap frame + 定时器中断抢占 + 阻塞睡眠 + idle 兜底）、P1-7 同步原语（互斥锁 + 计数信号量 + 等待通道阻塞）、P1-8 优先级调度（固定优先级抢占 + 同级时间片轮转 + 互斥锁优先级继承）、P1-9 超时等待（限时抢锁/限时等信号量 + 优先级按等待者重算）、P1-10 优先级天花板与链式继承（持锁即提级 + 嵌套锁逐级上溯）与 P1-11 条件变量与递归锁（原子放锁等待 + 单唤醒/广播 + 同任务重入）；在 QEMU `virt`（RV64GC，机器模式）上自检编排，后续可平滑移植到真实 RISC-V 开发板。

## 仓库

| 项 | 值 |
|---|---|
| 可见性 | Public |
| 网页 | https://github.com/MedianiGray/daometa |
| 展示站 | https://medianigray.github.io/daometa/ |
| SSH | `git@github.com:MedianiGray/daometa.git` |
| 默认分支 | `main` |

## 目录结构

```
daometa/
├── Makefile                # 构建、运行、冒烟测试入口
├── firmware/
│   ├── linker.ld           # 链接脚本（DRAM 0x80000000）
│   ├── boot/start.S        # 复位入口、gp/BSS/栈初始化、异常入口
│   ├── hal/
│   │   ├── hal.h           # 硬件抽象接口
│   │   ├── uart.c          # 16550 轮询串口
│   │   └── timer.c         # CLINT 定时器 + 异常处理
│   ├── mm/
│   │   ├── pmm.h           # 物理内存管理接口
│   │   └── pmm.c           # 位图 4K 页帧分配器
│   ├── cap/
│   │   ├── cap.h           # 能力令牌接口与权限位
│   │   └── cap.c           # 能力令牌签发/复制/委托/撤销/校验
│   ├── task/
│   │   ├── task.h          # 任务控制块、trap frame 与抢占式调度器接口
│   │   ├── task.c          # frame 构造、抢占轮转、阻塞睡眠、idle 兜底与回收
│   │   └── switch.S        # 任务跳板、内核上下文进出与 frame 切换汇编
│   ├── ipc/
│   │   ├── mq.h            # 消息队列接口与消息结构
│   │   └── mq.c            # 环形消息队列收发
│   ├── dev/
│   │   ├── reg.h           # 设备注册表、实例上下文与统一分发入口
│   │   └── reg.c           # 授权、注册/注销/查找与 open/read/write/ioctl 分发
│   ├── drv/
│   │   ├── driver.h        # 统一驱动接口（带 ctx）与统一错误码
│   │   ├── uart_drv.h/.c   # 16550 真实驱动适配
│   │   ├── clint_drv.h/.c  # CLINT 定时器驱动（probe/ioctl）
│   │   └── ram_drv.h/.c    # RAM 回环块设备（ctx、offset 读写）
│   ├── bus/
│   │   ├── bus.h           # 平台设备/驱动结构与总线 API
│   │   └── bus.c           # 按名匹配、ctx arena、枚举绑定与自动注册、销毁回收
│   ├── mon/
│   │   ├── monitor.h       # 监控快照结构与监控 API
│   │   └── monitor.c       # 指标采集、健康合取、异常计数、报告输出
│   ├── sync/
│   │   ├── sync.h          # 互斥锁、计数信号量结构与同步 API
│   │   └── sync.c          # 关中断临界区、阻塞唤醒实现
│   └── kernel/main.c       # 固件主流程与启动自检
├── docs/                   # 项目书、演进日志、任务书（A/B 双版）、附属调研与理念定稿
└── build/                  # 构建产物（不入库）
```

## 快速开始

本工程不依赖系统级 RISC-V 工具链，用 xPack 免 root 包即可（实测这套组合全流程可用）：

```bash
export PATH=$HOME/toolchains/xpack-qemu-riscv-9.2.4-1/bin:$PATH
CROSS=$HOME/toolchains/xpack-riscv-none-elf-gcc-14.2.0-3/bin/riscv-none-elf-

make CROSS=$CROSS            # 构建（零警告）
make CROSS=$CROSS run        # 运行（Ctrl+A 再按 X 退出 QEMU）
make CROSS=$CROSS test       # 冒烟：16 项断言，跑到完成标记即收尾
make CROSS=$CROSS static-check   # cppcheck 第二道网
make CROSS=$CROSS debug         # 一键 gdb：QEMU 停住等连接，连上停在 main
make CROSS=$CROSS trace         # 陷阱日志反解析成「函数:行」时间线
```

环境条件与调试判据见 [docs/37-开发环境与调试手册.md](docs/37-开发环境与调试手册.md)。

## 当前验证状态

| 验证项 | 结果 |
|---|---|
| 复位启动、BSS 清零、栈与 gp 初始化 | 通过 |
| 16550 串口输出与输入轮询 | 通过 |
| CLINT 定时器中断、周期心跳 | 通过 |
| 定时器关闭 / 重启（空模式，有无相生） | 通过 |
| 物理页分配 / 释放 / 干净态校验（位图 4K 页） | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| 能力令牌签发 / 复制 / 委托 / 撤销 / 校验 | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| 任务状态机 / 消息队列收发与能力传递 | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| 设备注册表注册 / 查找 / 访问校验 / 注销 | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| 统一驱动接口：probe/read/write/ioctl 分发、能力门槛与错误码 | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| 16550 真实驱动纳管（probe + 统一 write 输出） | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| CLINT 定时器驱动（probe 配置、ioctl 读 tick/周期） | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| RAM 回环块设备（ctx、offset 读写、写后读回一致） | 通过（QEMU 9.2.4 / GCC 15.2.0） |
| 平台总线：按名匹配、ctx arena 分配、枚举自动注册与销毁回收 | 通过（QEMU 6.2 / GCC 10.2） |
| 元监控器：指标快照、健康合取、异常计数与报告输出 | 通过（QEMU 6.2 / GCC 10.2） |
| 协作式调度：上下文切换、独立栈、退出再调度与栈回收 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 抢占式调度：定时器中断切换、阻塞睡眠、idle 兜底与栈回收 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 同步原语：互斥锁所有权、计数信号量、阻塞唤醒与栈回收 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 优先级调度：固定优先级抢占、同级轮转、优先级继承与还原 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 超时等待：限时取锁/取信号量、到期有界返回、优先级回落与重试 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 优先级天花板：持锁提级、挡住中优先级、嵌套锁链式传递与逐级回落 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 条件变量：原子放锁等待、单唤醒按优先级、广播、限时等待超时 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 递归锁：同任务三层重入不死锁、退完最后一层他任务可获取 | 通过（QEMU 9.2.4 / GCC 14.2） |
| 静态分析（`make static-check`，cppcheck 2.7） | 通过（零告警，含一处真实越界读已修复） |
| 冒烟测试自动化（`make test`） | 通过（16 项断言） |

## 版本

- 固件版本：`1.6.1`（P1-11 条件变量与递归锁；调试/静态分析设施补齐，修 `name_eq` 越界读）
- 文档版本：`1.6.1`（代际记录见 `docs/01-版本演进日志.md`）
- 复验环境：云主机用户目录 xPack 免 root 工具链，riscv-none-elf-gcc 14.2、QEMU 9.2.4（纯 TCG，无 KVM）；`make all` 零警告，`make test` 16 项断言全部通过，`make static-check` 零告警。
