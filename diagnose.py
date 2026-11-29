r"""游戏状态诊断：判断引擎类型、加密情况、可翻译性，给出建议。

用法：
  python diagnose.py <游戏目录>
  python diagnose.py <游戏目录> --json
"""

import argparse
import json
import os

# 引擎特征文件 → 引擎名
ENGINE_MARKS = [
    ("js/rmmz_core.js", "RPG Maker MZ"),
    ("js/rpg_core.js", "RPG Maker MV"),
    ("RPG_RT.ldb", "RPG Maker 2000/2003"),
    ("nw.dll", "NW.js 打包"),
    ("www", "MV/MZ（www 目录）"),
]
# 注意：不能凭 Game.ini 判定 XP/VX/VXAce——Wolf RPG Editor 也用 Game.ini。
# 真正的判据是 Data 目录里是 .rvdata/.rvdata2/.rxdata 还是 .wolf。


def find_data_dir(game_dir):
    """定位 data 目录（MV 在 www/data，MZ 在 data）。"""
    for rel in ("data", os.path.join("www", "data")):
        p = os.path.join(game_dir, rel)
        if os.path.isdir(p):
            return p
    return None


def check(game_dir):
    info = {
        "dir": os.path.abspath(game_dir),
        "exists": os.path.isdir(game_dir),
        "engines": [],
        "data_dir": None,
        "data_kind": None,
        "encrypted": [],
        "warnings": [],
        "ok": False,
        "suggestion": "",
    }

    if not info["exists"]:
        info["suggestion"] = "游戏目录不存在，请检查路径"
        return info

    # 引擎识别
    for rel, name in ENGINE_MARKS:
        p = os.path.join(game_dir, rel.replace("/", os.sep))
        if os.path.exists(p):
            info["engines"].append(name)

    # data 目录：先区分 MV/MZ（json）、XP系（rvdata）、Wolf（wolf）
    data = find_data_dir(game_dir)
    info["data_dir"] = data
    if data:
        json_files = [f for f in os.listdir(data) if f.endswith(".json")]
        rv_files = [f for f in os.listdir(data)
                    if f.lower().endswith((".rvdata", ".rvdata2", ".rxdata"))]
        wolf_files = [f for f in os.listdir(data) if f.lower().endswith(".wolf")]
        if wolf_files and not rv_files and "System.json" not in json_files:
            info["data_kind"] = "wolf"
            info["engines"].append("Wolf RPG Editor")
            info["warnings"].append(
                f"这是 Wolf RPG Editor（{len(wolf_files)} 个 .wolf 文件），"
                "本工具链不支持；可用 MTool 或 LinguaGacha 处理")
        elif rv_files and "System.json" not in json_files:
            # XP/VX/VXAce：Data 目录里是 .rvdata / .rvdata2
            info["data_kind"] = "rvdata"
            info["rv_count"] = len(rv_files)
            # 按扩展名区分具体版本
            if any(f.lower().endswith(".rvdata2") for f in rv_files):
                ver = "RPG Maker VX Ace"
            elif any(f.lower().endswith(".rvdata") for f in rv_files):
                ver = "RPG Maker XP/VX"
            else:
                ver = "RPG Maker XP/VX/VXAce"
            if ver not in info["engines"]:
                info["engines"].append(ver)
            info["warnings"].append(
                f"XP/VX/VXAce 结构（{len(rv_files)} 个 rvdata 文件）；"
                "rvpacker 会直接读写 Data 目录")
            if not any(f.lower().startswith("system") for f in rv_files):
                info["warnings"].append("缺少 System.rvdata，可能不完整")
            info["has_system"] = any(f.lower().startswith("system")
                                     for f in rv_files)
        else:
            has_system = os.path.exists(os.path.join(data, "System.json"))
            info["data_kind"] = "json"
            info["json_count"] = len(json_files)
            info["has_system"] = has_system
            if not has_system:
                info["warnings"].append("data 目录缺少 System.json，可能不是标准 MV/MZ 结构")
            if len(json_files) < 10:
                info["warnings"].append(f"data 目录只有 {len(json_files)} 个 JSON，可能不完整")
    else:
        # 找加密特征
        for f in os.listdir(game_dir):
            low = f.lower()
            if low.endswith((".rgssad", ".rgss2a", ".rgss3a")):
                info["encrypted"].append(f)
        if info["encrypted"]:
            info["data_kind"] = "rgss"
            info["warnings"].append(
                "检测到 RGSS 加密归档，rvpacker 会在 read 时自动解密")

    # MV/MZ 资源加密（只影响图片音频，不影响文本）
    img_dir = os.path.join(game_dir, "img")
    if os.path.isdir(img_dir):
        enc = [f for f in os.listdir(img_dir) if f.endswith((".rpgmvp", ".png_"))]
        if enc:
            info["warnings"].append(
                f"图片资源加密（{len(enc)} 个 .rpgmvp），不影响文本翻译")

    # 字体
    fonts_dir = os.path.join(game_dir, "fonts")
    if not os.path.isdir(fonts_dir):
        fonts_dir = os.path.join(game_dir, "www", "fonts")
    if os.path.isdir(fonts_dir):
        zh = [f for f in os.listdir(fonts_dir)
              if "zh" in f.lower() or "sc" in f.lower() or "cn" in f.lower()]
        if zh:
            info["fonts"] = zh
        else:
            info["warnings"].append("未发现中文字体，汉化后可能显示方块（可自动安装）")

    # 结论
    if info["data_kind"] == "wolf":
        info["ok"] = False
        info["suggestion"] = ("Wolf RPG Editor 游戏，本工具链不支持；"
                              "建议用 MTool 或 LinguaGacha")
    elif info["data_kind"] == "json" and info.get("has_system"):
        info["ok"] = True
        info["suggestion"] = "可以直接翻译写回（标准未加密结构）"
    elif info["data_kind"] == "rvdata":
        info["ok"] = bool(info.get("has_system"))
        info["suggestion"] = ("可以翻译写回（XP/VX/VXAce）；"
                              "注意中文字体需在 Game.ini 手动配置，本工具不自动注入")
    elif info["data_kind"] == "rgss":
        info["ok"] = True
        info["suggestion"] = "可以翻译，rvpacker 会自动解密 RGSS 归档"
    elif not info["engines"]:
        info["suggestion"] = "未识别到 RPG Maker 特征，可能不是目标引擎"
    else:
        info["suggestion"] = "结构不完整，建议先确认是否为完整游戏目录"

    return info


def print_report(info):
    print(f"游戏目录：{info['dir']}")
    print(f"引擎识别：{', '.join(info['engines']) or '未识别'}")
    print(f"data 目录：{info['data_dir'] or '未找到'}")
    if info.get("json_count") is not None:
        print(f"数据文件：{info['json_count']} 个 JSON，"
              f"System.json {'存在' if info.get('has_system') else '缺失'}")
    if info["encrypted"]:
        print(f"加密归档：{', '.join(info['encrypted'])}")
    if info.get("fonts"):
        print(f"中文字体：{', '.join(info['fonts'][:3])}")
    if info["warnings"]:
        print("提示：")
        for w in info["warnings"]:
            print(f"  - {w}")
    print(f"结论：{info['suggestion']}")
    print(f"DIAGNOSE ok={str(info['ok']).lower()} "
          f"engine={','.join(info['engines']) or 'unknown'} "
          f"data_kind={info['data_kind'] or 'none'}")


def main():
    ap = argparse.ArgumentParser(description="诊断 RPG Maker 游戏目录")
    ap.add_argument("game_dir", help="游戏根目录")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    info = check(args.game_dir)
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print_report(info)


if __name__ == "__main__":
    main()
