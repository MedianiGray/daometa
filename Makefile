# DaoMeta —— P0-1 启动与 HAL
# 目标平台：QEMU virt (RV64GC, M 模式)

CROSS   ?= riscv64-unknown-elf-
PYTHON  ?= python3
CC      := $(CROSS)gcc
OBJCOPY := $(CROSS)objcopy
OBJDUMP := $(CROSS)objdump
SIZE    := $(CROSS)size

BUILD   := build
GDB_PORT ?= 1234
SMOKE_LIMIT ?= 100
SMP ?= 2
# 1.22.0：状态矩阵，收尾标记 p127 clean
DONE_MARK ?= p127 clean
LAST    ?= 20
ELF     := $(BUILD)/daometa.elf

ARCH    := -march=rv64gc -mabi=lp64 -mcmodel=medany
CFLAGS  := $(ARCH) -ffreestanding -nostdlib -nostartfiles -std=c11 \
           -Wall -Wextra -Werror -O2 -g -Ifirmware/hal -Ifirmware/mm -Ifirmware/cap \
           -Ifirmware/task -Ifirmware/ipc -Ifirmware/dev -Ifirmware/drv -Ifirmware/bus \
           -Ifirmware/mon -Ifirmware/sync -Ifirmware/smp
LDFLAGS := $(ARCH) -nostdlib -T firmware/linker.ld -Wl,--gc-sections

SRCS    := firmware/boot/start.S \
           firmware/hal/uart.c \
           firmware/hal/timer.c \
           firmware/mm/pmm.c \
           firmware/cap/cap.c \
           firmware/task/task.c \
           firmware/task/switch.S \
           firmware/ipc/mq.c \
           firmware/dev/reg.c \
           firmware/drv/uart_drv.c \
           firmware/drv/clint_drv.c \
           firmware/drv/ram_drv.c \
           firmware/bus/bus.c \
           firmware/mon/monitor.c \
           firmware/sync/sync.c \
           firmware/smp/smp.c \
           firmware/kernel/main.c

OBJS    := $(patsubst firmware/%,$(BUILD)/%,$(SRCS:.c=.o))
OBJS    := $(OBJS:.S=.o)

.PHONY: all run test static-check debug debug-batch trace clean

all: $(ELF) $(BUILD)/daometa.bin $(BUILD)/daometa.dump
	$(SIZE) $(ELF)

$(BUILD)/%.o: firmware/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/%.o: firmware/%.S
	@mkdir -p $(dir $@)
	$(CC) $(ARCH) -c $< -o $@

$(ELF): $(OBJS)
	$(CC) $(LDFLAGS) $(OBJS) -o $@

$(BUILD)/daometa.bin: $(ELF)
	$(OBJCOPY) -O binary $< $@

$(BUILD)/daometa.dump: $(ELF)
	$(OBJDUMP) -d -S $< > $@

QEMU := qemu-system-riscv64 -M virt -smp $(SMP) -m 128M -bios none -nographic -kernel $(ELF)

run: $(ELF)
	$(QEMU)

# 道元闸门（D-CHECK）：文件行数、模块可逆入口、禁止动态分配、断言账
# 依据 A 书 1770–1784 与 docs/125 §五-1；豁免写在 tools/dao/daocheck.allow
dao-check:
	@$(PYTHON) tools/dao/daocheck.py \
	  && echo "[PASS] dao check" || { echo "[FAIL] dao check"; exit 1; }

# 静态分析：与编译告警互补的第二道网（抓越界、空指针、未用变量等）
# 先跑道元闸门（纯 Python，跨平台可复现），再跑 cppcheck
static-check: dao-check
	@scripts/static_check.sh --skip-dao \
	  && echo "[PASS] static analysis clean" || { echo "[FAIL] static analysis"; exit 1; }

