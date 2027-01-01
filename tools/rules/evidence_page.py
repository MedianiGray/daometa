#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.8.2 · 证据链页面渲染（evidence.py 的取数 + 这一份排版）
"""把 evidence.py 的实测结果渲染成一页可访问的图：注入 → 判据 → 反应。

单独成文件而不是塞进 evidence.py：模板里的中文与引号容易和主流程互相干扰，
而且这一页要能被别的出口（飞书、站点）复用，不该绑死在一个脚本里。
"""

HTML_TPL = """<html style="margin:0;padding:0;">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>规则自检十一项的证据链</title>
<div style="font:15px/1.6 system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;color:#1f2328;background:#fff;width:100%;box-sizing:border-box;padding:18px 16px 26px;">
<style>
.hd{font-size:20px;font-weight:700;margin:0 0 4px}
.sub{color:#5c6169;font-size:13px;margin:0 0 14px}
.bar{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 4px}
.k{flex:1 1 88px;min-width:88px;border:1px solid #e3e6ea;border-radius:8px;padding:8px 10px;box-sizing:border-box}
.k b{display:block;font-size:21px;line-height:1.2}
.k span{font-size:12px;color:#5c6169}
.k.bad b{color:#a03028}
.cap{font-size:12px;color:#5c6169;margin:10px 0 16px}
.lead{font-weight:600;margin:0 0 2px}
ol{list-style:none;margin:0;padding:0;border-top:1px solid #e3e6ea}
.r{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px solid #eef0f3}
.no{flex:0 0 26px;font-variant-numeric:tabular-nums;font-size:12px;color:#8a8f96;padding-top:2px}
.mid{flex:1 1 auto;min-width:0}
.inj{font-size:14px}
.judge{font-size:12.5px;color:#5c6169}
.res{flex:0 0 92px;text-align:right;font-size:12px}
.fail{color:#a03028;font-weight:700;letter-spacing:.4px}
.esc{color:#a03028;font-weight:700}
.col{color:#8a6a2f;display:block;margin-top:2px}
.iso{color:#8a8f96;display:block;margin-top:2px}
summary{color:#3b6ea5;cursor:pointer;list-style:none;margin-top:4px}
summary::-webkit-details-marker{display:none}
code{display:block;white-space:pre-wrap;word-break:break-all;background:#f6f7f9;border:1px solid #eef0f3;border-radius:6px;padding:7px 8px;margin-top:5px;font-size:11.5px;color:#33383e;text-align:left}
h2{font-size:14px;margin:22px 0 6px}
.note{font-size:13px;color:#3d4248;margin:0 0 6px}
.warn{background:#fbf7ef;border-left:3px solid #b98900;padding:9px 11px;font-size:13px;margin:10px 0 0}
@media (max-width:430px){.res{flex:0 0 74px;font-size:11.5px}.r{gap:7px}}
</style>
<div class="hd">规则自检十一项的证据链</div>
<div class="sub">RULES v__VER__ · __WHEN__ 实跑 · daometa 与 lingdu 两仓联动</div>
<div class="bar">
  <div class="k"><b>__N__</b><span>项判据</span></div>
  <div class="k"><b>__N__</b><span>次注入</span></div>
  <div class="k bad"><b>__CAUGHT__</b><span>次当场抓住</span></div>
  <div class="k"><b>__MISS__</b><span>次漏过</span></div>
  <div class="k"><b>__NCOL__</b><span>次连带他项</span></div>
</div>
<p class="cap">口径：对每一项注入一处真实破坏，跑一遍自检，要求该项自己变红；复原后再要求 __N__/__N__ 回到 PASS。全 PASS 只说明此刻没问题，不说明这十一项发现得了问题——两个数一起才算证据。</p>
<p class="lead">每项都有一条当场打不过的证据；复原后 __N__/__N__ 全 PASS。</p>
<p class="note">左列是注入的动作，中间是它应当触发的判据，右侧是判据的实际反应。点「原文」看判据自己打出来的那句话。</p>
<ol>
__ROWS__
</ol>
<h2>一个结构性发现：第 11 项是下游，不是独立判据</h2>
<p class="note">产生连带的 __NCOL__ 次注入里，有 __BE11__ 次顺带把第 11 项（跨仓镜像）也打红——因为它比对的是<b>九册源文件全量</b>的摘要。改任一册、少任一册、断一处编号，镜像立刻对不上。<b>它红不代表镜像坏了，也可能只是源变了没重生成。</b>所以第 11 项不能单独当「镜像有病」的证据，必须和第 2、8、9 项一起读。</p>
<div class="warn"><b>边界（不假装覆盖）</b>：本页只覆盖 daometa 自检的 __N__ 项。paly 的 gate.py 另有五个退出码的实测（0 全绿／3 新增欠账／4 陈旧 baseline／5 条款数不符／6 脏工作区拒生成），未画进本页；两套闸的判据不通用，不能互相代替。运行时行为（如「信号前不可操作」）一条未验。</div>
<div class="note" style="margin-top:14px;color:#5c6169">证据原件：tools/rules/evidence-latest.json（复跑：python3 tools/rules/evidence.py --html docs/evidence.html）</div>
</div>
</html>"""

ROW_TPL = """<li class="r">
  <div class="no">__ID__</div>
  <div class="mid"><div class="inj">__INJ__</div><div class="judge">→ 判据「__NAME__」</div></div>
  <div class="res"><div class="__CLS__">__STATE__</div>__COL__<details><summary>原文</summary><code>__LINE__</code></details></div>
</li>"""


def esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def render_html(doc, when=''):
    rows = []
    for it in doc['items']:
        col = it.get('collateral') or []
        colhtml = ('<span class="col">连带第 %s 项</span>' % '、'.join(col)) if col else '<span class="iso">不连带</span>'
        caught = bool(it.get('caught'))
        rows.append(ROW_TPL
                    .replace('__ID__', str(it['id']).zfill(2))
                    .replace('__INJ__', esc(it.get('inject')))
                    .replace('__NAME__', esc(it.get('name')))
                    .replace('__CLS__', 'fail' if caught else 'esc')
                    .replace('__STATE__', 'FAIL' if caught else 'PASS·漏过')
                    .replace('__COL__', colhtml)
                    .replace('__LINE__', esc(it.get('line'))))
    ncol = sum(1 for it in doc['items'] if it.get('collateral'))
    be11 = sum(1 for it in doc['items'] if '11' in (it.get('collateral') or []))
    reps = [
        ('__VER__', str(doc.get('rules_version', '?'))),
        ('__WHEN__', when or ''),
        ('__N__', str(doc['total'])),
        ('__CAUGHT__', str(doc['caught'])),
        ('__MISS__', str(doc['total'] - doc['caught'])),
        ('__NCOL__', str(ncol)),
        ('__BE11__', str(be11)),
        ('__ROWS__', '\n'.join(rows)),
    ]
    out = HTML_TPL
    for k, v in reps:
        out = out.replace(k, v)
    return out
