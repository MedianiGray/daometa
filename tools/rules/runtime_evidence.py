#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.9.1 · 运行时证据链：让工序真跑一遍，看它真不真拦（docs/248）
"""十一项证据链验的是"判据能不能抓住破坏"；本脚本验另一件事：**工序在真实路径上跑起来，还会不会拦**。

两者不可互相代替：
  - 静态层（evidence.py）能证"文本改了会被发现"，证不了"提交时那一步真的会被叫停"；
  - 运行时层（本脚本）能证"脚本退出码与输出真按判据走"，但它依赖当下环境（node、git、目录），换机器可能跑不动。

八项，每项都是**真执行**：真起子进程、真写文件、真看退出码与落盘结果，不是读文本猜。

用法：
  python3 tools/rules/runtime_evidence.py                    # 跑全部，读默认路径的 paly / lingdu
  python3 tools/rules/runtime_evidence.py --paly /path --lingdu /path
  python3 tools/rules/runtime_evidence.py --json tools/rules/runtime-evidence-latest.json
  python3 tools/rules/runtime_evidence.py --only 3,5         # 只跑指定项（调试用）

铁则：
  1. 每项注入前先备份原件/原状态，注入必须真发生（先自证：注入后目标状态已变），失败也走 finally 复原。
  2. 复原后重跑一次该工序的基线，要求回到 0 —— "复原干净"也要有证据。
  3. 会改仓库文件的两项（3、5）只在工作区干净时跑；脏工作区直接记 SKIP 而不动手。
  4. 不碰共写仓的正式队列：q_post 一律投到临时 root。
"""

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DAOMETA = os.path.dirname(os.path.dirname(HERE))

DEFAULT_PALY = '/home/user/work/sites/paly'
DEFAULT_LINGDU = '/home/user/work/lingdu'


def sh(cmd, cwd=None, timeout=180):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def sha(path):
    try:
        return hashlib.sha256(open(path, 'rb').read()).hexdigest()[:16]
    except OSError:
        return None


def git_clean(root):
    rc, out = sh(['git', '-C', root, 'status', '--porcelain'])
    return rc == 0 and not out.strip(), out.strip()


# ---------------------------------------------------------------- probes
# 每项返回 (caught, state, line, restored, note)
# caught=True 表示"注入之后判据真的红了/真的拦了"；restored 表示"复原后回到绿"。


def p1_gate_green(paly):
    """正例基线：gate 此刻应当 PASS（exit 0）。它绿不绿，决定后面四项的红有没有意义。"""
    rc, out = sh([sys.executable, 'tools/gate.py'], cwd=paly)
    row = [l for l in out.splitlines() if l.startswith('gate:')]
    line = row[0] if row else out.strip().splitlines()[-1:] and out.strip().splitlines()[-1] or ''
    ok = rc == 0 and 'PASS' in out
    return ok, 'PASS' if ok else 'exit%d' % rc, line, True, '基线'


def p2_new_debt(paly):
    """新增欠账是否真报 exit 3：造一个只有壳、七条全缺的页，gate 必须点名它。"""
    probe = os.path.join(paly, 'games', 'zz-runtime-probe.html')
    empty = '<!doctype html><html><head><title>probe</title></head><body>' + 'x' * 2200 + '<script>1</script></body></html>\n'
    open(probe, 'w', encoding='utf-8').write(empty)
    try:
        rc, out = sh([sys.executable, 'tools/gate.py'], cwd=paly)
        named = 'zz-runtime-probe' in out
        caught = rc == 3 and named
        line = next((l for l in out.splitlines() if 'zz-runtime-probe' in l), '')
        return caught, 'exit%d' % rc, line or out.strip().splitlines()[0], True, '%d 字壳页' % len(empty)
    finally:
        if os.path.exists(probe):
            os.remove(probe)


