# 大道元灵 · DaoMeta（SiliconMeta）裸机工程

> 硅基为骨，道元为魂。从一行启动代码开始，构建可自反、可演化的底层系统。

本仓库是「大道元灵」体系的工程化落地，阶段 0 裸机核心五子项（P0-1～P0-5）骨架已全部落地，阶段 1 已落地 P1-1 统一驱动接口（16550 UART 真实纳管）、P1-2 基础驱动集（CLINT 定时器 + RAM 回环块设备）、P1-3 平台总线框架（设备描述→驱动匹配→ctx 分配→probe→自动注册的枚举闭环）、P1-4 元监控器（系统级指标采集与健康快照）、P1-5 调度内核强化（独立栈 + 真实上下文切换 + 协作式轮转调度）、P1-6 抢占式调度（完整 trap frame + 定时器中断抢占 + 阻塞睡眠 + idle 兜底）、P1-7 同步原语（互斥锁 + 计数信号量 + 等待通道阻塞）与 P1-8 优先级调度（固定优先级抢占 + 同级时间片轮转 + 互斥锁优先级继承）；在 QEMU `virt`（RV64GC，机器模式）上自检编排，后续可平滑移植到真实 RISC-V 开发板。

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

```bash
# 安装依赖（Ubuntu 22.04）
sudo apt install gcc-riscv64-unknown-elf qemu-system-misc make

# 构建
make

# 运行（Ctrl+A 再按 X 退出 QEMU）
make run

# 自动化冒烟测试
make test
```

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
| 冒烟测试自动化（`make test`） | 通过（13 项断言） |

## 版本

- 固件版本：`1.3.0`（P1-8 优先级调度：固定优先级抢占、同级轮转与互斥锁优先级继承）
- 文档版本：`1.3.0`（代际记录见 `docs/01-版本演进日志.md`）
- 复验环境：云主机用户目录 xPack 免 root 工具链，riscv-none-elf-gcc 14.2、QEMU 9.2.4；`make all` 零警告，`make test` 13 项断言全部通过。
