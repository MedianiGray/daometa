# -*- coding: utf-8 -*-
"""壳基线快照：只记指纹，不复制二进制。

范围：
  Default\\connector_runtime   全量递归（大文件只记 size/mtime，避免读几十 MB 的 exe）
  Default\\trust_layer         全量（db 只有 20 KB，直接 hash）
  Remote_State / Preferences / Secure Preferences / Local State  各算 hash
  Profile 2\\Preferences / Profile 2\\trust_layer                  各算 hash

输出：
  C:\\Users\\35342\\AppData\\Local\\Temp\\shell_baseline.txt   人读清单
  C:\\Users\\35342\\AppData\\Local\\Temp\\shell_baseline.json  机读台账
"""
import hashlib
import io
import json
import os
import time

UD = r"C:\Users\35342\AppData\Local\Doubao\User Data"
DEFAULT = os.path.join(UD, "Default")
PROFILE2 = os.path.join(UD, "Profile 2")
HASH_LIMIT = 4 * 1024 * 1024  # 超过 4 MB 只记元数据

targets_single = [
    os.path.join(DEFAULT, "Remote_State"),
    os.path.join(DEFAULT, "Preferences"),
    os.path.join(DEFAULT, "Secure Preferences"),
    os.path.join(UD, "Local State"),
    os.path.join(PROFILE2, "Preferences"),
]
targets_tree = [
    os.path.join(DEFAULT, "connector_runtime"),
    os.path.join(DEFAULT, "trust_layer"),
    os.path.join(PROFILE2, "trust_layer"),
]


def sha256(p, limit=HASH_LIMIT):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def entry(p):
    st = os.stat(p)
    e = {"path": p, "size": st.st_size,
         "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))}
    if st.st_size <= HASH_LIMIT:
        try:
            e["sha256"] = sha256(p)
        except OSError as ex:
            e["error"] = repr(ex)
    else:
        e["sha256"] = "(skip >%dMB)" % (HASH_LIMIT // (1024 * 1024))
    return e


rows, tree_rows = [], []
for p in targets_single:
    if os.path.exists(p):
        tree_rows.append(entry(p))
    else:
        tree_rows.append({"path": p, "missing": True})

for root in targets_tree:
    if not os.path.isdir(root):
        tree_rows.append({"path": root, "missing": True})
        continue
    for dp, dn, fn in os.walk(root):
        dn.sort()
        for f in sorted(fn):
            p = os.path.join(dp, f)
            try:
                tree_rows.append(entry(p))
            except OSError as ex:
                tree_rows.append({"path": p, "error": repr(ex)})

lines = ["# 壳基线快照  " + time.strftime("%Y-%m-%d %H:%M:%S"),
         "# 大文件（>4MB）只记 size/mtime，不算 hash；小文件算 sha256", ""]
total = 0
for e in tree_rows:
    rel = e["path"].replace(UD, "…\\User Data")
    if e.get("missing"):
        lines.append("MISSING  " + rel)
    elif e.get("error"):
        lines.append("ERROR    " + rel + "  " + e["error"])
    else:
        total += e["size"]
        lines.append("%-12s %10d  %-19s  %s" % (e.get("sha256", "")[:12], e["size"], e["mtime"], rel))

lines.append("")
lines.append("文件数 %d，合计 %d 字节（%.1f MB）" % (len(tree_rows), total, total / 1048576.0))

io.open(r"C:\Users\35342\AppData\Local\Temp\shell_baseline.txt", "w", encoding="utf-8").write("\n".join(lines))
io.open(r"C:\Users\35342\AppData\Local\Temp\shell_baseline.json", "w", encoding="utf-8").write(
    json.dumps(tree_rows, ensure_ascii=False, indent=1))
print("ok")
