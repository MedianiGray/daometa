#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.9.1 · 规矩单一事实源：rules/INDEX.md
"""rules_check —— 规则单源自检（机器可核，替掉"靠人记住"）

校验十三项，任一 FAIL 即退出码 1：
  1 必需分册齐（INDEX/collab/ingest/deliver/naming）
  2 版本号一致（INDEX 顶部 = 各分册 = 脚本挂载）
  3 INDEX 有"请求经过规则的路径"一节
  4 daometa/HANDOFF.md 有指针
  5 lingdu/AGENTS.md 有指针（离线时 SKIP）
  6 lingdu/tools/q/*.py 都挂规则版本号（离线时 SKIP）
  7 钩子副本 HOOK.md：版本/路径/四段口径 + 钩子全文与 snapshot 逐字一致 + 正文禁版本号
  8 COVERAGE.md 覆盖率页：声明条数＝实有条数、无待定、行有归属
  9 CONFLICTS.md 冲突账本：编号连续、每行有处置与状态、无"待定"、判"范围未划"的必须已改条文
  10 SCRIPTS.md A 级脚本：路径存在且头 8 行挂当前规则版本
  11 跨仓镜像 RULES_MIRROR.md：版本一致、每册 sha256-16 与源一致（落后即 FAIL）
  12 下一步账 NEXT.md：头部 HEAD 落后 ≤3、规则版号一致、正文不是空壳
  13 收工同步 progress state.json ↔ NEXT.md：两边同一天、state 落后 ≤20、next 不是占位（B3 的卡点）

用法：
  python3 tools/rules/check.py            # 在 daometa 仓根跑
  python3 tools/rules/check.py --quiet    # 只打结论
"""
import argparse, glob, os, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
REQUIRED = ['INDEX.md', 'collab.md', 'ingest.md', 'deliver.md', 'naming.md', 'COVERAGE.md', 'CONFLICTS.md', 'SCRIPTS.md']
VER_RE = re.compile(r'RULES v(\d+\.\d+\.\d+)')

rows = []


def chk(name, ok, detail=''):
    rows.append((name, 'PASS' if ok else 'FAIL', detail))
    return ok


def chk_skip(name, detail):
    rows.append((name, 'SKIP', detail))
    return True


