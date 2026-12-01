# DaoMeta 调试命令集（gdb-multiarch 12+ / QEMU virt, RV64 M 模式）
# 用法见 docs/37-开发环境与调试手册.md：make debug / scripts/debug.sh --batch
# 本文件只做设置与命令定义，不负责连接与运行（由 debug.sh 负责），便于被 -batch 复用。

set confirm off
set pagination off
set print pretty on
set print elements 64
set architecture riscv:rv64

# 每次停下自动报位置，省得反复敲 x/i $pc
define hook-stop
printf "\n─── stop ───\n"
printf "pc=0x%lx  ", (unsigned long)$pc
info line *$pc
printf "mstatus=0x%lx mepc=0x%lx mcause=0x%lx\n", (unsigned long)$mstatus, (unsigned long)$mepc, (unsigned long)$mcause
end

# 任务表：状态/优先级/等待通道/栈顶帧/入口
define tasks
printf "idx used idle state prio base wait_chan   frame_sp         entry\n"
set $i = 0
while $i < 8
  printf "%3d %4d %4d %5d %4d %4d 0x%08lx 0x%08lx 0x%08lx\n", \
    $i, s_tasks[$i].used, s_tasks[$i].is_idle, s_tasks[$i].state, \
    s_tasks[$i].prio, s_tasks[$i].base_prio, (unsigned long)s_tasks[$i].wait_chan, \
    (unsigned long)s_tasks[$i].frame_sp, (unsigned long)s_tasks[$i].entry
  set $i = $i + 1
end
printf "current=%d used=%d idle_tid=%d\n", s_current, s_used, s_idle_tid
printf "锁归属表：\n"
set $j = 0
while $j < 8
  if s_binds[$j].used
    printf "  bind[%d] chan=0x%lx owner=%d ceiling=%d\n", \
      $j, (unsigned long)s_binds[$j].chan, s_binds[$j].owner, s_binds[$j].ceiling
  end
  set $j = $j + 1
end
end

# 中断与时钟现场
define irq
printf "mstatus=0x%lx (MIE=%d MPIE=%d MPP=%d)\n", (unsigned long)$mstatus, \
  ((unsigned long)$mstatus >> 3) & 1, ((unsigned long)$mstatus >> 7) & 1, ((unsigned long)$mstatus >> 11) & 3
printf "mie=0x%lx mip=0x%lx mepc=0x%lx mcause=0x%lx mtvec=0x%lx\n", \
  (unsigned long)$mie, (unsigned long)$mip, (unsigned long)$mepc, (unsigned long)$mcause, (unsigned long)$mtvec
end

# 当前 trap frame（仅在 trap_handler / task_schedule 栈帧内有效）
define trapframe
printf "frame @0x%lx\n", (unsigned long)frame_sp
printf "  ra =0x%lx  gp =0x%lx  mepc =0x%lx\n", \
  ((unsigned long *)frame_sp)[0], ((unsigned long *)frame_sp)[1], ((unsigned long *)frame_sp)[30]
printf "  mstatus=0x%lx  a0=0x%lx  a7=0x%lx\n", \
  ((unsigned long *)frame_sp)[31], ((unsigned long *)frame_sp)[8], ((unsigned long *)frame_sp)[15]
printf "  mepc -> "
info line *((unsigned long *)frame_sp)[30]
end

# 当前任务的 TCB（等价于 tasks 里那一行的高亮版）
define cur
printf "s_current=%d\n", s_current
if s_current >= 0
  printf "  state=%d prio=%d base=%d wait_chan=0x%lx timeout_tick=%lu timed_out=%d\n", \
    s_tasks[s_current].state, s_tasks[s_current].prio, s_tasks[s_current].base_prio, \
    (unsigned long)s_tasks[s_current].wait_chan, \
    (unsigned long)s_tasks[s_current].timeout_tick, s_tasks[s_current].timed_out
end
end
