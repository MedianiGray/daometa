"""任务分流器：把一句话任务分到 L0/L1/L2/L3 四层，并给出降级路径。

背景：云端额度断供后，项目要继续，必须先回答"这件活谁来干"。
本工具把这个问题变成查表，不依赖任何模型、不消耗任何额度。

四层：
  L0 确定性层  脚本 / PowerShell / Python        零模型、零额度
  L1 本地模型  1.5B(15.7 tok/s) / 3B(7.2 tok/s)  零额度，质量中下
  L2 云端模型  豆包 / ark / ds                    消耗额度，质量高
  L3 人        你                                  不可替代

用法：
  python tools/dispatch/route_task.py "把这批 200 个文件名改成日期前缀"
  python tools/dispatch/route_task.py "写一份 3000 字的实训总结" --json
  python tools/dispatch/route_task.py --rules            # 看规则表
"""
import argparse
import json
import re
import sys

# ---------------------------------------------------------------- 规则表
# 顺序即优先级：越靠前越优先被匹配（命中数相同时取靠前者）。
RULES = [
    {
        "id": "L3-commit",
        "layer": "L3",
        "name": "人对外的承诺与资金",
        "keywords": ["报名", "承诺", "签字", "付款", "实名", "投稿", "对外发布", "盖章", "投标", "合同签署"],
        "why": "涉及身份、资金、对外责任，任何模型都不能代办",
        "action": "自己办；模型只准备材料、核对清单",
    },
    {
        "id": "L2-plan",
        "layer": "L2",
        "name": "方案与取舍",
        "keywords": ["方案", "架构", "规划", "取舍", "决策", "路线", "评估", "值不值得", "优先级", "怎么选"],
        "why": "需要跨信息权衡，本地小模型会顺着最后一句话编",
        "action": "先查 docs/106 判据表；判据覆盖不到才上云端，且只问一次",
    },
    {
        "id": "L2-longform",
        "layer": "L2",
        "name": "长文成稿",
        "keywords": ["三千字", "3000字", "长文", "报告", "总结", "论文", "稿子", "演讲稿", "白皮书", "述职"],
        "why": "需要连贯结构与全局一致性，1.5B 写三段就散",
        "action": "断供时拆成小节：本地逐节写 → 人工串联；或整篇挂起等额度",
    },
    {
        "id": "L2-review",
        "layer": "L2",
        "name": "评审与挑错",
        "keywords": ["审", "挑错", "有没有问题", "风险", "漏洞", "合规", "站不站得住"],
        "why": "评审要发现模型自己没写到的点，本地同源模型看不出自己的错",
        "action": "本机先出多版草稿，云端只做选择与修改，省输出 token",
    },
    {
        "id": "L1-local",
        "layer": "L1",
        "name": "本地模型可承接",
        "keywords": ["改写", "润色", "摘要", "缩写", "扩写一段", "翻译", "分类", "打标", "提取", "问答", "解释概念", "代码片段", "正则", "注释"],
        "why": "单点、短输出、有明确输入输出，1.5B/3B 够用",
        "action": "打 8400 网关，模型名 local；>800 字输出改成分段",
    },
    {
        "id": "L0-script",
        "layer": "L0",
        "name": "脚本可完成",
        "keywords": ["批量", "重命名", "改名", "前缀", "后缀", "加序号", "转换", "转成", "格式", "清洗", "备份",
                     "日志", "部署", "迁移", "压缩", "打包", "去重", "统计", "排序", "筛选", "生成目录", "替换",
                     "PDF", "Word", "Excel", "CSV", "Markdown"],
        "why": "规则确定，模型只会增加出错面",
        "action": "写/跑脚本；脚本本身就是交付物",
    },
    {
        "id": "L0-read",
        "layer": "L0",
        "name": "检索与核对",
        "keywords": ["查一下", "在哪", "有没有", "版本", "端口", "路径", "配置", "日志里", "grep", "找文件"],
        "why": "事实查询不该问模型，直接查本机",
        "action": "Get-Content / Grep / Glob；结果落文件再读",
    },
]

LAYER_INFO = {
    "L0": ("确定性层", "脚本完成，零额度", "断供不影响"),
    "L1": ("本地模型层", "1.5B 15.7 tok/s / 3B 7.2 tok/s", "断供不影响"),
    "L2": ("云端模型层", "豆包 / ark / ds", "**断供即不可用**"),
    "L3": ("人", "你自己", "不可替代"),
}

