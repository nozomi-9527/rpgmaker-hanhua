"""统一入口：打包后既启动 UI，也负责以子进程方式执行各功能脚本。

打包（PyInstaller）后 sys.executable 是 exe 本身，无法再用
`python xxx.py` 的方式调用子脚本，因此这里提供 `--script` 分发：

    app.exe                          → 启动图形界面
    app.exe --script 一键汉化.py ...  → 以子进程执行指定脚本

源码运行时 ui.py 仍走正常 subprocess（python -u 脚本），行为不变。
"""

import importlib.util
import os
import sys

# 打包后无控制台时 stdout 默认用系统 ANSI 编码（GBK），
# 父进程按 UTF-8 解码会全部乱码。这里强制统一为 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 打包后脚本与资源解压在 sys._MEIPASS；源码模式即本文件目录
BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def load_script(name):
    """按文件路径加载脚本模块（支持中文文件名）。"""
    path = os.path.join(BASE, name)
    if not os.path.isfile(path):
        print(f"错误：找不到脚本 {name}（查找位置 {BASE}）")
        sys.exit(1)
    mod_name = "script_" + os.path.splitext(name)[0].replace(" ", "_")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--script":
        name = sys.argv[2]
        sys.argv = [name] + sys.argv[3:]
        module = load_script(name)
        entry = getattr(module, "main", None) or getattr(module, "run", None)
        if entry is None:
            print(f"错误：{name} 没有 main/run 入口")
            sys.exit(1)
        entry()
        return

    # 默认启动界面
    ui_path = os.path.join(BASE, "ui.py")
    spec = importlib.util.spec_from_file_location("ui_main", ui_path)
    ui = importlib.util.module_from_spec(spec)
    sys.modules["ui_main"] = ui
    spec.loader.exec_module(ui)
    ui.main()


if __name__ == "__main__":
    main()