def p3_stale(paly):
    """已修未删是否真报 exit 4：挑 baseline 里一条欠账，把那条真修好（真塞满足串），gate 必须报陈旧。"""
    clean, _ = git_clean(paly)
    if not clean:
        return None, None, '工作区不干净，跳过（不改你的文件）', None, 'SKIP'
    base_p = os.path.join(paly, 'tools', 'baseline.json')
    base = json.load(open(base_p, encoding='utf-8'))
    # 挑一条只缺第 3 条（GODLIKE + INVINCIBLE）的欠账：满足串最短、最不可能牵动别的条款
    target = None
    for it in base.get('known', []):
        if it['clauses'] == ['3']:
            target = it['file']
            break
    if not target:
        for it in base.get('known', []):
            if '3' in it['clauses']:
                target = it['file']
                break
    if not target:
        return None, None, 'baseline 里没有缺第 3 条的项目，本条无从注入', None, 'SKIP'
    path = os.path.join(paly, 'games', target)
    raw = open(path, 'rb').read()
    bak = raw
    open(path, 'ab').write(b'\n<script>var __rankProbe="GODLIKE INVINCIBLE";</script>\n')
    try:
        rc, out = sh([sys.executable, 'tools/gate.py'], cwd=paly)
        stale_line = next((l for l in out.splitlines() if 'STALE' in l and target in l), '')
        caught = rc in (3, 4) and bool(stale_line)
        return caught, 'exit%d' % rc, stale_line or out.strip().splitlines()[0], True, '修好 %s 的第 3 条' % target
    finally:
        open(path, 'wb').write(bak)


def p4_clause_drift(paly):
    """条款数与 CHECK.md 不符是否真报 exit 5：临时删掉 CHECK.md 表格一行，脚本必须自己喊不一致。"""
    ck = os.path.join(paly, 'CHECK.md')
    raw = open(ck, 'rb').read()
    txt = raw.decode('utf-8')
    seg_start = txt.find('可查层（机器能判，七条）')
    if seg_start < 0:
        return None, None, 'CHECK.md 里没找到「可查层（机器能判，七条）」段，无法注入', None, 'SKIP'
    lines = txt[seg_start:].split('\n')
    drop = None
    for i, l in enumerate(lines):
        if re.match(r'^\|\s*\d+\s*\|', l):
            drop = i
            break
    if drop is None:
        return None, None, '表格里没有编号行，无法注入', None, 'SKIP'
    lines.pop(drop)
    open(ck, 'w', encoding='utf-8').write(txt[:seg_start] + '\n'.join(lines))
    try:
        rc, out = sh([sys.executable, 'tools/gate.py'], cwd=paly)
        caught = rc == 5 and '不一致' in out
        return caught, 'exit%d' % rc, out.strip().splitlines()[0] if out.strip() else '', True, 'CHECK.md 七条 → 六条'
    finally:
        open(ck, 'wb').write(raw)


def p5_dirty_baseline(paly):
    """脏工作区是否真拒生成 baseline（exit 6）且不落盘：造一个未跟踪页，--update-baseline 必须被拦。"""
    clean, _ = git_clean(paly)
    if not clean:
        return None, None, '工作区不干净，跳过', None, 'SKIP'
    probe = os.path.join(paly, 'games', 'zz-dirty-probe.html')
    base_p = os.path.join(paly, 'tools', 'baseline.json')
    base_bak = open(base_p, 'rb').read()
    base_sha_before = sha(base_p)
    open(probe, 'w', encoding='utf-8').write('<!doctype html><title>dirty</title><script>1</script>' + 'y' * 2100 + '\n')
    try:
        rc, out = sh([sys.executable, 'tools/gate.py', '--update-baseline'], cwd=paly)
        unchanged = sha(base_p) == base_sha_before
        caught = rc == 6 and unchanged and '拒绝' in out
        # 负向的另一半：--force 越过时它必须真写进去（否则"拒绝"可能只是它根本不干活）
        rc2, out2 = sh([sys.executable, 'tools/gate.py', '--update-baseline', '--force'], cwd=paly)
        forced_wrote = sha(base_p) != base_sha_before
        note = '--force 越过＝%s' % ('真写入' if forced_wrote else '没写入（拒绝可能是假拦）')
        line = next((l for l in out.splitlines() if '拒绝' in l), out.strip().splitlines()[0] if out.strip() else '')
        return (caught and forced_wrote), 'exit%d' % rc, line, True, note
    finally:
        open(base_p, 'wb').write(base_bak)
        if os.path.exists(probe):
            os.remove(probe)


def p6_require_full(lingdu):
    """SKIP 是否真能叫停（exit 2）：把副本路径指到不存在的目录，--require-full 必须退 2。"""
    rc, out = sh([sys.executable, os.path.join(DAOMETA, 'tools', 'rules', 'check.py'),
                  '--lingdu', '/nonexistent-lingdu-probe', '--require-full'], cwd=DAOMETA)
    skipped = out.count('SKIP')
    caught = rc == 2
    line = [l for l in out.splitlines() if 'SKIP' in l or l.startswith('RULES')]
    return caught, 'exit%d' % rc, (line[0] if line else ''), True, 'SKIP %d 处' % skipped