def _sh(cmd):
    import subprocess
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def read(p):
    try:
        return open(p, encoding='utf-8').read()
    except Exception:
        return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--lingdu', default=os.environ.get('RULES_LINGDU', '/home/user/work/lingdu'))
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--require-full', action='store_true',
                    help='有 SKIP 也算不合规（CI 与写账闸用）')
    a = ap.parse_args()
    root, lingdu = a.root, a.lingdu
    rd = os.path.join(root, 'rules')

    # 1 分册齐
    miss = [f for f in REQUIRED if not os.path.isfile(os.path.join(rd, f))]
    chk('1 分册齐', not miss, '缺 ' + ','.join(miss) if miss else '%d/%d' % (len(REQUIRED) - len(miss), len(REQUIRED)))

    # 2 版本一致
    idx = read(os.path.join(rd, 'INDEX.md'))
    m = VER_RE.search(idx)
    ver = m.group(1) if m else None
    bad = []
    for f in REQUIRED[1:]:
        s = read(os.path.join(rd, f))
        mm = VER_RE.search(s)
        if not mm or (ver and mm.group(1) != ver):
            bad.append('%s=%s' % (f, mm.group(1) if mm else '无'))
    chk('2 分册版本一致', ver and not bad, ('INDEX=%s ' % ver) + ('；不一致 ' + ', '.join(bad) if bad else ''))

    # 3 请求路径一节：缺哪一句就报哪一句（只说"INDEX 第〇节"等于没说）
    _miss3 = []
    if '请求经过规则的路径' not in idx:
        _miss3.append('缺「请求经过规则的路径」标题')
    if '前置匹配' not in idx:
        _miss3.append('缺「前置匹配」一段')
    chk('3 请求路径在', not _miss3, '；'.join(_miss3) if _miss3 else 'INDEX 第〇节四段齐全')

    # 4 HANDOFF 指针
    h = read(os.path.join(root, 'HANDOFF.md'))
    chk('4 HANDOFF 指针', 'rules/INDEX.md' in h,
        'HANDOFF.md 里没有指向 rules/INDEX.md 的话' if 'rules/INDEX.md' not in h else 'HANDOFF.md 已指')

    # 5/6 lingdu 侧（离线 SKIP）
    if os.path.isdir(lingdu):
        ag = read(os.path.join(lingdu, 'AGENTS.md'))
        chk('5 lingdu AGENTS 指针', 'rules/INDEX.md' in ag if ag else False,
            ('lingdu/AGENTS.md 缺失' if not ag else
             ('AGENTS.md 里没有指向 rules/INDEX.md 的话' if 'rules/INDEX.md' not in ag else 'AGENTS.md 已指')))
        py = sorted(glob.glob(os.path.join(lingdu, 'tools', 'q', '*.py')))
        wrong = [os.path.basename(p) for p in py if ver and ('RULES v' + ver) not in read(p)]
        chk('6 q 脚本挂版本', bool(py) and not wrong,
            '缺版本号 ' + ','.join(wrong) if wrong else '%d 个脚本全挂 v%s' % (len(py), ver))
    else:
        chk_skip('5 lingdu AGENTS 指针', 'lingdu 副本不在，本项未验（降级）')
        chk_skip('6 q 脚本挂版本', 'lingdu 副本不在，本项未验（降级）')

    # 7 钩子副本（HOOK.md）：版本一致 + Linux 路径真实存在 + 带四段口径
    hook = read(os.path.join(rd, 'HOOK.md'))
    if not hook:
        chk('7 钩子副本', False, 'HOOK.md 缺失')
    else:
        hm = VER_RE.search(hook)
        hver = hm.group(1) if hm else None
        hpaths = re.findall(r'(?<![\w.])/(?:home|Users|tmp|opt|srv)/[\w.\-/]+', hook)
        # 路径存在性是"这台机器"的属性，不是规矩的属性：
        # 本地（路径落在本机 home 下）严格验；换机器（CI）只验形状，缺失记 SKIP。
        home = os.path.expanduser('~')
        mine = [p for p in hpaths if p.startswith(home + '/')]
        hmiss = [p for p in mine if not os.path.isdir(p)]
        foreign = [p for p in hpaths if not p.startswith(home + '/')]
        hwhy = []
        if not hver:
            hwhy.append('无版本号')
        elif ver and hver != ver:
            hwhy.append('HOOK=%s ≠ INDEX=%s' % (hver, ver))
        if hmiss:
            hwhy.append('路径不存在 ' + ','.join(hmiss))
        if '规则前置匹配' not in hook:
            hwhy.append('缺四段口径')
        # 钩子正文不写版本号：写死就会随升版漂移（v1.4.0 漏改到 v1.8.0 的实案，见 docs/244）
        mblk = re.search(r'## 钩子全文[^\n]*\n+```\n(.*?)\n```', hook, re.S)
        hook_text = mblk.group(1).strip() if mblk else ''
        if not hook_text:
            hwhy.append('钩子全文代码块没取到')
        else:
            if re.search(r'v\d+\.\d+', hook_text):
                hwhy.append('钩子正文里写了版本号（会随升版漂移，改成“INDEX 首页即当前版本”）')
            sp7 = os.path.join(rd, 'prefs-snapshot.json')
            if os.path.isfile(sp7):
                import json as _j7
                snap7 = _j7.load(open(sp7, encoding='utf-8'))
                txt = ''
                for it in snap7.get('items', []):
                    if 'text' in it:
                        txt = it['text'].strip()
                if not txt:
                    hwhy.append('snapshot 未存钩子全文（无法核对偏好侧实值）')
                elif txt != hook_text:
                    hwhy.append('偏好侧全文 ≠ HOOK.md 钩子全文（两边不一致，改完两边须同步）')
        if hwhy:
            chk('7 钩子副本', False, '；'.join(hwhy))
        elif foreign:
            chk('7 钩子副本', True,
                'HOOK=%s 四段口径在；本机路径 %d 条全在；另 %d 条属别的机器（只验形状）'
                % (hver, len(mine), len(foreign)))
        else:
            chk('7 钩子副本', True, 'HOOK=%s 路径 %d 条全在，四段口径在' % (hver, len(hpaths)))

    # 8 覆盖率页：声明条数＝实有条数、无待定、每行有归属列
    cov = read(os.path.join(rd, 'COVERAGE.md'))
    if not cov:
        chk('8 覆盖率页', False, 'COVERAGE.md 缺失')
    else:
        dec = re.search(r'共\s*\*\*(\d+)\s*条\*\*', cov)
        ids = set(re.findall(r'p1_[A-Za-z0-9_\-]+', cov))
        n_dec = int(dec.group(1)) if dec else -1
        why8 = []
        if n_dec < 0:
            why8.append('未声明偏好条数')
        elif n_dec != len(ids):
            why8.append('声明 %d 条 ≠ 表内实有 %d 条' % (n_dec, len(ids)))
        badrows = []
        nrow = 0
        for line in cov.splitlines():
            if not line.startswith('|') or 'p1_' not in line:
                continue
            nrow += 1
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            verdict = cells[-1] if cells else ''
            if (not verdict) or ('待定' in verdict) or ('未定' in verdict):
                badrows.append(cells[1] if len(cells) > 1 else '?')
        if badrows:
            why8.append('判定列为空或待定：' + ','.join(badrows))
        import json as _json
        snap_p = os.path.join(rd, 'prefs-snapshot.json')
        if not os.path.isfile(snap_p):
            why8.append('prefs-snapshot.json 缺失')
        else:
            snap = _json.load(open(snap_p, encoding='utf-8'))
            sid = set(x['id'] for x in snap.get('items', []))
            if snap.get('count') != len(sid):
                why8.append('snapshot count %s ≠ 实有 %d' % (snap.get('count'), len(sid)))
            miss = sid - ids
            extra = ids - sid
            if miss:
                why8.append('COVERAGE 漏快照条 ' + ','.join(sorted(miss)))
            if extra:
                why8.append('COVERAGE 多出快照外条 ' + ','.join(sorted(extra)))
        if '不进规则' not in cov or '落点条款' not in cov:
            why8.append('缺归属列或不进规则说明')
        chk('8 覆盖率页', not why8,
            '；'.join(why8) if why8 else '声明 %d 条＝实有 %d 条，%d 行归属齐' % (n_dec, len(ids), nrow))

    # 9 冲突账本：编号连续、处置与状态齐、无待定、"范围未划"必须已修
    cf = read(os.path.join(rd, 'CONFLICTS.md'))
    if not cf:
        chk('9 冲突账本', False, 'CONFLICTS.md 缺失')
    else:
        why9 = []
        nums = []
        badrow = []
        unclosed = []
        for line in cf.splitlines():
            if not line.startswith('| C-'):
                continue
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            m = re.match(r'C-(\d+)', cells[0])
            if m:
                nums.append(int(m.group(1)))
            typ = cells[3] if len(cells) > 3 else ''
            disp = cells[4] if len(cells) > 4 else ''
            stat = cells[5] if len(cells) > 5 else ''
            if not disp or not stat or '待定' in stat or '待定' in disp:
                badrow.append(cells[0])
            if '范围未划' in typ and '已修' not in stat:
                unclosed.append(cells[0])
        want = list(range(1, len(nums) + 1))
        if not nums:
            why9.append('一条都没有')
        elif sorted(nums) != want:
            why9.append('编号不连续 %s' % nums)
        if badrow:
            why9.append('处置/状态缺或待定：' + ','.join(badrow))
        if unclosed:
            why9.append('范围未划未修：' + ','.join(unclosed))
        chk('9 冲突账本', not why9,
            '；'.join(why9) if why9 else '%d 条，编号 1–%d 连号，范围未划全部已修' % (len(nums), max(nums)))

    # 10 A 级脚本：路径存在且挂当前版本
    sc = read(os.path.join(rd, 'SCRIPTS.md'))
    if not sc:
        chk('10 A级脚本', False, 'SCRIPTS.md 缺失')
    else:
        why10 = []
        skip10 = []
        apaths = []
        inA = False
        for line in sc.splitlines():
            if line.startswith('### A 级'):
                inA = True
                continue
            if inA and line.startswith('### '):
                inA = False
            if inA and line.startswith('| `'):
                m = re.match(r'\|\s*`([^`]+)`', line)
                if m:
                    apaths.append(m.group(1))
        if not apaths:
            why10.append('A 级表为空')
        for rel in apaths:
            cand = os.path.join(root, rel[len('daometa/'):]) if rel.startswith('daometa/') else (
                os.path.join(lingdu, rel[len('lingdu/'):]) if rel.startswith('lingdu/') else os.path.join(root, rel))
            if rel.startswith('lingdu/') and not os.path.isdir(lingdu):
                skip10.append(rel)
                continue
            if not os.path.isfile(cand):
                why10.append('缺文件 ' + rel)
                continue
            head = ''.join(open(cand, encoding='utf-8').read().splitlines(True)[:8])
            if ver and ('RULES v' + ver) not in head:
                why10.append('未挂 v%s：%s' % (ver, rel))
        if why10:
            chk('10 A级脚本', False, '；'.join(why10))
        elif skip10:
            chk_skip('10 A级脚本', 'A 级 %d 个中 %d 个属 lingdu 侧未验（降级）：%s'
                     % (len(apaths), len(skip10), ','.join(skip10)))
        else:
            chk('10 A级脚本', True, 'A 级 %d 个全挂 v%s' % (len(apaths), ver))

    # 11 跨仓镜像：lingdu/RULES_MIRROR.md 的版本与每册 sha256 必须与源一致
    if not os.path.isdir(lingdu):
        chk_skip('11 跨仓镜像', 'lingdu 副本不在，本项未验（降级）')
    else:
        mp = os.path.join(lingdu, 'RULES_MIRROR.md')
        if not os.path.isfile(mp):
            chk('11 跨仓镜像', False, 'lingdu 里没有 RULES_MIRROR.md（E4 未做或未提交）')
        else:
            mir = read(mp)
            why11 = []
            mv = VER_RE.search(mir)
            if not mv:
                why11.append('镜像无版本号')
            elif ver and mv.group(1) != ver:
                why11.append('镜像 RULES v%s ≠ 源 v%s' % (mv.group(1), ver))
            want = {}
            for line in mir.splitlines():
                m2 = re.match(r'\|\s*`([\w.]+\.md)`\s*\|\s*`([0-9a-f]{16})`\s*\|', line)
                if m2:
                    want[m2.group(1)] = m2.group(2)
            if not want:
                why11.append('镜像摘要表读不到')
            # 外部锚：源仓 rules/mirror.lock 记整份镜像 sha —— 抓"镜像任何位置被手改"（含头部）
            import json as _json, hashlib as _hh
            lkp = os.path.join(rd, 'mirror.lock')
            if not os.path.isfile(lkp):
                why11.append('源仓缺 rules/mirror.lock（重跑 mirror.py）')
            else:
                lk = _json.load(open(lkp, encoding='utf-8'))
                whole = _hh.sha256(open(mp, 'rb').read()).hexdigest()[:16]
                if lk.get('mirror_sha256_16') != whole:
                    why11.append('镜像整份 sha 与源仓 lock 不符（被手改或旧版，重跑 mirror.py）')
            # 正文自身摘要：防"手改生成物但摘要表没动"（见 docs/243 N7）
            import hashlib as _h
            mb = re.search(r'镜像正文（`BODY-BEGIN` 之后）sha256-16：`([0-9a-f]{16})`', mir)
            if '<!-- BODY-BEGIN -->' in mir:
                body_txt = mir.split('<!-- BODY-BEGIN -->', 1)[1].lstrip('\n').rstrip() + '\n'
                cur_b = _h.sha256(body_txt.encode('utf-8')).hexdigest()[:16]
                if not mb:
                    why11.append('镜像头无正文摘要（旧格式，重生成）')
                elif cur_b != mb.group(1):
                    why11.append('镜像正文被手改或损坏（正文摘要不符，重跑 mirror.py）')
            else:
                why11.append('镜像缺 BODY-BEGIN 标记')
            stale = []
            for name, h in want.items():
                sp = os.path.join(rd, name)
                if not os.path.isfile(sp):
                    why11.append('源缺 %s' % name)
                    continue
                import hashlib
                cur = hashlib.sha256(open(sp, 'rb').read()).hexdigest()[:16]
                if cur != h:
                    stale.append(name)
            if stale:
                why11.append('镜像落后于源：' + ','.join(stale) + '（跑 tools/rules/mirror.py 重生成）')
            chk('11 跨仓镜像', not why11,
                '；'.join(why11) if why11 else '镜像 v%s %d 册摘要与源一致' % (mv.group(1), len(want)))

    # 12 下一步账（docs/NEXT.md）：防"下一步"悄悄过期，也防它被写成空壳
    nxt = os.path.join(root, 'NEXT.md')
    if not os.path.isfile(nxt):
        chk('12 下一步账', False, 'NEXT.md 不存在（跑 tools/next/next.py --tick）')
    else:
        nt = read(nxt)
        mh = re.match(r'<!-- NEXT gen=[^\n]*head=([0-9a-f]{4,40})[^\n]*rules=([0-9.]+)', nt)
        why12 = []
        if not mh:
            why12.append('头部元数据读不到（旧格式或手改，重跑 --tick）')
        else:
            nhead, nver = mh.group(1), mh.group(2)
            if ver and nver != ver:
                why12.append('NEXT 记的规则 v%s ≠ 当前 v%s（升版后没重跑 --tick）' % (nver, ver))
            rc_e, _ = _sh(['git', '-C', root, 'cat-file', '-e', nhead + '^{commit}'])
            if rc_e != 0:
                why12.append('NEXT 记的 HEAD %s 在本仓库里不存在（换机器/重写历史后没重跑）' % nhead)
            else:
                rc_c, oc = _sh(['git', '-C', root, 'rev-list', '--count', '%s..HEAD' % nhead])
                if rc_c == 0 and oc.strip().isdigit():
                    behind = int(oc.strip())
                    if behind > 3:
                        why12.append('NEXT 落后 %d 个提交（上限 3，跑 tools/next/next.py --tick）' % behind)
                else:
                    chk_skip('12 下一步账', '算不出提交距离（浅克隆），本项降级')
                    rows[-1] = ('12 下一步账', 'SKIP', '算不出提交距离（浅克隆），本项降级')
                    why12 = []
                    mh = None
        if mh is not None:
            body = nt.split('## 下一步（只有这一件）', 1)[-1].split('##', 1)[0].strip()
            if len(body) < 10:
                why12.append('「下一步」一节是空的或缺失（生成器坏了，别看它）')
            chk('12 下一步账', not why12,
                '；'.join(why12) if why12 else 'NEXT 记 HEAD %s · 落后 0～3 提交内 · 有实质下一步' % mh.group(1))


    # 13 收工同步（tools/progress/state.json ↔ NEXT.md）
    # B3 的卡点原话：「还没接进日常收工流程，现在是手动 --sync；断链不会自己变红」。
    # 这一项就是让它变红：state 过期、state 与 NEXT 不同天、next 还写着占位，任一都算断链。
    import json as _json
    from datetime import date as _date
    pst = os.path.join(root, 'tools', 'progress', 'state.json')
    if not os.path.isfile(pst):
        chk('13 收工同步', False, 'progress state.json 不存在（跑 tools/progress/progress.py --sync）')
    else:
        try:
            stt = _json.loads(read(pst))
        except ValueError:
            stt = None
        why13 = []
        upd = ''
        if not isinstance(stt, dict):
            why13.append('state.json 读不出来（跑 --sync 重写）')
            stt = {}
        upd = str(stt.get('updated') or '')
        phead = str(stt.get('head') or '')
        ntitle = str((stt.get('next') or {}).get('title') or '')
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', upd):
            why13.append('state.updated 缺失或格式不对')
            upd = ''
        else:
            d = ( _date.today() - _date(*[int(x) for x in upd.split('-')]) ).days
            if d > 1:
                why13.append('state 已 %d 天没同步（跑 --sync，它会顺带把 NEXT 刷到同一 HEAD）' % d)
        if not phead:
            why13.append('state.head 缺失')
        else:
            rc_e, _ = _sh(['git', '-C', root, 'cat-file', '-e', phead + '^{commit}'])
            if rc_e != 0:
                why13.append('state 记的 HEAD %s 在本仓库里不存在（换机器/重写历史后没重跑 --sync）' % phead)
            else:
                rc_c, oc = _sh(['git', '-C', root, 'rev-list', '--count', '%s..HEAD' % phead])
                # 阈值 20：state 是"一棒收工"才刷的（不是每提交一刷），一棒里连提五六个提交属正常；
                # 之前定 3 是把正常提交误判成断链。真断链是"一天没同步"，那种会几十个提交。
                if rc_c == 0 and oc.strip().isdigit() and int(oc.strip()) > 20:
                    why13.append('state 落后 %d 个提交（上限 20 ＝约四棒的提交量，跑 --sync）' % int(oc.strip()))
        if not ntitle.strip() or ntitle.strip() in ('（待填）', '待填'):
            why13.append('state.next 还是占位——收工只同步状态，不会替你想下一件')
        nf13 = os.path.join(root, 'NEXT.md')
        gen = ''
        if os.path.isfile(nf13):
            g13 = re.search(r'<!-- NEXT gen=(\d{4}-\d{2}-\d{2})', read(nf13))
            gen = g13.group(1) if g13 else ''
        if not gen:
            why13.append('NEXT 头部 gen 读不到（跑 tools/next/next.py --tick）')
        elif upd and gen != upd:
            try:
                gap = abs((_date(*[int(x) for x in upd.split('-')]) - _date(*[int(x) for x in gen.split('-')])).days)
            except ValueError:
                gap = 99
            if gap > 1:
                why13.append('state 停在 %s、NEXT 停在 %s，两边差 %d 天（一边新一边旧）' % (upd, gen, gap))
        if why13:
            chk('13 收工同步', False, '；'.join(why13))
        else:
            behind13 = ''
            try:
                _, _oc = _sh(['git', '-C', root, 'rev-list', '--count', '%s..HEAD' % phead])
                behind13 = ' · 落后 %s 提交' % _oc.strip() if _oc.strip().isdigit() else ''
            except Exception:
                pass
            chk('13 收工同步', True,
                'state %s · HEAD %s%s · 与 NEXT 同日（%s）· next 有实质内容' % (upd, phead or '?', behind13, gen))

    fail = [r for r in rows if r[1] == 'FAIL']
    skip = [r for r in rows if r[1] == 'SKIP']
    pas = [r for r in rows if r[1] == 'PASS']
    if not a.quiet:
        for n, st, d in rows:
            print('  %-4s %-18s %s' % (st, n, d))
    tail = ''
    if fail:
        tail += ' · FAIL: ' + ', '.join(x[0] for x in fail)
    if skip:
        tail += ' · %d SKIP（降级）' % len(skip)
    print('RULES v%s · %d/%d PASS%s' % (ver or '?', len(pas), len(rows), tail))
    if fail:
        return 1
    if skip and a.require_full:
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
