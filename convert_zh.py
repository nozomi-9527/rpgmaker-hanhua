r"""简繁转换：把翻译 JSON 的译文在简体/繁体之间转换。

只转换译文（value），不动原文键（key），保证翻译文件仍能匹配游戏文本。

用法：
  python convert_zh.py <翻译.json> [-o 输出.json] --to tw
  --to: s2t（简→繁）、t2s（繁→简）、s2tw（简→台繁）、tw2s（台繁→简）
"""

import argparse
import json
import os
import sys

try:
    import opencc
except ImportError:
    print("缺少依赖：请先运行 pip install opencc-python-reimplemented")
    sys.exit(1)


CONFIGS = {
    "s2t": "s2t",      # 简 → 繁
    "t2s": "t2s",      # 繁 → 简
    "s2tw": "s2tw",    # 简 → 台湾正体
    "tw2s": "tw2s",    # 台湾正体 → 简
    "s2hk": "s2hk",    # 简 → 香港繁体
}


def main():
    ap = argparse.ArgumentParser(description="简繁转换翻译文件")
    ap.add_argument("input", help="翻译 JSON")
    ap.add_argument("-o", "--output", help="输出 JSON（默认同名加后缀）")
    ap.add_argument("--to", default="t2s", choices=list(CONFIGS),
                    help="转换方向，默认 t2s（繁→简）")
    args = ap.parse_args()

    if not os.path.isfile(args.input):
        print(f"错误：文件不存在：{args.input}")
        sys.exit(1)

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    conv = opencc.OpenCC(CONFIGS[args.to])
    converted = 0
    out = {}
    for k, v in data.items():
        if isinstance(v, str) and v and v != k:
            nv = conv.convert(v)
            if nv != v:
                converted += 1
            out[k] = nv
        else:
            out[k] = v

    target = args.output or (
        os.path.splitext(args.input)[0] + f"_{args.to}.json")
    with open(target, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"方向：{args.to}，共 {len(data)} 条，实际转换 {converted} 条")
    print(f"已保存：{target}")
    print(f"CONVERT_RESULT total={len(data)} converted={converted} to={args.to}")


if __name__ == "__main__":
    main()
