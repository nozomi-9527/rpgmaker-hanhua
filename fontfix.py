# -*- coding: utf-8 -*-
"""给 RPG Maker MV/MZ 游戏装中文字体（整合自 Sugarcane233/mtool-hanhua）。

原版 mplus 字体缺简体字，中文会显示成方块。
本脚本把内置 GameFont-zh.ttf 复制进游戏并改写 gamefont.css，改动留 .bak 备份。

命令行用法：
    python fontfix.py <游戏目录>          # 安装字体
    python fontfix.py --revert <游戏目录>  # 单独还原字体（不经过整体备份还原）
"""
import os
import re
import shutil
import sys

FONT_NAME = "GameFont-zh.ttf"
CSS_TMPL = """@font-face { font-family: GameFont; src: url("%s"); }
.IIV::-webkit-media-controls-play-button,
video::-webkit-media-controls-start-playback-button {
  opacity: 0; pointer-events: none; width: 5px;
}
"""


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def find_font_dir(game_root):
    for sub in ("www/fonts", "fonts"):
        p = os.path.join(game_root, sub.replace("/", os.sep))
        if os.path.isdir(p):
            return p
    return None


def find_css(game_root):
    fd = find_font_dir(game_root)
    if not fd:
        return None
    for name in ("gamefont.css", "GameFont.css"):
        p = os.path.join(fd, name)
        if os.path.exists(p):
            return p
    return None


def backup(path):
    b = path + ".bak"
    if os.path.exists(path) and not os.path.exists(b):
        shutil.copy2(path, b)
    return b


def install(game_root, verbose=True):
    if not game_root or not os.path.isdir(game_root):
        return False, "游戏目录不存在"
    fd = find_font_dir(game_root)
    if not fd:
        # XP/VX/VXAce 通过 Game.ini 指定系统字体，无 fonts 目录；
        # 2000/2003 用系统字体。这两类需要手动配置字体，非本工具自动处理。
        return False, "此引擎无 fonts 目录（XP/VX/VXAce 等需在 Game.ini 手动指定中文字体）"
    asset = resource_path(os.path.join("assets", FONT_NAME))
    if not os.path.exists(asset):
        return False, "内置字体缺失：assets/GameFont-zh.ttf"

    dst = os.path.join(fd, FONT_NAME)
    try:
        shutil.copy2(asset, dst)
    except Exception as e:
        return False, "复制字体失败：%s" % e

    # MZ 用 rmmz-mainfont 字体族；MV 用 gamefont.css。两者都要覆盖到。
    targets = []
    game_css = os.path.join(game_root, "css", "game.css")
    if os.path.exists(game_css):
        targets.append(game_css)
    css = find_css(game_root)
    if css and css not in targets:
        targets.append(css)

    face = '@font-face { font-family: rmmz-mainfont; src: url("../fonts/%s"); }\n' % FONT_NAME
    face += '@font-face { font-family: GameFont; src: url("%s"); }\n' % FONT_NAME

    for t in targets:
        backup(t)
        try:
            with open(t, encoding="utf-8", errors="replace") as f:
                old = f.read()
            # 去掉旧的同名声明，避免重复
            old = re.sub(r"@font-face\s*\{[^}]*font-family:\s*rmmz-mainfont[^}]*\}\s*", "", old)
            old = re.sub(r"@font-face\s*\{[^}]*font-family:\s*GameFont[^}]*\}\s*", "", old)
            with open(t, "w", encoding="utf-8", newline="\n") as f:
                f.write(face + old)
        except Exception as e:
            return False, "改写 %s 失败：%s" % (t, e)

    if not targets:
        css = os.path.join(fd, "gamefont.css")
        with open(css, "w", encoding="utf-8", newline="\n") as f:
            f.write(CSS_TMPL % FONT_NAME)
        idx = os.path.join(game_root, "www", "index.html")
        if os.path.exists(idx):
            html = open(idx, encoding="utf-8").read()
            if "gamefont.css" not in html:
                html = html.replace("</head>", '<link rel="stylesheet" href="fonts/gamefont.css">\n</head>')
                backup(idx)
                open(idx, "w", encoding="utf-8", newline="\n").write(html)
        targets = [css]

    if verbose:
        print(" 字体已装: %s" % dst)
        print(" css 已改: %s" % ", ".join(targets))
    return True, dst


def revert(game_root):
    targets = []
    game_css = os.path.join(game_root, "css", "game.css")
    if os.path.exists(game_css + ".bak"):
        targets.append(game_css)
    css = find_css(game_root)
    if css and os.path.exists(css + ".bak") and css not in targets:
        targets.append(css)
    for t in targets:
        shutil.copy2(t + ".bak", t)
        os.remove(t + ".bak")
    fd = find_font_dir(game_root)
    if fd:
        p = os.path.join(fd, FONT_NAME)
        if os.path.exists(p):
            os.remove(p)
    return True


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--revert":
        target = args[1] if len(args) > 1 else input("游戏根目录: ").strip('" ')
        revert(target)
        print("已还原字体")
    else:
        root = args[0] if args else input("游戏根目录: ").strip('" ')
        print(install(root))