# 混合任务：出现这些组合时提示拆成流水线
PIPELINE_HINT = {
    ("L2", "L0"): "长文 + 格式转换 → 先出稿（L2 或本地拼），再脚本转 PDF/Word（L0）",
    ("L1", "L0"): "改写 + 批量 → 先定模板（L1 一次），再脚本套用（L0）",
    ("L2", "L1"): "方案 + 执行 → 方案（L2/判据表），执行交本地（L1）",
}


def score(text, rule):
    hits = [k for k in rule["keywords"] if k in text]
    return len(hits), hits


def route(text):
    scored = []
    for r in RULES:
        n, hits = score(text, r)
        if n:
            scored.append((n, r, hits))
    if not scored:
        return {
            "task": text,
            "layers": ["L1"],
            "primary": "L1",
            "matched": [],
            "reason": "未命中规则，按最省路径试本地模型；质量不够再升级",
            "action": "先打 8400 试一次，输出不满意再拆或升级",
            "fallback": "本机 1.5B 一次不超过 800 字输出",
        }

    scored.sort(key=lambda x: (-x[0], [r["id"] for r in RULES].index(x[1]["id"])))
    top_n = scored[0][0]
    top = [s for s in scored if s[0] == top_n]

    layers = []
    matched = []
    for n, r, hits in scored:
        if r["layer"] not in layers:
            layers.append(r["layer"])
        matched.append({"rule": r["id"], "layer": r["layer"], "hits": hits, "why": r["why"]})

    primary = top[0][1]["layer"]
    # 层级排序 L3 > L2 > L1 > L0，主判定取最高
    order = {"L3": 3, "L2": 2, "L1": 1, "L0": 0}
    layers_sorted = sorted(set(layers), key=lambda x: -order[x])
    primary = layers_sorted[0]

    # 理由与做法取主判定层中命中最多的一条，避免混合任务被后置环节抢走解释
    primary_rule = next(s[1] for s in scored if s[1]["layer"] == primary)

    hint = ""
    for (a, b), msg in PIPELINE_HINT.items():
        if a in layers_sorted and b in layers_sorted:
            hint = msg
            break

    return {
        "task": text,
        "primary": primary,
        "layers": layers_sorted,
        "matched": matched,
        "reason": primary_rule["why"],
        "action": primary_rule["action"],
        "pipeline": hint,
        "fallback": {
            "L2": "断供时降级：拆小节交 L1，或整件挂起进任务栈",
            "L1": "质量不够：拆成更小块，或升级 L2（消耗额度）",
            "L0": "脚本写不出来：说明规则还没理清，先补规则再写",
            "L3": "只能本人办，模型只备材料",
        }.get(primary, ""),
    }


def render(res):
    name, desc, supply = LAYER_INFO[res["primary"]]
    lines = []
    lines.append("任务：" + res["task"])
    lines.append("")
    lines.append(f"判定：{res['primary']} · {name}")
    lines.append(f"能力：{desc}")
    lines.append(f"断供：{supply}")
    lines.append(f"理由：{res['reason']}")
    lines.append(f"做法：{res['action']}")
    if res.get("pipeline"):
        lines.append(f"流水线：{res['pipeline']}")
    if len(res["layers"]) > 1:
        lines.append(f"涉及层：{' → '.join(res['layers'])}")
    if res.get("fallback"):
        lines.append(f"降级：{res['fallback']}")
    if res["matched"]:
        lines.append("")
        lines.append("命中：")
        for m in res["matched"]:
            lines.append(f"  - {m['rule']} ({m['layer']}) ← {'、'.join(m['hits'])}")
    return "\n".join(lines)


def print_rules():
    print("层级说明")
    print("-" * 60)
    for k in ["L0", "L1", "L2", "L3"]:
        n, d, s = LAYER_INFO[k]
        print(f"{k}  {n:<10} {d:<28} {s}")
    print()
    print("规则表（顺序即优先级）")
    print("-" * 60)
    for r in RULES:
        print(f"[{r['layer']}] {r['id']:<14} {r['name']}")
        print(f"      关键词：{' / '.join(r['keywords'])}")
        print(f"      判据：{r['why']}")


def main():
    ap = argparse.ArgumentParser(description="任务分流器：判定一件活该走 L0/L1/L2/L3")
    ap.add_argument("task", nargs="*", help="任务描述")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--rules", action="store_true", help="打印规则表")
    args = ap.parse_args()

    if args.rules:
        print_rules()
        return 0

    text = " ".join(args.task).strip()
    if not text:
        print("给一句任务描述，例如：route_task.py \"把这批文件批量改名\"", file=sys.stderr)
        return 2

    res = route(text)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
