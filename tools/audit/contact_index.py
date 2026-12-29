#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接触面索引：把 docs/ 里 201 篇编号文档按"归位簇"排一遍，并统计被引次数。

用法：
    python3 tools/audit/contact_index.py            # 打印摘要
    python3 tools/audit/contact_index.py --csv docs/contact-index.csv

归位五类（口径见 docs/201）：
    A 主干·工程   任务书双版、总纲、卷次、收口对照
    B 治理·闸门   登记册、判据、缺口、指纹、副本、极端情况
    C 输入·学习   认证、横向迁移、动向简报、吸收台账
    D 设施·工具   本机推理栈、网关、壳、算力、模型
    E 运维·盘面   盘面腾挪、内存调度、归档通道
    F 外部·调研   附属调研（不含 _ref 底本，底本由 _manifest 管）
跨簇：一篇文档主用途归一处，其余簇在"跨"列记字母。
"""
import argparse, csv, os, re, sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

A = set([0,1,14,37,71,72,83,115,118,119,125,126,128,164,200])
B = {70,105,106,116,117,120,121,122,123,124}
C = {73,75,76,77,78,80,82,84,85,88,89,90,91}
D = ({74,79,81,86,87,107,108,109,110,111,112,113,114,127,181,182,
      190,191,192,193,194,195,196,197,199}
     | set(range(92,105)) | set(range(129,167)))
E = {147,198} | set(range(167,181)) | set(range(183,190))
F = {12,13}
TASKS = set(range(2,12)) | set(range(15,16+20)) | set(range(35,37)) | set(range(38,70))
A |= TASKS

def cluster(n):
    tags=[]
    for k,s in (("A",A),("B",B),("C",C),("D",D),("E",E),("F",F)):
        if n in s: tags.append(k)
    return tags

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    a = ap.parse_args()
    files = {}
    for p in DOCS.glob("*.md"):
        m = re.match(r"(\d{2,3})-", p.name)
        if m: files[int(m.group(1))] = p.name
    body = {n: (DOCS/f).read_text(encoding="utf-8", errors="replace") for n,f in files.items()}
    alltext = "\n".join(body.values()) + "\n" + "\n".join(
        p.read_text(encoding="utf-8", errors="replace") for p in ROOT.glob("*.md"))
    rows=[]
    for n in sorted(files):
        forms = sorted({str(n), "%02d" % n}, key=len, reverse=True)
        pat = re.compile(
            r"(?<![0-9A-Za-z\-\.])(?:%s)-(?!\d)|docs[/\\](?:%s)(?!\d)"
            % ("|".join(forms), "|".join(forms)))
        cite = 0
        for m, txt in body.items():
            if m == n: continue
            cite += len(pat.findall(txt))
        tags = cluster(n)
        rows.append({"编号":n,"标题":re.sub(r"^\d+-|\.md$","",files[n]),
                     "归位":"/".join(tags) or "未归",
                     "被引":cite})
    unassigned=[r for r in rows if r["归位"]=="未归"]
    zero=[r for r in rows if r["被引"]==0]
    if a.csv:
        Path(a.csv).parent.mkdir(parents=True, exist_ok=True)
        with open(a.csv,"w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=["编号","标题","归位","被引"]); w.writeheader(); w.writerows(rows)
        print(f"写出 {a.csv}（{len(rows)} 行）")
    from collections import Counter
    c=Counter(r["归位"] for r in rows)
    print("归位分布：")
    for k,v in sorted(c.items()): print(f"  {k}: {v}")
    print(f"总计 {len(rows)} 篇；未归 {len(unassigned)} 篇；零引用 {len(zero)} 篇")
    if unassigned:
        print("未归：", ", ".join(f'{r["编号"]}-{r["标题"]}' for r in unassigned))
    top=sorted(rows,key=lambda r:-r["被引"])[:12]
    print("被引最多：")
    for r in top: print(f'  {r["编号"]:>3}  {r["被引"]:>3} 次  {r["标题"][:30]}')

if __name__ == "__main__":
    main()
