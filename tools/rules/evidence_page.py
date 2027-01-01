#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.9.1 · 证据链页面渲染（evidence.py 的取数 + 这一份排版）
"""把 evidence.py 的实测结果渲染成一页可访问的图：注入 → 判据 → 反应。

单独成文件而不是塞进 evidence.py：模板里的中文与引号容易和主流程互相干扰，
而且这一页要能被别的出口（飞书、站点）复用，不该绑死在一个脚本里。
"""

HTML_TPL = """<html style="margin:0;padding:0;">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>规则自检 __N__ 项的证据链</title>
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
<div class="hd">规则自检 __N__ 项的证据链</div>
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
__RUNTIME__
<div class="warn"><b>边界（不假装覆盖）</b>：上半页是<b>静态层</b>——证明十一项判据发现得了文本层面的破坏；它证不了「提交时那一步真会被叫停」。那件事在下半页的<b>运行时层</b>：真起子进程、真写文件、真看退出码。两层不能互相代替：静态层换机器照样成立，运行时层依赖当下的目录、node、git。仍未验的一条：paly 第 1 条「信号前不可操作」里的<b>后半句</b>——现在只验到「起跑信号存在」「脚本解析得了」，没验「信号真的挡住了操作」。</div>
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


RUNTIME_HEAD = """<h2>运行时层：工序真跑一遍，还会不会拦</h2>
<p class="note">上半页验的是「判据读得出破坏」，这一页验另半边：<b>真执行时它真会叫停吗</b>。九项都是真起进程、真写文件、真读退出码——注入必须真发生（探针先自证注入已生效），复原后再跑一次基线回到绿，才算这一条干净。</p>
<p class="lead">__CAUGHT__/__NH__ 项真拦住了__SKIP__。</p>
<ol>
__ROWS__
</ol>
"""

RUNTIME_ROW = """<li class="r">
  <div class="no">R__ID__</div>
  <div class="mid"><div class="inj">__INJ__</div><div class="judge">→ 应当：__EXPECT__<span class="iso">__NOTE__</span></div></div>
  <div class="res"><div class="__CLS__">__STATE__</div><details><summary>原文</summary><code>__LINE__</code></details></div>
</li>"""


def render_runtime(rt):
    if not rt:
        return ''
    rows = []
    for it in rt.get('items', []):
        rows.append(RUNTIME_ROW
                    .replace('__ID__', str(it.get('id')))
                    .replace('__INJ__', esc(it.get('inject')))
                    .replace('__EXPECT__', esc(it.get('expect')))
                    .replace('__NOTE__', esc(it.get('note') or ''))
                    .replace('__CLS__', 'fail' if it.get('caught') else 'esc')
                    .replace('__STATE__', '拦住' if it.get('caught') else '漏过')
                    .replace('__LINE__', esc(it.get('line') or '')))
    out = RUNTIME_HEAD
    reps = [('__CAUGHT__', str(rt.get('caught'))), ('__NH__', str(rt.get('total'))),
            ('__SKIP__', ('（%d 项跳过不计）' % rt['skipped']) if rt.get('skipped') else ''),
            ('__ROWS__', '\n'.join(rows))]
    for k, v in reps:
        out = out.replace(k, v)
    return out


def render_html(doc, when='', runtime=None):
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
        ('__RUNTIME__', render_runtime(runtime)),
    ]
    out = HTML_TPL
    for k, v in reps:
        out = out.replace(k, v)
    return out
