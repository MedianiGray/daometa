#!/usr/bin/env python3
# RULES v1.9.1 · 接力自驱：让「下一棒」不用人喊继续（docs/251）
"""loopd.py —— 家门内的接力棒执行器。cron 每 20 分钟 `--once`，它自己往下推。

为什么要它：`tools/next/next.py` 只解决「知道下一步是什么」，不解决「谁去做那一棒」。
真实卡点是每轮做完就停下等人喊「继续」——人不喊，事就冻在那儿。这个脚本补的就是执行侧。

它只做**能机械完成**的三类事，绝不假装能做需要判断的活：
  1. 判据维护（auto）：重生成跨仓镜像、重算下一步账、必要时重建证据页——错了立刻可回滚；
  2. 施工单（agent）：把必须由会话里的 agent 动手的活，写成一张自带上下文与验收口的单子，
     下一个会话读单即开工——**这才是「不用喊继续」的真解**：不是机器替我思考，
     而是我一进对话就已经有单在手，不需要你先说一句"继续"；
  3. 排队与签字：每棒谁做的、什么时候、结果如何，写进 docs/loop.log。

铁则：
  - **不许空转**：每次 tick 必须留下可核的增量（关了一棒 / 新写或更新了一张单 / 明确记下"无变化+原因"）。
    那种"触发了但什么都没干"的定时任务，比没有更糟——它让人以为在推进。
  - auto 类只许跑幂等、可回滚的命令；写内容、改判断的活一律进 agent 单。
  - 队列只减不增：新增棒必须写明来源（哪条判据红／哪篇留的未验项／哪条待办）。

用法：
  python3 tools/loopd.py --once      # 跑一趟（cron 用这个）
  python3 tools/loopd.py --status    # 看队列与最近回执
"""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
QUEUE = os.path.join(ROOT, 'docs', 'orders', 'queue.json')
ORDERS = os.path.join(ROOT, 'docs', 'orders')
LOG = os.path.join(ROOT, 'docs', 'loop.log')


def sh(cmd, cwd=None, timeout=300):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def read(p):
    try:
        return open(p, encoding='utf-8').read()
    except OSError:
        return ''


def log(line):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write('%s\t%s\n' % (time.strftime('%Y-%m-%dT%H:%M:%S%z'), line))


def load():
    try:
        return json.load(open(QUEUE, encoding='utf-8'))
    except (OSError, ValueError):
        return {'schema': 1, 'beats': []}


def save(q):
    os.makedirs(ORDERS, exist_ok=True)
    with open(QUEUE, 'w', encoding='utf-8') as f:
        json.dump(q, f, ensure_ascii=False, indent=1)
        f.write('\n')


ORDER_TPL = """# 施工单 · {id} · {title}

> 由 `tools/loopd.py` 自动开单（{when}）。**这一棒不需要人再喊"继续"**：会话里读到这张单就直接开工，
> 单里已经写清目标、判据、验收口与上下文；做完把 `queue.json` 里这一棒标 `done` 并签一行。

## 为什么有这一棒

{why}

## 要做成什么样（验收口）

{accept}

## 上一棒留下的上下文

{context}

## 收工签字

```bash
python3 tools/loopd.py --status      # 看还有几棒
```
关棒：把 `docs/orders/queue.json` 里该棒的 `"status"` 改成 `"done"`，`note` 写证据（命令/退出码/文件名）。
"""


def open_order(b, when):
    path = os.path.join(ORDERS, '%s.md' % b['id'])
    body = ORDER_TPL.format(id=b['id'], title=b['title'], when=when,
                            why=b.get('why', '（未写来源——补上它，否则这一棒没有意义）'),
                            accept=b.get('accept', '（未写验收口——补上，否则做完了也不知道成没成）'),
                            context=b.get('context', '（无）'))
    old = read(path)
    # 单一旦开出就不再重写：模板里带 when（分钟级时间戳），若拿 when 判幂等，
    # 每次 tick 都"有变化"，就会把 agent 在单里落下的回执冲掉（实测：B2/B3 被连写两遍）。
    # 只有缺单或空壳才补写——文件在，就当它在手上。
    if old and len(old) > len(ORDER_TPL) // 2:
        return False
    if old == body:
        return False
    os.makedirs(ORDERS, exist_ok=True)
    open(path, 'w', encoding='utf-8').write(body)
    return True


def once():
    q = load()
    beats = q.get('beats', [])
    when = time.strftime('%Y-%m-%d %H:%M')
    done, opened, ran = [], [], []

    for b in beats:
        if b.get('status') not in ('todo', 'doing'):
            continue
        if b.get('kind') == 'auto':
            rc, out = sh(b.get('cmd', '').split(), cwd=ROOT)
            tail = (out.strip().splitlines() or [''])[-1][:120]
            ran.append((b['id'], rc, tail))
            if rc == 0:
                b['status'] = 'done'
                b['finished'] = when
                b['note'] = 'auto：exit 0 ｜' + tail
                done.append(b['id'])
        else:
            if open_order(b, when):
                opened.append(b['id'])
            if b.get('status') == 'todo':
                b['status'] = 'doing'  # doing 的也复查：单丢了会补开（实测栽过：手工置 doing 后无单）

    save(q)

    if done or opened or ran:
        for i, rc, tail in ran:
            log('auto %s exit=%d %s' % (i, rc, tail))
        if done:
            log('close ' + ','.join(done))
        if opened:
            log('order ' + ','.join(opened))
        print('loopd: 关棒 %s ｜开单 %s ｜跑命令 %d 条'
              % (','.join(done) or '无', ','.join(opened) or '无', len(ran)))
        return 0
    # 不空转：没有增量也要留一句为什么
    todo = [b['id'] for b in beats if b.get('status') == 'todo']
    doing = [b['id'] for b in beats if b.get('status') == 'doing']
    log('idle 队列无变化 todo=%s doing=%s' % (','.join(todo) or '无', ','.join(doing) or '无'))
    print('loopd: 无变化（todo %d／doing %d），已记 idle' % (len(todo), len(doing)))
    return 0


def status():
    q = load()
    beats = q.get('beats', [])
    print('队列 %d 棒：todo %d ／ doing %d ／ done %d'
          % (len(beats),
             sum(1 for b in beats if b.get('status') == 'todo'),
             sum(1 for b in beats if b.get('status') == 'doing'),
             sum(1 for b in beats if b.get('status') == 'done')))
    for b in beats:
        print('  [%s] %-6s %-8s %s' % (b.get('status'), b.get('id'), b.get('kind'), b.get('title')))
        if b.get('note'):
            print('        证据：' + b['note'][:140])
    print('\n最近回执：')
    for line in read(LOG).strip().splitlines()[-6:]:
        print('  ' + line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--status', action='store_true')
    a = ap.parse_args()
    if a.status:
        status()
        return 0
    if a.once:
        return once()
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
