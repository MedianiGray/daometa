#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接力台 · 板外看门狗（跨机那一条）

为什么要有它：这台笔记本主板上没有 BMC，本机一卡死／断网／被关机，屋里没人知道；
云主机那边也一样。飞书群里发消息这条路不成立——本 build 的推送全以用户本人身份发出
（`--as bot` 被禁），平台不会给"自己发给自己"做通知，@ 自己也不提醒（实测回读 sender
全是 ou_550edff…）。所以把「还活着」做成仓库里的一个时间戳文件，让 GitHub Actions 在
远端读它：GitHub 账号的通知（邮件／App 推送）不需要企业账号，也不用我们自建服务。

分工：
  本机 hb.js 每 10 分钟往群里报一行 → 云主机 chatd.py feishu-pull 收到就写
  docs/chat/hb-seen.json（epoch + 原文）→ 本脚本比对这个 epoch 与现在的时间。

判据（不是感觉）：
  gap = now - epoch
  gap <= --max-gap-min           → 正常，若之前开着静默单就关闭并说明
  gap >  --max-gap-min           → 开单（或往已有单里补一条），标题带 @MedianiGray 触发通知

用法：
  GH_TOKEN=... python3 tools/relay/watch_hb.py            # 真跑（Actions 里这样跑）
  python3 tools/relay/watch_hb.py --dry-run               # 只判不说，本地验判据

退出码：0 正常／已处理（含"没凭据跳过"），1 判据读不到（文件缺或坏了）
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HBSEEN = os.path.join(ROOT, 'docs', 'chat', 'hb-seen.json')
TITLE_PREFIX = '【接力台】本机静默'
MENTION = '@MedianiGray'


def read_seen():
    with open(HBSEEN, encoding='utf-8') as f:
        d = json.load(f)
    ep = int(d.get('epoch') or 0)
    if not ep:
        raise ValueError('hb-seen.json 里没有 epoch')
    return d, ep


def run(cmd, token):
    env = dict(os.environ)
    if token:
        env['GH_TOKEN'] = token
        env['GITHUB_TOKEN'] = token
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def open_silent_issues(token):
    rc, out = run(['gh', 'issue', 'list', '--state', 'open', '--limit', '20',
                   '--json', 'number,title,updatedAt'], token)
    if rc != 0:
        return None, out
    try:
        rows = json.loads(out)
    except ValueError:
        return None, out
    return [r for r in rows if TITLE_PREFIX in (r.get('title') or '')], ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--max-gap-min', type=int, default=25)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or ''

    try:
        seen, ep = read_seen()
    except (IOError, ValueError) as e:
        print('watch_hb: 读不到心跳时间戳（%s）' % e)
        return 1

    gap = int((time.time() - ep) / 60)
    # 跑在 GitHub 的 runner 上是 UTC，直接 localtime 会印出 07:19 这种"北京下午七点"错位的假时刻；
    # 心跳是人看的，统一按北京时间印，并标出来。
    stamp = time.strftime('%Y-%m-%d %H:%M', time.gmtime(ep + 8 * 3600)) + '（北京）'
    print('watch_hb: 最后一次心跳 %s（%s），距今 %d 分钟，阈值 %d 分钟'
          % (stamp, str(seen.get('text', ''))[:60], gap, args.max_gap_min))

    if gap <= args.max_gap_min:
        if args.dry_run:
            print('watch_hb: 正常（dry-run，不去看有没有开着的单）')
            return 0
        issues, err = open_silent_issues(token)
        if issues is None:
            print('watch_hb: 正常；但列不出单（%s）' % err.strip()[:120])
            return 0
        for it in issues:
            body = ('恢复：最后一次心跳 %s，静默 %d 分钟后重新报到。\n本条由 watch_hb.py 自动关闭。'
                    % (stamp, gap))
            rc, out = run(['gh', 'issue', 'close', str(it['number']), '--comment', body], token)
            print('watch_hb: 已关掉 #%s（%s）' % (it['number'], 'ok' if rc == 0 else out.strip()[:80]))
        if not issues:
            print('watch_hb: 正常，没有开着的静默单')
        return 0

    # 停了：开单或补一条
    body = (
        '**%s**\n\n'
        '最后一次心跳：%s（%d 分钟前）\n'
        '心跳原文：`%s`\n\n'
        '这说明本机（或这台云主机的收集端）已经不出声。可能：关机／断网／巡检进程死了／'
        '收集端停了。屋里没有带外通道（主板无 BMC），所以这条单就是唯一的报警。\n\n'
        '要查什么：\n'
        '1. 本机是否开机、是否联网；\n'
        '2. `C:\\Users\\35342\\Doubao\\beat\\` 里的 `beatd.pid` 是否还在，'
        '`beat.log` / `notify.log` 最后一条是几点；\n'
        '3. 云主机上 `pgrep -af chatd_tick` 是否还有进程。\n\n'
        '恢复后本单会被自动关闭并留下恢复说明（下一轮看门狗跑的时候就关）。\n\n%s\n' % (TITLE_PREFIX, stamp, gap,
                                                          str(seen.get('text', ''))[:200], MENTION)
    )
    if args.dry_run:
        print('watch_hb: 该报警了（dry-run，不建单）。正文预览：\n' + body)
        return 0

    issues, err = open_silent_issues(token)
    if issues is None:
        print('watch_hb: 想报警但列不出单（%s）' % err.strip()[:120])
        return 0
    if issues:
        it = issues[0]
        # 单已经开着就别每 10 分钟再补一条：一条评论就是一次通知，停一小时补一次就够吵人了。
        try:
            upd = time.mktime(time.strptime(it['updatedAt'][:19].replace('T', ' '), '%Y-%m-%d %H:%M:%S'))
            upd -= time.timezone      # Actions 里 updatedAt 是 UTC
        except (KeyError, ValueError):
            upd = 0
        if upd and time.time() - upd < 3600:
            print('watch_hb: 已有单 #%s 开着，一小时内的评论不重复补（免得刷屏）' % it['number'])
            return 0
        rc, out = run(['gh', 'issue', 'comment', str(it['number']), '--body',
                       '仍在静默：%d 分钟（最后心跳 %s）。%s' % (gap, stamp, MENTION)], token)
        print('watch_hb: 已有单 #%s，补了一条（%s）' % (it['number'], 'ok' if rc == 0 else out.strip()[:80]))
        return 0

    rc, out = run(['gh', 'issue', 'create', '--title', '%s %d 分钟（最后心跳 %s）' % (TITLE_PREFIX, gap, stamp),
                   '--body', body], token)
    url = ''
    for line in out.splitlines():
        if line.strip().startswith('http'):
            url = line.strip()
    print('watch_hb: 开了新单（%s）%s' % ('ok' if rc == 0 else 'fail', url or out.strip()[-120:]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
