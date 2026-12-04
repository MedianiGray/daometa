# -*- coding: utf-8 -*-
"""前缀缓存对照实测：同一长提示连发 / 追加一轮 / 破坏前缀。"""
import json
import time
import urllib.request

URL = "http://127.0.0.1:11434/v1/chat/completions"
OUT = r"I:\AI\logs\kv_cache_test.txt"

FILLER = (
    "本地算力调度需要考虑内存带宽与计算能力的配比，权重文件越大，每生成一个词元需要搬运的数据越多，"
    "当内存带宽成为瓶颈时，增加线程数并不能提高吞吐，反而会加剧内存控制器的竞争。"
    "在这个前提下，减少重复计算成为最有效的杠杆：前缀缓存让相同的对话历史只计算一次，"
    "量化让每个词元搬运的字节数下降，批处理让一次搬运服务多个请求。"
)


def call(messages, max_tokens=8, label=""):
    body = {"model": "local", "max_tokens": max_tokens, "temperature": 0.0,
            "messages": messages}
    req = urllib.request.Request(URL, data=json.dumps(body).encode("utf-8"),
                                 method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.loads(r.read().decode("utf-8"))
    dt = time.time() - t0
    usage = data.get("usage", {})
    return dt, usage


def main():
    long_sys = {"role": "system", "content": FILLER * 9}
    q1 = {"role": "user", "content": "用一句话总结上面这段的意思。"}
    lines = []

    base = [long_sys, q1]
    dt_a, ua = call(base, 8, "A")
    lines.append(f"A 首次   {dt_a:6.2f}s  prompt_tokens={ua.get('prompt_tokens')}")

    dt_b, ub = call(base, 8, "B")
    lines.append(f"B 全同   {dt_b:6.2f}s  prompt_tokens={ub.get('prompt_tokens')}")

    more = base + [
        {"role": "assistant", "content": "这段讲的是本地算力受内存带宽限制，减少重复计算最有效。"},
        {"role": "user", "content": "那具体该先做哪一件？"},
    ]
    dt_c, uc = call(more, 8, "C")
    lines.append(f"C 追加   {dt_c:6.2f}s  prompt_tokens={uc.get('prompt_tokens')}")

    broken = [{"role": "system", "content": "换个开头。" + FILLER * 9}, q1]
    dt_d, ud = call(broken, 8, "D")
    lines.append(f"D 破前缀 {dt_d:6.2f}s  prompt_tokens={ud.get('prompt_tokens')}")

    lines.append("")
    pb = ua.get("prompt_tokens") or 1
    lines.append(f"B/A 耗时比 {dt_b/dt_a*100:5.1f}%   (命中的话应显著低于 100%)")
    lines.append(f"C/A 耗时比 {dt_c/dt_a*100:5.1f}%   (追加一轮只算增量)")
    lines.append(f"D/A 耗时比 {dt_d/dt_a*100:5.1f}%   (破坏前缀应回到 100% 附近)")

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
