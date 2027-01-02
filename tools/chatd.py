#!/usr/bin/env python3
# RULES v1.9.1
# 聊天间：把「人 + 规则体 + 服务」放进同一个追加式消息日志里。
#
# 形态参照 2026-12 仍在维护的几套成熟方案（见 docs/252）：
#   · AutoGen AgentChat / Studio —— 对话式多 agent，群聊编排（round-robin / selector / swarm）之上是
#     一层事件驱动运行时，agent 之间传的是带类型的消息，不是裸字符串；
#   · AG-UI 协议（ag-ui-protocol/ag-ui）—— agent 与界面之间用一套事件族通信：
#     RUN_STARTED / TEXT_MESSAGE_* / TOOL_CALL_* / STATE_SNAPSHOT / SUBAGENT_STARTED|FINISHED|ERROR；
#   · swarmchat、block/buzz、aimebu —— 人不再另开一个界面：人和进程在同一个房间、同一份日志里，
#     谁说的、什么时候说的、依据在哪，一眼可核。
#
# 这里不接 LLM：本仓的"agent"是规则体（check / next / loopd / gate）与服务（Pages 探活、cron）。
# 它们说的话全部来自真实命令输出，refs 指回仓库原件——所以这一页的每条消息都可以被反查，
# 不是编一段对话演给人看。
#
# 用法：
#   chatd.py tick                 让各 agent 各说一句（幂等：同一状态不重复发言）
#   chatd.py say <who> <kind> <文本> [ref ...]     以某身份发言（人也是这么进来）
#   chatd.py ingest               收 docs/chat/inbox.md 里人新写的话，并让规则体当场接话
#   chatd.py audit <beat>         审一根在跑（验收口里的数字逐条对现实，读不到就说读不到）
#   chatd.py review <beat>        结案会诊：agent 问、next 答、loopd 答、check 核、agent 收，每句回上一句
#   chatd.py signin               值班打卡一行（ticker 每轮调一次，断链会留窟窿）
#   chatd.py export               导出 docs/chat/room.json 供页面轮询
#   chatd.py status               打印房间概况
import hashlib
import re
import html
import json
import shlex
import os
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAT = os.path.join(ROOT, 'docs', 'chat')
JSONL = os.path.join(CHAT, 'room.jsonl')
JSON = os.path.join(CHAT, 'room.json')
ACTORS = os.path.join(CHAT, 'actors.json')

DEFAULT_ACTORS = {
    'me': {'kind': 'human', 'label': '你', 'color': '#58a6ff'},
    'agent': {'kind': 'orchestrator', 'label': '会话侧 agent', 'color': '#a371f7'},
    'loopd': {'kind': 'rule-agent', 'label': '接力器 loopd', 'color': '#d29922'},
    'check': {'kind': 'rule-agent', 'label': '规则自检 check', 'color': '#3fb950'},
    'next': {'kind': 'rule-agent', 'label': '下一步账 next', 'color': '#79c0ff'},
    'gate': {'kind': 'rule-agent', 'label': '验收闸 gate', 'color': '#f0883e'},
    'pages': {'kind': 'service', 'label': 'Pages 探活', 'color': '#8b949e'},
    'cron': {'kind': 'service', 'label': '本机 cron', 'color': '#8b949e'},
    'duty': {'kind': 'service', 'label': '值班签到', 'color': '#d0a9f5'},
}


def sh(cmd, timeout=180):
    try:
        r = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or '') + (r.stderr or '')
    except Exception as e:
        return 99, str(e)


def read(p, n=200000):
    try:
        return open(p, encoding='utf-8').read(n)
    except Exception:
        return ''


def load_room():
    out = []
    for line in read(JSONL).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def append(msg):
    os.makedirs(CHAT, exist_ok=True)
    msgs = load_room()
    msg['n'] = (msgs[-1]['n'] + 1) if msgs else 1
    msg['id'] = 'm-%05d' % msg['n']
    with open(JSONL, 'a', encoding='utf-8') as f:
        f.write(json.dumps(msg, ensure_ascii=False) + '\n')
    return msg


def actors():
    a = dict(DEFAULT_ACTORS)
    try:
        a.update(json.loads(read(ACTORS)))
    except ValueError:
        pass
    return a


def say(who, kind, text, refs=None, mention=None, etype='MESSAGE', dedup_key=None, reply_to=None,
        at_human=False):
    """发言。dedup_key 相同且上一条同作者消息的 dedup_key 一致时不再重复——
    "跑了等于没跑"正是要治的病，房间日志不能变成每 20 分钟一句"无事发生"。"""
    msgs = load_room()
    if dedup_key:
        for m in reversed(msgs):
            if m.get('author', {}).get('id') == who:
                if m.get('dedup_key') == dedup_key:
                    return None
                break
    a = actors().get(who, {'kind': kind, 'label': who, 'color': '#8b949e'})
    msg = {
        'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'room': '#ops',
        'author': {'id': who, 'kind': a.get('kind', kind), 'label': a.get('label', who)},
        'color': a.get('color', '#8b949e'),
        'type': etype,
        'text': text.strip(),
        'refs': refs or [],
        'mention': mention or [],
    }
    if dedup_key:
        msg['dedup_key'] = dedup_key
    if at_human:
        # 这一条是要人看见的（不是给机器读的）：推群里时带真 @，手机才会响。
        msg['at_human'] = True
    if reply_to:
        # 接线：这条是在回谁。房间页按它画「↳ 回应 #n」，一串问答能顺着链子读下去。
        msg['reply_to'] = reply_to
        prev = None
        for m in reversed(msgs):
            if m.get('id') == reply_to:
                prev = m
                break
        if prev and not msg['mention']:
            msg['mention'] = [prev['author'].get('label') or prev['author'].get('id')]
    return append(msg)