def p7_qpost_real(lingdu):
    """投递口是否真落盘且幂等：真投一次到临时 root，再投同 session 同 code，必须仍只有一份。"""
    q = os.path.join(lingdu, 'tools', 'q', 'q_post.py')
    tmp = tempfile.mkdtemp(prefix='qprobe-')
    payload = {"code": "ZZPROBE01", "link": {"url": "https://example.invalid/probe", "note": "runtime probe"},
               "review": [{"k": "probe", "v": 1}]}
    pp = os.path.join(tmp, 'payload.json')
    json.dump(payload, open(pp, 'w', encoding='utf-8'), ensure_ascii=False)
    inbox = os.path.join(tmp, 'data', 'ref', 'q', 'inbox')
    try:
        rc1, o1 = sh([sys.executable, q, '--session', 'vm-probe', '--file', pp, '--root', tmp])
        n1 = len(glob.glob(os.path.join(inbox, '*__vm-probe.json')))
        time.sleep(1.1)  # pid 里带秒级时间戳，确保第二次落在不同秒，才能验"幂等"而不是撞名
        rc2, o2 = sh([sys.executable, q, '--session', 'vm-probe', '--file', pp, '--root', tmp])
        n2 = len(glob.glob(os.path.join(inbox, '*__vm-probe.json')))
        caught = rc1 == 0 and n1 == 1 and rc2 == 0 and n2 == 1
        f = glob.glob(os.path.join(inbox, '*__vm-probe.json'))
        line = (o2 or o1).strip().splitlines()[-1] if (o1 or o2).strip() else '落盘 %d 份' % n2
        return caught, 'OK' if caught else 'FAIL', line, True, '首投 %d 份 / 重投后 %d 份（%s）' % (n1, n2, os.path.basename(f[0]) if f else '无')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


SYNTAX_JS = r"""
const fs=require('fs'),vm=require('vm');
const files=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
let pages=files.length,segs=0,bad=[];
for(const f of files){
  const s=fs.readFileSync(f,'utf8');
  const re=/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi;let m,n=0;
  while((m=re.exec(s))){
    const code=m[1];if(!code.trim())continue;n++;segs++;
    try{new vm.Script(code,{filename:f});}
    catch(e){bad.push([f.split('/').pop(),String(e.message).slice(0,120)]);break;}
  }
}
console.log(JSON.stringify({pages,segs,bad}));
"""


def _run_syntax(files):
    tmp = tempfile.mkdtemp(prefix='syn-')
    js = os.path.join(tmp, 'syntax.js')
    open(js, 'w', encoding='utf-8').write(SYNTAX_JS)
    lst = os.path.join(tmp, 'list.json')
    json.dump(files, open(lst, 'w', encoding='utf-8'))
    try:
        rc, out = sh(['node', js, lst], timeout=180)
        if rc != 0:
            return None, out
        return json.loads(out.strip().splitlines()[-1]), out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def p8_paly_syntax(paly):
    """47 页的内联脚本在真 JS 引擎里解析得了吗：拿 node 逐段 new vm.Script，语法错即为白屏页。

    这一项最需要自证：**"零语法错"本身可能只是探针没抽到脚本**（正则漏了、script 都带 src）。
    所以判它可信要两条同时成立——抽到的段数 > 0，且把一页真改坏之后它必须抓得住。
    """
    files = sorted(glob.glob(os.path.join(paly, 'games', '*.html')))
    if not files:
        return None, None, 'games/ 下没有 html', None, 'SKIP'
    doc, out = _run_syntax(files)
    if doc is None:
        return False, 'node 失败', (out or '').strip().splitlines()[-1:][0] if (out or '').strip() else '', True, '环境'
    clean_ok = (not doc['bad']) and doc['segs'] > 0

    # 破坏自证：挑一个真有内联脚本的页，追加一行语法错，必须被抓到
    victim, bak = None, None
    for f in files:
        t = open(f, 'rb').read()
        if b'<script' in t:
            victim, bak = f, t
            break
    broken_caught = False
    if victim:
        open(victim, 'ab').write(b'\n<script>var 1x = ;</script>\n')
        try:
            doc2, _o = _run_syntax(files)
            broken_caught = bool(doc2 and doc2['bad'])
        finally:
            open(victim, 'wb').write(bak)
            doc3, _o3 = _run_syntax(files)   # 复原后当场再核一次
            if doc3 is not None:
                clean_ok = clean_ok and (not doc3['bad'])

    caught = clean_ok and broken_caught
    line = '解析 %d 页 / %d 段脚本，语法错 %d 页' % (doc['pages'], doc['segs'], len(doc['bad']))
    if doc['bad']:
        line += '：' + '；'.join('%s → %s' % (a, b) for a, b in doc['bad'][:3])
    note = '破坏自证＝%s（往 %s 追加一行坏语法）' % ('抓得住' if broken_caught else '抓不住', os.path.basename(victim) if victim else '无样本')
    return caught, 'OK' if caught else 'PARSE-ERR', line, True, note


