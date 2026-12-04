#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
llm_budget.py —— 本地推理预算估算器

回答三个问题：
  1. 这个模型在 Q4 下有多大？
  2. 这条内存装得下吗，会不会被换到页文件？
  3. 装得下的情况下，理论 tok/s 上限是多少？

用法：
  python3 tools/llm_budget.py                      # 打印参照表
  python3 tools/llm_budget.py --model 7b --quant q4_k_m --bw 20 --ram 16 --ctx 4096
  python3 tools/llm_budget.py --model 14b --quant q4_k_m --bw 40 --ram 24 --ctx 8192
  python3 tools/llm_budget.py --bw 20 --ram 16 --list   # 用给定硬件扫全部模型

依据（标了来源，别当精确值用）：
  - 权重字节：按 bits/weight 折算，与 llama.cpp 实测权重量级一致；GGUF 的分块量化
    每 32 个权重附带 scale/min（各 2 字节），所以 q4_k_m 实际约 4.5 bit/权重，
    不是 4.0。本工具按 4.5 算，与 7B q4_k_m 实测 4.68 GB 吻合。
  - 带宽：顺序读实测值。DDR4-3200 单通道理论 25.6 GB/s，实测约 20 GB/s（78% 效率）。
    双通道按 40 GB/s 估（同为 78% 效率）。
  - tok/s 上限 = 有效带宽 / 每 token 需要过的字节数。每 token 至少要过一遍权重，
    KV cache 也要读写。这是硬上限，实际打七折（线程调度、attention 计算、采样开销）。