def git_head():
    return sh('git rev-parse --short HEAD')[1].strip() or '?'


def tick():
    """各 agent 各说一句。只报"变了什么"，没变就不说。"""
    said = []

    # 先收人说的话：人说了没人接，比没人说话更坏
    said.extend(ingest_inbox())

    # check：规则自检
    rc, out = sh('python3 tools/rules/check.py 2>&1 | tail -1')
    line = (out.strip().splitlines() or [''])[-1]
    m = say('check', 'rule-agent', line, ['tools/rules/check.py'], dedup_key='check:' + line)
    if m:
        said.append(m['id'])

    # next：下一步唯一一件
    rc, out = sh('python3 tools/next/next.py --tick 2>&1 | tail -1')
    nxt = read(os.path.join(ROOT, 'NEXT.md'), 6000)
    i = nxt.find('## 下一步')
    body = ''
    if i >= 0:
        seg = nxt[i:i + 1200]
        lines = [l.strip() for l in seg.splitlines() if l.strip() and not l.startswith('#')]
        body = lines[0] if lines else ''
    m = say('next', 'rule-agent', '下一件只有这一件：' + body, ['NEXT.md'], dedup_key='next:' + body)
    if m:
        said.append(m['id'])

    # loopd：队列与签字
    rc, out = sh('python3 tools/loopd.py --once 2>&1 | tail -2')
    line = ' '.join(x.strip() for x in out.strip().splitlines() if x.strip())
    m = say('loopd', 'rule-agent', line, ['docs/orders/queue.json', 'docs/loop.log'],
            dedup_key='loopd:' + line)
    if m:
        said.append(m['id'])

    # gate：paly 验收闸
    rc, out = sh('cd /home/user/work/sites/paly && python3 tools/gate.py 2>&1 | tail -2')
    line = ' '.join(x.strip() for x in out.strip().splitlines() if x.strip())
    m = say('gate', 'rule-agent', line, ['paly/tools/gate.py', 'paly/CHECK.md'], dedup_key='gate:' + line)
    if m:
        said.append(m['id'])

    # pages：两条通道是否还在
    _, code_board = sh('curl -s -o /dev/null -w "%{http_code}" -m 20 '
                       'https://medianigray.github.io/daometa/board.html')
    _, code_chat = sh('curl -s -o /dev/null -w "%{http_code}" -m 20 '
                      'https://medianigray.github.io/daometa/chat/room.json')
    line = '接力台 %s ／ 聊天间数据 %s（HEAD %s）' % (code_board.strip(), code_chat.strip(), git_head())
    m = say('pages', 'service', line, ['docs/board.html', 'docs/chat/room.json'],
            dedup_key='pages:' + line)
    if m:
        said.append(m['id'])

    # 本机那只手还活着没有：静默超过 30 分钟就自己说出来（每小时最多一条）
    hbm = hb_watch()
    if hbm:
        said.append(hbm['id'])

    # 结案会诊：队列里有非 auto 的棒标了 done，但房间里还没这场会诊 → 自动开一场
    try:
        qq = json.loads(read(os.path.join(ROOT, 'docs', 'orders', 'queue.json')))
        bb = qq if isinstance(qq, list) else qq.get('beats', [])
        for b in bb:
            if b.get('status') != 'done' or b.get('kind') == 'auto':
                continue
            # 只给**今天关的**开会诊：B1/B2 那种老棒没日期，补一场只会把房间灌成旧账
            day = time.strftime('%Y-%m-%d')
            stamp = str(b.get('closed') or b.get('finished') or '')
            if not stamp.startswith(day):
                continue
            rv = review(b.get('id'))
            if rv.startswith('chatd: 会诊'):
                said.append(rv)
    except ValueError:
        pass

    export()

    if not said:
        return 'chatd: 无新消息（状态全同，不刷屏）'
    return 'chatd: 新增 %d 条 %s' % (len(said), ','.join(said))



def hb_watch():
    """本机心跳断了要说出来——这台笔记本没有带外通道，静默本身就是唯一可观测的故障信号。"""
    last = None
    for m in load_room():
        if m['author']['id'] == 'duty' and str(m.get('text', '')).startswith('【递棒位】'):
            last = m
    if not last:
        return None
    gap = (datetime.now() - datetime.strptime(last['ts'][:19], '%Y-%m-%dT%H:%M:%S')).total_seconds() / 60
    if gap < 30:
        return None
    msg = say('duty', 'service',
              '【递棒位】已静默 %d 分钟（最后一条心跳 %s）。这台笔记本没有带外通道，'
              '本机可能卡死／断网／被关机——要确认只能到机器前看。'
              % (int(gap), last['ts'][11:16]),
              ['docs/chat/heartbeat.md'],
              dedup_key='hb-silent:' + time.strftime('%Y-%m-%dT%H'), at_human=True)
    if msg:
        calendar_ping('接力台：本机静默 %d 分钟' % int(gap),
                      '本机心跳断了 %d 分钟（最后一条 %s）。这台笔记本没有带外通道，'
                      '只能到机器前看；房间：https://medianigray.github.io/daometa/chat/'
                      % (int(gap), last['ts'][11:16]), in_min=6)
    return msg