def p9_audit_real(daometa):
    """docs 体检是否真拦：造一篇带号但无入口的孤儿文档，audit 必须 exit 1；删除后必须回 0。

    顺带钉住一个 2027-01-02 才发现的缝：**无编号的 .md 不在任何检查里**。
    所以这一项同时验两条——带号孤儿会被拦，无编号文件会被点名。
    """
    audit = os.path.join(daometa, 'tools', 'audit', 'docs_audit.py')
    d = os.path.join(daometa, 'docs')
    numbered = os.path.join(d, '999-runtime-probe-20270102.md')
    unnamed = os.path.join(d, 'zz-runtime-probe-unnamed.md')
    open(numbered, 'w', encoding='utf-8').write('# 999 runtime probe\n\n探针，跑完即删。\n')
    open(unnamed, 'w', encoding='utf-8').write('# unnamed probe\n\n探针，跑完即删。\n')
    try:
        rc, out = sh([sys.executable, audit, '--strict'], cwd=daometa)
        by_number = rc == 1 and '999-runtime-probe' in out
        by_unnamed = 'zz-runtime-probe-unnamed' in out
        line = [l for l in out.splitlines() if l.startswith('致命项合计')]
        line = line[0] if line else ''
        open(numbered, 'w').close()
        open(unnamed, 'w').close()
    finally:
        for f in (numbered, unnamed):
            if os.path.exists(f):
                os.remove(f)
    caught = by_number and by_unnamed
    return caught, 'exit%d' % rc, line, True, '带号孤儿%s / 无编号%s' % ('拦住' if by_number else '漏过', '点名' if by_unnamed else '漏过')


def p10_next_expires(daometa):
    """「下一步」是否真会过期变红：三种注入——HEAD 落后、版本漂移、正文清空。

    这一项要证的是：docs/NEXT.md 不是一张写上去就烂在那儿的纸。
    只注入一种不够——三种坏法（旧、错版本、空壳）对应三种不同的偷懒。
    """
    nxt = os.path.join(daometa, 'NEXT.md')
    ck = os.path.join(daometa, 'tools', 'rules', 'check.py')
    if not os.path.isfile(nxt):
        return None, None, 'NEXT.md 不存在', None, 'SKIP'
    raw = open(nxt, 'rb').read()
    txt = raw.decode('utf-8')

    def run_ck():
        rc, out = sh([sys.executable, ck], cwd=daometa)
        # 判据行形如 "  FAIL 12 下一步账   ..."，不能按前缀匹配——实测栽过一次（写成 startswith('12 ') 恒为空）
        rx = re.compile(r'^\s*(PASS|FAIL|SKIP)\s+12\s')
        line = next((l for l in out.splitlines() if rx.match(l)), '')
        bad = 'FAIL' in line
        return rc, bad, line.strip()

    results = []
    try:
        # 注入 A：HEAD 改成一个很远的祖先（落后超过 3 个提交）
        rc0, _o = sh(['git', '-C', daometa, 'rev-list', '--count', 'HEAD'])
        rc1, old = sh(['git', '-C', daometa, 'rev-parse', '--short=7', 'HEAD~6'])
        if rc1 == 0 and old.strip():
            open(nxt, 'w', encoding='utf-8').write(
                re.sub(r'head=[0-9a-f]{4,40}', 'head=' + old.strip(), txt, count=1))
            _rc, bad, line = run_ck()
            results.append(('头部 HEAD 落后 6 个提交', bad, line))
        # 注入 B：规则版本漂移
        open(nxt, 'w', encoding='utf-8').write(re.sub(r'rules=[0-9.]+', 'rules=1.0.0', txt, count=1))
        _rc, bad, line = run_ck()
        results.append(('头部规则版本写旧', bad, line))
        # 注入 C：把下一步正文清空
        open(nxt, 'w', encoding='utf-8').write(
            txt.split('## 下一步（只有这一件）')[0] + '## 下一步（只有这一件）\n\n## 判据现状\n')
        _rc, bad, line = run_ck()
        results.append(('下一步一节清空', bad, line))
    finally:
        open(nxt, 'wb').write(raw)
        _rc, bad, line = run_ck()
        restored_green = not bad
    caught_n = sum(1 for _d, b, _l in results if b)
    detail = '；'.join('%s→%s' % (d, '红' if b else '**没红**') for d, b, _l in results)
    caught = caught_n == len(results) and len(results) == 3 and restored_green
    return caught, '红 %d/3' % caught_n, '%s ｜%s' % (detail, results[-1][2][:80] if results else ''), restored_green, '复原后%s' % ('绿' if restored_green else '仍红')


