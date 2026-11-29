r"""术语表提取：从 RPG Maker 游戏与待翻译文本中生成术语表。

两种来源：
  1. 游戏数据（Actors.json 等）——确定的人名/昵称，可信度最高
  2. 待翻译文本——按出现频率提取疑似专有名词（片假名串、带「」的人名）

输出格式：{"原文": "", "原文2": ""}，值留空等你或 AI 填写译名。
也可用 --translate 调用 AI 直接填译名（需 API Key）。

用法：
  python glossary_extract.py <游戏目录> <待翻译.json> -o 术语表.json
  python glossary_extract.py <游戏目录> <待翻译.json> -o 术语表.json --min-count 5
"""

import argparse
import json
import os
import re
import sys
from collections import Counter

# 片假名串（常见人名/技能名/地名），2-12 字符
KATAKANA_RE = re.compile(r"[\u30A0-\u30FFー]{2,12}")
# 「」内的短串，可能是人名或称呼
QUOTED_RE = re.compile(r"「([^」\n]{1,12})」")
# 纯假名/汉字但过短的排除词
STOP = {
    "これ", "それ", "あれ", "ここ", "そこ", "どこ", "です", "ます", "した", "して",
    "ある", "いる", "なる", "よう", "こと", "もの", "ため", "ところ", "さん",
}


def load_game_names(game_dir):
    """从游戏 data 目录提取确定的人名/昵称。"""
    names = {}
    data_dir = os.path.join(game_dir, "data")
    if not os.path.isdir(data_dir):
        data_dir = os.path.join(game_dir, "www", "data")
    if not os.path.isdir(data_dir):
        return names

    # Actors: name / nickname
    p = os.path.join(data_dir, "Actors.json")
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                for a in json.load(f):
                    if not isinstance(a, dict):
                        continue
                    for key in ("name", "nickname"):
                        v = (a.get(key) or "").strip()
                        if v and v.isprintable():
                            names[v] = ""
        except Exception:
            pass

    # 装备/技能/道具/敌人名：这些是确定的专有名词
    for fname, fields in (
        ("Weapons.json", ("name",)),
        ("Armors.json", ("name",)),
        ("Items.json", ("name",)),
        ("Skills.json", ("name",)),
        ("States.json", ("name",)),
        ("Enemies.json", ("name",)),
        ("Classes.json", ("name",)),
    ):
        p = os.path.join(data_dir, fname)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                for item in json.load(f):
                    if not isinstance(item, dict):
                        continue
                    for key in fields:
                        v = (item.get(key) or "").strip()
                        # 只要含假名或汉字的，排除纯数字/符号
                        if v and re.search(r"[\u3040-\u30FF\u4E00-\u9FFF]", v):
                            names.setdefault(v, "")
        except Exception:
            pass
    return names


def _looks_like_name(word):
    """排除感叹词、拟声词、语气碎片，只保留像专有名词的。"""
    if len(word) < 2 or len(word) > 8:
        return False
    # 含感叹号/问号/省略号/心形等符号的是语气碎片
    if re.search(r"[！？!?…❤♥♪・、。,\s]", word):
        return False
    # 纯平假名多为口语词，专有名词通常是片假名或汉字
    if re.fullmatch(r"[\u3040-\u309F]{2,}", word):
        return False
    return True


def extract_candidates(texts, min_count=3, limit=300):
    """从待翻译文本中按频率提取疑似专有名词。"""
    kata = Counter()
    quoted = Counter()
    for t in texts:
        for m in KATAKANA_RE.findall(t):
            if m not in STOP and _looks_like_name(m):
                kata[m] += 1
        for m in QUOTED_RE.findall(t):
            m = m.strip()
            if m and m not in STOP and _looks_like_name(m) \
                    and re.search(r"[\u3040-\u30FF\u4E00-\u9FFF]", m):
                quoted[m] += 1

    result = {}
    # 引用内容权重更高（通常是称呼/专名）
    for word, cnt in quoted.most_common(limit):
        if cnt >= max(2, min_count // 2):
            result[word] = ""
    for word, cnt in kata.most_common(limit):
        if cnt >= min_count and word not in result:
            result[word] = ""
    return result


def main():
    ap = argparse.ArgumentParser(description="提取术语表")
    ap.add_argument("game_dir", help="游戏根目录（用于读 Actors 等数据）")
    ap.add_argument("pending_json", help="待翻译 JSON（{原文:原文}）")
    ap.add_argument("-o", "--output", default="glossary.json", help="输出术语表路径")
    ap.add_argument("--min-count", type=int, default=3,
                    help="片假名候选最低出现次数，默认 3")
    ap.add_argument("--no-game", action="store_true", help="不读游戏数据，只从文本提取")
    args = ap.parse_args()

    if not os.path.isfile(args.pending_json):
        print(f"错误：待翻译文件不存在：{args.pending_json}")
        sys.exit(1)

    with open(args.pending_json, encoding="utf-8") as f:
        texts = list(json.load(f).keys())

    names = {}
    if not args.no_game and os.path.isdir(args.game_dir):
        names = load_game_names(args.game_dir)
        print(f"游戏数据中提取到 {len(names)} 个专有名词")

    candidates = extract_candidates(texts, args.min_count)
    print(f"文本中提取到 {len(candidates)} 个候选")

    # 游戏数据优先，文本候补
    glossary = {}
    for k in names:
        glossary[k] = ""
    for k in candidates:
        glossary.setdefault(k, "")

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(glossary, f, ensure_ascii=False, indent=2)

    print(f"术语表已生成：{args.output}")
    print(f"共 {len(glossary)} 条（游戏数据 {len(names)} + 文本候选 {len(candidates)}）")
    print("译名留空，填写后用 --glossary 传给翻译脚本")
    print(f"GLOSSARY_RESULT total={len(glossary)} game={len(names)} text={len(candidates)}")


if __name__ == "__main__":
    main()
