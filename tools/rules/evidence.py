#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.9.0 · 判据证据链：11 项每项至少一个"打不过"的实测
"""evidence —— 对 check.py 的 11 项逐一注入破坏，断言"该项 FAIL 且没人替它兜底"，再复原。

为什么要有这个：十一项全 PASS 只证明"此刻没发现问题"，不证明"这十一项发现得了问题"。
`docs/243` 里第 11 项前两次被手改镜像绕过、`docs/242` 里 SKIP 被记成 PASS，都是"闸看起来在、其实不拦"。
所以每一项都要有一条当场打不过的证据；没有证据的那项，等于没验过。

用法：
  python3 tools/rules/evidence.py            # 跑全 11 项，出报告
  python3 tools/rules/evidence.py --json out.json
退出码：0 全部 11 项都被抓住；1 有项没抓住（列出哪项）
"""
import argparse, json, os, re, shutil, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
RD = os.path.join(ROOT, 'rules')
LINGDU = os.environ.get('RULES_LINGDU', '/home/user/work/lingdu')
CHECK = os.path.join(ROOT, 'tools', 'rules', 'check.py')
MIRROR = os.path.join(LINGDU, 'RULES_MIRROR.md')
TMP = '/tmp/rules_evidence_bak'


def read(p):
    try:
        return open(p, encoding='utf-8').read()
    except Exception:
        return ''


def write(p, s):
    open(p, 'w', encoding='utf-8').write(s)


def run_check():
    """返回 (行文本, {项名: 状态})"""
    r = subprocess.run([sys.executable, CHECK], capture_output=True, text=True, cwd=ROOT)
    out = r.stdout + r.stderr
    states = {}
    for line in out.splitlines():
        m = re.match(r'\s*(PASS|FAIL|SKIP)\s+(\d+)\s+(\S.*)$', line)
        if m:
            states[m.group(2)] = m.group(1)
    return out, states


class Ctx(object):
    """注入上下文：bak() 必须在改文件之前调用。上一版把备份放在注入之后，等于备份了坏文件，
    七项复原失败、连带一片红——这是"复原也要有证据"的实案。"""
    def __init__(self):
        self.saved = {}

    def bak(self, p):
        if p in self.saved:
            return
        b = p + '.evbak'
        if os.path.isfile(p):
            shutil.copy2(p, b)
            self.saved[p] = b

    def restore(self):
        for p, b in self.saved.items():
            if os.path.isfile(b):
                shutil.copy2(b, p)
                os.remove(b)
        self.saved = {}


def backup(paths):
    os.makedirs(TMP, exist_ok=True)
    for p in paths:
        if os.path.isfile(p):
            shutil.copy2(p, os.path.join(TMP, str(abs(hash(p)))))
    return {p: os.path.join(TMP, str(abs(hash(p)))) for p in paths if os.path.isfile(p)}


def restore(baks):
    for p, b in baks.items():
        if os.path.isfile(b):
            shutil.copy2(b, p)


# 每项一个注入器：返回 (改了哪些文件, 人话说明)
def inj_1(ctx):
    p = os.path.join(RD, 'naming.md')
    ctx.bak(p)
    shutil.move(p, p + '.hidden')
    return [p], '把 rules/naming.md 临时移走（分册少一册）'


def inj_2(ctx):
    p = os.path.join(RD, 'deliver.md')
    ctx.bak(p)
    s = read(p)
    s2 = re.sub(r'RULES v\d+\.\d+\.\d+', 'RULES v1.0.0', s)
    write(p, s2)
    return [p], '把 deliver.md 的版本号改成 v1.0.0（与 INDEX 不一致）'


def inj_3(ctx):
    p = os.path.join(RD, 'INDEX.md')
    ctx.bak(p)
    s = read(p)
    write(p, s.replace('前置匹配', '前置比对'))
    return [p], '把 INDEX 第〇节里的「前置匹配」改掉（四段口径缺一段）'


def inj_4(ctx):
    p = os.path.join(ROOT, 'HANDOFF.md')
    ctx.bak(p)
    s = read(p)
    write(p, s.replace('rules/INDEX.md', 'rules/INDEX-old.md'))
    return [p], '把 HANDOFF.md 的指针指向不存在的 rules/INDEX-old.md'


