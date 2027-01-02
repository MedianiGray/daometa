#!/usr/bin/env python3
# RULES v1.9.1 · 下一步账：把「下一件该干什么」写成仓库自己的一页（docs/250）
"""next.py —— 让「下一步」由仓库产出，而不是每次由人问、由 agent 口头答。

为什么要有它：`tools/progress` 早就会写「下一步」，但那一页是手跑 `--sync` 才有，
没人跑它就停在几天前。于是真实流程变成：每开一个新对话，人都要问一句"下一步呢"，
agent 再现场编一句——**这一步靠嘴，等于没有这一步**。

这一件的口径：
  1. 「下一步」只有一件，写在一页（docs/NEXT.md），不散在对话里；
  2. 这一页由判据现状推出来（红项 > 挂着的事 > 未落地清单），不是凭记忆写；
  3. 这一页会**自己过期**：头里记 HEAD，`check.py` 第 12 项核它落后几个提交，超了即红。

用法：
  python3 tools/next/next.py --tick        # 生成本页（幂等：实质内容没变就不写文件）
  python3 tools/next/next.py --show        # 只打印，不落盘
  python3 tools/next/next.py --tick --force  # 实质内容没变也重写（改格式时用）

退出码：0 已生成/无需改；1 有红项（本页会把它写成下一步）。
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
NEXT_MD = os.path.join(ROOT, 'NEXT.md')
LOG = os.path.join(ROOT, 'docs', 'next.log')
PROGRESS_STATE = os.path.join(ROOT, 'tools', 'progress', 'state.json')
COVERAGE = os.path.join(ROOT, 'rules', 'COVERAGE.md')
INDEX = os.path.join(ROOT, 'rules', 'INDEX.md')


def sh(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def read(p):
    try:
        return open(p, encoding='utf-8').read()
    except OSError:
        return ''


def head_sha():
    rc, out = sh(['git', '-C', ROOT, 'rev-parse', '--short=7', 'HEAD'])
    return out.strip() if rc == 0 else 'unknown'


def rules_ver():
    m = re.search(r'RULES v(\d+\.\d+\.\d+)', read(INDEX))
    return m.group(1) if m else '?'


def run_judge(script, *args):
    rc, out = sh([sys.executable, os.path.join(ROOT, script), *args], cwd=ROOT)
    return rc, out



def beat_hand():
    """手上那根棒：queue.json 里 status=doing 的第一根。

    这一级要排在"最新篇留的未验项"之前——单已经在手上，说明这一棒已经开工、
    还没签字；再往下推等于把人当成"没开工"。用户嫌的正是这种停顿（docs/251 第七节）。
    """
    try:
        q = json.load(open(os.path.join(ROOT, 'docs', 'orders', 'queue.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return None
    for b in q.get('beats', []):
        if b.get('status') == 'doing':
            return b
    return None


def latest_doc_gaps():
    """取最近几篇 docs 里最后一处「边界」段：那一句通常是"还没验的那条"。

    只取最新一篇会漏——最新那篇往往是一次小修补，没有边界段；所以往回找 6 篇。
    """
    d = os.path.join(ROOT, 'docs')
    nums = []
    for f in os.listdir(d):
        m = re.match(r'^(\d{2,3})-', f)
        if m and f.endswith('.md'):
            nums.append((int(m.group(1)), f))
    nums.sort(reverse=True)
    for num, f in nums[:6]:
        txt = read(os.path.join(d, f))
        # 只认行内加粗那种写法：**边界**：一句话／**边界（…）**：一句话。
        # 不要把标题里的「边界」当边界——那会把段落的下一行当成"还没验的项"（实测踩过一次）。
        m = re.search(r'\*\*边界[^*\n]{0,12}\*\*\s*[:：]\s*([^\n]{10,})', txt) \
            or re.search(r'(?:仍然空着的一条|还没验的?一条|未验的?一条|空着的一条)\s*[:：]\s*([^\n]{10,})', txt)
        if m and m.group(1).strip():
            return '（docs/%d）' % num + m.group(1).strip()
    return 


def progress_next():
    try:
        st = json.load(open(PROGRESS_STATE, encoding='utf-8'))
    except (OSError, ValueError):
        return '', []
    acting = st.get('acting') or []
    return st.get('next', ''), acting


# 等凭据/等身份的那一类不进「下一步唯一一件」：那件事该我做的是把路铺到门口，不是把
# 「等一个手机号」当成今天的进展摆上来。判据关键词按 docs/240 的 C-03 口径取——
# 只有回滚不了、非得本人的那几个动作才属于这一类（见 rules/COVERAGE.md 第 11 项）。
USER_GATE = ('凭据', '手机号', '验证码', '2FA', 'two-factor', '扫码', '实名', '身份证',
             '付款', '缴费', '转账', '开号密码', '登录授权', '授权码')


def blocked_by_user(text):
    return any(k.lower() in (text or '').lower() for k in USER_GATE)


def coverage_pending():
    """COVERAGE 里"留在本页的待办"那一张表的条目，取前三条当备选。

    这张表是刻意留的：不藏待办。它同时也是"下一步"的合法来源——
    红项没有、手上的事也清了的时候，就该从这类账上没消的条目里挑一件。
    """
    txt = read(COVERAGE)
    seg = txt.split('留在本页的待办')[-1]
    out = []
    for line in seg.splitlines():
        m = re.match(r'\|\s*\d+\s*\|\s*([^|]{4,60})\s*\|', line)
        if m:
            out.append(m.group(1).strip())
    return out[:3]


def build():
    red = []
    rc1, o1 = run_judge('tools/rules/check.py')
    # 自指陷阱：check 第 12 项核的就是 NEXT 自己。next 在重写 NEXT 之前跑 check，它必然红；
    # 这时把「修规则自检」写成下一件，就是让人去修一个正在被自己修掉的红。
    # 只红第 12 项 → 当绿处理（重写完再核，真红会由后续 tick 抓到）。
    if rc1 != 0:
        fails = [l for l in o1.splitlines() if 'FAIL' in l]
        if fails and all('12' in l and '下一步账' in l for l in fails):
            rc1 = 0
    if rc1 != 0:
        last = [l for l in o1.splitlines() if 'FAIL' in l][:3]
        red.append(('规则自检', rc1, last))
    rc2, o2 = run_judge('tools/audit/docs_audit.py', '--strict')
    if rc2 != 0:
        last = [l for l in o2.splitlines() if l.strip().startswith('X ')
                or '无入口' in l or '无编号' in l or '致命项合计' in l][-3:]
        red.append(('docs 体检', rc2, last))

    pnext_raw, acting = progress_next()
    pnext = pnext_raw.get('title', '') if isinstance(pnext_raw, dict) else (pnext_raw or '')
    p_why = pnext_raw.get('why', '') if isinstance(pnext_raw, dict) else ''
    p_first = pnext_raw.get('first', '') if isinstance(pnext_raw, dict) else ''
    gaps = latest_doc_gaps()
    pend = coverage_pending()

    # 唯一一件：先红，再挂在身上的事，再未落地清单
    if red:
        name, code, lines = red[0]
        one = '把 %s 修回绿（exit %d）' % (name, code)
        why = '判据此刻是红的：红着的东西不修，后面每一步都建在沙上。'
        proof = lines
    elif pnext and not blocked_by_user(pnext + ' ' + p_why):
        one = pnext.strip()[:200] or '推进态里那一件'
        why = p_why or '推进态里那一件还挂着；它不是新想法，是上一轮没做完的。'
        proof = [p_first] if p_first else []
    elif beat_hand():
        b = beat_hand()
        one = '接着干手上的 %s：%s' % (b.get('id'), b.get('title', ''))[:200]
        why = '这根棒已经开了单、还没签字；单就是这一轮的开头，不用等人喊开工。'
        proof = [b.get('accept', '')[:200]] + ([b.get('context', '')[:200]] if b.get('context') else [])
    elif gaps:
        one = '把上一篇留下的未验项补上：' + gaps[:80]
        why = '最新一篇自己写了"还没验"，那就是最近的一刀。'
        proof = [gaps[:160]]
    elif pend:
        one = '挑一件只提过没落地的开工：' + pend[0]
        why = '红项没有、挂着的事没有，就从清单里挑一件真做。'
        proof = pend
    else:
        one = '没有红项、也没有挂着的事：挑下一件新增'
        why = '清空了。这时最该做的不是再自检一遍，是往外面推一件。'
        proof = []

    L = []
    L.append('<!-- NEXT gen=%s head=%s rules=%s red=%d -->'
             % (time.strftime('%Y-%m-%dT%H:%M:%S%z'), head_sha(), rules_ver(), len(red)))
    L.append('')
    L.append('# 下一步')
    L.append('')
    L.append('> 这一页由 `tools/next/next.py --tick` 生成，不是手写的。头里记着 HEAD，'
             '`check.py` 第 12 项核它落后几个提交——落后超过 3 个就红，所以它没法悄悄过期。')
    L.append('')
    L.append('## 下一步（只有这一件）')
    L.append('')
    L.append(one)
    L.append('')
    L.append('为什么是它：' + why)
    if proof:
        L.append('')
        L.append('依据（判据自己打出来的）：')
        L.append('')
        for p in proof:
            L.append('- `%s`' % p.strip()[:200])
    L.append('')
    L.append('## 判据现状')
    L.append('')
    L.append('| 判据 | 结果 |')
    L.append('|---|---|')
    L.append('| 规则自检（11 项） | %s |' % ('**红** exit %d' % rc1 if rc1 else '绿'))
    L.append('| docs 体检 | %s |' % ('**红** exit %d' % rc2 if rc2 else '绿'))
    L.append('')
    wait_u = [x for x in ([pnext] + [it.get('title', '') + ' ' + (it.get('blocker') or '') for it in acting])
              if blocked_by_user(x)]
    if wait_u:
        L.append('## 等你那一下（不算下一步，路已经铺到门口）')
        L.append('')
        for w in wait_u[:3]:
            L.append('- ' + w.strip()[:160])
        L.append('')
    if acting:
        L.append('## 还在手上的事')
        L.append('')
        for it in acting[:4]:
            L.append('- [%s] %s ｜卡点：%s' % (it.get('layer', '-'), it.get('title', ''),
                                              (it.get('blocker', '') or '')[:120]))
        L.append('')
    if gaps:
        L.append('## 最新一篇自己留的未验项')
        L.append('')
        L.append(gaps[:400])
        L.append('')
    L.append('## 怎么用这一页')
    L.append('')
    L.append('开工先读它，不问「下一步呢」；做完就 `--tick` 一次，让它把新的下一步写出来。'
             '每 20 分钟本机有一趟自动 tick（`crontab -l` 可见），所以它不是靠谁记得才更新。')
    return '\n'.join(L) + '\n', len(red)


def body_sha(text):
    """实质内容摘要：去掉头部两行（gen/head 会变），只比正文。"""
    lines = text.splitlines()
    core = [l for l in lines if not l.startswith('<!-- NEXT gen=')]
    return hashlib.sha256('\n'.join(core).encode('utf-8')).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tick', action='store_true')
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    if not (a.tick or a.show):
        ap.print_help()
        return 2

    page, nred = build()
    if a.show:
        print(page)
        return 0 if nred == 0 else 1

    old = read(NEXT_MD)
    if old.strip() and body_sha(old) == body_sha(page) and not a.force:
        # 实质没变，只把头上那枚 HEAD 印记刷成当前值：
        # 不刷就会永远红在第 12 项（下一步账落后），而 --tick 又不肯写，成了死结。
        new_head = '<!-- NEXT gen=%s head=%s rules=%s red=%d -->' % (
            time.strftime('%Y-%m-%dT%H:%M:%S%z'), head_sha(), rules_ver(), nred)
        stamped = re.sub(r'^<!-- NEXT .*?-->', new_head, old, count=1)
        if stamped != old:
            open(NEXT_MD, 'w', encoding='utf-8').write(stamped)
            with open(LOG, 'a', encoding='utf-8') as f:
                f.write('%s\tstamp\thead=%s\trules=%s\tred=%d\n'
                        % (time.strftime('%Y-%m-%dT%H:%M:%S%z'), head_sha(), rules_ver(), nred))
            print('next: 实质没变，只刷新头里的 HEAD 印记（红项 %d）' % nred)
        else:
            print('next: 实质没变，印记已是最新（红项 %d）' % nred)
        return 0 if nred == 0 else 1
    os.makedirs(os.path.dirname(NEXT_MD), exist_ok=True)
    open(NEXT_MD, 'w', encoding='utf-8').write(page)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write('%s\ttick\thead=%s\trules=%s\tred=%d\n'
                % (time.strftime('%Y-%m-%dT%H:%M:%S%z'), head_sha(), rules_ver(), nred))
    print('next: 已写 NEXT.md（红项 %d）' % nred)
    return 0 if nred == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