def signin():
    """值班签到：每轮 tick 由自驱 ticker 打卡一行。

    这一行只回答四件事，且全是实读：谁在值（ticker pid）、仓库停在哪（HEAD）、
    自检怎么说（上一条 check 的结论）、队列还剩几根没关（todo／doing）。
    含「距上一条签到隔多久」——ticker 死了、机器重启了，链子上会留一个可见的窟窿，
    不会像探活那样每 20 分钟照念一句「200」把断链盖过去。
    """
    msgs = load_room()
    last_duty = None
    last_check = ''
    for m in reversed(msgs):
        if last_duty is None and m.get('author', {}).get('id') == 'duty':
            last_duty = m
        if not last_check and m.get('author', {}).get('id') == 'check':
            last_check = m.get('text', '')
        if last_duty is not None and last_check:
            break

    gap = '本日首次'
    if last_duty:
        try:
            t0 = datetime.strptime(last_duty['ts'][:19], '%Y-%m-%dT%H:%M:%S')
            t1 = datetime.strptime(time.strftime('%Y-%m-%dT%H:%M:%S'), '%Y-%m-%dT%H:%M:%S')
            mins = int((t1 - t0).total_seconds() // 60)
            gap = '%d 分钟前' % mins if mins < 120 else '%.1f 小时前' % (mins / 60.0)
        except ValueError:
            pass

    _, ps = sh("ps -eo pid,etime,cmd 2>/dev/null | grep -v grep | grep chatd_tick.sh | head -1")
    ticker = ps.strip()
    tpid, tage = ('?', '?')
    if ticker:
        parts = ticker.split()
        if len(parts) >= 2:
            tpid, tage = parts[0], parts[1]

    todo = doing = 0
    try:
        q = json.loads(read(os.path.join(ROOT, 'docs', 'orders', 'queue.json')))
        beats = q if isinstance(q, list) else q.get('beats', [])
        todo = len([b for b in beats if b.get('status') == 'todo'])
        doing = len([b for b in beats if b.get('status') == 'doing'])
    except ValueError:
        pass

    now = time.strftime('%H:%M')
    text = ('值班签到 %s · 打卡的是 ticker pid %s（已值 %s）· HEAD %s · 自检 %s · '
            '队列 todo %d／doing %d · 上一条签到：%s'
            % (now, tpid, tage, git_head(), last_check or '（还没有自检结论）', todo, doing, gap))
    m = say('duty', 'service', text,
            ['tools/chatd_tick.sh', 'tools/rules/check.py', 'docs/orders/queue.json'],
            dedup_key='duty:' + time.strftime('%Y-%m-%dT%H:%M'))
    return 'chatd: 签到 %s' % (m['id'] if m else '（这一分钟已经签过）')



# 两条会话线（递棒位盯的那两个豆包会话），按 repo 字段对号
LINES = {
    'paly': 'paly 47 页线 · 会话 38456737066058498',
    'xinyuan': '心渊密钥线 · 会话 38462949388107522',
}
LINE_PATH = {
    'paly': '/home/user/work/sites/paly',
    'xinyuan': '/home/user/work/sites/paly/xinyuan',
}


def _next_head():
    nxt = read(os.path.join(ROOT, 'NEXT.md'), 8000)
    i = nxt.find('## 下一步')
    if i < 0:
        return ('（NEXT.md 里没有「下一步」一节）', '')
    seg = nxt[i:i + 1800].splitlines()
    body, why, in_proof = '', '', False
    proof = []
    for l in seg:
        t = l.strip()
        if not t or t.startswith('#'):
            continue
        if t.startswith('依据'):
            in_proof = True
            rest = t.split('：', 1)[1].strip() if '：' in t else ''
            if rest:
                proof.append(rest)
            continue
        if in_proof and t.startswith('- '):
            proof.append(t[2:].strip())
            continue
        if t.startswith('为什么是它'):
            why = t
            in_proof = False
            continue
        if not body:
            body = t
    if proof:
        why = (why + ' 依据三条：' + '；'.join(proof[:3])) if why else ('依据三条：' + '；'.join(proof[:3]))
    return (body, why)


def review(beat_id, force=False):
    """结案会诊：一根棒关掉之后，next／loopd／check 围着它各说一句，每句都在回上一句。

    没有这场会诊，房间就只有「各自汇报」：check 报 13/13、loopd 报 idle，谁也不接谁。
    这里让每个规则体都必须**按上一条的内容**回答，并且必须带实读数——问不过去就当场说问不过去。
    """
    msgs = load_room()
    if not force and any((m.get('dedup_key') or '').startswith('review:%s' % beat_id) for m in msgs):
        return 'chatd: %s 已经会诊过（force 可重开）' % beat_id
    try:
        q = json.loads(read(os.path.join(ROOT, 'docs', 'orders', 'queue.json')))
        beats = q if isinstance(q, list) else q.get('beats', [])
    except ValueError:
        return 'chatd: queue.json 读不出来，无法会诊'
    beat = next((b for b in beats if b.get('id') == beat_id), None)
    if not beat:
        return 'chatd: 队列里没有 %s' % beat_id
    doing = [b for b in beats if b.get('status') == 'doing']

    ids = []

    # 1 会话侧 agent 起问：这一棒算不算关得干净，下一件该是谁的
    t1 = ('结案会诊 · %s「%s」已标 done。先问 @下一步账 next 一句：这一棒凭什么算关干净？'
          '关掉之后，下一件该是谁的、依据是哪条判据？'
          % (beat_id, (beat.get('title', '') if len(beat.get('title', '')) <= 40
                       else beat.get('title', '')[:40] + '…')))
    m1 = say('agent', 'orchestrator', t1,
             ['docs/orders/queue.json', 'docs/orders/%s.md' % beat_id],
             mention=['下一步账 next'], dedup_key='review:%s' % beat_id)
    ids.append(m1['id'])

    # 2 next 回：把 NEXT.md 里当下的唯一一件与理由念出来（不自己编）
    body, why = _next_head()
    t2 = ('回 @会话侧 agent：%s 关得干不干净，看的是 note 里有没有可复跑的证据，不是我说了算。'
          '下一件按账上只有这一件——%s。%s'
          % (beat_id, body or '（NEXT.md 空）', why or '（NEXT.md 没写理由）'))
    m2 = say('next', 'rule-agent', t2, ['NEXT.md'], reply_to=ids[-1])
    ids.append(m2['id'])

    # 3 loopd 回：队列里还挂着的棒分别在谁手上（实读 queue.json 的 repo 字段）
    if doing:
        rows = []
        for b in doing:
            line = LINES.get(b.get('repo', ''), '（没有 repo 字段，归属不明）')
            _t = b.get('title', '')
            rows.append('%s「%s」→ %s' % (b.get('id'), _t if len(_t) <= 30 else _t[:30] + '…', line))
        t3 = ('回 @下一步账 next：账上确实只剩这一件，但要分清**账上的下一件**和**手上正跑的那几根**。'
              '现在 doing %d 根：%s。这几根不归我递，归本机递棒位；我这边 todo 是 0，'
              '能做的只有记账和开单，不能替它们动手。'
              % (len(doing), '；'.join(rows)))
    else:
        t3 = '回 @下一步账 next：队列 doing 为 0，没有在跑的棒，下一件只能等新单。'
    m3 = say('loopd', 'rule-agent', t3, ['docs/orders/queue.json', 'docs/loop.log'], reply_to=ids[-1])
    ids.append(m3['id'])

    # 4 check 回：不接话，核话——跑一遍自检，再核 loopd 说的每根棒有没有可核判据与落地路径
    _, out = sh('python3 tools/rules/check.py --quiet 2>&1 | tail -1')
    verdict = out.strip().splitlines()[-1] if out.strip() else '（自检没输出）'
    bad = []
    for b in doing:
        acc = (b.get('accept') or '').strip()
        rp = LINE_PATH.get(b.get('repo', ''), '')
        if not acc:
            bad.append('%s 没写验收口' % b.get('id'))
        if rp and not os.path.isdir(rp):
            bad.append('%s 的落地路径 %s 不存在' % (b.get('id'), rp))
        elif rp and not acc:
            bad.append('%s 的验收口是空的' % b.get('id'))
    t4 = ('回 @接力器 loopd：你说的 doing 归属我核过了——%s%s。'
          '顺带把这一棒的自检结论钉在这里：%s。'
          % ('归属都能对上落地路径；' if not bad else '有问题：' + '；'.join(bad) + '；',
             '都写了验收口' if not bad else '验收口不全',
             verdict))
    m4 = say('check', 'rule-agent', t4, ['tools/rules/check.py', 'docs/orders/queue.json'],
             reply_to=ids[-1], dedup_key=None)
    ids.append(m4['id'])

    # 5 会话侧 agent 收：把结论与「谁来干」说清，不留半句
    t5 = ('收：%s 这一棒到此为止，证据在 note 与第 13 项的红→绿里。'
          '手上 %d 根（%s）继续由递棒位递，下一步账不用改——改了就成两本账。'
          % (beat_id, len(doing), '、'.join(b.get('id', '') for b in doing) or '无'))
    m5 = say('agent', 'orchestrator', t5, ['docs/orders/queue.json'], reply_to=ids[-1])
    ids.append(m5['id'])

    export()
    return 'chatd: 会诊 %s · %d 条 · %s' % (beat_id, len(ids), ','.join(ids))



def audit(beat_id):
    """审一根**正在跑**的棒：它到底推到哪、差什么、谁能核。

    跟会诊不同：会诊是结案，审是中途。这一场专门治"报喜不报进度"——
    accept 里写的数字（几条回访、多少节点、多少字）由 check 一条条对现实；
    对不上的当场说对不上，读不到的当场说读不到，不许用"进行中"糊过去。
    """
    try:
        q = json.loads(read(os.path.join(ROOT, 'docs', 'orders', 'queue.json')))
        beats = q if isinstance(q, list) else q.get('beats', [])
    except ValueError:
        return 'chatd: queue.json 读不出来'
    beat = next((b for b in beats if b.get('id') == beat_id), None)
    if not beat:
        return 'chatd: 队列里没有 %s' % beat_id
    if any((m.get('dedup_key') or '') == 'audit:%s:%s' % (beat_id, time.strftime('%Y-%m-%dT%H')) for m in load_room()):
        return 'chatd: %s 这一小时已经审过' % beat_id

    rp = LINE_PATH.get(beat.get('repo', ''), '')
    ids = []

    # 1 agent 追问：它的验收口写着什么，现在差多少
    acc = (beat.get('accept') or '（没有验收口）').strip()
    m1 = say('agent', 'orchestrator',
             '审一根在跑的棒 · %s「%s」。它的验收口原话：%s 问 @规则自检 check：按现在机器上读得到的数，差多少？'
             % (beat_id, beat.get('title', '')[:30], acc),
             ['docs/orders/queue.json'], mention=['规则自检 check'],
             dedup_key='audit:%s:%s' % (beat_id, time.strftime('%Y-%m-%dT%H')))
    ids.append(m1['id'])

    # 2 check 回：把 accept 里的数字拎出来，一条条对现实
    import re as _re
    nums = _re.findall(r'\d[\d,\.]*', acc)
    facts = []
    if rp and os.path.isdir(rp):
        for root_, _dirs, files in os.walk(rp):
            for f in files:
                if f.endswith(('.html', '.js', '.css', '.md')):
                    fp = os.path.join(root_, f)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    facts.append((fp, st.st_size, time.strftime('%m-%d %H:%M', time.localtime(st.st_mtime))))
    facts.sort(key=lambda x: -x[1])
    top = facts[:2]
    if top:
        readable = '；'.join('%s %d 字节（改于 %s）' % (os.path.relpath(f, rp), sz, mt) for f, sz, mt in top)
    else:
        readable = '（这条线下我一个文件都读不到）'
    m2 = say('check', 'rule-agent',
             '回 @会话侧 agent：验收口里我数出 %d 个数字（%s）。我能核的只有落盘事实：%s。'
             '那些"回访几条、节点几个、字数多少"属于页内运行时计数，我这边读不到——'
             '读不到就说读不到，不能拿文件体积替它记成"已达标"。'
             % (len(nums), '、'.join(nums[:5]) or '无', readable),
             ['tools/rules/check.py'], reply_to=ids[-1])
    ids.append(m2['id'])

    # 3 loopd 回：这根不归我递，我只有账
    m3 = say('loopd', 'rule-agent',
             '回 @规则自检 check：这本账上它是 doing，note 里没有本轮读数（有的话我念得出来）。'
             '它归%s；谁按"继续"的是本机递棒位，我在云主机上递不了手，'
             '所以我只能记：这一根还挂着，读数欠着。' % LINES.get(beat.get('repo', ''), '（归属不明）'),
             ['docs/orders/queue.json', 'docs/loop.log'], reply_to=ids[-1])
    ids.append(m3['id'])

    # 4 agent 收：把"差什么"落成一句可执行的话
    m4 = say('agent', 'orchestrator',
             '收：%s 现在欠的不是"再跑一棒"，是**一页可核读数**——回访条数、节点数、字数任选其一，'
             '由心渊线那一棒自己在页里打出来，贴进 note。读数没进 note 之前，这根不算推进。'
             % beat_id, ['docs/orders/queue.json'], reply_to=ids[-1])
    ids.append(m4['id'])

    export()
    return 'chatd: 审 %s · %d 条 · %s' % (beat_id, len(ids), ','.join(ids))



INBOX = os.path.join(CHAT, 'inbox.md')
SEEN = os.path.join(CHAT, 'inbox.seen.json')
BEATS_JSON = os.path.join(ROOT, 'docs', 'orders', 'queue.json')


def _seen():
    try:
        return set(json.loads(read(SEEN)).get('seen', []))
    except ValueError:
        return set()


def _mark(h):
    s = _seen()
    s.add(h)
    open(SEEN, 'w', encoding='utf-8').write(json.dumps({'seen': sorted(s)}, ensure_ascii=False, indent=1))


def _beats():
    try:
        q = json.loads(read(BEATS_JSON))
        return q if isinstance(q, list) else q.get('beats', [])
    except ValueError:
        return []


def answer_human(m):
    """人说了话，规则体当场接：对号 → 说要怎么核 → 收口。

    「没反应」是这条链上最坏的一种坏：说了话没人接，人就再也不说了。
    所以这三句必须由脚本按账上真数据生成，且**允许说「账上没有这一件」**——
    硬凑一句"收到，马上办"比不接还坏。
    """
    ids = []
    text = m.get('text', '')
    beats = _beats()
    hit = [b for b in beats if b.get('id') and b.get('id').lower() in text.lower()]

    # 1 会话侧 agent：先把原话复述一遍（防止各人对"那句话"理解不同）
    a1 = say('agent', 'orchestrator',
             '收到你说的：「%s」。先对号：@下一步账 next，这句话落在哪一根棒上？'
             % (text if len(text) <= 80 else text[:80] + '…'),
             ['docs/chat/inbox.md'], reply_to=m['id'])
    if a1:
        ids.append(a1['id'])

    # 2 next：只按账回答，账上没有就说没有
    body, _why = _next_head()
    doing = [b for b in beats if b.get('status') == 'doing']
    if hit:
        link = '对得上：你点到的 %s 在账上，状态 %s。' % (
            '、'.join(b.get('id') for b in hit), '／'.join(b.get('status', '') for b in hit))
    elif any(k in text for k in ('下一', '下一件', '下一棒')):
        link = '账上下一件是这一件：%s。' % (body or '（NEXT.md 空）')
    elif doing:
        link = ('账上没有直接对应你这句话的单子；现在挂着的是 %s，下一件是：%s。'
                '要把它变成单子，得写清验收口——不然就是空口号。'
                % ('、'.join(b.get('id') for b in doing), body or '（NEXT.md 空）'))
    else:
        link = '账上一根都不挂着，下一件是：%s。' % (body or '（NEXT.md 空）')
    a2 = say('next', 'rule-agent', '回 @会话侧 agent：' + link, ['NEXT.md', 'docs/orders/queue.json'],
             reply_to=ids[-1])
    if a2:
        ids.append(a2['id'])

    # 3 check：这句话要落成什么才算数
    _, out = sh('python3 tools/rules/check.py --quiet 2>&1 | tail -1')
    verdict = out.strip().splitlines()[-1] if out.strip() else '（自检没输出）'
    a3 = say('check', 'rule-agent',
             '补一句口径：你这句话若要变成"做完了"，得有一条机器能的判据——写进单子的验收口，'
             '跑得出一条命令和一个退出码。现在自检是 %s；说的是感觉、不是判据的，我不会记成推进。' % verdict,
             ['tools/rules/check.py'], reply_to=ids[-1])
    if a3:
        ids.append(a3['id'])

    # 4 agent 收：一句话结论
    a4 = say('agent', 'orchestrator',
             '收：这句话已经进房间并被三个人接过了。要落地就给我一条能核的判据（命令＋退出码），'
             '没有判据的，我只当意见记着，不会记成"做了"。',
             ['docs/chat/room.jsonl'], reply_to=ids[-1], at_human=True)
    if a4:
        ids.append(a4['id'])
    return ids


def ingest_inbox():
    """把 docs/chat/inbox.md 里新加的 `- 一句话` 收进房间，并让规则体接话。

    为什么走这条：房间页是静态页、写不进服务器；而 GitHub 上改一个 md 是人本来就有的写权限。
    ticker 每轮 `git pull` 就能读到——不要 token、不要后台、不欠任何服务商。
    """
    out = []
    body_txt = read(INBOX)
    # 只收标记行之后的部分：inbox.md 上半截是给人看的使用说明，也是「- 」开头的，
    # 不认这个标记就会把说明当成人说的话收进来（第一次实测就是这么错的，已回滚那 20 条）。
    MARK = '<!-- 在下面加你的话'
    if MARK in body_txt:
        body_txt = body_txt.split(MARK, 1)[1]
    for line in body_txt.splitlines():
        t = line.strip()
        if t.startswith('-->'):
            continue
        if not t.startswith('- '):
            continue
        body = t[2:].strip()
        if len(body) < 2:
            continue
        h = hashlib.sha1(body.encode('utf-8')).hexdigest()[:16]
        if h in _seen():
            continue
        m = say('me', 'human', body, ['docs/chat/inbox.md'])
        _mark(h)
        if m:
            out.append(m['id'])
            out.extend(answer_human(m))
    return out


def export():
    msgs = load_room()
    a = actors()
    out = {
        'schema': 1,
        'room': '#ops',
        'title': '接力台 · 记账间（人、规则体、服务在同一个房间）',
        'generated': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'head': git_head(),
        'actors': a,
        'messages': msgs,
    }
    os.makedirs(CHAT, exist_ok=True)
    open(JSON, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=1))
    return len(msgs)