def inj_5(ctx):
    p = os.path.join(LINGDU, 'AGENTS.md')
    ctx.bak(p)
    s = read(p)
    write(p, s.replace('rules/INDEX.md', 'rules/INDEX-x.md'))
    return [p], '把 lingdu/AGENTS.md 的指针改坏'


def inj_6(ctx):
    p = os.path.join(LINGDU, 'tools', 'q', 'q_post.py')
    ctx.bak(p)
    s = read(p)
    write(p, re.sub(r'RULES v\d+\.\d+\.\d+', 'RULES v0.9.9', s))
    return [p], '把 lingdu/tools/q/q_post.py 的版本号回退到 v0.9.9'


def inj_7(ctx):
    p = os.path.join(RD, 'prefs-snapshot.json')
    ctx.bak(p)
    s = read(p)
    write(p, s.replace('首页即当前规则版本', 'RULES v1.9.0'))
    return [p], '把 snapshot 里钩子全文改回"写版本号"（偏好侧与副本不一致）'


def inj_8(ctx):
    p = os.path.join(RD, 'COVERAGE.md')
    ctx.bak(p)
    s = read(p)
    write(p, re.sub(r'共\s*\*\*(\d+)\s*条\*\*', lambda m: '共 **%d 条**' % (int(m.group(1)) + 1), s, count=1))
    return [p], '把 COVERAGE 声明的偏好条数 21 改成 22（声明 ≠ 实有）'


def inj_9(ctx):
    p = os.path.join(RD, 'CONFLICTS.md')
    ctx.bak(p)
    s = read(p)
    write(p, re.sub(r'\|\s*C-05\s*\|', '| C-6 |', s, count=1))
    return [p], '把冲突账本 C-05 的编号改成 C-6（编号断号）'


def inj_10(ctx):
    p = os.path.join(ROOT, 'tools', 'progress', 'progress.py')
    ctx.bak(p)
    s = read(p)
    write(p, re.sub(r'RULES v\d+\.\d+\.\d+', 'RULES v1.7.0', s))
    return [p], '把 A 级脚本 tools/progress/progress.py 的版本号回退到 v1.7.0'


def inj_11(ctx):
    ctx.bak(MIRROR)
    s = read(MIRROR)
    write(MIRROR, s.replace('- 规则版本：', '- 规则版本：`（手改）`', 1))
    return [MIRROR], '手改 lingdu/RULES_MIRROR.md 的头部（生成物被编辑）'


def inj_12(ctx):
    """第 12 项：把下一步账的 HEAD 换成一个很远的老提交（落后超过上限）。"""
    nxt = os.path.join(ROOT, 'NEXT.md') if 'ROOT' in globals() else os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'NEXT.md')
    if not os.path.isfile(nxt):
        raise RuntimeError('NEXT.md 不存在，第 12 项无从注入')
    ctx.bak(nxt)
    old_sha = subprocess.run(['git', '-C', os.path.dirname(nxt), 'rev-parse', '--short=7', 'HEAD~6'],
                             capture_output=True, text=True).stdout.strip()
    s = read(nxt)
    write(nxt, re.sub(r'head=[0-9a-f]{4,40}', 'head=' + old_sha, s, count=1))
    return [nxt], '把 NEXT.md 头部的 HEAD 换成 6 个提交以前的 %s' % old_sha


