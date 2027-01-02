#!/usr/bin/env python3
# RULES v1.9.1
# 接力台：把「谁在手上、下一件是什么、机器最近真跑了什么」摊成一页，供人直接看。
# 只读，不改任何账本；数据全部来自 queue.json / NEXT.md / loop.log / next.log / crontab。
import html
import json
import os
import subprocess
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
Q = os.path.join(ROOT, 'docs', 'orders', 'queue.json')
NEXT = os.path.join(ROOT, 'NEXT.md')
LOOP = os.path.join(ROOT, 'docs', 'loop.log')
NEXTLOG = os.path.join(ROOT, 'docs', 'next.log')
OUT = os.path.join(ROOT, 'docs', 'board.html')


def read(p, n=4000):
    try:
        return open(p, encoding='utf-8').read(n)
    except Exception:
        return ''


def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return ''


def head():
    return sh('git rev-parse --short HEAD').strip() or '?'


def rules_ver():
    s = read(os.path.join(ROOT, 'rules', 'INDEX.md'), 4000)
    for tok in s.split():
        if tok.startswith('v1.'):
            return tok
    return '?'


def check_line():
    out = sh('python3 tools/rules/check.py 2>&1 | tail -1').strip()
    return out or '（未跑）'


def audit_line():
    out = sh('python3 tools/audit/docs_audit.py --strict 2>&1 | tail -1').strip()
    return out or '（未跑）'


def beats():
    try:
        return json.load(open(Q, encoding='utf-8')).get('beats', [])
    except Exception:
        return []


def next_block():
    s = read(NEXT, 6000)
    i = s.find('## 下一步')
    if i < 0:
        return s.strip()[-1200:] or '（NEXT.md 缺失）'
    j = s.find('\n## ', i + 5)
    return s[i:j if j > 0 else None].strip()


def log_rows(p, limit=14):
    rows = [l.rstrip('\n') for l in read(p, 20000).splitlines() if l.strip()]
    return rows[-limit:][::-1]


def cron_rows():
    out = sh('crontab -l 2>/dev/null')
    return [l for l in out.splitlines() if 'daometa' in l]


def ticker_rows():
    # crontab 被清空之后改走自驱进程（tools/chatd_tick.sh），这里如实读它在不在跑。
    out = sh("ps -eo pid,etime,cmd 2>/dev/null | grep -v grep | grep chatd_tick.sh")
    return [l.strip() for l in out.splitlines() if 'chatd_tick.sh' in l]


def esc(x):
    return html.escape(str(x))