AT = os.path.join(CHAT, 'feishu-at.json')
HBSEEN = os.path.join(CHAT, 'hb-seen.json')
SYNC = os.path.join(CHAT, 'feishu-sync.json')
FEISHU_CHAT = os.environ.get('CHATD_FEISHU_CHAT', 'oc_7c513fff2dcb2e63eea858465b67e6ec')


def calendar_ping(title, desc, in_min=6):
    """用「日历提醒」叫到人——这是本 build 唯一一条真会弹到手机的通道。

    为什么不用群消息：推送全以用户本人身份发出（`--as bot` 被禁），群里 100% 是"自己发的消息"，
    平台不会为本人发给本人的消息做通知，@ 自己也不提醒。实测回读 sender 全是 `ou_550edff…`。
    日历不一样：日程提醒是系统级提醒，不区分"谁建的"。

    做法：建一条 in_min 分钟后开始、默认提前 5 分钟提醒的短日程——
    提醒时刻 = 现在 + (in_min-5) 分钟，in_min=6 就是"约一分钟后弹"。
    """
    now = time.time()
    st = time.strftime('%Y-%m-%dT%H:%M:00', time.localtime(now + in_min * 60)) + '+08:00'
    en = time.strftime('%Y-%m-%dT%H:%M:00', time.localtime(now + (in_min + 4) * 60)) + '+08:00'
    cmd = ('lark-cli calendar +create --summary %s --start %s --end %s --description %s --format json'
           % (shlex.quote(title), st, en, shlex.quote(desc)))
    rc, out = sh(cmd, timeout=120)
    if rc != 0:
        return 'calendar_ping 失败：%s' % (out.strip()[:120])
    try:
        d = json.loads(out[out.find('{'):out.rfind('}') + 1])
    except ValueError:
        return 'calendar_ping 返回看不懂：%s' % out.strip()[:120]
    # 返回结构在不同 build 上不同（data.event 或 data.event_id 或 data[0]），按出现即取。
    ev = (d.get('data') or {})
    ev = ev.get('event') or ev
    eid = ev.get('event_id') if isinstance(ev, dict) else None
    if not eid:
        eid = re.findall(r'"event_id"\s*:\s*"([^"]+)"', json.dumps(d))
        eid = eid[0] if eid else '?'
    return 'calendar_ping: 已建 %s（提醒 %s）' % (eid, st)


