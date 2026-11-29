r"""两阶段翻译的精修阶段：对低质量译文用强模型重翻。

流程：
  1. 用 quality_report 的规则给每条译文打分（未翻译/残留假名/长度异常等）
  2. 只挑出有问题的条目，用指定模型重新翻译
  3. 合并回原文件，保留其余译文

用法：
  python refine.py <翻译.json> -o 输出.json --base-url ... --model ...
  python refine.py <翻译.json> --dry-run   # 只看有多少条需要精修
"""

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from openai import OpenAI
except ImportError:
    print("缺少依赖：请先运行 pip install openai")
    sys.exit(1)

import quality_report as qr

CTRL_RE = re.compile(r"\\[A-Za-z]\d*(?:\[[^\]]*\])?|\{[^}]*\}")
KANA_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")

SYSTEM_PROMPT = """你是资深游戏本地化审校。用户会给出「原文 → 有问题的译文」，
请重新翻译，输出高质量译文。

规则：
1. 每条输出一行，与输入行数、顺序严格一致。
2. 只输出译文，不要编号、不要解释。
3. 控制符、变量、占位符原样保留（如 \\F5[luna100]、{0}、\\n）。
4. 人名、术语保持与上下文一致。
5. 语气自然，符合游戏场景。
"""


def score_entry(src, dst, glossary=None):
    """返回问题标签列表，空表示质量合格。"""
    return qr.classify(src, dst, glossary)


def build_batch(items):
    """把待精修条目拼成 prompt 正文。"""
    lines = []
    for src, dst in items:
        s = src.replace("\n", "\\n")
        d = str(dst).replace("\n", "\\n")
        lines.append(f"原文：{s}\n旧译：{d}")
    return "\n---\n".join(lines)


def refine_batch(client, model, items, glossary, retries=3):
    """精修一批，返回与原顺序一致的译文列表。"""
    body = build_batch(items)
    prompt = SYSTEM_PROMPT
    if glossary:
        lines = [f"{k} → {v}" for k, v in glossary.items() if v][:100]
        if lines:
            prompt += "\n【术语表·强制】\n" + "\n".join(lines)

    last_err = None
    for attempt in range(retries):
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": prompt},
                          {"role": "user", "content": body}],
                temperature=0.3)
            out = (resp.choices[0].message.content or "").strip()
            lines = [l.strip() for l in out.split("\n") if l.strip()]
            if len(lines) != len(items):
                raise ValueError(f"返回 {len(lines)} 行，应为 {len(items)} 行")
            return lines
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"精修失败：{last_err}")


def main():
    ap = argparse.ArgumentParser(description="精修低质量译文")
    ap.add_argument("input", help="翻译 JSON")
    ap.add_argument("-o", "--output", help="输出 JSON（默认覆盖输入）")
    ap.add_argument("--base-url", default=os.getenv(
        "TRANSLATE_BASE_URL", "https://api.deepseek.com/v1"))
    ap.add_argument("--model", default=os.getenv("TRANSLATE_MODEL", "deepseek-chat"))
    ap.add_argument("--glossary", help="术语表")
    ap.add_argument("--batch-size", type=int, default=10)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true", help="只统计不翻译")
    ap.add_argument("--types", default="untranslated,kana",
                    help="要精修的问题类型，逗号分隔："
                         "untranslated,kana,ctrl_lost,length,empty,glossary")
    args = ap.parse_args()

    if not os.path.isfile(args.input):
        print(f"错误：文件不存在：{args.input}")
        sys.exit(1)

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    glossary = {}
    if args.glossary and os.path.isfile(args.glossary):
        with open(args.glossary, encoding="utf-8") as f:
            glossary = {k: v for k, v in json.load(f).items() if v}

    # 英文 key → 中文标签（classify 返回的是中文标签）
    want_keys = {t.strip() for t in args.types.split(",") if t.strip()}
    want_labels = {qr.ISSUE_LABELS[k] for k in want_keys if k in qr.ISSUE_LABELS}

    # 找需要精修的条目
    targets = []
    for src, dst in data.items():
        tags = score_entry(src, dst, glossary)
        if not tags:
            continue
        if want_labels and not (set(tags) & want_labels):
            continue
        targets.append((src, dst))

    print(f"总条目 {len(data)}，需要精修 {len(targets)} 条")
    if args.dry_run:
        from collections import Counter
        c = Counter()
        for src, dst in targets:
            for t in score_entry(src, dst, glossary):
                c[t] += 1
        for k, v in c.most_common():
            print(f"  {qr.ISSUE_LABELS.get(k, k)}：{v}")
        print(f"REFINE_DRY total={len(data)} targets={len(targets)}")
        return
    if not targets:
        print("没有需要精修的条目。")
        return

    api_key = os.getenv("TRANSLATE_API_KEY")
    if not api_key:
        print("错误：请先设置环境变量 TRANSLATE_API_KEY")
        sys.exit(1)

    client = OpenAI(api_key=api_key, base_url=args.base_url)
    out_path = args.output or args.input

    # 分批
    batches = [targets[i:i + args.batch_size]
               for i in range(0, len(targets), args.batch_size)]
    done = 0
    failed = 0
    started = time.time()

    def run(chunk):
        return refine_batch(client, args.model, chunk, glossary)

    if args.workers <= 1:
        results = [(b, run(b)) for b in batches]
    else:
        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run, b): b for b in batches}
            for fut in as_completed(futs):
                b = futs[fut]
                try:
                    results.append((b, fut.result()))
                except Exception as e:
                    print(f"批次失败：{e}")
                    failed += len(b)

    for chunk, translated in results:
        for (src, old), new in zip(chunk, translated):
            data[src] = new
        done += len(chunk)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"REFINE done={done} total={len(targets)} failed={failed}",
              flush=True)
        print(f"进度 {done}/{len(targets)}")

    elapsed = time.time() - started
    print(f"精修完成：{out_path}")
    print(f"REFINE_RESULT total={len(targets)} done={done} "
          f"failed={failed} elapsed={elapsed:.0f}")


if __name__ == "__main__":
    main()