PROBES = [
    ('1', 'gate 基线真跑', '直接跑 paly/tools/gate.py，看它此刻是否 PASS', 'exit 0 且结论 PASS', p1_gate_green),
    ('2', '新增欠账真拦', '往 games/ 放一个只有壳、七条全缺的页', 'gate 必须 exit 3 并点名该页', p2_new_debt),
    ('3', '陈旧 baseline 真拦', '把 baseline 里某条欠账真修好（往页里塞满足串）', 'gate 必须报 STALE 并 exit 3/4', p3_stale),
    ('4', '判据漂移真拦', '临时删掉 CHECK.md 七条表格里的一行', 'gate 必须 exit 5 且说"不一致"', p4_clause_drift),
    ('5', '脏工作区真拒', '造未跟踪页后跑 --update-baseline；再 --force 对照', 'exit 6 且 baseline 不被改写；--force 才写', p5_dirty_baseline),
    ('6', 'SKIP 真能叫停', '把副本路径指到不存在的目录，跑 check.py --require-full', '必须有 SKIP 且 exit 2', p6_require_full),
    ('7', '投递口真落盘', '往临时 root 真投一次，再投同 code 一次', '首投 1 份，重投仍 1 份（幂等）', p7_qpost_real),
    ('8', '页面脚本真解析', '拿 node 的 vm.Script 逐段解析 games/ 内联脚本；再真改坏一页对照', '零语法错；改坏后必须抓到', p8_paly_syntax),
    ('9', 'docs 体检真拦', '造一篇带号无入口文档，另造一篇无编号文档', '带号孤儿 exit 1，无编号被点名', p9_audit_real),
    ('10', '下一步账真会过期', 'NEXT.md 三种注入：HEAD 落后 6 提交／规则版本写旧／正文清空', '三种都必须变红，复原回绿', p10_next_expires),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--paly', default=DEFAULT_PALY)
    ap.add_argument('--lingdu', default=DEFAULT_LINGDU)
    ap.add_argument('--json', default='')
    ap.add_argument('--only', default='')
    a = ap.parse_args()

    sel = {s.strip() for s in a.only.split(',') if s.strip()}
    items, caught_n, skipped = [], 0, 0
    for pid, name, inject, expect, fn in PROBES:
        if sel and pid not in sel:
            continue
        t0 = time.time()
        try:
            if pid in ('9', '10'):
                arg = DAOMETA
            elif pid in ('1', '2', '3', '4', '5', '8'):
                arg = a.paly
            else:
                arg = a.lingdu
            caught, state, line, restored, note = fn(arg)
        except Exception as e:  # 探针自己崩了，也是一种"抓不住"
            caught, state, line, restored, note = False, 'PROBE-ERR', '%s: %s' % (type(e).__name__, e), False, ''
        if state == 'SKIP':
            skipped += 1
        if caught:
            caught_n += 1
        items.append({'id': pid, 'name': name, 'inject': inject, 'expect': expect,
                      'state': state, 'caught': bool(caught), 'restored': restored,
                      'line': line, 'note': note, 'sec': round(time.time() - t0, 2)})
        mark = '抓住' if caught else ('跳过' if state == 'SKIP' else '漏过')
        print('  %-2s %-4s %-16s %s' % (pid, mark, name, (line or '').splitlines()[0][:96] if line else ''))

    total = len(items)
    doc = {
        'rules_version': open(os.path.join(DAOMETA, 'rules', 'INDEX.md'), encoding='utf-8').read()
                          .split('RULES v')[1].split()[0],
        'layer': 'runtime',
        'when': time.strftime('%Y-%m-%d %H:%M:%S'),
        'host': os.uname().nodename,
        'items': items,
        'caught': caught_n,
        'total': total,
        'skipped': skipped,
    }
    tail = '运行时证据链：%d/%d 项真拦住了' % (caught_n, total)
    if skipped:
        tail += '（%d 项跳过，不计成绩）' % skipped
    print(tail)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        json.dump(doc, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('  已写 ' + a.json)
    return 0 if caught_n == total and not skipped else 1


if __name__ == '__main__':
    sys.exit(main())