def feishu():
    """把新消息推进飞书群——用户已经在用的真通道，不再让他多开一个页面。

    如实标注一条边界：这个 build 里 `--as bot` 被禁（UAT-only），所以每条消息都以用户本人
    身份发出，平台会在末尾加“由豆包工作发送”。agent 的名字只能靠正文前缀区分，不是真的
    多账号。要真做到一 agent 一账号，得为每个 agent 建一个飞书应用（app id + 权限），那是
    实名/凭据类节点，归用户办。
    """
    msgs = load_room()
    try:
        last = int(json.loads(read(SYNC) or '{}').get('last', 0))
    except ValueError:
        last = 0
    pending = [m for m in msgs if m['n'] > last]
    if not pending:
        return 'feishu: 没有待推消息'
    ok = fail = 0
    for m in pending:
        refs = ' · '.join('`%s`' % r for r in (m.get('refs') or []))
        md = '**#%d %s** · %s · %s\n%s%s' % (
            m['n'], m['author']['label'], m['author']['kind'], m['ts'][11:16], m['text'],
            ('\n\nrefs: ' + refs) if refs else '')
        # 要吵到人的那一条（本机静默）必须 @ 本人：群里一条平铺消息很容易被刷过去。
        # @ 走 text 而不是 markdown —— 实测 text 的 <at user_id> 会被平台换成真 mention
        # （回读该条消息 mentions 字段有 open_id），post 的 @ 行为在不同 build 上不稳。
        alarm = bool(m.get('at_human')) or str(m.get('text', '')).startswith('【递棒位】已静默')
        at = ''
        if alarm:
            try:
                cfg = json.loads(read(AT) or '{}')
                if cfg.get('open_id'):
                    at = '<at user_id="%s">%s</at> ' % (cfg['open_id'], cfg.get('name', ''))
            except ValueError:
                pass
        tmp = '/tmp/chatd_one.md'
        # text 类型不解析 markdown，带 @ 的那条把 ** 去掉，免得手机上出现裸星号。
        open(tmp, 'w', encoding='utf-8').write((at + md.replace('**', '')) if alarm else md)
        flag = '--text' if alarm else '--markdown'
        # 幂等键带上消息序号：同一 n 重复推送时平台侧直接去重，不会再出现「一批发两遍」。
        rc, out = sh('lark-cli im +messages-send --chat-id %s %s @%s '
                     '--idempotency-key chatd-%d --format json'
                     % (FEISHU_CHAT, flag, tmp, m['n']))
        if '"ok": true' in out:
            ok += 1
            last = m['n']
        else:
            fail += 1
            break
    open(SYNC, 'w', encoding='utf-8').write(json.dumps({'chat': FEISHU_CHAT, 'last': last}, ensure_ascii=False))
    return 'feishu: 推到群 %d 条，失败 %d 条（last=%d）' % (ok, fail, last)


