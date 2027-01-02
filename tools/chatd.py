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
#   chatd.py signin               值班打卡一行（ticker 每轮调一次，断链会留窟窿）
#   chatd.py export               导出 docs/chat/room.json 供页面轮询
#   chatd.py status               打印房间概况
import hashlib
import html
import json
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


def say(who, kind, text, refs=None, mention=None, etype='MESSAGE', dedup_key=None):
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
    return append(msg)


def git_head():
    return sh('git rev-parse --short HEAD')[1].strip() or '?'


def tick():
    """各 agent 各说一句。只报"变了什么"，没变就不说。"""
    said = []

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

    export()

    if not said:
        return 'chatd: 无新消息（状态全同，不刷屏）'
    return 'chatd: 新增 %d 条 %s' % (len(said), ','.join(said))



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


SYNC = os.path.join(CHAT, 'feishu-sync.json')
FEISHU_CHAT = os.environ.get('CHATD_FEISHU_CHAT', 'oc_7c513fff2dcb2e63eea858465b67e6ec')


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
        tmp = '/tmp/chatd_one.md'
        open(tmp, 'w', encoding='utf-8').write(md)
        # 幂等键带上消息序号：同一 n 重复推送时平台侧直接去重，不会再出现「一批发两遍」。
        rc, out = sh('lark-cli im +messages-send --chat-id %s --markdown @%s '
                     '--idempotency-key chatd-%d --format json'
                     % (FEISHU_CHAT, tmp, m['n']))
        if '"ok": true' in out:
            ok += 1
            last = m['n']
        else:
            fail += 1
            break
    open(SYNC, 'w', encoding='utf-8').write(json.dumps({'chat': FEISHU_CHAT, 'last': last}, ensure_ascii=False))
    return 'feishu: 推到群 %d 条，失败 %d 条（last=%d）' % (ok, fail, last)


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
