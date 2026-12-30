#!/usr/bin/env python3
"""衍生作品冒烟闸：每个作品至少要有「什么算不合格」。

判据（三条，缺一即不合格）：
  1. 站点可达：HTTP 200
  2. 有标题：能取到 <title>
  3. 入口资源全可达：页面里所有本地 script/link 引用逐个请求均为 200

（v3 记：Pages 的 CDN 对短时连发会回 503，故站点间 0.7s、失败退避重试 3 次。
  判据还得算上「测它的人本身也在打它」这一层。）

（v1 曾用「正文 > 1 KB」当判据，被 stillframe 证伪：现代 SPA 的 index.html
  只有 841 字节，内容在 JS 里。判据自己不成立时会误杀合格作品，故改为
  「入口资源可达」。这一条对静态站与 SPA 同时成立。）

用法：python3 tools/audit/derived_sites_smoke.py [--json]
退出码：0 全过；1 有不合格。
"""
import json, re, sys, urllib.request, urllib.error

SITES = [
    ("MedianiGray.github.io", "https://medianigray.github.io/"),
    ("daometa",               "https://medianigray.github.io/daometa/"),
    ("lingdu",                "https://medianigray.github.io/lingdu/"),
    ("paly",                  "https://medianigray.github.io/paly/"),
    ("heir-agent-site",       "https://medianigray.github.io/heir-agent-site/"),
    ("tools-panel",           "https://medianigray.github.io/tools-panel/"),
    ("class-cloud-2502",      "https://medianigray.github.io/class-cloud-2502/"),
    ("plant-factory-inspection-demo", "https://medianigray.github.io/plant-factory-inspection-demo/"),
    ("stillframe",            "https://medianigray.github.io/stillframe/"),
    ("class-console",         "https://medianigray.github.io/class-console/"),
    ("harmonyos-notes",       "https://medianigray.github.io/harmonyos-notes/"),
    ("python-path-basics",    "https://medianigray.github.io/python-path-basics/"),
]

from urllib.parse import urljoin

def _refs(html, base):
    out = []
    for m in re.finditer(r'<(?:script|link)\b[^>]*?(?:src|href)="([^"]+)"', html, re.I):
        u = m.group(1).strip()
        if not u or u.startswith(("http", "data:", "#", "mailto:", "//")):
            continue
        out.append(urljoin(base, u))
    return list(dict.fromkeys(out))

def _probe(u, tries=3):
    """用 GET 探活，不用 HEAD。
    GitHub Pages 的 CDN 对 HEAD 会返回错误的 404（实测 app.js、share-300.png 用 HEAD 判死、
    用 GET 均 200），HEAD 判据会把合格作品误杀。"""
    for i in range(tries):
        req = urllib.request.Request(u, headers={"User-Agent": "dao-smoke/1"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                r.read(1024)
                return r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception:
            code = 0
        if i + 1 < tries:
            import time; time.sleep(1.5 * (i + 1))
    return code

def check(url):
    req = urllib.request.Request(url, headers={"User-Agent": "dao-smoke/1"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        return {"code": e.code, "size": 0, "title": "", "ok": False, "why": f"HTTP {e.code}", "refs": 0, "dead": []}
    except Exception as e:
        return {"code": 0, "size": 0, "title": "", "ok": False, "why": type(e).__name__, "refs": 0, "dead": []}
    text = body.decode("utf-8", "ignore")
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    title = (m.group(1).strip()[:40] if m else "")
    refs = _refs(text, url)
    bad_refs = [(u, _probe(u)) for u in refs[:8]]
    dead = [u for u, c in bad_refs if c != 200]
    ok = code == 200 and bool(title) and not dead
    why = "" if ok else ("无标题" if not title else (f"入口资源 {len(dead)}/{len(bad_refs)} 不可达" if dead else f"HTTP {code}"))
    return {"code": code, "size": len(body), "title": title, "ok": ok, "why": why,
            "refs": len(refs), "dead": dead[:3]}

def main():
    rows, bad = [], 0
    import time
    for name, url in SITES:
        r = check(url)
        time.sleep(0.7)
        r["name"], r["url"] = name, url
        rows.append(r)
        bad += 0 if r["ok"] else 1
    if "--json" in sys.argv:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        print(f"{'作品':<32}{'码':>4} {'字节':>9}  {'标题':<30} 判定")
        for r in rows:
            print(f"{r['name']:<32}{r['code']:>4} {r['size']:>9} 资源{r['refs']:>2}  {r['title'][:26]:<28} {'过' if r['ok'] else '不过·' + r['why']}")
        print(f"\n合计 {len(rows)} 件，不合格 {bad} 件")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