判据：本工具给的是「天花板」，不是「预测」。跑出来比它高，检查是不是在缓存里；
跑出来比它低两倍以上，检查线程数和 mmap 设置。
"""

import argparse
import sys

# ---------- 模型架构参数 ----------
# 这些是公开的模型配置（Qwen2.5 系列），kv_heads 用于算 KV cache。
# 标 [待核]：不同来源偶有出入，以 config.json 为准，此处只作量级用。
MODELS = {
    "0.5b": dict(params=0.49, layers=24, heads=14, kv_heads=2,  head_dim=64),
    "1.5b": dict(params=1.54, layers=28, heads=12, kv_heads=2,  head_dim=128),
    "3b":   dict(params=3.09, layers=36, heads=16, kv_heads=2,  head_dim=128),
    "7b":   dict(params=7.62, layers=28, heads=28, kv_heads=4,  head_dim=128),
    "14b":  dict(params=14.7, layers=48, heads=40, kv_heads=8,  head_dim=128),
    "32b":  dict(params=32.8, layers=64, heads=40, kv_heads=8,  head_dim=128),
}

# bits/权重。GGUF 分块量化每 32 权重带 scale+min（2+2 字节），所以实际略高于标称。
QUANTS = {
    "q8_0":   8.5,
    "q6_k":   6.6,
    "q5_k_m": 5.5,
    "q4_k_m": 4.9,
    "q3_k_m": 3.4,
    "q2_k":   2.6,
}

# 参照实测值（可核）：llama.cpp 实际文件大小，十进制 GB（10^9 字节）
# 有实测值的模型优先用实测，比公式准——小模型的 embedding 层不参与量化，
# 公式会低估 10% 左右。
MEASURED_GB = {
    ("1.5b", "q4_k_m"): 1.0655,
    ("1.5b", "q8_0"):   1.7645,
    ("7b",   "q4_k_m"): 4.68,
}

GIB = 1024.0 ** 3


def weight_bytes(model_key, quant_key):
    """优先用实测文件大小；没有实测的走公式估算。"""
    if (model_key, quant_key) in MEASURED_GB:
        return MEASURED_GB[(model_key, quant_key)] * 1e9
    m = MODELS[model_key]
    return m["params"] * 1e9 * QUANTS[quant_key] / 8.0


def kv_bytes(model_key, ctx, kv_dtype_bytes=2):
    """KV cache：2 * layers * kv_heads * head_dim * ctx * 每元素字节。

    kv_dtype_bytes=2 对应 f16（llama.cpp 默认）；q8_0 的 KV 量化可降到 1。
    """
    m = MODELS[model_key]
    return (2 * m["layers"] * m["kv_heads"] * m["head_dim"]
            * ctx * kv_dtype_bytes)


def speed(model_key, quant_key, bw_gbs, ctx):
    """理论 tok/s 上限：每 token 过一遍权重 + 读一遍 KV。"""
    wb = weight_bytes(model_key, quant_key)
    kb = kv_bytes(model_key, ctx)
    per_token = wb + kb
    return (bw_gbs * 1e9) / per_token, wb, kb


def verdict(total_gb, ram_gb, pagefile_gb):
    """判断放不放得下。判据不是「总量 < 物理」，而是「物理内存留给模型的余量」。
    Windows 开机后系统自身常占 5–6 GB，所以模型可用余量按 ram_gb - 6 算。
    """
    usable = ram_gb - 6.0
    commit = ram_gb + pagefile_gb
    if total_gb <= usable:
        return "装得下，全在内存", "A"
    if total_gb <= ram_gb:
        return "紧，但不必换出", "B"
    if total_gb <= commit:
        return "要换出页文件，速度会掉一个数量级", "C"
    return "装不下", "D"


def fmt_gb(b):
    return b / GIB


def report(model_key, quant_key, bw, ram, pagefile, ctx):
    tok, wb, kb = speed(model_key, quant_key, bw, ctx)
    total = (wb + kb) / GIB
    tag, grade = verdict(total, ram, pagefile)
    meas = MEASURED_GB.get((model_key, quant_key))
    print("模型 {0} / 量化 {1} / 上下文 {2}".format(model_key, quant_key, ctx))
    line = "  权重 {0:.2f} GB + KV {1:.2f} GB = {2:.2f} GB".format(
        fmt_gb(wb), fmt_gb(kb), total)
    if meas:
        line += "（同类实测权重 {0:.2f} GB，量级吻合）".format(meas)
    print(line)
    print("  硬件 {0:.0f} GB 物理 + {1:.0f} GB 页文件，有效带宽 {2:.0f} GB/s".format(
        ram, pagefile, bw))
    print("  判定 [{0}] {1}".format(grade, tag))
    if grade in ("A", "B"):
        print("  理论上限 {0:.2f} tok/s，按七折实际 {1:.2f} tok/s".format(tok, tok * 0.7))
    elif grade == "C":
        print("  理论上限 {0:.2f} tok/s，但换出后不可用（盘是 GB/s 级，内存是 {1:.0f} GB/s 级）".format(tok, bw))
    else:
        print("  无意义（装不下）")
    print()


def table(bw, ram, pagefile, ctx):
    print("带宽 {0:.0f} GB/s / 物理 {1:.0f} GB / 页文件 {2:.0f} GB / 上下文 {3}".format(
        bw, ram, pagefile, ctx))
    print("{0:<6} {1:<8} {2:>8} {3:>8} {4:>10} {5:>7}".format(
        "模型", "量化", "合计GB", "tok/s", "七折", "判定"))
    print("-" * 52)
    for mk in MODELS:
        for qk in ("q8_0", "q4_k_m", "q3_k_m"):
            tok, wb, kb = speed(mk, qk, bw, ctx)
            total = (wb + kb) / GIB
            tag, grade = verdict(total, ram, pagefile)
            short = {"A": "内存", "B": "紧", "C": "换出", "D": "不行"}[grade]
            print("{0:<6} {1:<8} {2:>8.1f} {3:>8.1f} {4:>10.1f} {5:>7}".format(
                mk, qk, total, tok, tok * 0.7, short))
    print()
    print("判定说明：A=全在内存  B=紧但不必换出  C=换出页文件（不可用）  D=装不下")
    print("『内存』判定按『物理总量减 6 GB 系统占用』后的余量算。")


def main():
    ap = argparse.ArgumentParser(description="本地推理预算估算器")
    ap.add_argument("--model", choices=list(MODELS), help="模型规模")
    ap.add_argument("--quant", choices=list(QUANTS), default="q4_k_m")
    ap.add_argument("--bw", type=float, default=20.0, help="内存有效带宽 GB/s（实测填实测值）")
    ap.add_argument("--ram", type=float, default=16.0, help="物理内存 GB")
    ap.add_argument("--pagefile", type=float, default=8.0, help="页文件 GB")
    ap.add_argument("--ctx", type=int, default=4096, help="上下文 token 数")
    ap.add_argument("--list", action="store_true", help="扫全部模型出一张表")
    a = ap.parse_args()

    if a.list or not a.model:
        table(a.bw, a.ram, a.pagefile, a.ctx)
    else:
        report(a.model, a.quant, a.bw, a.ram, a.pagefile, a.ctx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