# 一键调试：QEMU 停住等 gdb，连接后停在 main（依赖 apt 装好的 gdb-multiarch）
debug: $(ELF)
	@QEMU_BIN=$(firstword $(QEMU)) GDB_PORT=$(GDB_PORT) scripts/debug.sh

# 同上但非交互：连上、命中 main、打印任务表与中断现场后退出，用于验证调试链路
debug-batch: $(ELF)
	@QEMU_BIN=$(firstword $(QEMU)) GDB_PORT=$(GDB_PORT) scripts/debug.sh --batch

# 陷阱追踪：跑 3 秒采集 -d int 日志，再反解析成「函数:行号」时间线
trace: $(ELF)
	@timeout 3 $(QEMU) -d int -D $(BUILD)/trap.log > /dev/null 2>&1 || true
	@ADDR2LINE=$(CROSS)addr2line ELF=$(ELF) LAST=$(LAST) scripts/trap_trace.sh $(BUILD)/trap.log

# 自动化冒烟测试：跑到完成标记即收尾（不再死等固定秒数），上限兜底
test: $(ELF)
	@QEMU_BIN=$(firstword $(QEMU)) SMP=$(SMP) DONE_MARK="$(DONE_MARK)" LIMIT=$(SMOKE_LIMIT) scripts/run_smoke.sh
	@grep -q "DAOMETA boot ok" $(BUILD)/smoke.log \
		&& echo "[PASS] boot banner" || { echo "[FAIL] boot"; exit 1; }
	@test $$(grep -c "tick:" $(BUILD)/smoke.log) -ge 2 \
		&& echo "[PASS] timer heartbeat" || { echo "[FAIL] timer"; exit 1; }
	@grep -q "pmm clean" $(BUILD)/smoke.log \
		&& echo "[PASS] pmm alloc/release" || { echo "[FAIL] pmm"; exit 1; }
	@grep -q "cap clean" $(BUILD)/smoke.log \
		&& echo "[PASS] capability token lifecycle" || { echo "[FAIL] cap"; exit 1; }
	@grep -q "sched clean" $(BUILD)/smoke.log \
		&& echo "[PASS] task state machine + message queue" || { echo "[FAIL] sched"; exit 1; }
	@grep -q "dev clean" $(BUILD)/smoke.log \
		&& echo "[PASS] device registry register/lookup/access" || { echo "[FAIL] dev"; exit 1; }
	@grep -q "drv clean" $(BUILD)/smoke.log \
		&& grep -q "unified write path" $(BUILD)/smoke.log \
		&& echo "[PASS] unified driver interface (probe/read/write/ioctl/error codes)" \
		|| { echo "[FAIL] driver"; exit 1; }
	@grep -q "p12 clean" $(BUILD)/smoke.log \
		&& grep -q "p12 ram data match: ok" $(BUILD)/smoke.log \
		&& echo "[PASS] basic drivers (clint timer + ram loopback)" \
		|| { echo "[FAIL] basic drivers"; exit 1; }
	@grep -q "p13 clean" $(BUILD)/smoke.log \
	   && grep -q "bus ram ctx works: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] platform bus (match/ctx arena/probe/auto-register)" \
	   || { echo "[FAIL] platform bus"; exit 1; }
	@grep -q "p14 clean" $(BUILD)/smoke.log \
	   && grep -q "mon detects fault" $(BUILD)/smoke.log \
	   && echo "[PASS] meta monitor (snapshot/health/fault/report)" \
	   || { echo "[FAIL] meta monitor"; exit 1; }
	@grep -q "p16 clean" $(BUILD)/smoke.log \
	   && test $$(grep -c "preempt A=" $(BUILD)/smoke.log) -eq 3 \
	   && test $$(grep -c "preempt B=" $(BUILD)/smoke.log) -eq 3 \
	   && grep -q "B delay 3 ticks" $(BUILD)/smoke.log \
	   && grep -q "sched blocking delay honored: ok" $(BUILD)/smoke.log \
	   && grep -q "sched stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] preemptive scheduler (timer switch/blocking delay/reclaim)" \
	   || { echo "[FAIL] scheduler"; exit 1; }
	@grep -q "p17 clean" $(BUILD)/smoke.log \
	   && grep -q "mutex no lost update: ok" $(BUILD)/smoke.log \
	   && grep -q "sem wait/post sync: ok" $(BUILD)/smoke.log \
	   && grep -q "sync stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] sync primitives (mutex ownership/counting semaphore/reclaim)" \
	   || { echo "[FAIL] sync"; exit 1; }
	@grep -q "p18 clean" $(BUILD)/smoke.log \
	   && grep -q "prio higher runs first: ok" $(BUILD)/smoke.log \
	   && grep -q "prio inheritance boosted: ok" $(BUILD)/smoke.log \
	   && grep -q "prio restored on unlock: ok" $(BUILD)/smoke.log \
	   && grep -q "prio stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] priority scheduling (preempt/order + inheritance/restore)" \
	   || { echo "[FAIL] priority"; exit 1; }
	@grep -q "p19 clean" $(BUILD)/smoke.log \
	   && grep -q "timeout lock wait bounded: ok" $(BUILD)/smoke.log \
	   && grep -q "timeout lock prio rolled back: ok" $(BUILD)/smoke.log \
	   && grep -q "timeout lock retry acquired: ok" $(BUILD)/smoke.log \
	   && grep -q "timeout sem wait bounded: ok" $(BUILD)/smoke.log \
	   && grep -q "timeout stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] timeout waits (bounded lock/sem wait + prio rollback + reclaim)" \
	   || { echo "[FAIL] timeout"; exit 1; }
	@grep -q "p110 clean" $(BUILD)/smoke.log \
	   && grep -q "ceiling lifts holder to ceiling: ok" $(BUILD)/smoke.log \
	   && grep -q "ceiling blocks mid task: ok" $(BUILD)/smoke.log \
	   && grep -q "chain reached lock bottom: ok" $(BUILD)/smoke.log \
	   && grep -q "chain middle back to base: ok" $(BUILD)/smoke.log \
	   && grep -q "ceiling stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] priority ceiling + chain inheritance (nested lock propagation)" \
	   || { echo "[FAIL] ceiling"; exit 1; }
	@grep -q "p111 clean" $(BUILD)/smoke.log \
	   && grep -q "cond wakeup delivers items: ok" $(BUILD)/smoke.log \
	   && grep -q "cond broadcast wakes all: ok" $(BUILD)/smoke.log \
	   && grep -q "cond wait timeout honored: ok" $(BUILD)/smoke.log \
	   && grep -q "recursive depth counted: ok" $(BUILD)/smoke.log \
	   && grep -q "recursive fully released: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] condition variable + recursive mutex (atomic handoff/signal/broadcast/reenter)" \
	   || { echo "[FAIL] condvar"; exit 1; }
	@grep -q "p112 clean" $(BUILD)/smoke.log \
	   && grep -q "waitq hands lock in priority order: ok" $(BUILD)/smoke.log \
	   && grep -q "waitq keeps FIFO within same priority: ok" $(BUILD)/smoke.log \
	   && grep -q "cond signal wakes by priority: ok" $(BUILD)/smoke.log \
	   && grep -q "cond signal reports success: ok" $(BUILD)/smoke.log \
	   && grep -q "sem hands resource to both waiters: ok" $(BUILD)/smoke.log \
	   && grep -q "sem count not inflated by handoff: ok" $(BUILD)/smoke.log \
	   && grep -q "mutex handoff happened repeatedly: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] explicit priority wait queue + lock handoff (ordered/FIFO/direct transfer)" \
	   || { echo "[FAIL] waitq"; exit 1; }
	@grep -q "p113 clean" $(BUILD)/smoke.log \
	   && grep -q "deadlock detected in two-task cycle: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock cycle length is two: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock timeout hands lock over: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock detected in three-task cycle: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock cycle length is three: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock not reported for plain contention: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock guard refuses circular wait: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock guard unblocks peer: ok" $(BUILD)/smoke.log \
	   && grep -q "try lock succeeds when free: ok" $(BUILD)/smoke.log \
	   && grep -q "try lock reenters on own lock: ok" $(BUILD)/smoke.log \
	   && grep -q "try lock fails when held without blocking: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock all exited: ok" $(BUILD)/smoke.log \
	   && grep -q "deadlock stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] runtime deadlock detection + guarded refusal + trylock" \
	   || { echo "[FAIL] deadlock"; exit 1; }
	@grep -q "p114 clean" $(BUILD)/smoke.log \
	   && grep -q "rw concurrent readers share lock: ok" $(BUILD)/smoke.log \
	   && grep -q "rw writer blocked while readers hold: ok" $(BUILD)/smoke.log \
	   && grep -q "rw writer excludes readers: ok" $(BUILD)/smoke.log \
	   && grep -q "rw writer priority orders late reader after writer: ok" $(BUILD)/smoke.log \
	   && grep -q "rw barrier holds early arrivals: ok" $(BUILD)/smoke.log \
	   && grep -q "rw barrier releases all at once: ok" $(BUILD)/smoke.log \
	   && grep -q "rw barrier both rounds completed: ok" $(BUILD)/smoke.log \
	   && grep -q "rw barrier reusable across rounds: ok" $(BUILD)/smoke.log \
	   && grep -q "rw all exited: ok" $(BUILD)/smoke.log \
	   && grep -q "rw stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] rwlock (concurrent readers/writer exclusion/writer priority) + reusable barrier" \
	   || { echo "[FAIL] rwlock-barrier"; exit 1; }
	@grep -q "p115 clean" $(BUILD)/smoke.log \
	   && grep -q "slice configured per task: ok" $(BUILD)/smoke.log \
	   && grep -q "slice runs full quantum before rotation: ok" $(BUILD)/smoke.log \
	   && grep -q "slice expire triggers rotation: ok" $(BUILD)/smoke.log \
	   && grep -q "slice kept across preemption: ok" $(BUILD)/smoke.log \
	   && grep -q "slice reload on voluntary yield: ok" $(BUILD)/smoke.log \
	   && grep -q "slice config and bounds: ok" $(BUILD)/smoke.log \
	   && grep -q "slice stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] configurable time slice (per-task quantum/full-quantum run/kept on preempt/" \
	   && echo "       reloaded on yield/expire rotation/bounds)" \
	   || { echo "[FAIL] time-slice"; exit 1; }
	@grep -q "p116 clean" $(BUILD)/smoke.log \
	   && grep -q "stats sleep not charged: ok" $(BUILD)/smoke.log \
	   && grep -q "stats busy time counted: ok" $(BUILD)/smoke.log \
	   && grep -q "stats window tracks cpu: ok" $(BUILD)/smoke.log \
	   && grep -q "stats snapshot re-based: ok" $(BUILD)/smoke.log \
	   && grep -q "stats reset clears counters: ok" $(BUILD)/smoke.log \
	   && grep -q "stats stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] cpu time accounting (sleep excluded/busy counted/window/rebase/reset)" \
	   || { echo "[FAIL] cpu-stats"; exit 1; }
	@grep -q "p119 clean" $(BUILD)/smoke.log \
	   && grep -q "adaptive off keeps configured slice: ok" $(BUILD)/smoke.log \
	   && grep -q "adaptive shortens hog: ok" $(BUILD)/smoke.log \
	   && grep -q "adaptive lengthens laggard: ok" $(BUILD)/smoke.log \
	   && grep -q "adaptive raises laggard cpu: ok" $(BUILD)/smoke.log \
	   && grep -q "adaptive single task untouched: ok" $(BUILD)/smoke.log \
	   && grep -q "adaptive stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] adaptive time slice (off keeps config/converges to peer average/" \
	   && echo "       laggard cpu uplift/single task untouched)" \
	   || { echo "[FAIL] adaptive-slice"; exit 1; }
	@grep -q "wait sleep counted: ok" $(BUILD)/smoke.log \
	   && grep -q "wait io bound detected: ok" $(BUILD)/smoke.log \
	   && grep -q "wait busy has no wait: ok" $(BUILD)/smoke.log \
	   && grep -q "wait cpu bound not flagged: ok" $(BUILD)/smoke.log \
	   && grep -q "wait mixed classified io: ok" $(BUILD)/smoke.log \
	   && grep -q "wait invalid handle not io: ok" $(BUILD)/smoke.log \
	   && grep -q "wait stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] wait-duration accounting (sleep counted/io-bound flagged/" \
	   && echo "       busy has zero/mixed classified/invalid rejected)" \
	   || { echo "[FAIL] wait-stats"; exit 1; }
	@grep -q "boost off keeps full slice: ok" $(BUILD)/smoke.log \
	   && grep -q "boost on halves after wake: ok" $(BUILD)/smoke.log \
	   && grep -q "boost re-arms each wake: ok" $(BUILD)/smoke.log \
	   && grep -q "boost busy task untouched: ok" $(BUILD)/smoke.log \
	   && grep -q "boost stacks reclaimed: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] wake-up boost (off keeps full/halved on wake/re-armed/" \
	   && echo "       busy untouched/stacks back)" \
	   || { echo "[FAIL] wake-boost"; exit 1; }
	@grep -q "p120 clean" $(BUILD)/smoke.log \
	   && grep -q "auto quiet when alone: ok" $(BUILD)/smoke.log \
	   && grep -q "auto boosts io under contention: ok" $(BUILD)/smoke.log \
	   && grep -q "auto leaves cpu peer alone: ok" $(BUILD)/smoke.log \
	   && grep -q "always boosts even alone: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] automatic boost (alone stays quiet/io halved under contention/" \
	   && echo "       cpu peer untouched/always mode boosts alone)" \
	   || { echo "[FAIL] auto-boost"; exit 1; }
	@grep -q "p121 clean" $(BUILD)/smoke.log \
	   && grep -q "weight multiplies base slice: ok" $(BUILD)/smoke.log \
	   && grep -q "weight gives 1:2 cpu: ok" $(BUILD)/smoke.log \
	   && grep -q "weight rejects zero: ok" $(BUILD)/smoke.log \
	   && grep -q "weight rejects oversize: ok" $(BUILD)/smoke.log \
	   && grep -q "weight accepts in range: ok" $(BUILD)/smoke.log \
	   && grep -q "weight clamps to slice max: ok" $(BUILD)/smoke.log \
	   && grep -q "adaptive keeps weight ratio: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] task weight (base slice multiplied/1:2 cpu share/bounds refused/" \
	   && echo "       clamped at max/ratio kept under adaptive)" \
	   || { echo "[FAIL] task-weight"; exit 1; }
	@grep -q "p122 clean" $(BUILD)/smoke.log \
	   && grep -q "smp secondary hart started: ok" $(BUILD)/smoke.log \
	   && grep -q "smp secondary hart online: ok" $(BUILD)/smoke.log \
	   && grep -q "smp counter no loss: ok" $(BUILD)/smoke.log \
	   && grep -q "smp critical exclusive: ok" $(BUILD)/smoke.log \
	   && grep -q "smp secondary finished rounds: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] smp bring-up (hart1 started/online/counter kept/" \
	   && echo "       no overlap inside critical/secondary round-trip)" \
	   || { echo "[FAIL] smp"; exit 1; }
	@grep -q "p123 clean" $(BUILD)/smoke.log \
	   && grep -q "p23 create four jobs: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 owner assigned: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 owner readable: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 owner hart bounded: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 jobs ran on own hart: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 both harts finished jobs: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 delay woke on both harts: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 secondary dispatch done: ok" $(BUILD)/smoke.log \
	   && grep -q "p23 resources clean: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] secondary hart scheduling (jobs pinned to own hart/" \
	   && echo "       both harts finished/per-hart tick wakes delay/clean)" \
	   || { echo "[FAIL] smp-scheduling"; exit 1; }
	@grep -q "p124 clean" $(BUILD)/smoke.log \
	   && grep -q "p24 sleeper created: ok" $(BUILD)/smoke.log \
	   && grep -q "p24 sleeper pinned to hart1: ok" $(BUILD)/smoke.log \
	   && grep -q "p24 sleeper armed on hart1: ok" $(BUILD)/smoke.log \
	   && grep -q "p24 woke all rounds: ok" $(BUILD)/smoke.log \
	   && grep -q "p24 latency below tick: ok" $(BUILD)/smoke.log \
	   && grep -q "p24 resources clean: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] cross-hart wakeup (job pinned to hart1 sleeps on chan/" \
	   && echo "       hart0 wakes it by IPI, 3 rounds under 5ms, clean)" \
	   || { echo "[FAIL] smp-ipi"; exit 1; }
	@grep -q "p125 clean" $(BUILD)/smoke.log \
	   && grep -q "p25 six jobs created: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 slots distinct: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 balance moved jobs: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 owner split even: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 all jobs completed: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 jobs ran on both harts: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 builder on hart1 built two: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 stress both harts ran: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 stress no slot clash: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 critical section exclusive: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 table lock blocks other hart: ok" $(BUILD)/smoke.log \
	   && grep -q "p25 resources clean: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] shared task table + migration (locked slot alloc/" \
	   && echo "       ready tasks split 3/3, ran on both harts/builder on hart1/" \
	   && echo "       concurrent create-exit no clash/trylock blocked/clean)" \
	   || { echo "[FAIL] smp-balance"; exit 1; }
	@grep -q "p126 clean" $(BUILD)/smoke.log \
	   && grep -q "p26 ready slot exit keeps bitmap clean: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 five jobs created: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 weights staged: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 weighted split even: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 ready bitmap consistent: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 weighted jobs all ran: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 handover prepared: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 long job started on hart1: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 handover requested: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 handover switched owner: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 long job ran on both harts: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 peer not starved: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 final bitmap clean: ok" $(BUILD)/smoke.log \
	   && grep -q "p26 resources clean: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] ready bitmap + weighted balance + handover (bitmap indices/" \
	   && echo "       weighted split 3/6 vs 2/5/bitmap-TCB audit clean/" \
	   && echo "       long job handed over mid-run, ran on both harts/peer fed)" \
	   || { echo "[FAIL] smp-handover"; exit 1; }
	@grep -q "p127 clean" $(BUILD)/smoke.log \
	   && grep -q "p27 audit clean at rest: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 code matches ready: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 exit leaves code clean: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 workers staged on both harts: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 audit clean while both harts run: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 state code says running while running: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 prio case staged: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 prio-aware balance moved one: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 high prio spread across harts: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 low prio kept in place: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 all staged jobs reclaimed: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 final audit clean: ok" $(BUILD)/smoke.log \
	   && grep -q "p27 resources clean: ok" $(BUILD)/smoke.log \
	   && echo "[PASS] state matrix + prio-aware balance (state code in queue word/" \
	   && echo "       audit clean 48x while both harts run/code READY+RUNNING agree/" \
	   && echo "       R3 split P6+P6 vs P2+P2 with counts+weights both flat)" \
	   || { echo "[FAIL] state matrix"; exit 1; }
	@echo "smoke test passed"

clean:
	rm -rf $(BUILD)
