#!/usr/bin/env python3
"""底本覆盖率与引用率实测（可复跑）

用途：回答「底本到底收了多少、文档到底用了多少」这两个可测问题，
      给「完整性」划一条能证的线，而不是口头保证。

三个指标：
  1. 段落规模 paras      —— 底本里 >=40 字的段落数（近似的「可引用单元」）
  2. 引用率 cite_rate    —— 随机抽样 200 段，其中前 30 字原样出现在 docs/*.md 的比例
  3. 轮数 THINK          —— DeepSeek 页里「已思考（用时 …）」出现次数，近似 AI 轮数

用法： python3 tools/audit/source_coverage.py [--seed 7]
"""
import glob, os, random, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCS = os.path.join(ROOT, 'docs')
SRC_GLOBS = ['sources/deepseek-2026/*.txt', 'sources/doubao-2026-03/*.txt', 'sources/doubao-2026-12/*.txt']
SAMPLE = 200
MINLEN = 40
KEYLEN = 30

def main():
    seed = 7
    if '--seed' in sys.argv:
        seed = int(sys.argv[sys.argv.index('--seed') + 1])
    random.seed(seed)

    docs_text = []
    for p in glob.glob(os.path.join(DOCS, '*.md')):
        docs_text.append(open(p, encoding='utf-8', errors='replace').read())
    docs = '\n'.join(docs_text)

    print(f'docs 语料 {len(docs_text)} 篇 / {len(docs)} 字符；抽样 seed={seed}，每份至多 {SAMPLE} 段，比对键长 {KEYLEN}')
    print(f'{"file":46s} {"paras":>6s} {"samp":>5s} {"cited":>5s} {"rate":>7s} {"THINK":>6s}')
    tp = ts = tc = 0
    for pat in SRC_GLOBS:
        for path in sorted(glob.glob(os.path.join(ROOT, pat))):
            t = open(path, encoding='utf-8', errors='replace').read()
            paras = [x.strip() for x in re.split(r'\n{1,}', t) if len(x.strip()) >= MINLEN]
            think = len(re.findall(r'已思考（用时', t))
            if not paras:
                print(f'{os.path.basename(path):46s} {0:6d} {0:5d} {0:5d} {"-":>7s} {think:6d}')
                continue
            samp = random.sample(paras, min(SAMPLE, len(paras)))
            cited = sum(1 for s in samp if s[:KEYLEN] in docs)
            tp += len(paras); ts += len(samp); tc += cited
            print(f'{os.path.basename(path):46s} {len(paras):6d} {len(samp):5d} {cited:5d} {cited/len(samp):6.1%} {think:6d}')
    print(f'{"TOTAL":46s} {tp:6d} {ts:5d} {tc:5d} {tc/ts:6.1%}')

if __name__ == '__main__':
    main()