INJECTORS = {
    '1': (inj_1, '分册齐', '少了分册要被点名'),
    '2': (inj_2, '分册版本一致', '版本不一致要被点名'),
    '3': (inj_3, '请求路径在', '四段口径缺一段要红'),
    '4': (inj_4, 'HANDOFF 指针', '指针坏掉要红'),
    '5': (inj_5, 'lingdu AGENTS 指针', '跨仓指针坏掉要红'),
    '6': (inj_6, 'q 脚本挂版本', 'q 脚本没挂当前版本要红'),
    '7': (inj_7, '钩子副本', '偏好侧与副本不一致、或钩子写死版本号要红'),
    '8': (inj_8, '覆盖率页', '偏好条数声明不实要红'),
    '9': (inj_9, '冲突账本', '冲突编号断号要红'),
    '10': (inj_10, 'A级脚本', 'A 级脚本没挂当前版本要红'),
    '11': (inj_11, '跨仓镜像', '生成物被手改要红'),
    '12': (inj_12, '下一步账', '下一步账悄悄过期要红'),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='')
    ap.add_argument('--html', default='', help='同时写出可视化页（放 docs/evidence.html 即上 GitHub Pages）')
    ap.add_argument('--runtime-json', default='',
                    help='运行时层结果（runtime_evidence.py --json 的产物）；给了就把两层画进同一页')
    a = ap.parse_args()

    base_out, base = run_check()
    base_fail = [k for k, v in base.items() if v != 'PASS']
    print('基线：%s' % ('%d 项全 PASS' % len(base) if not base_fail else 'FAIL/SKIP: ' + ','.join(base_fail)))

    results = []
    for key in sorted(INJECTORS, key=int):
        inj, name, expect = INJECTORS[key]
        paths, how = ([], '')
        states = {}
        ctx = Ctx()
        try:
            paths, how = inj(ctx)
            out, states = run_check()
            got = states.get(key, 'MISSING')
            ok = (got == 'FAIL')
            # 有没有"替它兜底"：若同一次还有别的项变红，不算兜底，但要记下来
            collateral = [k for k, v in states.items() if k != key and v == 'FAIL' and base.get(k) == 'PASS']
            results.append({
                'id': key, 'name': name, 'inject': how, 'expect': expect,
                'state': got, 'caught': ok, 'collateral': collateral,
                'line': next((l.strip() for l in out.splitlines() if re.match(r'\s*(PASS|FAIL|SKIP)\s+%s\s' % key, l)), ''),
            })
            print('%s %-2s %-22s 注入=%-38s 结果=%s%s'
                  % ('✓' if ok else '✗', key, name, how[:36], got,
                     '' if not collateral else '（连带第 %s 项也红）' % ','.join(collateral)))
        finally:
            ctx.restore()
            hidden = os.path.join(RD, 'naming.md.hidden')
            if os.path.isfile(hidden):
                shutil.move(hidden, os.path.join(RD, 'naming.md'))
            # 复原也要有证据：每项跑完当场核一次，别把脏状态带进下一项
            _o, chk_state = run_check()
            dirty = [k for k, v in chk_state.items() if v != 'PASS']
            if dirty:
                results[-1]['restore_dirty'] = dirty
                print('    ！复原后仍有非 PASS：%s（下一项会带脏跑）' % ','.join(dirty))

    out2, after = run_check()
    clean = all(v == 'PASS' for v in after.values())
    caught = sum(1 for r in results if r['caught'])
    print('\n复原后：%s' % ('%d 项全 PASS' % len(after) if clean else '仍有非 PASS：' +
                            ','.join(k for k, v in after.items() if v != 'PASS')))
    print('证据链：%d/%d 项被判据当场抓住%s'
          % (caught, len(results), '' if caught == len(results) else '（未抓住：%s）'
             % ','.join(r['id'] for r in results if not r['caught'])))

    doc = {
        'rules_version': (re.search(r'RULES v(\d+\.\d+\.\d+)', read(os.path.join(RD, 'INDEX.md'))) or [None, '?'])[1]
        if read(os.path.join(RD, 'INDEX.md')) else '?',
        'baseline_all_pass': not base_fail,
        'items': results,
        'restored_all_pass': clean,
        'caught': caught,
        'total': len(results),
    }
    if a.html:
        import datetime
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from evidence_page import render_html
        when = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
        rt = None
        if a.runtime_json:
            if os.path.isfile(a.runtime_json):
                rt = json.load(open(a.runtime_json, encoding='utf-8'))
            else:
                print('  ! 运行时结果文件不存在，本页只画静态层：%s' % a.runtime_json)
        page = render_html(doc, when, rt)
        dd = os.path.dirname(os.path.abspath(a.html))
        if dd and not os.path.isdir(dd):
            os.makedirs(dd)
        open(a.html, 'w', encoding='utf-8').write(page)
        print('已写页面 %s（%d 字节）' % (a.html, len(page.encode('utf-8'))))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        print('已写 %s' % a.json)
    return 0 if (caught == len(results) and clean) else 1


if __name__ == '__main__':
    sys.exit(main())