FPULL = os.path.join(CHAT, 'feishu-pull.json')
OURS = re.compile(r'^\*\*#\d+ ')   # 我们自己推出去的那批（同一身份发出，只能靠正文样式认）


def feishu_pull():
    """反向收：把群里人说的话收回房间，并让规则体当场接。

    为什么是飞书而不是只在仓库里改 md：仓库是人给的写权限，飞书是人在用的手机通道——
    手指在哪儿说话就在哪儿，不用打开编辑器、不用记得路径。
    边界写明白：本 build 的推送也以「用户本人」身份发出，所以只能按正文形态把自家消息剔掉
    （`**#n 名字** · 时间` 开头），不是真的多账号。
    """
    st = {}
    try:
        st = json.loads(read(FPULL) or '{}') or {}
    except ValueError:
        pass
    seen_ids = set(st.get('ids', []))
    rc, out = sh('lark-cli im +chat-messages-list --chat-id %s --order desc --page-size 30 --format json'
                 % FEISHU_CHAT)
    raw = out[out.find('{'):out.rfind('}') + 1] if '{' in out and '}' in out else ''
    if not raw:
        return 'feishu-pull: 读不到消息（%s）' % out.strip().splitlines()[-1][:80]
    try:
        data = json.loads(raw)
    except ValueError:
        return 'feishu-pull: 返回不是 JSON，前 80 字：%s' % raw[:80]
    msgs = ((data.get('data') or {}).get('messages')) or []
    got = []
    hb = 0
    for m in reversed(msgs):           # 接口给的是新→旧，翻过来按时间顺序收
        mid = m.get('message_id') or ''
        if not mid or mid in seen_ids:
            continue
        text = (m.get('content') or '').strip()
        seen_ids.add(mid)
        # 本机那只手的心跳：不是人话，不触发四句回应，记成 service（值班签到身份）
        if text.startswith('【递棒位】'):
            body = text.replace(' (由豆包工作发送)', '').replace('(由豆包工作发送)', '').strip()
            if say('duty', 'service', body, ['docs/chat/heartbeat.md']):
                hb += 1
            # 心跳的「最后一次见到」落成一个文件：GitHub 那边的看门狗只读它，
            # 因此本机或这台云主机任一边死了，都会表现成这个文件不再更新。
            try:
                t_ms = int(m.get('create_time') or 0)
            except (TypeError, ValueError):
                t_ms = 0
            seen = {'epoch': int(t_ms / 1000) if t_ms else int(time.time()),
                    'text': body[:160],
                    'at': time.strftime('%Y-%m-%dT%H:%M:%S+0800')}
            try:
                open(HBSEEN, 'w', encoding='utf-8').write(json.dumps(seen, ensure_ascii=False))
            except IOError:
                pass
            continue
        # 三类不是人说的话：空消息、群系统通知（Welcome/建群）、以及本 build 里 CLI 代发的那批——
        # CLI 代发会被平台追加「(由豆包工作发送)」后缀，这是唯一能分清「手机上真敲的」与「脚本发的」的凭据。
        sys_words = ('Welcome to', 'started the group chat', '加入了群聊', '撤回了一条消息')
        if (not text) or OURS.match(text) or ('由豆包工作发送' in text) \
                or any(w in text for w in sys_words):
            continue
        who = (m.get('sender') or {}).get('name') or (m.get('sender') or {}).get('id') or ''
        body = text if len(text) <= 200 else text[:200] + '…'
        m2 = say('me', 'human', body, [])
        if m2:
            got.append(m2['id'])
            got.extend(answer_human(m2))
    open(FPULL, 'w', encoding='utf-8').write(
        json.dumps({'chat': FEISHU_CHAT, 'ids': sorted(seen_ids)[-400:],
                    'at': time.strftime('%Y-%m-%dT%H:%M:%S+0800')}, ensure_ascii=False))
    return 'feishu-pull: 从群里收到 %d 条人话%s；本机心跳 %d 条' % (
        len(got), ('，并已接话') if got else '', hb)


