r"""RPG Maker MV/MZ 一键永久汉化工具。

把游戏目录 + MTool 翻译文件放进去，自动完成：
  提取原文 -> 精确/片段桥接译文 -> 写回游戏文件 -> 生成可玩目录

用法：
  python 一键汉化.py "<游戏目录>" "<MTool翻译.json>" "<输出目录>"

示例：
  python 一键汉化.py "E:\GAME\某游戏" "E:\GAME\某游戏\翻译文件.json" "E:\Nozomi\汉化输出"

说明：
  - 原游戏目录只读，不改
  - 输出目录是一个完整可玩的游戏副本，双击 Game.exe 即可，无需 MTool
  - 依赖：同目录下的 rvpacker-txt-rs.exe、mechanical_translation.py
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
EXE = os.path.join(HERE, "rvpacker-txt-rs.exe")
MECH = os.path.join(HERE, "mechanical_translation.py")
BANLIST = os.path.join(HERE, "禁翻表.json")          # 全局通用表
BANLIST_LOCAL = ".禁翻表.json"                        # 游戏目录专属表


def script_cmd(script_path, args):
    """构造调用子脚本的命令。

    源码模式：python -u 脚本.py ...
    打包模式：exe --script 脚本.py ...（frozen 后 sys.executable 是 exe 本身）
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--script", os.path.basename(script_path)] + args
    return [sys.executable, script_path] + args

SEP = "<#>"
CMT = "<!>"
BREAK = r"\\#"
MIN_COVER = 0.3  # 按有效文本（去控制符）计算的覆盖率阈值
# RPG Maker 控制符 / 变量占位符：不参与覆盖率计算
CTRL_RE = re.compile(r"\\[A-Za-z]\d*(?:\[[^\]]*\])?|\{[^{}]*\}")

# 自动识别：分隔线、纯符号、测试残留，这些不该翻译
# 例：-----オリジナル、===、***、--- 魔王 ---、@@@@
# 注意：不含「ー」（日文长音符号，拟声词结尾常见，如 ゴブリン拘束ーーー）
DECOR_CHARS = r"[-=*#~_─━＋+☆★■□◆◇※]"
TESTY_RE = re.compile(r"^(?:test|Test|TEST|あ|ア|test\d*|sample\d*)$")


def is_decorative(s):
    """判断是否为装饰性/测试文本（分隔线、纯符号行等）。

    换游戏时无需改表：分隔线形态高度相似，规则可通用。
    """
    if not s or not s.strip():
        return True
    t = s.strip()
    # 单个假名（「あ」「ア」）无翻译价值；
    # 但单个汉字（「水」「火」）是合法道具名，必须翻译
    if len(t) <= 1:
        return bool(re.fullmatch(r"[\u3040-\u30FF\s]", t))
    if TESTY_RE.match(t):
        return True
    # 无任何假名/汉字/字母（含全角字母、半角片假名）→ 纯符号或数字
    # 注意：汉字（水/火）、全角字母（ＨＰ）、半角片假名（ﾋﾞｸﾝ）都是
    # 正常游戏文本，必须翻译
    if not re.search(
            r"[A-Za-zＡ-Ｚａ-ｚ\u3040-\u30FF\uFF66-\uFF9F\u4E00-\u9FFF]", t):
        return True
    # 以分隔符开头（-----标题、=== 等），且符号占比 >= 30%
    if re.match(rf"^\s*{DECOR_CHARS}{{2,}}", t):
        sym = len(re.findall(DECOR_CHARS + r"|\s", t))
        if sym / len(t) >= 0.3:
            return True
    # 以分隔符结尾（--追加スキル--）
    if re.search(rf"{DECOR_CHARS}{{2,}}\s*$", t):
        sym = len(re.findall(DECOR_CHARS + r"|\s", t))
        if sym / len(t) >= 0.3:
            return True
    # 符号占比极高（>60%）
    sym = len(re.findall(DECOR_CHARS + r"|\s", t))
    if sym / len(t) > 0.6 and re.search(DECOR_CHARS, t):
        return True
    return False


# 加载禁翻表：全局表 + 游戏目录专属表（换游戏不用改全局表）
BANNED = set()
if os.path.isfile(BANLIST):
    try:
        with open(BANLIST, encoding="utf-8") as _f:
            BANNED = set(json.load(_f))
    except Exception:
        BANNED = set()


