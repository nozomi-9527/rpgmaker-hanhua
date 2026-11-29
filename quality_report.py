r"""质量报告：检查 MTool 翻译文件的质量问题。

检查项：
  1. 未翻译（译文 == 原文）
  2. 残留日文假名（译文里还有平假名/片假名，通常是漏翻）
  3. 控制符丢失（原文有 \F[..] 等，译文里没有）
  4. 长度异常（译文长度不到原文 20%，或超过 300%）
  5. 空译文

用法：
  python quality_report.py <翻译.json> [-o 报告.txt] [--glossary 术语表.json]
"""

import argparse
import json
import os
import re
import sys

CTRL_RE = re.compile(r"\\[A-Za-z]\d*(?:\[[^\]]*\])?|\{[^}]*\}")
KANA_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")
CJK_RE = re.compile(r"[\u4E00-\u9FFF]")


ISSUE_LABELS = {
    "untranslated": "未翻译",
    "kana": "残留假名",
    "ctrl_lost": "控制符丢失",
    "length": "长度异常",
    "empty": "空译文",
    "glossary": "术语不一致",
}


def classify(src, dst, glossary=None):
    """判断单条译文的问题类型，返回标签列表（空列表表示正常）。"""
    tags = []
    if not isinstance(dst, str):
        return ["空译文"]
    if dst.strip() == "":
        return ["空译文"]
    if dst == src:
        if not KANA_RE.search(src) and CJK_RE.search(src) and len(src) <= 8:
            return []  # 中日同形纯汉字，不需翻译
        return ["未翻译"]

    if KANA_RE.search(src) and KANA_RE.search(dst):
        tags.append("残留假名")

    if len(CTRL_RE.findall(src)) > len(CTRL_RE.findall(dst)):
        tags.append("控制符丢失")

    if len(src) >= 6:
        ratio = len(dst) / len(src)
        if ratio < 0.2 or ratio > 3.0:
            tags.append("长度异常")

    if glossary:
        for term, expect in glossary.items():
            if term in src and expect and expect not in dst:
                tags.append("术语不一致")
                break
    return tags


def analyze(tr, glossary=None):
    total = 0
    issues = {k: [] for k in ("untranslated", "kana", "ctrl_lost",
                              "length", "empty", "glossary")}

    for src, dst in tr.items():
        total += 1
        if not isinstance(dst, str):
            issues["empty"].append((src, "", "译文不是字符串"))
            continue
        if dst.strip() == "":
            issues["empty"].append((src, dst, "空译文"))
            continue
        if dst == src:
            # 原文是纯汉字且中日同形（如「老人」「教会」），本来就不必翻，不算问题
            if not KANA_RE.search(src) and CJK_RE.search(src) and len(src) <= 8:
                continue
            issues["untranslated"].append((src, dst, "译文与原文相同"))
            continue

        # 残留假名：原文有假名，译文也还有假名（排除刻意保留的拟声词）
        if KANA_RE.search(src) and KANA_RE.search(dst):
            if not CJK_RE.search(dst):
                issues["kana"].append((src, dst, "译文仍为纯假名"))
            else:
                issues["kana"].append((src, dst, "译文残留假名"))

        # 控制符丢失
        src_ctrl = CTRL_RE.findall(src)
        dst_ctrl = CTRL_RE.findall(dst)
        if len(src_ctrl) > len(dst_ctrl):
            issues["ctrl_lost"].append(
                (src, dst, f"控制符 {len(src_ctrl)}→{len(dst_ctrl)}"))

        # 长度异常
        if len(src) >= 6:
            ratio = len(dst) / len(src)
            if ratio < 0.2:
                issues["length"].append((src, dst, f"过短 {ratio:.0%}"))
            elif ratio > 3.0:
                issues["length"].append((src, dst, f"过长 {ratio:.0%}"))

        # 术语不一致：术语表里给了译名，但译文没用
        if glossary:
            for term, expect in glossary.items():
                if term in src and expect and expect not in dst:
                    issues["glossary"].append(
                        (src, dst, f"术语「{term}」应为「{expect}」"))
                    break

    return total, issues


def write_report(total, issues, path, glossary):
    lines = ["# 翻译质量报告", ""]
    lines.append(f"总条目：{total}")
    lines.append("")
    lines.append("## 问题统计")
    labels = {
        "untranslated": "未翻译（译文=原文）",
        "kana": "残留日文假名",
        "ctrl_lost": "控制符丢失",
        "length": "长度异常",
        "empty": "空译文",
        "glossary": "术语不一致",
    }
    for k, label in labels.items():
        lines.append(f"- {label}：{len(issues[k])} 条")
    ok = total - sum(len(v) for v in issues.values())
    lines.append(f"- 疑似正常：约 {max(0, ok)} 条")
    lines.append("")

    for k, label in labels.items():
        items = issues[k]
        if not items:
            continue
        lines.append(f"## {label}（{len(items)} 条，最多显示 50 条）")
        lines.append("")
        for src, dst, reason in items[:50]:
            lines.append(f"- [{reason}]")
            lines.append(f"  原文：{src[:120]}")
            lines.append(f"  译文：{dst[:120]}")
        if len(items) > 50:
            lines.append(f"  …… 另有 {len(items) - 50} 条未显示")
        lines.append("")

    text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return text


def main():
    ap = argparse.ArgumentParser(description="生成翻译质量报告")
    ap.add_argument("input", help="翻译 JSON")
    ap.add_argument("-o", "--output", help="报告输出路径（默认同名 .report.txt）")
    ap.add_argument("--glossary", help="术语表 JSON，用于检查术语一致性")
    args = ap.parse_args()

    if not os.path.isfile(args.input):
        print(f"错误：文件不存在：{args.input}")
        sys.exit(1)

    with open(args.input, encoding="utf-8") as f:
        tr = json.load(f)

    glossary = None
    if args.glossary and os.path.isfile(args.glossary):
        with open(args.glossary, encoding="utf-8") as f:
            glossary = {k: v for k, v in json.load(f).items() if v}

    total, issues = analyze(tr, glossary)
    out = args.output or (os.path.splitext(args.input)[0] + ".report.txt")
    write_report(total, issues, out, glossary)

    print(f"总条目：{total}")
    for k, label in (("untranslated", "未翻译"), ("kana", "残留假名"),
                     ("ctrl_lost", "控制符丢失"), ("length", "长度异常"),
                     ("empty", "空译文"), ("glossary", "术语不一致")):
        print(f"  {label}：{len(issues[k])}")
    print(f"报告已保存：{out}")
    print(f"REPORT total={total} untranslated={len(issues['untranslated'])} "
          f"kana={len(issues['kana'])} ctrl_lost={len(issues['ctrl_lost'])} "
          f"length={len(issues['length'])} empty={len(issues['empty'])} "
          f"glossary={len(issues['glossary'])}")


if __name__ == "__main__":
    main()