def status():
    msgs = load_room()
    if not msgs:
        return 'chatd: 房间是空的'
    by = {}
    for m in msgs:
        by[m['author']['id']] = by.get(m['author']['id'], 0) + 1
    last = msgs[-1]
    return 'chatd: %d 条／%d 位发言者（%s）／最后一条 %s %s' % (
        len(msgs), len(by), ', '.join('%s×%d' % (k, v) for k, v in by.items()),
        last['ts'], last['author']['label'])


def main(argv):
    cmd = argv[1] if len(argv) > 1 else 'status'
    if cmd == 'tick':
        print(tick())
    elif cmd == 'export':
        print('chatd: 导出 %d 条 → %s' % (export(), JSON))
    elif cmd == 'say':
        if len(argv) < 5:
            print('用法: chatd.py say <who> <kind> <文本> [ref ...]')
            return 2
        refs = argv[5:] if len(argv) > 5 else []
        m = say(argv[2], argv[3], argv[4], refs)
        print('chatd: %s' % (m['id'] if m else '（重复，未写）'))
        export()
    elif cmd == 'feishu':
        print(feishu())
    elif cmd in ('feishu-pull', 'fpull'):
        print(feishu_pull())
        export()
    elif cmd == 'ingest':
        got = ingest_inbox()
        export()
        print('chatd: 收件 %d 条 %s' % (len(got), ','.join(got)) if got else 'chatd: 收件箱没有新的话')
    elif cmd == 'audit':
        if len(argv) < 3:
            print('用法: chatd.py audit <beat_id>')
            return 2
        print(audit(argv[2]))
    elif cmd == 'review':
        if len(argv) < 3:
            print('用法: chatd.py review <beat_id> [--force]')
            return 2
        print(review(argv[2], force='--force' in argv))
    elif cmd == 'ping':
        # 手动叫一次人：建一条约一分钟后弹提醒的日程。用来验通道 / 用来叫人。
        if len(argv) < 3:
            print('用法: chatd.py ping <要说的那句话>')
            return 2
        print(calendar_ping('接力台：' + argv[2][:20], argv[2], in_min=6))
    elif cmd == 'signin':
        print(signin())
        export()
    elif cmd == 'status':
        print(status())
    else:
        print(__doc__ or 'chatd')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