def load_banlist(game_dir):
    """合并全局表与游戏目录下的 .禁翻表.json。"""
    merged = set(BANNED)
    if game_dir:
        p = os.path.join(game_dir, BANLIST_LOCAL)
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    merged |= set(json.load(f))
            except Exception:
                pass
    return merged


# 插件参数 / 资源名 / 坐标等非玩家可见文本，不应计入覆盖率分母
PLUGIN_RE = re.compile(
    r"^<[A-Za-z][^>]*>$"                          # <AddEquipSlot:4, 1>
    r"|^[A-Za-z_][\w]*[-:][\w .,\-]*$"            # x-0 / speed:2
    r"|\.(?:png|ogg|m4a|jpg|jpeg|webp|ttf|otf)$"  # 画像-xxx.png
    r"|^[A-Za-z_]\w*=\S+$"                        # key=value
)


def is_game_text(s):
    """判断是否为玩家可见的文本（需要翻译且计入覆盖率）。

    含假名（含半角片假名）的才算是真文本；纯英文标识符、
    插件参数、资源路径、坐标等不计入。
    """
    if not s:
        return False
    if PLUGIN_RE.match(s.strip()):
        return False
    return bool(re.search(r"[\u3040-\u30FF\uFF66-\uFF9F]", s))


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run_tool(cmd, what="提取"):
    """执行外部工具，失败时输出其真实错误而不是只抛 traceback。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except FileNotFoundError:
        print(f"错误：找不到程序 {cmd[0]}")
        sys.exit(1)
    except Exception as e:
        print(f"错误：{what}时无法启动进程：{e}")
        sys.exit(1)

    if r.returncode != 0:
        print(f"错误：{what}失败（退出码 {r.returncode}）")
        err = (r.stderr or "").strip()
        out = (r.stdout or "").strip()
        if err:
            print("--- 错误详情 ---")
            print(err[-2000:])
        elif out:
            print("--- 输出 ---")
            print(out[-2000:])
        print(f"命令：{' '.join(str(x) for x in cmd[:4])} ...")
        sys.exit(1)
    return r


def build_index(tr):
    """按首字符建立片段索引，按长度降序。"""
    idx = {}
    for k in tr:
        if k:
            idx.setdefault(k[0], []).append(k)
    for v in idx.values():
        v.sort(key=len, reverse=True)
    return idx


def translate_text(s, tr, idx, banned=None):
    banned = banned if banned is not None else BANNED
    # 禁翻表：仅整条完全匹配时原样保留，避免短词误伤（如 test 命中大量文本）
    if s in banned:
        return s, "banned"
    # 自动识别装饰性文本（分隔线/纯符号/测试残留），换游戏也能自动生效
    if is_decorative(s):
        return s, "banned"
    if s in tr:
        return tr[s].replace("\n", BREAK), "exact"
    out = []
    pos = 0
    covered = 0
    while pos < len(s):
        best = None
        for k in idx.get(s[pos], ()):
            if len(k) <= len(s) - pos and s.startswith(k, pos):
                best = k
                break
        if best:
            out.append(tr[best].replace("\n", BREAK))
            covered += len(best)
            pos += len(best)
        else:
            out.append(s[pos])
            pos += 1
    # 覆盖率按"有效文本"计算：控制符/变量占位符本就应保留原文，
    # 不应因它们占比高而被误判为翻译不全。
    effective = len(CTRL_RE.sub("", s))
    if effective == 0:
        # 整条只有控制符，无需翻译
        return "".join(out), "fragment"
    if covered >= effective * MIN_COVER and covered > 0:
        return "".join(out), "fragment"
    return None, "miss"


def bridge(mtool_json, extract_dir, out_dir, banned=None):
    banned = banned if banned is not None else BANNED
    with open(mtool_json, encoding="utf-8") as f:
        d = json.load(f)
    tr = {k: v for k, v in d.items() if k != v}

    # 合并机械类人工译文
    mech_file = os.path.join(os.path.dirname(out_dir), "机械补充.json")
    if os.path.exists(MECH):
        run_tool(script_cmd(MECH, [mtool_json, mech_file]), "生成机械词典")
        with open(mech_file, encoding="utf-8") as f:
            tr = {k: v for k, v in json.load(f).items() if k != v}

    idx = build_index(tr)
    os.makedirs(out_dir, exist_ok=True)
    stats = {"total": 0, "exact": 0, "fragment": 0, "miss": 0,
             "banned": 0, "nontext": 0}

    for src_path in glob.glob(os.path.join(extract_dir, "*.txt")):
        name = os.path.basename(src_path)
        if name.startswith("."):
            continue
        out_lines = []
        with open(src_path, encoding="utf-8") as f:
            for raw in f:
                line = raw.rstrip("\n")
                if not line or line.startswith(CMT) or SEP not in line:
                    out_lines.append(line)
                    continue
                source, _ = line.split(SEP, 1)
                original = source.replace(BREAK, "\n")
                stats["total"] += 1
                t, kind = translate_text(original, tr, idx, banned)
                stats[kind] += 1
                # 非文本（插件参数/资源名/坐标）不计入覆盖率分母
                if kind == "miss" and not is_game_text(original):
                    stats["nontext"] += 1
                if kind == "banned":
                    # 禁翻：保留原行（右栏空），rvpacker 写回时保持原文
                    out_lines.append(line)
                elif t is not None:
                    out_lines.append(f"{source}{SEP}{t}")
                else:
                    out_lines.append(line)
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="") as f:
            f.write("\n".join(out_lines) + "\n")
    return stats


def backup_and_apply(game_dir, out_dir, write_out):
    """备份原文件后直接覆盖游戏目录。返回备份目录路径。"""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup_dir = os.path.join(out_dir, f"原文件备份_{stamp}")
    os.makedirs(backup_dir, exist_ok=True)

    manifest = {"time": stamp, "game": os.path.abspath(game_dir),
                "files": [], "added": []}

    # 备份并覆盖 rvpacker 输出的全部文件。
    # 不写死 data/js：MV/MZ 输出 data/*.json，XP/VX/VXAce 输出 Data/*.rvdata，
    # 2000/2003 输出 RPG_RT.ldb，统一按相对路径覆盖即可。
    out_root = os.path.join(write_out, "output")
    if os.path.isdir(out_root):
        for root, _dirs, files in os.walk(out_root):
            rel_dir = os.path.relpath(root, out_root)
            for name in files:
                src_f = os.path.join(root, name)
                rel = name if rel_dir == "." else os.path.join(rel_dir, name)
                dst_f = os.path.join(game_dir, rel)
                if os.path.isfile(dst_f):
                    bk = os.path.join(backup_dir, rel)
                    os.makedirs(os.path.dirname(bk), exist_ok=True)
                    shutil.copy2(dst_f, bk)
                    manifest["files"].append(rel.replace(os.sep, "/"))
                os.makedirs(os.path.dirname(dst_f), exist_ok=True)
                shutil.copy2(src_f, dst_f)

    # 备份 css（fontfix 会改它）
    for rel in ("css/game.css", "fonts/gamefont.css"):
        p = os.path.join(game_dir, rel.replace("/", os.sep))
        if os.path.isfile(p):
            bk = os.path.join(backup_dir, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(bk), exist_ok=True)
            shutil.copy2(p, bk)
            manifest["files"].append(rel)

    # 记录字体新增文件（还原时删除）
    font = os.path.join(game_dir, "fonts", FONT_NAME if "FONT_NAME" in globals() else "GameFont-zh.ttf")
    if os.path.exists(font):
        manifest["added"].append("fonts/GameFont-zh.ttf")

    with open(os.path.join(backup_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    log(f"  原文件已备份：{backup_dir}")
    log(f"  备份文件数：{len(manifest['files'])}")
    return backup_dir


def restore_from_backup(game_dir, backup_dir):
    """从备份还原原游戏文件。"""
    manifest_path = os.path.join(backup_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        print(f"错误：备份清单不存在：{manifest_path}")
        sys.exit(1)
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)

    for rel in manifest.get("files", []):
        src = os.path.join(backup_dir, rel.replace("/", os.sep))
        dst = os.path.join(game_dir, rel.replace("/", os.sep))
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

    for rel in manifest.get("added", []):
        p = os.path.join(game_dir, rel.replace("/", os.sep))
        if os.path.exists(p):
            os.remove(p)

    # 字体是覆盖后才由 fontfix 安装的，需主动清理
    font = os.path.join(game_dir, "fonts", "GameFont-zh.ttf")
    if os.path.exists(font):
        os.remove(font)

    # 清理 fontfix 留下的 .bak
    for rel in ("css/game.css", "fonts/gamefont.css"):
        p = os.path.join(game_dir, rel.replace("/", os.sep)) + ".bak"
        if os.path.exists(p):
            shutil.copy2(p, p[:-4])
            os.remove(p)

    print(f"已还原 {len(manifest.get('files', []))} 个文件，游戏恢复为汉化前状态")


def export_pending(game_dir, out_json, existing_json=None):
    """从游戏提取全部待翻译文本，导出为 MTool 格式的 {原文: 原文}。

    这是"为外部翻译导出文本"功能：不依赖 MTool，直接读游戏文件。
    existing_json 可选，用于跳过已有译文的条目。
    """
    banned = load_banlist(game_dir)
    work = os.path.join(os.path.dirname(out_json), "_work_export")
    extract = os.path.join(work, "extract")
    # 每次导出必须清理旧提取结果：rvpacker read 默认不覆盖已有翻译文件，
    # 复用目录会导致读到上一次（可能是另一个游戏/汉化版）的文本。
    if os.path.isdir(extract):
        shutil.rmtree(extract, ignore_errors=True)
    os.makedirs(extract, exist_ok=True)

    log("提取游戏原文中...")
    run_tool([EXE, "read", "-i", game_dir, "-o", extract], "提取游戏文本")
    extract_txt = os.path.join(extract, "translation")

    # 已有译文（可选）
    have = set()
    if existing_json and os.path.isfile(existing_json):
        with open(existing_json, encoding="utf-8") as f:
            have = {k for k, v in json.load(f).items() if k != v}

    # 检测源文本语言：若已是中文（无假名），说明这是二次导出（游戏已部分汉化），
    # 此时只导出仍含日文的条目，实现「迭代补翻」。
    all_lines = []
    for f in glob.glob(os.path.join(extract_txt, "*.txt")):
        if os.path.basename(f).startswith("."):
            continue
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line or line.startswith(CMT) or SEP not in line:
                    continue
                source = line.split(SEP, 1)[0]
                all_lines.append(source.replace(BREAK, "\n"))

    kana_re = re.compile(r"[\u3040-\u30FF\uFF66-\uFF9F]")
    # 判断是否已是中文：看「含假名的条目占比」。
    # 日文游戏通常 60%+ 的条目含假名；中文游戏接近 0%。
    # 不能用"无假名比例"判断——日文里大量纯汉字词（老人/教会）会误判。
    text_lines = [s for s in all_lines if len(s) >= 2]
    if text_lines:
        kana_ratio = sum(1 for s in text_lines if kana_re.search(s)) / len(text_lines)
        # 阈值 15%：原版日文约 90%+，已汉化约 5%，间隔很大
        already_zh = kana_ratio < 0.15
    else:
        already_zh = False

    pending = {}
    skipped = 0
    skipped_zh = 0
    for original in all_lines:
        if original in banned or is_decorative(original):
            skipped += 1
            continue
        if original in have:
            skipped += 1
            continue
        # 迭代补翻：已经是中文（无假名）的条目不再导出
        if already_zh and not kana_re.search(original):
            skipped_zh += 1
            continue
        pending[original] = original

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(pending, f, ensure_ascii=False, indent=2)

    log(f"待翻译 {len(pending)} 条，跳过 {skipped} 条（禁翻/已有译文）")
    if already_zh:
        log(f"检测到游戏已是中文：额外跳过 {skipped_zh} 条已汉化条目（迭代补翻）")
    log(f"已导出：{out_json}")
    print(f"EXPORT_RESULT pending={len(pending)} skipped={skipped} "
          f"skipped_zh={skipped_zh} already_zh={str(already_zh).lower()} "
          f"path={out_json}")


def merge_translation(translated_json, target_json):
    """把翻译结果合并进目标 MTool JSON（保留目标中已有的其他条目）。"""
    with open(translated_json, encoding="utf-8") as f:
        new = json.load(f)
    target = {}
    if os.path.isfile(target_json):
        with open(target_json, encoding="utf-8") as f:
            target = json.load(f)
    added = 0
    for k, v in new.items():
        if v and v != k:
            target[k] = v
            added += 1
    with open(target_json, "w", encoding="utf-8") as f:
        json.dump(target, f, ensure_ascii=False, indent=2)
    print(f"MERGE_RESULT added={added} total={len(target)}")
    return added


def run():
    dry_run = "--dry-run" in sys.argv
    inplace = "--inplace" in sys.argv
    restore = "--restore" in sys.argv
    export = "--export" in sys.argv
    merge = "--merge" in sys.argv
    iterate = "--iterate" in sys.argv
    args = [a for a in sys.argv[1:]
            if a not in ("--dry-run", "--inplace", "--restore", "--export",
                         "--merge", "--iterate")]

    if export:
        # 用法: --export <游戏目录> <输出json> [已有译文json]
        if len(args) not in (2, 3):
            print("用法: python 一键汉化.py --export <游戏目录> <输出json> [已有译文json]")
            sys.exit(1)
        if not os.path.isfile(EXE):
            print(f"错误：找不到 rvpacker-txt-rs.exe（应在 {HERE}）")
            sys.exit(1)
        if not os.path.isdir(args[0]):
            print(f"错误：游戏目录不存在：{args[0]}")
            sys.exit(1)
        export_pending(args[0], args[1], args[2] if len(args) == 3 else None)
        return

    if merge:
        # 用法: --merge <译文json> <目标json>
        if len(args) != 2:
            print("用法: python 一键汉化.py --merge <译文json> <目标json>")
            sys.exit(1)
        merge_translation(args[0], args[1])
        return

    if restore:
        if len(args) != 2:
            print("用法: python 一键汉化.py --restore <游戏目录> <备份目录>")
            sys.exit(1)
        restore_from_backup(args[0], args[1])
        return

    if len(args) != 3:
        print("用法: python 一键汉化.py [--dry-run] [--inplace] <游戏目录> <MTool翻译.json> <输出目录>")
        sys.exit(1)
    game_dir, mtool_json, out_dir = args

    if not os.path.isfile(EXE):
        print(f"错误：找不到 rvpacker-txt-rs.exe（应在 {HERE}）")
        sys.exit(1)
    if not os.path.isdir(game_dir):
        print(f"错误：游戏目录不存在：{game_dir}")
        sys.exit(1)
    if not os.path.isfile(mtool_json):
        print(f"错误：翻译文件不存在：{mtool_json}")
        sys.exit(1)

    work = os.path.join(out_dir, "_work")
    os.makedirs(work, exist_ok=True)
    extract = os.path.join(work, "extract")
    extract_txt = os.path.join(extract, "translation")
    translated = os.path.join(work, "translation")
    write_out = os.path.join(work, "write")
    os.makedirs(extract, exist_ok=True)
    os.makedirs(translated, exist_ok=True)
    os.makedirs(os.path.join(write_out, "translation"), exist_ok=True)

    log("步骤 1/5：提取游戏原文")
    run_tool([EXE, "read", "-i", game_dir, "-o", extract], "提取游戏文本")

    log("步骤 2/5：桥接 MTool 译文（精确 + 片段）")
    banned_set = load_banlist(game_dir)
    stats = bridge(mtool_json, extract_txt, translated, banned_set)
    total = stats["total"]
    hit = stats["exact"] + stats["fragment"]
    # 只统计"玩家可见文本"：排除禁翻、插件参数、资源名、坐标等
    text_total = max(1, total - stats["banned"] - stats["nontext"])
    rate = hit / text_total * 100
    log(f"  覆盖率：{hit}/{text_total} ({rate:.1f}%) "
        f"[精确 {stats['exact']} + 片段 {stats['fragment']}]")
    log(f"  已排除：禁翻 {stats['banned']} + 非文本 {stats['nontext']}"
        f"（插件参数/资源名/坐标）")
    if stats["miss"] - stats["nontext"] > 0:
        log(f"  仍未覆盖的可翻文本：{stats['miss'] - stats['nontext']} 条")
    print(f"PRECHECK_RESULT total={total} hit={hit} exact={stats['exact']} "
          f"fragment={stats['fragment']} miss={stats['miss']} "
          f"banned={stats['banned']} nontext={stats['nontext']} rate={rate:.1f}")

    if dry_run:
        log("预检完成（未写盘、未复制游戏）")
        return

    log("步骤 3/5：写回游戏文件")
    for f in glob.glob(os.path.join(translated, "*.txt")):
        shutil.copy2(f, os.path.join(write_out, "translation", os.path.basename(f)))
    run_tool([EXE, "write", "-i", game_dir, "-o", write_out], "写回游戏文件")

    if inplace:
        log("步骤 4/5：备份原文件并直接覆盖游戏目录")
        backup_dir = backup_and_apply(game_dir, out_dir, write_out)
        play = game_dir
        log("  已直接覆盖原游戏目录")
    else:
        log("步骤 4/5：复制游戏并覆盖汉化数据")
        if os.path.exists(out_dir):
            # 只清理输出目录内的可玩游戏副本，不动 _work
            for item in os.listdir(out_dir):
                p = os.path.join(out_dir, item)
                if item != "_work" and not item.startswith("原文件备份_"):
                    if os.path.isdir(p):
                        shutil.rmtree(p)
                    else:
                        os.remove(p)
        play = os.path.join(out_dir, "汉化版游戏")

        # 输出目录若在游戏目录内，复制时必须排除它自身，否则递归复制膨胀
        abs_game = os.path.normcase(os.path.abspath(game_dir))
        abs_out = os.path.normcase(os.path.abspath(out_dir))
        inside = abs_out.startswith(abs_game + os.sep)

        def _ignore(path, names):
            if not inside:
                return []
            p = os.path.normcase(os.path.abspath(path))
            ignored = []
            for name in names:
                full = os.path.join(p, name)
                if full == abs_out or full.startswith(abs_out + os.sep):
                    ignored.append(name)
            return ignored

        if os.path.exists(play):
            shutil.rmtree(play)
        shutil.copytree(game_dir, play, ignore=_ignore)
        if inside:
            log("  输出目录在游戏目录内，已排除自身避免递归复制")
        # 通用覆盖：output 下有什么就复制什么（适配 MV/MZ、XP/VX/VXAce、2000/2003）
        out_root = os.path.join(write_out, "output")
        if os.path.isdir(out_root):
            for root, _dirs, files in os.walk(out_root):
                rel_dir = os.path.relpath(root, out_root)
                for name in files:
                    src_f = os.path.join(root, name)
                    rel = name if rel_dir == "." else os.path.join(rel_dir, name)
                    dst_f = os.path.join(play, rel)
                    os.makedirs(os.path.dirname(dst_f), exist_ok=True)
                    shutil.copy2(src_f, dst_f)

        # 移除 MTool 启动器文件
        for name in ("与工具一同启动.bat", "从游戏中移除工具文件.bat",
                     "MTool挂载翻译文件&使用教程.txt"):
            p = os.path.join(play, name)
            if os.path.exists(p):
                os.remove(p)

    log("步骤 5/5：安装中文字体")
    try:
        import fontfix
        ok, msg = fontfix.install(play, verbose=False)
        log(f"  字体：{'安装成功' if ok else '跳过（' + msg + '）'}")
    except ImportError as e:
        log(f"  字体：跳过（fontfix 模块缺失：{e}）")
    except PermissionError as e:
        log(f"  字体：跳过（无写入权限：{e}）")
    except Exception as e:
        import traceback
        log(f"  字体安装异常：{type(e).__name__}: {e}")
        log(f"  详情：{traceback.format_exc().splitlines()[-1]}")

    log("完成")
    if inplace:
        log(f"已直接汉化原游戏：{game_dir}")
        log(f"如需还原：python 一键汉化.py --restore \"{game_dir}\" \"{backup_dir}\"")
    else:
        log(f"可玩游戏目录：{play}")
    log(f"覆盖率：{hit}/{text_total} ({rate:.1f}%)，"
        f"仍未覆盖可翻文本 {max(0, stats['miss'] - stats['nontext'])} 条（保留原文）")

    # 一键迭代：对刚生成的汉化版重新导出，告诉用户还剩多少要翻
    if iterate:
        log("")
        log("=== 迭代：检查汉化后剩余文本 ===")
        remain_json = os.path.join(out_dir, "剩余待翻译.json")
        try:
            export_pending(play, remain_json)
            try:
                with open(remain_json, encoding="utf-8") as f:
                    remain = len(json.load(f))
                log(f"汉化后仍需翻译：{remain} 条")
                log(f"剩余清单：{remain_json}")
                log("补翻后把新译文合并进翻译文件，再运行一次即可继续收敛")
                print(f"ITERATE_RESULT remain={remain} path={remain_json}")
            except Exception as e:
                log(f"读取剩余清单失败：{e}")
        except Exception as e:
            log(f"迭代导出失败：{e}")


if __name__ == "__main__":
    run()