def build():
    bs = beats()
    doing = [b for b in bs if b.get('status') == 'doing']
    done = [b for b in bs if b.get('status') == 'done']
    todo = [b for b in bs if b.get('status') == 'todo']

    def card(b):
        cls = b.get('status', 'todo')
        badge = {'doing': '在手上', 'done': '已签字', 'todo': '排队'}.get(cls, cls)
        sign = b.get('sign') or b.get('note') or ''
        return f"""<article class="beat {esc(cls)}">
  <header><span class="id">{esc(b.get('id'))}</span><span class="badge">{badge}</span>
  <span class="kind">{esc(b.get('kind'))} · {esc(b.get('repo') or 'daometa')}</span></header>
  <h3>{esc(b.get('title'))}</h3>
  <p class="why"><b>为什么有这一棒</b>{esc(b.get('why', ''))}</p>
  <p class="acc"><b>验收口</b>{esc(b.get('accept', ''))}</p>
  {f'<p class="sig"><b>签字</b>{esc(sign)}</p>' if sign else ''}
</article>"""

    loop_l = ''.join(f'<li><code>{esc(r.split(chr(9))[0])}</code> {esc(chr(9).join(r.split(chr(9))[1:]))}</li>'
                     for r in log_rows(LOOP))
    next_l = ''.join(f'<li><code>{esc(r.split(chr(9))[0])}</code> {esc(chr(9).join(r.split(chr(9))[1:]))}</li>'
                     for r in log_rows(NEXTLOG, 8))
    cr = cron_rows()
    tk = ticker_rows()
    if cr:
        cron_l = ''.join(f'<li><code>{esc(c)}</code></li>' for c in cr)
    elif tk:
        cron_l = ''.join(f'<li><code>{esc(t)}</code></li>' for t in tk)
    else:
        cron_l = '<li>（crontab 里没有 daometa 行，自驱 ticker 也没在跑——机器不在转）</li>'

    now = time.strftime('%Y-%m-%d %H:%M:%S')
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>接力台 · 棒盘</title>
<style>
:root{{--bg:#0d1117;--fg:#e6edf3;--dim:#8b949e;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--line:#21262d}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1100px;margin:0 auto;padding:32px 20px 80px}}
h1{{font-size:26px;margin:0 0 6px}}
.sub{{color:var(--dim);font-size:13px;margin-bottom:24px}}
.bar{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-bottom:28px}}
.kpi{{background:#161b22;border:1px solid var(--line);border-radius:10px;padding:14px}}
.kpi .k{{color:var(--dim);font-size:12px;letter-spacing:.05em}}
.kpi .v{{font-size:15px;margin-top:4px;word-break:break-all}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}}
.beat{{background:#161b22;border:1px solid var(--line);border-left:4px solid var(--dim);border-radius:10px;padding:14px 16px}}
.beat.doing{{border-left-color:var(--warn)}}
.beat.done{{border-left-color:var(--ok)}}
.beat header{{display:flex;align-items:center;gap:8px;margin-bottom:8px;font-size:12px;color:var(--dim)}}
.beat .id{{font-weight:700;color:var(--fg);font-size:13px}}
.badge{{padding:1px 8px;border-radius:99px;border:1px solid var(--line)}}
.beat.doing .badge{{color:var(--warn);border-color:var(--warn)}}
.beat.done .badge{{color:var(--ok);border-color:var(--ok)}}
.beat h3{{font-size:15px;margin:0 0 8px;font-weight:600}}
.beat p{{margin:6px 0;font-size:13.5px;color:#c9d1d9}}
.beat b{{color:var(--dim);font-weight:500;margin-right:6px;font-size:12px}}
.sig{{color:var(--ok)!important}}
section{{margin-top:30px}}
h2{{font-size:16px;margin:0 0 10px;padding-bottom:8px;border-bottom:1px solid var(--line)}}
pre{{background:#161b22;border:1px solid var(--line);border-radius:10px;padding:14px;overflow:auto;font-size:13px;white-space:pre-wrap}}
ul{{list-style:none;padding:0;margin:0}}
li{{padding:6px 0;border-bottom:1px dashed var(--line);font-size:13px;color:#c9d1d9}}
code{{color:#79c0ff;font-size:12.5px}}
footer{{margin-top:40px;color:var(--dim);font-size:12px}}
</style></head><body><div class="wrap">
<h1>接力台 · 棒盘</h1>
<div class="sub">接力台是一个名字下的两块：<b>记账间</b>（人、规则体、服务同一个房间，议定与签字）与 <b>递棒位</b>（本机那只手，替你按「继续」）。这一页是棒盘：谁在手上、下一件是什么、机器最近真跑了什么，由 <code>tools/rules/board.py</code> 从账本现读生成，不手写、不缓存。</div>

<div class="bar">
  <div class="kpi"><div class="k">规则版本</div><div class="v">{esc(rules_ver())}</div></div>
  <div class="kpi"><div class="k">规则自检</div><div class="v">{esc(check_line())}</div></div>
  <div class="kpi"><div class="k">docs 体检</div><div class="v">{esc(audit_line())}</div></div>
  <div class="kpi"><div class="k">手上 / 已签 / 排队</div><div class="v">{len(doing)} / {len(done)} / {len(todo)}</div></div>
</div>

<section><h2>下一件只有这一件（仓库自己说的，不是我问出来的）</h2>
<pre>{esc(next_block())}</pre></section>

<section><h2>棒子：在手上的 {len(doing)} 根</h2>
<div class="grid">{''.join(card(b) for b in doing) or '<p>手上没有棒。</p>'}</div></section>

<section><h2>已签字 {len(done)} 根（不是"做完了"，是"有证据"）</h2>
<div class="grid">{''.join(card(b) for b in done)}</div></section>

<section><h2>机器最近真跑了什么（loopd，本机 cron 每 20 分钟）</h2>
<ul>{loop_l or '<li>（还没有记录）</li>'}</ul>
<h2 style="margin-top:18px">下一步账的刷新记录（next --tick）</h2>
<ul>{next_l or '<li>（还没有记录）</li>'}</ul>
<h2 style="margin-top:18px">让机器自己转的那一行</h2>
<ul>{cron_l}</ul>
<p style="color:var(--dim);font-size:12.5px">原设计是 crontab 两行；这台机的 crontab 被清过后，改由仓库自带的自驱进程
<code>tools/chatd_tick.sh</code> 每 20 分钟自己跑一轮（进程在不在跑，上面这行就是实读的）。都不是任何平台的定时任务。</p></section>

<footer>生成于 {now} · HEAD <code>{esc(head())}</code> · 源：docs/orders/queue.json、NEXT.md、docs/loop.log、docs/next.log、crontab</footer>
</div></body></html>"""


if __name__ == '__main__':
    body = build()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, 'w', encoding='utf-8').write(body)
    print('board: %s  %d 字节' % (OUT, len(body.encode('utf-8'))))
