r"""RPG Maker 一键汉化工具 · 美化版图形界面。

包装同目录下的 一键汉化.py，提供路径选择、预检、一键汉化、历史记录、
拖拽、快捷键、日志查看与主题切换。界面语言：简体中文。
"""

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

try:
    import ttkbootstrap as ttk
    HAS_TTKBOOTSTRAP = True
except ImportError:
    from tkinter import ttk
    HAS_TTKBOOTSTRAP = False

try:
    import darkdetect
    HAS_DARKDETECT = True
except ImportError:
    HAS_DARKDETECT = False

try:
    import pywinstyles
    HAS_PYWINSTYLES = True
except ImportError:
    HAS_PYWINSTYLES = False

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    HAS_DND = False

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "一键汉化.py")
HISTORY = os.path.join(HERE, ".history.json")
STATE = os.path.join(HERE, ".ui_state.json")
LOG_DIR = os.path.join(HERE, "logs")
TRANS_CFG = os.path.join(HERE, ".translate_config.json")

# 主题配色
THEMES = {
    "light": {
        "bg": "#F4F6F9", "card": "#FFFFFF", "fg": "#1B2430", "muted": "#6B7785",
        "accent": "#2F6FED", "accent_hover": "#255CCB", "border": "#DDE3EA",
        "log_bg": "#FFFFFF", "log_fg": "#2B3440",
        "info": "#5A6673", "step": "#2F6FED", "ok": "#16803C", "warn": "#C77700",
        "err": "#D32F2F", "entry_bg": "#FFFFFF",
    },
    "dark": {
        "bg": "#1E2229", "card": "#272C35", "fg": "#E6EAF0", "muted": "#9AA5B1",
        "accent": "#5B9BFF", "accent_hover": "#7CB0FF", "border": "#3A424E",
        "log_bg": "#1B1F26", "log_fg": "#D7DEE7",
        "info": "#9AA5B1", "step": "#7CB0FF", "ok": "#5BD68A", "warn": "#E5C07B",
        "err": "#FF6B6B", "entry_bg": "#333A45",
    },
}

FONT = "Microsoft YaHei UI"
MONO = "Consolas"


def build_cmd(script_path, args):
    """构造子进程命令。

    源码模式：python -u 脚本.py ...
    打包模式：app.exe --script 脚本.py ...（frozen 后 sys.executable 是 exe 本身）
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--script", os.path.basename(script_path)] + args
    return [sys.executable, "-u", script_path] + args


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("RPG Maker 一键汉化工具")
        # 恢复上次的窗口尺寸（不可低于最小值）
        st = self._load_state()
        geo = st.get("geometry", "900x700")
        self.root.geometry(geo)
        # 最小宽度需容纳两行按钮 + 路径行的浏览按钮，避免缩小时控件被截断
        self.root.minsize(900, 560)

        self.theme_name = st.get("theme", "light")
        if HAS_TTKBOOTSTRAP:
            try:
                self.theme_name = ("dark" if "dark" in root.style.theme.name
                                   else "light")
            except Exception:
                pass
        self.c = THEMES[self.theme_name]
        self.log_queue = queue.Queue()
        self.running = False
        self.proc = None
        self.history = self._load_history()
        self._log_file = None

        self.game_var = tk.StringVar(value=st.get("game", ""))
        self.mtool_var = tk.StringVar(value=st.get("mtool", ""))
        self.out_var = tk.StringVar(value=st.get("out", ""))
        self.out_inside_var = tk.BooleanVar(value=st.get("out_inside", True))
        self.inplace_var = tk.BooleanVar(value=st.get("inplace", False))
        self.status_var = tk.StringVar(value="就绪")
        self.rate_var = tk.StringVar(value="—")
        self.theme_var = tk.StringVar(
            value="暗色" if self.theme_name == "dark" else "亮色")

        self._setup_style()
        self._build_ui()
        self._sync_titlebar()
        self._center()
        self._apply_bindings()
        self.root.after(100, self._poll_log)

    # ---------- 基础 ----------

    def _on_close(self):
        self._save_state()
        self._close_log_file()
        self.root.destroy()

    def _close_log_file(self):
        if self._log_file:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None

    def _sync_titlebar(self):
        """标题栏颜色跟随主题（来自 Sun-Valley wiki 的 pywinstyles 方案）。"""
        if not HAS_PYWINSTYLES or sys.platform != "win32":
            return
        try:
            ver = sys.getwindowsversion()
            dark = self.theme_name == "dark"
            if ver.major == 10 and ver.build >= 22000:  # Windows 11
                pywinstyles.change_header_color(
                    self.root, "#1E2229" if dark else "#FFFFFF")
            elif ver.major == 10:  # Windows 10 只能黑白
                pywinstyles.apply_style(self.root, "dark" if dark else "normal")
                self.root.wm_attributes("-alpha", 0.99)
                self.root.wm_attributes("-alpha", 1)
        except Exception:
            pass  # 非 Windows 或权限不足时静默跳过

    def _center(self):
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.root.geometry(f"+{x}+{y}")

    def _load_state(self):
        try:
            with open(STATE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_state(self):
        """保存窗口尺寸、主题与路径等界面状态。"""
        try:
            with open(STATE, "w", encoding="utf-8") as f:
                json.dump({
                    "geometry": self.root.geometry(),
                    "theme": self.theme_name,
                    "game": self.game_var.get().strip(),
                    "mtool": self.mtool_var.get().strip(),
                    "out": self.out_var.get().strip(),
                    "out_inside": self.out_inside_var.get(),
                    "inplace": self.inplace_var.get(),
                }, f, ensure_ascii=False, indent=2)
        except PermissionError:
            # 只读目录（如 Program Files）下无法保存，状态栏提示一次
            try:
                self.status_var.set("提示：配置无法保存（目录只读），下次需重设")
            except Exception:
                pass
        except Exception:
            pass

    def _load_history(self):
        try:
            with open(HISTORY, encoding="utf-8") as f:
                return json.load(f).get("items", [])[:5]
        except Exception:
            return []

    def _save_history(self):
        items = []
        cur = {
            "game": self.game_var.get().strip(),
            "mtool": self.mtool_var.get().strip(),
            "out": self.out_var.get().strip(),
            "inside": self.out_inside_var.get(),
        }
        if cur["game"] and cur["mtool"]:
            items.append(cur)
        for it in self.history:
            if it not in items:
                items.append(it)
        self.history = items[:5]
        try:
            with open(HISTORY, "w", encoding="utf-8") as f:
                json.dump({"items": self.history}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _setup_style(self):
        if HAS_TTKBOOTSTRAP:
            # 从 ttkbootstrap 当前主题读取真实配色，供自定义语义样式与日志着色使用
            colors = self.root.style.colors
            def col(name, default):
                return getattr(colors, name, default)
            self.c = {
                "bg": col("bg", "#F4F6F9"),
                "card": col("bg", "#FFFFFF"),
                "fg": col("fg", "#1B2430"),
                "muted": col("secondary", "#6B7785"),
                "accent": col("primary", "#2F6FED"),
                "accent_hover": col("primary", "#2F6FED"),
                "border": col("border", "#DDE3EA"),
                "log_bg": col("bg", "#FFFFFF"),
                "log_fg": col("fg", "#2B3440"),
                "info": col("secondary", "#5A6673"),
                "step": col("info", "#2F6FED"),
                "ok": col("success", "#16803C"),
                "warn": col("warning", "#C77700"),
                "err": col("danger", "#D32F2F"),
                "entry_bg": col("inputbg", "#FFFFFF"),
            }
            c = self.c
            style = self.root.style
            # ttkbootstrap 已给基础控件上色，这里只加自定义语义样式
            for name in ("Card.TFrame", "TFrame", "Title.TLabel", "Sub.TLabel",
                         "Card.TLabel", "Muted.TLabel", "Status.TLabel", "Rate.TLabel"):
                try:
                    style.configure(name, background=c["bg"], foreground=c["fg"],
                                    font=(FONT, 10))
                except Exception:
                    pass
            style.configure("Card.TFrame", background=c["card"])
            style.configure("Card.TLabel", background=c["card"])
            style.configure("Muted.TLabel", background=c["card"], foreground=c["muted"],
                            font=(FONT, 8))
            style.configure("Title.TLabel", background=c["bg"], foreground=c["fg"],
                            font=(FONT, 18, "bold"))
            style.configure("Sub.TLabel", background=c["bg"], foreground=c["muted"],
                            font=(FONT, 9))
            style.configure("Status.TLabel", background=c["bg"], foreground=c["muted"],
                            font=(FONT, 9))
            style.configure("Rate.TLabel", background=c["bg"], foreground=c["ok"],
                            font=(FONT, 11, "bold"))
            return

        # 回退：无 ttkbootstrap 时用原来的手写样式
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        c = self.c
        style.configure("TFrame", background=c["bg"])
        style.configure("Card.TFrame", background=c["card"], relief="flat")
        style.configure("TLabel", background=c["bg"], foreground=c["fg"], font=(FONT, 10))
        style.configure("Card.TLabel", background=c["card"], foreground=c["fg"], font=(FONT, 10))
        style.configure("Muted.TLabel", background=c["card"], foreground=c["muted"], font=(FONT, 8))
        style.configure("Title.TLabel", background=c["bg"], foreground=c["fg"],
                        font=(FONT, 18, "bold"))
        style.configure("Sub.TLabel", background=c["bg"], foreground=c["muted"], font=(FONT, 9))
        style.configure("Status.TLabel", background=c["bg"], foreground=c["muted"], font=(FONT, 9))
        style.configure("Rate.TLabel", background=c["bg"], foreground=c["ok"],
                        font=(FONT, 11, "bold"))
        style.configure("TLabelframe", background=c["bg"], borderwidth=0)
        style.configure("TLabelframe.Label", background=c["bg"], foreground=c["fg"],
                        font=(FONT, 10, "bold"))
        style.configure("TEntry", fieldbackground=c["entry_bg"], foreground=c["fg"],
                        insertcolor=c["fg"], borderwidth=1, relief="flat")
        style.map("TEntry", bordercolor=[("focus", c["accent"]), ("!focus", c["border"])])
        style.configure("TButton", background=c["card"], foreground=c["fg"],
                        font=(FONT, 9), borderwidth=1, padding=(10, 6))
        style.map("TButton", background=[("active", c["border"])])
        style.configure("Accent.TButton", background=c["accent"], foreground="#FFFFFF",
                        font=(FONT, 11, "bold"), borderwidth=0, padding=(16, 10))
        style.map("Accent.TButton", background=[("active", c["accent_hover"]),
                                                ("disabled", c["border"])])
        style.configure("TCombobox", fieldbackground=c["entry_bg"], foreground=c["fg"],
                        background=c["card"], borderwidth=1)
        style.configure("TProgressbar", background=c["accent"], troughcolor=c["border"],
                        borderwidth=0, thickness=6)

    # ---------- 界面 ----------

    def _icon_btn(self, parent, text, icon, command=None, **kw):
        """创建带 Bootstrap 图标的按钮（无 ttkbootstrap 时降级为纯文字）。"""
        if HAS_TTKBOOTSTRAP:
            return ttk.Button(parent, text=text, icon=icon, command=command, **kw)
        return ttk.Button(parent, text=text, command=command, **kw)

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=18)
        main.pack(fill=tk.BOTH, expand=True)

        # 顶部标题
        header = ttk.Frame(main)
        header.pack(fill=tk.X, pady=(0, 14))
        ttk.Label(header, text="RPG Maker 一键汉化工具", style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(header, text="MTool 译文 → 写入游戏本体 · 脱离 MTool 独立运行",
                  style="Sub.TLabel").pack(side=tk.LEFT, padx=14, pady=(8, 0))
        theme_btn = ttk.Button(header, textvariable=self.theme_var, width=9,
                               command=self._toggle_theme)
        theme_btn.pack(side=tk.RIGHT)

        # 路径卡片
        card = ttk.Frame(main, style="Card.TFrame", padding=14)
        card.pack(fill=tk.X, pady=(0, 12))
        card.columnconfigure(1, weight=1)

        self._path_row(card, "游戏目录", self.game_var, self._pick_game, 0, "含 Game.exe 与 data 文件夹")
        self._path_row(card, "翻译文件", self.mtool_var, self._pick_mtool, 1,
                       "MTool 导出的翻译 JSON", extra=("刷新", self._refresh_translations))
        self._path_row(card, "输出目录", self.out_var, self._pick_out, 2, "生成「汉化版游戏」子目录")

        # 输出位置开关
        opt_row = ttk.Frame(card, style="Card.TFrame")
        opt_row.grid(row=6, column=0, columnspan=3, sticky="w", pady=(2, 6))
        ttk.Checkbutton(opt_row, text="输出在游戏目录内", variable=self.out_inside_var,
                        command=self._on_out_mode).pack(side=tk.LEFT)
        ttk.Label(opt_row, text="（关闭则输出到游戏同级目录）",
                  style="Muted.TLabel").pack(side=tk.LEFT, padx=6)

        # 覆盖原文件开关（危险操作）
        inplace_row = ttk.Frame(card, style="Card.TFrame")
        inplace_row.grid(row=8, column=0, columnspan=3, sticky="w", pady=(0, 4))
        ttk.Checkbutton(inplace_row, text="⚠ 直接覆盖原游戏文件（先自动备份，可还原）",
                        variable=self.inplace_var,
                        command=self._on_inplace_toggle).pack(side=tk.LEFT)
        self._icon_btn(inplace_row, "导出待翻译文件", "file-earmark-arrow-down",
                       self._export_pending).pack(side=tk.RIGHT, padx=(18, 0))

        # 历史记录
        hist_row = ttk.Frame(card, style="Card.TFrame")
        hist_row.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        ttk.Label(hist_row, text="历史记录", style="Card.TLabel").pack(side=tk.LEFT)
        self.hist_combo = ttk.Combobox(hist_row, state="readonly", width=42)
        self.hist_combo["values"] = [self._hist_label(it) for it in self.history]
        self.hist_combo.pack(side=tk.LEFT, padx=8)
        self.hist_combo.bind("<<ComboboxSelected>>", self._apply_history)
        self._icon_btn(hist_row, "校对", "pencil-square",
                       self._open_proofread).pack(side=tk.RIGHT)
        self._icon_btn(hist_row, "简繁转换", "arrow-left-right",
                       self._convert_zh).pack(side=tk.RIGHT, padx=(0, 8))
        self._icon_btn(hist_row, "生成术语表", "bookmarks",
                       self._gen_glossary).pack(side=tk.RIGHT, padx=(0, 8))
        self._icon_btn(hist_row, "质量报告", "clipboard-check",
                       self._quality_report).pack(side=tk.RIGHT, padx=(0, 8))
        self._icon_btn(hist_row, "精修", "magic",
                       self._open_refine).pack(side=tk.RIGHT, padx=(0, 8))

        # 操作按钮（分两行，避免窗口变窄时被截断）
        bar = ttk.Frame(main)
        bar.pack(fill=tk.X, pady=(0, 6))
        row1 = ttk.Frame(bar)
        row1.pack(fill=tk.X)
        self.start_btn = self._icon_btn(row1, "开始汉化", "play-fill",
                                        self._start, style="Accent.TButton")
        self.start_btn.pack(side=tk.LEFT)
        self.precheck_btn = self._icon_btn(row1, "预检覆盖率", "lightning-charge-fill",
                                           self._precheck)
        self.precheck_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.iterate_btn = self._icon_btn(row1, "迭代汉化", "arrow-repeat",
                                          self._start_iterate)
        self.iterate_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.cancel_btn = self._icon_btn(row1, "取消", "stop-fill",
                                         self._cancel, state=tk.DISABLED)
        self.cancel_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.open_btn = self._icon_btn(row1, "打开输出", "folder2-open",
                                       self._open_out, state=tk.DISABLED)
        self.open_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.safe_label = ttk.Label(row1, text="原游戏目录只读", style="Status.TLabel")
        self.safe_label.pack(side=tk.RIGHT)

        row2 = ttk.Frame(bar)
        row2.pack(fill=tk.X, pady=(6, 0))
        self._icon_btn(row2, "复制日志", "clipboard", self._copy_log).pack(side=tk.LEFT)
        self._icon_btn(row2, "原游戏目录", "folder2",
                       self._open_game).pack(side=tk.LEFT, padx=(8, 0))
        self._icon_btn(row2, "还原原文件", "arrow-counterclockwise",
                       self._restore).pack(side=tk.LEFT, padx=(8, 0))
        self._icon_btn(row2, "导出配置", "download",
                       self._export_config).pack(side=tk.LEFT, padx=(8, 0))
        self._icon_btn(row2, "导入配置", "upload",
                       self._import_config).pack(side=tk.LEFT, padx=(8, 0))
        self._icon_btn(row2, "日志", "journal-text",
                       self._open_logs).pack(side=tk.LEFT, padx=(8, 0))
        self._icon_btn(row2, "翻译文件", "translate",
                       self._open_translate).pack(side=tk.RIGHT)

        # 进度条
        prog = ttk.Frame(main)
        prog.pack(fill=tk.X, pady=(0, 8))
        self.progress = ttk.Progressbar(prog, mode="indeterminate", length=100)
        self.progress.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(prog, textvariable=self.rate_var, style="Rate.TLabel").pack(side=tk.RIGHT, padx=(10, 0))

        # 日志
        logbox = ttk.LabelFrame(main, text="运行日志", padding=6)
        logbox.pack(fill=tk.BOTH, expand=True)
        self.log = tk.Text(logbox, height=14, wrap=tk.WORD, state=tk.DISABLED,
                           font=(MONO, 9), bg=self.c["log_bg"], fg=self.c["log_fg"],
                           relief="flat", borderwidth=0, padx=8, pady=6)
        scroll = ttk.Scrollbar(logbox, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._setup_log_tags()

        # 状态栏
        statusbar = ttk.Frame(main)
        statusbar.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(statusbar, textvariable=self.status_var, style="Status.TLabel").pack(side=tk.LEFT)
        ttk.Label(statusbar, text="Ctrl+O 游戏 · Ctrl+T 翻译 · Enter 开始 · Ctrl+E 输出",
                  style="Status.TLabel").pack(side=tk.RIGHT)

        # 重建界面后同步覆盖模式的提示
        if self.inplace_var.get():
            self.safe_label.configure(text="⚠ 将直接修改原游戏（自动备份）",
                                      foreground=self.c["warn"])

    def _setup_log_tags(self):
        c = self.c
        for name, color in (("info", c["info"]), ("step", c["step"]), ("ok", c["ok"]),
                            ("warn", c["warn"]), ("err", c["err"])):
            self.log.tag_configure(name, foreground=color)

    def _path_row(self, parent, label, var, cmd, row, hint, extra=None):
        # 每个路径占两行：控件行 + 提示行，避免提示文字与输入框重叠
        r = row * 2
        ttk.Label(parent, text=label + "：", style="Card.TLabel").grid(
            row=r, column=0, sticky="w", pady=(6, 0))
        entry = ttk.Entry(parent, textvariable=var)
        entry.grid(row=r, column=1, sticky="ew", padx=8, pady=(6, 0))
        btn_box = ttk.Frame(parent, style="Card.TFrame")
        btn_box.grid(row=r, column=2, sticky="w", pady=(6, 0))
        ttk.Button(btn_box, text="浏览...", command=cmd, width=9).pack(side=tk.LEFT)
        if extra:
            text, command = extra
            ttk.Button(btn_box, text=text, command=command, width=7).pack(
                side=tk.LEFT, padx=(4, 0))
        ttk.Label(parent, text=hint, style="Muted.TLabel").grid(
            row=r + 1, column=1, sticky="w", padx=8, pady=(2, 4))

    def _hist_label(self, it):
        game = os.path.basename(it.get("game", "")) or "?"
        return f"{game}  |  {os.path.basename(it.get('mtool', '')) or '?'}"

    def _apply_history(self, event=None):
        idx = self.hist_combo.current()
        if 0 <= idx < len(self.history):
            it = self.history[idx]
            self.game_var.set(it.get("game", ""))
            self.mtool_var.set(it.get("mtool", ""))
            self.out_var.set(it.get("out", ""))
            self.out_inside_var.set(it.get("inside", True))

    # ---------- 交互 ----------

    def _apply_bindings(self):
        self.root.bind("<Control-o>", lambda e: self._pick_game())
        self.root.bind("<Control-t>", lambda e: self._pick_mtool())
        self.root.bind("<Control-e>", lambda e: self._open_out())
        self.root.bind("<Return>", lambda e: self._start())
        self.root.bind("<Control-l>", lambda e: self._copy_log())
        self.root.bind("<Escape>", lambda e: self._cancel())
        # 关闭窗口前保存界面状态
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # 拖拽支持
        if HAS_DND:
            for widget in (self.root,):
                try:
                    widget.drop_target_register(DND_FILES)
                    widget.dnd_bind("<<Drop>>", self._on_drop)
                except Exception as e:
                    # 拖拽注册失败不影响使用，但要告知（否则用户不知道为什么拖不进去）
                    self._log(f"提示：拖拽功能不可用（{type(e).__name__}），"
                              "请用「浏览」按钮选择路径", "warn")

    def _on_drop(self, event):
        """拖拽文件或目录进窗口。"""
        raw = event.data
        # Windows 路径含空格时用 {} 包裹
        paths = re.findall(r"\{([^}]+)\}|(\S+)", raw)
        paths = [a or b for a, b in paths]
        for p in paths:
            p = p.strip('"')
            if os.path.isdir(p):
                self.game_var.set(os.path.normpath(p))
                if not self.out_var.get():
                    self.out_var.set(self._default_out(p))
                if not self.mtool_var.get():
                    self._auto_detect_mtool(p)
                self.status_var.set("已载入游戏目录")
                self._diagnose(os.path.normpath(p))
            elif os.path.isfile(p) and p.lower().endswith(".json"):
                self.mtool_var.set(os.path.normpath(p))
                self.status_var.set("已载入翻译文件")
            if os.path.isdir(p) or (os.path.isfile(p) and p.lower().endswith(".json")):
                return

    def _on_inplace_toggle(self):
        if self.inplace_var.get():
            self.safe_label.configure(text="⚠ 将直接修改原游戏（自动备份）",
                                      foreground=self.c["warn"])
        else:
            self.safe_label.configure(text="原游戏目录只读",
                                      foreground=self.c["muted"])

    def _restore(self):
        game = self.game_var.get().strip()
        if not game or not os.path.isdir(game):
            messagebox.showerror("错误", "请先选择游戏目录")
            return
        out = self.out_var.get().strip()
        search_root = out if out and os.path.isdir(out) else game
        backup = filedialog.askdirectory(
            title="选择「原文件备份_时间戳」文件夹",
            initialdir=search_root)
        if not backup:
            return
        if not os.path.isfile(os.path.join(backup, "manifest.json")):
            messagebox.showerror("错误", "所选目录不是有效的备份目录（缺少 manifest.json）")
            return
        if not messagebox.askyesno(
                "确认还原",
                f"将把游戏还原到备份时的状态：\n{game}\n\n当前汉化内容会丢失，继续？"):
            return
        try:
            subprocess.run(build_cmd(SCRIPT, ["--restore", game, backup]),
                           check=True, capture_output=True, text=True)
            messagebox.showinfo("完成", "已还原为汉化前的原版文件")
            self.status_var.set("已还原")
        except Exception as e:
            messagebox.showerror("失败", f"还原失败：{e}")

    def _toggle_theme(self):
        if HAS_TTKBOOTSTRAP:
            # ttkbootstrap 原生切换，控件自动跟随，无需重建界面
            self.root.toggle_theme()
            self.theme_name = "dark" if "dark" in self.root.style.theme.name else "light"
            self._setup_style()  # 刷新 self.c 配色
            self.theme_var.set("暗色" if self.theme_name == "dark" else "亮色")
            self.log.configure(bg=self.c["log_bg"], fg=self.c["log_fg"])
            self._setup_log_tags()
            self._on_inplace_toggle()
            self._sync_titlebar()
            self._save_state()
            return

        # 回退路径：手写主题需要重建界面
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.c = THEMES[self.theme_name]
        self.theme_var.set("暗色" if self.theme_name == "dark" else "亮色")
        self.root.configure(bg=self.c["bg"])
        self._setup_style()
        self.log.configure(bg=self.c["log_bg"], fg=self.c["log_fg"])
        self._setup_log_tags()
        for child in list(self.root.winfo_children()):
            child.destroy()
        self._build_ui()
        self._apply_bindings()
        self._sync_titlebar()

    NAME_HINTS = ("翻译", "ManualTransFile", "TrsData", "译文", "translation")

    def _inspect_json(self, path):
        """判断 JSON 是否是翻译文件，返回 (是否翻译文件, 条数, 已翻译数)。"""
        try:
            if os.path.getsize(path) > 200 * 1024 * 1024:  # 跳过超大文件
                return False, 0, 0
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return False, 0, 0
        if not isinstance(data, dict) or not data:
            return False, 0, 0
        # 翻译文件特征：键值都是字符串
        pairs = [(k, v) for k, v in data.items() if isinstance(k, str)]
        if not pairs:
            return False, 0, 0
        str_vals = sum(1 for _, v in pairs if isinstance(v, str))
        if str_vals / len(pairs) < 0.9:
            return False, 0, 0
        translated = sum(1 for k, v in pairs if isinstance(v, str) and v != k)
        return True, len(pairs), translated

    def _scan_translations(self, game_dir):
        """扫描游戏目录、www、输出目录里的候选翻译文件。"""
        roots = [game_dir]
        www = os.path.join(game_dir, "www")
        if os.path.isdir(www):
            roots.append(www)
        out = self.out_var.get().strip()
        if out and os.path.isdir(out):
            roots.append(out)
            play = os.path.join(out, "汉化版游戏")
            if os.path.isdir(play):
                roots.append(play)

        found = []
        seen = set()
        for root in roots:
            try:
                names = os.listdir(root)
            except Exception:
                continue
            for name in names:
                if not name.lower().endswith(".json"):
                    continue
                path = os.path.join(root, name)
                if not os.path.isfile(path):
                    continue
                key = os.path.normcase(os.path.abspath(path))
                if key in seen:
                    continue
                seen.add(key)
                # 文件名命中或内容校验通过都算候选
                hinted = any(h.lower() in name.lower() for h in self.NAME_HINTS)
                ok, total, translated = self._inspect_json(path)
                if not (hinted or (ok and translated > 0)):
                    continue
                found.append({
                    "path": path,
                    "name": name,
                    "total": total,
                    "translated": translated,
                    "hinted": hinted,
                })
        # 已翻译条目多的排前面
        found.sort(key=lambda x: (-x["translated"], -x["total"]))
        return found

    def _auto_detect_mtool(self, game_dir):
        """自动探测翻译文件：优先已翻译程度高的。"""
        found = self._scan_translations(game_dir)
        if not found:
            return False
        best = found[0]
        self.mtool_var.set(best["path"])
        pct = best["translated"] / best["total"] * 100 if best["total"] else 0
        self._log(f"自动检测到翻译文件：{best['name']}"
                  f"（{best['total']} 条，已译 {pct:.0f}%）", "ok")
        return True

    def _refresh_translations(self):
        """刷新：重新扫描翻译文件，列出全部候选供选择。"""
        game = self.game_var.get().strip()
        if not game or not os.path.isdir(game):
            messagebox.showerror("错误", "请先选择游戏目录")
            return

        found = self._scan_translations(game)
        self._log("刷新检测翻译文件...", "step")

        if not found:
            self._log("未发现翻译文件。可点「导出待翻译文件」生成，"
                      "或把 MTool 导出的 JSON 放进游戏目录。", "err")
            self.status_var.set("未发现翻译文件")
            messagebox.showinfo(
                "未发现翻译文件",
                "在游戏目录及输出目录中没有找到可用的翻译文件。\n\n"
                "可以：\n"
                "1. 用 MTool 导出 翻译文件.json 放进游戏目录\n"
                "2. 点「翻译文件」按钮选择现有 JSON\n"
                "3. 先用「导出待翻译文件」生成再翻译")
            return

        for it in found[:8]:
            pct = it["translated"] / it["total"] * 100 if it["total"] else 0
            self._log(f"  {it['name']}：{it['total']} 条，已译 {pct:.0f}%", "ok")

        if len(found) == 1:
            self._apply_candidate(found[0])
            return

        # 多个候选时弹窗选择
        dlg = tk.Toplevel(self.root)
        dlg.title("选择翻译文件")
        dlg.geometry("680x360")
        dlg.transient(self.root)
        dlg.grab_set()

        ttk.Label(dlg, text=f"发现 {len(found)} 个候选，选择要使用的：",
                  padding=(14, 12, 14, 6)).pack(anchor="w")

        cols = ("name", "total", "translated", "dir")
        tree = ttk.Treeview(dlg, columns=cols, show="headings", height=8)
        for c, w, t in (("name", 220, "文件名"), ("total", 80, "条数"),
                        ("translated", 80, "已译"), ("dir", 300, "位置")):
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w" if c != "total" else "center")
        for it in found:
            tree.insert("", tk.END, values=(
                it["name"], it["total"], it["translated"],
                os.path.dirname(it["path"])))
        tree.pack(fill=tk.BOTH, expand=True, padx=14)

        def choose():
            sel = tree.selection()
            if not sel:
                return
            idx = tree.index(sel[0])
            self._apply_candidate(found[idx])
            dlg.destroy()

        bar = ttk.Frame(dlg, padding=14)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text="使用选中", bootstyle="success",
                   command=choose).pack(side=tk.RIGHT)
        ttk.Button(bar, text="取消", command=dlg.destroy).pack(side=tk.RIGHT, padx=8)
        tree.bind("<Double-1>", lambda e: choose())

    def _apply_candidate(self, it):
        self.mtool_var.set(it["path"])
        pct = it["translated"] / it["total"] * 100 if it["total"] else 0
        self._log(f"已选用：{it['name']}（{it['total']} 条，已译 {pct:.0f}%）", "ok")
        self.status_var.set(f"已载入翻译文件：{it['name']}")

    def _default_out(self, game_dir):
        """按开关计算默认输出目录。"""
        if self.out_inside_var.get():
            return os.path.join(game_dir, "汉化输出")
        return os.path.join(os.path.dirname(game_dir),
                            os.path.basename(game_dir) + "_汉化输出")

    def _on_out_mode(self):
        game = self.game_var.get().strip()
        if game and os.path.isdir(game):
            self.out_var.set(self._default_out(game))
            where = "游戏目录内" if self.out_inside_var.get() else "游戏同级目录"
            self.status_var.set(f"输出位置：{where}")

    def _diagnose(self, game_dir):
        """选完游戏目录后自动诊断，结果输出到日志。"""
        try:
            import diagnose
        except ImportError:
            return
        info = diagnose.check(game_dir)
        self._log(f"引擎：{', '.join(info['engines']) or '未识别'}", "info")
        if info.get("json_count") is not None:
            self._log(f"数据文件：{info['json_count']} 个 JSON", "info")
        for w in info["warnings"]:
            self._log(f"提示：{w}", "warn")
        self._log(f"结论：{info['suggestion']}",
                  "ok" if info["ok"] else "err")
        if not info["ok"]:
            self.status_var.set("游戏目录结构异常，请看日志")

    def _pick_game(self):
        p = filedialog.askdirectory(title="选择游戏目录")
        if not p:
            return
        self.game_var.set(os.path.normpath(p))
        if not self.out_var.get():
            self.out_var.set(self._default_out(p))
        if not self.mtool_var.get():
            self._auto_detect_mtool(p)
        self._diagnose(p)

    def _pick_mtool(self):
        p = filedialog.askopenfilename(
            title="选择 MTool 翻译文件",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")])
        if p:
            self.mtool_var.set(os.path.normpath(p))

    def _pick_out(self):
        p = filedialog.askdirectory(title="选择输出目录")
        if p:
            self.out_var.set(os.path.normpath(p))

    def _validate(self):
        game = self.game_var.get().strip()
        mtool = self.mtool_var.get().strip()
        out = self.out_var.get().strip()
        if not game or not os.path.isdir(game):
            messagebox.showerror("错误", "请选择有效的游戏目录")
            return None
        if not mtool or not os.path.isfile(mtool):
            messagebox.showerror("错误", "请选择有效的翻译文件")
            return None
        if not out:
            messagebox.showerror("错误", "请选择输出目录")
            return None
        if not os.path.exists(SCRIPT):
            messagebox.showerror("错误", f"找不到核心脚本：{SCRIPT}")
            return None
        if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(game)):
            messagebox.showerror("错误", "输出目录不能与游戏目录相同")
            return None
        return game, mtool, out

    def _set_running(self, running):
        self.running = running
        self.start_btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self.precheck_btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self.cancel_btn.configure(state=tk.NORMAL if running else tk.DISABLED)
        if running:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _run(self, dry, iterate=False):
        paths = self._validate()
        if not paths:
            return
        self._save_history()
        self.hist_combo["values"] = [self._hist_label(it) for it in self.history]
        self.log.configure(state=tk.NORMAL)
        self.log.delete("1.0", tk.END)
        self.log.configure(state=tk.DISABLED)
        self.rate_var.set("—")
        if dry:
            self.status_var.set("预检中...")
        elif iterate:
            self.status_var.set("迭代汉化中...")
        else:
            self.status_var.set("正在汉化...")
        self._set_running(True)
        inplace = self.inplace_var.get() and not dry
        t = threading.Thread(target=self._worker,
                             args=(*paths, dry, inplace, iterate), daemon=True)
        t.start()

    def _start(self):
        if self.running:
            return
        if self.inplace_var.get():
            ok = messagebox.askyesno(
                "⚠ 危险操作确认",
                "你选择了「直接覆盖原游戏文件」。\n\n"
                "原游戏的 data/js 会被改写，字体将被安装。\n"
                "系统会自动备份原文件到输出目录，之后可用「还原原文件」按钮恢复。\n\n"
                "确认继续？")
            if not ok:
                return
        self._run(dry=False)

    def _start_iterate(self):
        """一键迭代：汉化 + 自动导出剩余待翻译。"""
        if self.running:
            return
        if self.inplace_var.get():
            ok = messagebox.askyesno(
                "⚠ 危险操作确认",
                "迭代模式会直接覆盖原游戏文件。\n"
                "汉化后会立即重新导出剩余待翻译文本。\n\n确认继续？")
            if not ok:
                return
        self._run(dry=False, iterate=True)

    def _precheck(self):
        if self.running:
            return
        self._run(dry=True)

    def _cancel(self):
        if not self.running or not self.proc:
            return
        try:
            self.proc.terminate()
            self.status_var.set("已取消")
            self._log("已取消运行", "warn")
        except Exception:
            pass

    def _worker(self, game, mtool, out, dry, inplace=False, iterate=False):
        cmd = build_cmd(SCRIPT, [])
        if dry:
            cmd.append("--dry-run")
        if inplace:
            cmd.append("--inplace")
        if iterate and not dry:
            cmd.append("--iterate")
        cmd += [game, mtool, out]
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in self.proc.stdout:
                line = line.rstrip()
                m = re.search(r"PRECHECK_RESULT .*rate=([\d.]+)", line)
                if m:
                    self.log_queue.put(("rate", m.group(1) + "%"))
                elif "覆盖率" in line:
                    self.log_queue.put(("ok", line))
                elif "步骤" in line or "完成" in line:
                    self.log_queue.put(("step", line))
                elif "错误" in line or "失败" in line or "异常" in line:
                    self.log_queue.put(("err", line))
                elif "警告" in line or "跳过" in line:
                    self.log_queue.put(("warn", line))
                else:
                    self.log_queue.put(("log", line))
            code = self.proc.wait()
            if code == 0:
                self.log_queue.put(("done", (out, dry, inplace)))
            else:
                self.log_queue.put(("status", f"失败（退出码 {code}）"))
        except Exception as e:
            self.log_queue.put(("status", "出错"))
            self.log_queue.put(("err", f"异常：{e}"))
        finally:
            self.log_queue.put(("reset", ""))

    # ---------- 日志与队列 ----------

    def _log(self, text, tag="info"):
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, text + "\n", tag)
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)
        self._write_logfile(text)

    def _write_logfile(self, text):
        """同步写入日志文件，便于事后排查。"""
        try:
            if self._log_file is None:
                os.makedirs(LOG_DIR, exist_ok=True)
                stamp = time.strftime("%Y%m%d_%H%M%S")
                path = os.path.join(LOG_DIR, f"{stamp}.log")
                self._log_file = open(path, "w", encoding="utf-8")
                self._log_file.write(
                    f"# RPG Maker 一键汉化工具 运行日志 {stamp}\n")
            self._log_file.write(text + "\n")
            self._log_file.flush()
        except Exception:
            pass  # 日志写入失败不应影响主流程

    def _open_logs(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        try:
            os.startfile(LOG_DIR)
        except Exception as e:
            messagebox.showerror("提示", f"无法打开日志目录：{e}")

    def _poll_log(self):
        while True:
            try:
                kind, text = self.log_queue.get_nowait()
            except queue.Empty:
                break
            if kind in ("log", "info", "step", "ok", "warn", "err"):
                self._log(text, kind if kind != "log" else "info")
            elif kind == "rate":
                self.rate_var.set(text)
            elif kind == "status":
                self.status_var.set(text)
            elif kind == "done":
                out, dry, did_inplace = text
                self.status_var.set("预检完成" if dry else "完成")
                if not dry:
                    self.open_btn.configure(state=tk.NORMAL)
                    self._save_history()
                    if did_inplace:
                        play = self.game_var.get().strip()
                        msg = (f"已直接汉化原游戏目录：\n{play}\n\n"
                               "原文件已备份到输出目录的「原文件备份_时间戳」文件夹。"
                               "如需恢复，点击「还原原文件」按钮。")
                    else:
                        play = os.path.join(out, "汉化版游戏")
                        msg = (f"汉化完成！\n\n可玩游戏目录：\n{play}\n\n"
                               "双击 Game.exe 即可运行。")
                    messagebox.showinfo("完成", msg)
            elif kind == "tooldone":
                title, path = text
                self.status_var.set(f"{title}完成")
                if title == "生成术语表":
                    msg = (f"术语表已生成：\n{path}\n\n"
                           "译名留空，填写后可在翻译对话框「术语表」里选择它。")
                else:
                    msg = f"质量报告已生成：\n{path}"
                if messagebox.askyesno(title, msg + "\n\n是否打开所在文件夹？"):
                    try:
                        os.startfile(os.path.dirname(path))
                    except Exception:
                        pass
            elif kind == "exported":
                self.status_var.set("已导出待翻译文本")
                messagebox.showinfo(
                    "导出完成",
                    f"待翻译文本已导出：\n{text}\n\n"
                    "可用外部工具（AiNiee / 大模型 / 翻译姬等）翻译，\n"
                    "翻完后把该文件选为「翻译文件」即可一键汉化。")
            elif kind == "reset":
                self._set_running(False)
        self.root.after(100, self._poll_log)

    def _copy_log(self):
        text = self.log.get("1.0", tk.END)
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set("日志已复制")

    def _open_out(self):
        out = self.out_var.get().strip()
        if self.inplace_var.get():
            target = self.game_var.get().strip() or out
        else:
            play = os.path.join(out, "汉化版游戏")
            target = play if os.path.isdir(play) else out
        if os.path.isdir(target):
            os.startfile(target)
        else:
            messagebox.showwarning("提示", "输出目录尚不存在")

    def _open_game(self):
        game = self.game_var.get().strip()
        if os.path.isdir(game):
            os.startfile(game)
        else:
            messagebox.showwarning("提示", "游戏目录不存在")

    def _export_pending(self):
        """从游戏导出待翻译文本（不依赖 MTool）。"""
        game = self.game_var.get().strip()
        if not game or not os.path.isdir(game):
            messagebox.showerror("错误", "请先选择有效的游戏目录")
            return
        out_json = filedialog.asksaveasfilename(
            title="导出待翻译文本", defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")],
            initialfile="待翻译_全部.json",
            initialdir=game)
        if not out_json:
            return

        # 若已有翻译文件，询问是否跳过已译条目
        existing = self.mtool_var.get().strip()
        args = build_cmd(SCRIPT, ["--export", game, out_json])
        if existing and os.path.isfile(existing):
            if messagebox.askyesno(
                    "增量导出",
                    f"检测到已有翻译文件：\n{os.path.basename(existing)}\n\n"
                    "是否只导出尚未翻译的条目？\n（选「否」则导出全部文本）"):
                args.append(existing)

        self.status_var.set("正在导出待翻译文本...")
        self._set_running(True)
        self.log.configure(state=tk.NORMAL)
        self.log.delete("1.0", tk.END)
        self.log.configure(state=tk.DISABLED)

        def worker():
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            try:
                proc = subprocess.Popen(
                    args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                for line in proc.stdout:
                    self.log_queue.put(("log", line.rstrip()))
                proc.wait()
                self.log_queue.put(("exported", out_json))
            except Exception as e:
                self.log_queue.put(("err", f"导出异常：{e}"))
            finally:
                self.log_queue.put(("reset", ""))

        threading.Thread(target=worker, daemon=True).start()

    def _open_proofread(self):
        """打开校对界面，默认用当前翻译文件。"""
        src = self.mtool_var.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("错误", "请先选择要校对的翻译文件")
            return
        ProofreadDialog(self, src)

    def _gen_glossary(self):
        """从游戏数据 + 待翻译文本生成术语表。"""
        game = self.game_var.get().strip()
        if not game or not os.path.isdir(game):
            messagebox.showerror("错误", "请先选择游戏目录")
            return
        # 优先用当前翻译文件，其次找待翻译文件
        src = self.mtool_var.get().strip()
        if not src or not os.path.isfile(src):
            for name in ("待翻译_全部.json", "待翻译.json"):
                p = os.path.join(game, name)
                if os.path.isfile(p):
                    src = p
                    break
        if not src or not os.path.isfile(src):
            messagebox.showerror(
                "错误",
                "找不到待翻译文件。\n请先点「导出待翻译文件」生成，或手动选择翻译文件。")
            return

        out = filedialog.asksaveasfilename(
            title="保存术语表", defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")],
            initialfile="glossary.json", initialdir=game)
        if not out:
            return

        script = os.path.join(HERE, "glossary_extract.py")
        self._run_tool(build_cmd(script, [game, src, "-o", out]),
                       "生成术语表", out)

    def _convert_zh(self):
        """简繁转换当前翻译文件。"""
        src = self.mtool_var.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("错误", "请先选择要转换的翻译文件")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("简繁转换")
        dlg.geometry("420x220")
        dlg.transient(self.root)
        dlg.grab_set()

        mode = tk.StringVar(value="t2s")
        ttk.Label(dlg, text="选择转换方向：", padding=(16, 14, 16, 6)).pack(anchor="w")
        opts = [("繁 → 简", "t2s"), ("简 → 繁", "s2t"),
                ("简 → 台繁", "s2tw"), ("台繁 → 简", "tw2s")]
        box = ttk.Frame(dlg, padding=(16, 0))
        box.pack(anchor="w")
        for label, val in opts:
            ttk.Radiobutton(box, text=label, value=val, variable=mode).pack(
                side=tk.LEFT, padx=(0, 12))

        info = ttk.Label(dlg, text=f"源文件：{os.path.basename(src)}",
                         style="Muted.TLabel", padding=(16, 12, 16, 0))
        info.pack(anchor="w")

        def do_convert():
            out = os.path.splitext(src)[0] + f"_{mode.get()}.json"
            dlg.destroy()
            script = os.path.join(HERE, "convert_zh.py")
            self._run_tool(build_cmd(script, [src, "-o", out,
                                             "--to", mode.get()]),
                           "简繁转换", out)

        bar = ttk.Frame(dlg, padding=16)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(bar, text="开始转换", bootstyle="success",
                   command=do_convert).pack(side=tk.RIGHT)
        ttk.Button(bar, text="取消", command=dlg.destroy).pack(side=tk.RIGHT, padx=8)

    def _open_refine(self):
        """精修当前译文中质量不合格的条目。"""
        src = self.mtool_var.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("错误", "请先选择要精修的翻译文件")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("精修低质量译文")
        dlg.geometry("560x340")
        dlg.transient(self.root)
        dlg.grab_set()

        ttk.Label(dlg, text=f"文件：{os.path.basename(src)}",
                  padding=(16, 12, 16, 4)).pack(anchor="w")
        ttk.Label(dlg, text="只重翻有问题的条目（未翻译、残留假名等），正常条目保持不变。",
                  style="Muted.TLabel", padding=(16, 0, 16, 8)).pack(anchor="w")

        form = ttk.Frame(dlg, padding=(16, 0))
        form.pack(fill=tk.X)
        form.columnconfigure(1, weight=1)

        base_var = tk.StringVar(value="https://api.deepseek.com/v1")
        model_var = tk.StringVar(value="deepseek-chat")
        key_var = tk.StringVar()
        batch_var = tk.StringVar(value="10")
        dry_var = tk.BooleanVar(value=True)

        r = 0
        for label, var, show in (("Base URL", base_var, None),
                                 ("模型", model_var, None),
                                 ("API Key", key_var, "*")):
            ttk.Label(form, text=label + "：").grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(form, textvariable=var, show=show or "").grid(
                row=r, column=1, sticky="ew", padx=6, pady=3)
            r += 1
        ttk.Label(form, text="每批条数：").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Spinbox(form, from_=3, to=30, textvariable=batch_var, width=6).grid(
            row=r, column=1, sticky="w", padx=6, pady=3)

        log = tk.Text(dlg, height=6, wrap=tk.WORD, font=(MONO, 9),
                      state=tk.DISABLED)
        log.pack(fill=tk.BOTH, expand=True, padx=16, pady=(8, 4))

        def put(text):
            log.configure(state=tk.NORMAL)
            log.insert(tk.END, text + "\n")
            log.see(tk.END)
            log.configure(state=tk.DISABLED)

        def run(dry):
            script = os.path.join(HERE, "refine.py")
            cmd = build_cmd(script, [src,
                   "--base-url", base_var.get().strip() or "https://api.deepseek.com/v1",
                   "--model", model_var.get().strip() or "deepseek-chat",
                   "--batch-size", batch_var.get() or "10"])
            if dry:
                cmd.append("--dry-run")
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["TRANSLATE_API_KEY"] = key_var.get().strip()

            def worker():
                try:
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace", env=env,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    for line in proc.stdout:
                        self.after(0, put, line.rstrip())
                    proc.wait()
                    if not dry and proc.returncode == 0:
                        self.after(0, lambda: self.app.status_var.set("精修完成"))
                except Exception as e:
                    self.after(0, put, f"异常：{e}")

            threading.Thread(target=worker, daemon=True).start()

        bar = ttk.Frame(dlg, padding=16)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(bar, text="只统计", command=lambda: run(True)).pack(side=tk.LEFT)
        ttk.Button(bar, text="开始精修", bootstyle="success",
                   command=lambda: run(False)).pack(side=tk.LEFT, padx=8)
        ttk.Button(bar, text="关闭", command=dlg.destroy).pack(side=tk.RIGHT)

    def _quality_report(self):
        """对当前翻译文件生成质量报告。"""
        src = self.mtool_var.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("错误", "请先选择要检查的翻译文件")
            return
        out = filedialog.asksaveasfilename(
            title="保存质量报告", defaultextension=".txt",
            filetypes=[("文本文件", "*.txt")],
            initialfile="质量报告.txt",
            initialdir=os.path.dirname(src))
        if not out:
            return
        script = os.path.join(HERE, "quality_report.py")
        self._run_tool(build_cmd(script, [src, "-o", out]),
                       "质量报告", out)

    def _run_tool(self, cmd, title, result_path):
        """通用小工具执行：后台跑脚本，日志输出到主日志区。"""
        self.status_var.set(f"{title}中...")
        self._set_running(True)
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        def worker():
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                for line in proc.stdout:
                    self.log_queue.put(("log", line.rstrip()))
                proc.wait()
                if proc.returncode == 0:
                    self.log_queue.put(("tooldone", (title, result_path)))
                else:
                    self.log_queue.put(("status", f"{title}失败"))
            except Exception as e:
                self.log_queue.put(("err", f"{title}异常：{e}"))
            finally:
                self.log_queue.put(("reset", ""))

        threading.Thread(target=worker, daemon=True).start()

    def _open_translate(self):
        """打开翻译对话框，默认带入当前翻译文件或游戏目录下的待翻译文件。"""
        default = self.mtool_var.get().strip()
        if not default:
            game = self.game_var.get().strip()
            if game and os.path.isdir(game):
                for name in ("待翻译_全部.json", "待翻译.json"):
                    p = os.path.join(game, name)
                    if os.path.isfile(p):
                        default = p
                        break
        TranslateDialog(self, default)

    def _export_config(self):
        path = filedialog.asksaveasfilename(
            title="导出配置", defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")],
            initialfile="汉化配置.json")
        if not path:
            return
        cfg = {
            "game": self.game_var.get().strip(),
            "mtool": self.mtool_var.get().strip(),
            "out": self.out_var.get().strip(),
            "out_inside": self.out_inside_var.get(),
            "inplace": self.inplace_var.get(),
            "theme": self.theme_name,
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            self.status_var.set("配置已导出")
        except Exception as e:
            messagebox.showerror("失败", f"导出失败：{e}")

    def _import_config(self):
        path = filedialog.askopenfilename(
            title="导入配置", filetypes=[("JSON 文件", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
            self.game_var.set(cfg.get("game", ""))
            self.mtool_var.set(cfg.get("mtool", ""))
            self.out_var.set(cfg.get("out", ""))
            self.out_inside_var.set(cfg.get("out_inside", True))
            self.inplace_var.set(cfg.get("inplace", False))
            # 主题不同则切换
            if cfg.get("theme") and cfg["theme"] != self.theme_name:
                self._toggle_theme()
            self._on_inplace_toggle()
            self.status_var.set("配置已导入")
        except Exception as e:
            messagebox.showerror("失败", f"导入失败：{e}")


class ProofreadDialog(tk.Toplevel):
    """校对界面：原文/译文对照、筛选问题、双击编辑、保存回 JSON。"""

    FILTERS = ["全部", "仅问题条目", "未翻译", "残留假名", "控制符丢失",
               "长度异常", "空译文", "术语不一致"]

    def __init__(self, app, json_path, glossary_path=None):
        self.app = app
        super().__init__(app.root)
        self.title(f"校对 · {os.path.basename(json_path)}")
        self.geometry("1080x680")
        self.transient(app.root)
        self.json_path = json_path
        self.glossary = {}
        self.data = {}
        self.dirty = False
        self.rows = []

        self._load(glossary_path)

        self.search_var = tk.StringVar()
        self.filter_var = tk.StringVar(value="仅问题条目")
        self.count_var = tk.StringVar(value="")

        self._build()
        self._refresh()

    def _load(self, glossary_path):
        with open(self.json_path, encoding="utf-8") as f:
            self.data = json.load(f)
        gpath = glossary_path
        if not gpath:
            cand = os.path.join(os.path.dirname(self.json_path), "glossary.json")
            if os.path.isfile(cand):
                gpath = cand
        if gpath and os.path.isfile(gpath):
            try:
                with open(gpath, encoding="utf-8") as f:
                    self.glossary = {k: v for k, v in json.load(f).items() if v}
            except Exception:
                self.glossary = {}

    def _build(self):
        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill=tk.X)

        ttk.Label(top, text="搜索").pack(side=tk.LEFT)
        e = ttk.Entry(top, textvariable=self.search_var, width=28)
        e.pack(side=tk.LEFT, padx=(4, 12))
        e.bind("<KeyRelease>", lambda ev: self._refresh())

        ttk.Label(top, text="筛选").pack(side=tk.LEFT)
        cb = ttk.Combobox(top, textvariable=self.filter_var, state="readonly",
                          values=self.FILTERS, width=12)
        cb.pack(side=tk.LEFT, padx=4)
        cb.bind("<<ComboboxSelected>>", lambda ev: self._refresh())

        ttk.Label(top, textvariable=self.count_var, style="Muted.TLabel").pack(
            side=tk.LEFT, padx=12)

        ttk.Button(top, text="保存", bootstyle="success",
                   command=self._save).pack(side=tk.RIGHT)
        ttk.Button(top, text="关闭", command=self._close).pack(side=tk.RIGHT, padx=8)

        # 表格
        box = ttk.Frame(self, padding=(12, 4, 12, 10))
        box.pack(fill=tk.BOTH, expand=True)
        cols = ("idx", "tag", "src", "dst")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", height=20)
        self.tree.heading("idx", text="#")
        self.tree.heading("tag", text="问题")
        self.tree.heading("src", text="原文")
        self.tree.heading("dst", text="译文")
        self.tree.column("idx", width=52, anchor="center", stretch=False)
        self.tree.column("tag", width=110, stretch=False)
        self.tree.column("src", width=430)
        self.tree.column("dst", width=430)
        vs = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        hs = ttk.Scrollbar(box, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)

        self.tree.tag_configure("bad", foreground=self.app.c["err"])
        self.tree.tag_configure("ok", foreground=self.app.c["fg"])
        self.tree.bind("<Double-1>", self._edit)

        ttk.Label(self, text="双击一行可编辑译文；修改后点「保存」写回文件。",
                  style="Muted.TLabel", padding=(12, 0, 12, 8)).pack(fill=tk.X)

    def _refresh(self):
        try:
            import quality_report as qr
        except ImportError:
            qr = None

        kw = self.search_var.get().strip().lower()
        mode = self.filter_var.get()

        # 一次渲染过多行会卡顿，限制单次显示上限
        MAX_ROWS = 2000
        self.tree.delete(*self.tree.get_children())
        self.rows = []
        shown = 0
        bad_total = 0
        truncated = False

        for i, (src, dst) in enumerate(self.data.items(), 1):
            tags = qr.classify(src, dst, self.glossary) if qr else []
            if tags:
                bad_total += 1

            if mode == "仅问题条目" and not tags:
                continue
            if mode not in ("全部", "仅问题条目") and mode not in tags:
                continue
            if kw and kw not in src.lower() and kw not in str(dst).lower():
                continue

            shown += 1
            # 统计已完整，仅限制实际渲染行数以保持流畅
            if len(self.rows) >= MAX_ROWS:
                truncated = True
                continue
            tag_text = "/".join(tags) if tags else "—"
            item = self.tree.insert(
                "", tk.END, values=(i, tag_text, src[:200], str(dst)[:200]),
                tags=("bad",) if tags else ("ok",))
            self.rows.append((item, src))

        msg = f"符合 {shown} / 共 {len(self.data)} 条，问题 {bad_total} 条"
        if truncated:
            msg += f"（仅显示前 {MAX_ROWS} 条，请用搜索缩小范围）"
        self.count_var.set(msg)

    def _edit(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        idx = self.tree.index(item)
        if idx >= len(self.rows):
            return
        _, src = self.rows[idx]

        dlg = tk.Toplevel(self)
        dlg.title("编辑译文")
        dlg.geometry("720x420")
        dlg.transient(self)
        dlg.grab_set()

        ttk.Label(dlg, text="原文：", padding=(12, 10, 12, 2)).pack(anchor="w")
        src_box = tk.Text(dlg, height=5, wrap=tk.WORD, font=(FONT, 10))
        src_box.pack(fill=tk.X, padx=12)
        src_box.insert("1.0", src)
        src_box.configure(state=tk.DISABLED)

        ttk.Label(dlg, text="译文：", padding=(12, 8, 12, 2)).pack(anchor="w")
        dst_box = tk.Text(dlg, height=8, wrap=tk.WORD, font=(FONT, 10))
        dst_box.pack(fill=tk.BOTH, expand=True, padx=12)
        dst_box.insert("1.0", self.data.get(src, ""))
        dst_box.focus_set()

        def do_save():
            self.data[src] = dst_box.get("1.0", tk.END).rstrip("\n")
            self.dirty = True
            dlg.destroy()
            self._refresh()

        bar = ttk.Frame(dlg, padding=12)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text="确定", bootstyle="success",
                   command=do_save).pack(side=tk.RIGHT)
        ttk.Button(bar, text="取消", command=dlg.destroy).pack(side=tk.RIGHT, padx=8)
        dlg.bind("<Control-Return>", lambda e: do_save())

    def _save(self):
        try:
            with open(self.json_path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            self.dirty = False
            self.app.status_var.set("校对结果已保存")
            messagebox.showinfo("已保存", f"已写回：\n{self.json_path}", parent=self)
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self)

    def _close(self):
        if self.dirty:
            if not messagebox.askyesno("未保存", "有修改尚未保存，确定关闭？", parent=self):
                return
        self.destroy()


class TranslateDialog(tk.Toplevel):
    """翻译对话框：把待翻译 JSON 交给 translate_batch.py 翻译。

    参考 WWWee80/MTool-Translator 的设计：引擎配置、术语表、上下文、断点续译。
    翻译由用户自己的 API Key 发起，本工具不内置任何密钥。
    """

    PRESETS = {
        "DeepSeek": ("https://api.deepseek.com/v1", "deepseek-chat"),
        "OpenAI": ("https://api.openai.com/v1", "gpt-4o-mini"),
        "Ollama 本地": ("http://127.0.0.1:11434/v1", "qwen2.5:7b"),
        "自定义": ("", ""),
    }

    def __init__(self, app, default_input=""):
        # app 是主窗口 App 实例（需要它的 mtool_var/status_var），窗口 master 用 app.root
        self.app = app
        super().__init__(app.root)
        self.title("翻译待翻译文件")
        self.geometry("740x740")
        self.transient(app.root)
        self.proc = None
        self.ui_queue = queue.Queue()

        # 恢复上次的翻译配置（不含 API Key，安全考虑不落盘）
        cfg = self._load_cfg()
        preset = cfg.get("preset", "DeepSeek")
        if preset not in self.PRESETS:
            preset = "DeepSeek"
        self.in_var = tk.StringVar(value=default_input)
        self.out_var = tk.StringVar()
        self.preset_var = tk.StringVar(value=preset)
        self.base_var = tk.StringVar(
            value=cfg.get("base_url", self.PRESETS[preset][0]))
        self.model_var = tk.StringVar(
            value=cfg.get("model", self.PRESETS[preset][1]))
        self.key_var = tk.StringVar()
        self.glossary_var = tk.StringVar()
        self.batch_var = tk.StringVar(value=cfg.get("batch", "20"))
        self.ctx_var = tk.StringVar(value=cfg.get("ctx", "0"))
        self.workers_var = tk.StringVar(value=cfg.get("workers", "1"))
        self.chars_var = tk.StringVar(value=cfg.get("chars", "1500"))
        self.source_var = tk.StringVar(value=cfg.get("source", "ja"))
        self.target_var = tk.StringVar(value=cfg.get("target", "zh-CN"))
        self.show_key = False
        self.progress_var = tk.DoubleVar(value=0)
        self.stat_var = tk.StringVar(value="就绪")
        self.pause_flag = os.path.join(HERE, ".translate_pause.flag")
        self.failed_file = os.path.join(HERE, ".translate_failed.json")
        self.paused = False
        self.price_var = tk.StringVar(value=cfg.get("price", "0"))
        self.reset_failed()

        self._build()

    def _load_cfg(self):
        try:
            with open(TRANS_CFG, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_cfg(self):
        """保存翻译配置（故意不含 API Key）。"""
        try:
            with open(TRANS_CFG, "w", encoding="utf-8") as f:
                json.dump({
                    "preset": self.preset_var.get(),
                    "base_url": self.base_var.get().strip(),
                    "model": self.model_var.get().strip(),
                    "batch": self.batch_var.get(),
                    "ctx": self.ctx_var.get(),
                    "workers": self.workers_var.get(),
                    "chars": self.chars_var.get(),
                    "source": self.source_var.get(),
                    "target": self.target_var.get(),
                    "price": self.price_var.get(),
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _build(self):
        pad = {"padx": 8, "pady": 4}
        f = ttk.Frame(self, padding=14)
        f.pack(fill=tk.BOTH, expand=True)
        f.columnconfigure(1, weight=1)

        r = 0
        ttk.Label(f, text="输入 JSON：").grid(row=r, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.in_var).grid(row=r, column=1, sticky="ew", **pad)
        ttk.Button(f, text="浏览", width=8, command=self._pick_in).grid(row=r, column=2, **pad)
        r += 1
        ttk.Label(f, text="输入说明：待翻译文件（{原文:原文}），可先用「导出待翻译」生成。",
                  style="Muted.TLabel").grid(row=r, column=1, sticky="w", padx=8)
        r += 1

        ttk.Label(f, text="输出 JSON：").grid(row=r, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.out_var).grid(row=r, column=1, sticky="ew", **pad)
        ttk.Button(f, text="浏览", width=8, command=self._pick_out).grid(row=r, column=2, **pad)
        r += 1

        ttk.Label(f, text="引擎：").grid(row=r, column=0, sticky="w", **pad)
        cb = ttk.Combobox(f, textvariable=self.preset_var, state="readonly",
                          values=list(self.PRESETS), width=16)
        cb.grid(row=r, column=1, sticky="w", **pad)
        cb.bind("<<ComboboxSelected>>", self._on_preset)
        r += 1

        ttk.Label(f, text="Base URL：").grid(row=r, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.base_var).grid(row=r, column=1, sticky="ew", **pad)
        self.test_btn = ttk.Button(f, text="测试连接", width=10, command=self._test_conn)
        self.test_btn.grid(row=r, column=2, **pad)
        r += 1
        ttk.Label(f, text="模型：").grid(row=r, column=0, sticky="w", **pad)
        self.model_cb = ttk.Combobox(f, textvariable=self.model_var)
        self.model_cb.grid(row=r, column=1, sticky="ew", **pad)
        self.fetch_btn = ttk.Button(f, text="获取模型", width=10, command=self._fetch_models)
        self.fetch_btn.grid(row=r, column=2, **pad)
        r += 1
        ttk.Label(f, text="API Key：").grid(row=r, column=0, sticky="w", **pad)
        self.key_entry = ttk.Entry(f, textvariable=self.key_var, show="*")
        self.key_entry.grid(row=r, column=1, sticky="ew", **pad)
        self.eye_btn = ttk.Button(f, text="显示", width=10, command=self._toggle_key)
        self.eye_btn.grid(row=r, column=2, **pad)
        r += 1
        ttk.Label(f, text="仅本机使用，不写入任何文件。Ollama 本地模型可留空。",
                  style="Muted.TLabel").grid(row=r, column=1, sticky="w", padx=8)
        r += 1

        ttk.Label(f, text="术语表：").grid(row=r, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.glossary_var).grid(row=r, column=1, sticky="ew", **pad)
        ttk.Button(f, text="浏览", width=8, command=self._pick_glossary).grid(row=r, column=2, **pad)
        r += 1
        ttk.Label(f, text="可选。JSON {原文:译名} 或每行「原文=译名」，用于统一人名/术语。",
                  style="Muted.TLabel").grid(row=r, column=1, sticky="w", padx=8)
        r += 1

        # 语言设置
        lang = ttk.Frame(f)
        lang.grid(row=r, column=0, columnspan=3, sticky="w", pady=(4, 2))
        ttk.Label(lang, text="源语言").pack(side=tk.LEFT)
        ttk.Combobox(lang, textvariable=self.source_var, state="readonly", width=8,
                     values=["auto", "ja", "en", "ko", "zh-CN"]).pack(
            side=tk.LEFT, padx=(4, 16))
        ttk.Label(lang, text="目标语言").pack(side=tk.LEFT)
        ttk.Combobox(lang, textvariable=self.target_var, state="readonly", width=8,
                     values=["zh-CN", "zh-TW", "en", "ja"]).pack(side=tk.LEFT, padx=4)
        r += 1

        # 翻译参数
        opt = ttk.Frame(f)
        opt.grid(row=r, column=0, columnspan=3, sticky="w", pady=(2, 2))
        ttk.Label(opt, text="并发").pack(side=tk.LEFT)
        ttk.Spinbox(opt, from_=1, to=32, textvariable=self.workers_var, width=4).pack(
            side=tk.LEFT, padx=(4, 12))
        ttk.Label(opt, text="每批条数").pack(side=tk.LEFT)
        ttk.Spinbox(opt, from_=5, to=100, textvariable=self.batch_var, width=4).pack(
            side=tk.LEFT, padx=(4, 12))
        ttk.Label(opt, text="分段字符").pack(side=tk.LEFT)
        ttk.Spinbox(opt, from_=0, to=8000, increment=100,
                    textvariable=self.chars_var, width=6).pack(side=tk.LEFT, padx=(4, 12))
        ttk.Label(opt, text="单价(元/百万字符)").pack(side=tk.LEFT)
        ttk.Entry(opt, textvariable=self.price_var, width=6).pack(
            side=tk.LEFT, padx=4)
        r += 1

        opt2 = ttk.Frame(f)
        opt2.grid(row=r, column=0, columnspan=3, sticky="w", pady=(2, 6))
        ttk.Label(opt2, text="上下文行数").pack(side=tk.LEFT)
        ttk.Spinbox(opt2, from_=0, to=20, textvariable=self.ctx_var, width=4).pack(
            side=tk.LEFT, padx=(4, 12))
        self.resume_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt2, text="断点续译", variable=self.resume_var).pack(side=tk.LEFT)
        ttk.Label(opt2, text="并发建议 4-8（LLM）；传统引擎可更高",
                  style="Muted.TLabel").pack(side=tk.LEFT, padx=12)
        r += 1

        # 进度条 + 统计
        prog_box = ttk.Frame(f)
        prog_box.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        self.progress = ttk.Progressbar(prog_box, mode="determinate",
                                        variable=self.progress_var, maximum=100)
        self.progress.pack(fill=tk.X)
        ttk.Label(prog_box, textvariable=self.stat_var, style="Muted.TLabel").pack(
            anchor="w", pady=(2, 0))
        r += 1

        bar = ttk.Frame(f)
        bar.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(4, 8))
        self.start_btn = ttk.Button(bar, text="开始翻译", style="Accent.TButton",
                                    command=self._start)
        self.start_btn.pack(side=tk.LEFT)
        self.pause_btn = ttk.Button(bar, text="暂停", state=tk.DISABLED,
                                    command=self._toggle_pause)
        self.pause_btn.pack(side=tk.LEFT, padx=8)
        self.stop_btn = ttk.Button(bar, text="停止", state=tk.DISABLED, command=self._stop)
        self.stop_btn.pack(side=tk.LEFT)
        self.retry_btn = ttk.Button(bar, text="重试失败项", state=tk.DISABLED,
                                    command=self._retry_failed)
        self.retry_btn.pack(side=tk.LEFT, padx=8)
        ttk.Button(bar, text="估算费用", command=self._estimate).pack(side=tk.LEFT)
        ttk.Button(bar, text="关闭", command=self.destroy).pack(side=tk.RIGHT)
        r += 1

        self.log = tk.Text(f, height=11, wrap=tk.WORD, state=tk.DISABLED,
                           font=(MONO, 9))
        self.log.grid(row=r, column=0, columnspan=3, sticky="nsew")
        f.rowconfigure(r, weight=1)
        sc = ttk.Scrollbar(f, command=self.log.yview)
        sc.grid(row=r, column=2, sticky="ns")
        self.log.configure(yscrollcommand=sc.set)
        self.after(100, self._poll)

    def _on_preset(self, event=None):
        name = self.preset_var.get()
        base, model = self.PRESETS.get(name, ("", ""))
        if base:
            self.base_var.set(base)
        if model:
            self.model_var.set(model)

    def _toggle_key(self):
        self.show_key = not self.show_key
        self.key_entry.configure(show="" if self.show_key else "*")
        self.eye_btn.configure(text="隐藏" if self.show_key else "显示")

    def _client(self):
        from openai import OpenAI
        return OpenAI(api_key=self.key_var.get().strip() or "sk-none",
                      base_url=self.base_var.get().strip() or "https://api.deepseek.com/v1")

    def _test_conn(self):
        """发一条最小请求，验证 Base URL / 模型 / Key 是否可用。"""
        self.test_btn.configure(state=tk.DISABLED, text="测试中...")
        self.stat_var.set("正在测试连接...")

        def worker():
            try:
                client = self._client()
                t0 = time.time()
                resp = client.chat.completions.create(
                    model=self.model_var.get().strip() or "deepseek-chat",
                    messages=[{"role": "user", "content": "你好，世界"}],
                    max_tokens=16, temperature=0)
                reply = (resp.choices[0].message.content or "").strip()
                cost = time.time() - t0
                self._ui("log", f"✓ 连接成功（{cost:.2f}s）：{reply[:60]}")
                self._ui("stat", f"连接成功，延迟 {cost:.2f}s")
            except Exception as e:
                self._ui("log", f"✗ 连接失败：{e}")
                self._ui("stat", "连接失败")
            finally:
                self._ui("test_done", None)

        threading.Thread(target=worker, daemon=True).start()

    def _fetch_models(self):
        """拉取 {base_url}/models 填入模型下拉。"""
        self.fetch_btn.configure(state=tk.DISABLED, text="获取中...")
        base = self.base_var.get().strip().rstrip("/")

        def worker():
            try:
                import urllib.request
                req = urllib.request.Request(
                    base + "/models",
                    headers={"Authorization": f"Bearer {self.key_var.get().strip()}"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                names = [m.get("id") for m in data.get("data", []) if m.get("id")]
                self._ui("models", names)
            except Exception as e:
                self._ui("log", f"获取模型失败：{e}")
                self._ui("stat", "获取模型失败")
            finally:
                self._ui("fetch_done", None)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_models(self, names):
        if not names:
            self._log("未返回模型列表")
            return
        self.model_cb.configure(values=names)
        if self.model_var.get() not in names:
            self.model_var.set(names[0])
        self._log(f"获取到 {len(names)} 个模型")
        self.stat_var.set(f"已加载 {len(names)} 个模型")

    def _pick_in(self):
        p = filedialog.askopenfilename(title="选择待翻译 JSON",
                                       filetypes=[("JSON", "*.json")])
        if p:
            self.in_var.set(os.path.normpath(p))

    def _pick_out(self):
        p = filedialog.asksaveasfilename(title="保存译文 JSON", defaultextension=".json",
                                         filetypes=[("JSON", "*.json")],
                                         initialfile="译文.json")
        if p:
            self.out_var.set(os.path.normpath(p))

    def _pick_glossary(self):
        p = filedialog.askopenfilename(
            title="选择术语表",
            filetypes=[("术语表", "*.json *.txt"), ("所有文件", "*.*")])
        if p:
            self.glossary_var.set(os.path.normpath(p))

    def _log(self, text):
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, text + "\n")
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)

    def reset_failed(self):
        """清理上次的失败记录。"""
        try:
            if os.path.exists(self.failed_file):
                os.remove(self.failed_file)
        except Exception:
            pass

    def _toggle_pause(self):
        """暂停/继续：通过创建/删除标志文件通知子进程。"""
        if self.paused:
            try:
                if os.path.exists(self.pause_flag):
                    os.remove(self.pause_flag)
            except Exception:
                pass
            self.paused = False
            self.pause_btn.configure(text="暂停")
            self.stat_var.set("已继续")
        else:
            try:
                with open(self.pause_flag, "w") as f:
                    f.write("1")
            except Exception as e:
                self._log(f"暂停失败：{e}")
                return
            self.paused = True
            self.pause_btn.configure(text="继续")
            self.stat_var.set("已暂停（当前批次完成后停住）")

    def _estimate(self):
        """按总字符数估算费用。"""
        src = self.in_var.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("错误", "请先选择待翻译 JSON", parent=self)
            return
        try:
            with open(src, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            messagebox.showerror("错误", f"读取失败：{e}", parent=self)
            return

        # 与后端一致：只算未翻译条目
        todo = [v for k, v in data.items() if k == v or not v]
        total_chars = sum(len(v) for v in todo)
        try:
            price = float(self.price_var.get() or 0)
        except ValueError:
            price = 0

        msg = f"待翻译 {len(todo)} 条，共 {total_chars} 字符"
        if price > 0:
            cost = total_chars / 1_000_000 * price
            msg += f"\n按 {price} 元/百万字符 估算 ≈ {cost:.2f} 元"
        else:
            msg += "\n未填单价，无法估算金额"
        self._log(msg.replace("\n", "  "))
        messagebox.showinfo("费用预估", msg, parent=self)

    def _start(self):
        src = self.in_var.get().strip()
        dst = self.out_var.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("错误", "请选择有效的待翻译 JSON", parent=self)
            return
        if not dst:
            messagebox.showerror("错误", "请指定输出 JSON 路径", parent=self)
            return
        if not self.key_var.get().strip() and "127.0.0.1" not in self.base_var.get() \
                and "localhost" not in self.base_var.get():
            if not messagebox.askyesno(
                    "未填写 API Key",
                    "未填写 API Key，且 Base URL 不是本地地址。\n"
                    "确认继续？（云端服务通常会返回鉴权失败）", parent=self):
                return

        script = os.path.join(HERE, "translate_batch.py")
        cmd = build_cmd(script, [src, "-o", dst,
               "--base-url", self.base_var.get().strip() or "https://api.deepseek.com/v1",
               "--model", self.model_var.get().strip() or "deepseek-chat",
               "--batch-size", self.batch_var.get() or "20",
               "--context", self.ctx_var.get() or "0",
               "--workers", self.workers_var.get() or "1",
               "--max-chars", self.chars_var.get() or "1500",
               "--source", self.source_var.get() or "ja",
               "--target", self.target_var.get() or "zh-CN",
               "--pause-flag", self.pause_flag,
               "--failed-out", self.failed_file])
        try:
            price = float(self.price_var.get() or 0)
        except ValueError:
            price = 0
        if price > 0:
            cmd += ["--price", str(price)]
        if self.glossary_var.get().strip():
            cmd += ["--glossary", self.glossary_var.get().strip()]
        if self.resume_var.get():
            cmd.append("--resume")

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        # 密钥只通过环境变量传给子进程，不落盘、不进命令行
        env["TRANSLATE_API_KEY"] = self.key_var.get().strip()
        env["TRANSLATE_BASE_URL"] = self.base_var.get().strip()
        env["TRANSLATE_MODEL"] = self.model_var.get().strip()

        self.start_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.NORMAL)
        self.pause_btn.configure(state=tk.NORMAL, text="暂停")
        self.retry_btn.configure(state=tk.DISABLED)
        self.paused = False
        # 清掉可能残留的暂停标志
        try:
            if os.path.exists(self.pause_flag):
                os.remove(self.pause_flag)
        except Exception:
            pass
        self.reset_failed()
        self._save_cfg()  # 记住本次配置，下次自动填入
        self.progress_var.set(0)
        self.stat_var.set("准备中...")
        self._log(f"开始翻译：{os.path.basename(src)}")

        def worker():
            try:
                self.proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                for line in self.proc.stdout:
                    line = line.rstrip()
                    m = re.search(
                        r"PROGRESS done=(\d+) total=(\d+) percent=([\d.]+) "
                        r"failed=(\d+) speed=([\d.]+) remain=(\d+)", line)
                    if m:
                        done, total, pct, failed, speed, remain = (
                            int(m.group(1)), int(m.group(2)), float(m.group(3)),
                            int(m.group(4)), float(m.group(5)), int(m.group(6)))
                        self._ui("progress",
                                 (pct, done, total, failed, speed, remain))
                        continue
                    mr = re.search(
                        r"RESULT total=(\d+) done=(\d+) failed=(\d+) elapsed=([\d.]+)",
                        line)
                    if mr:
                        self._ui("result", (int(mr.group(1)), int(mr.group(2)),
                                            int(mr.group(3)), float(mr.group(4))))
                        continue
                    if line.startswith("PAUSED"):
                        self._ui("stat", "已暂停")
                        continue
                    if line.startswith("RESUMED"):
                        self._ui("stat", "已继续")
                        continue
                    if line.startswith("FAILED_OUT"):
                        mf = re.search(r"count=(\d+)", line)
                        self._ui("failed", int(mf.group(1)) if mf else 0)
                        continue
                    if line.startswith("PROGRESS") or line.startswith("RESULT") \
                            or line.startswith("ESTIMATE"):
                        continue
                    self._ui("log", line)
                self.proc.wait()
                self._ui("finish", None)
            except Exception as e:
                import traceback
                self._ui("log", f"异常：{type(e).__name__}: {e}")
                self._ui("log", f"位置：{traceback.format_exc().splitlines()[-3]}")
                self._ui("finish", None)

        threading.Thread(target=worker, daemon=True).start()

    def _ui(self, kind, payload):
        """后台线程通过队列投递 UI 更新，主线程轮询消费（Tkinter 线程安全）。"""
        self.ui_queue.put((kind, payload))

    def _poll(self):
        while True:
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._log(payload)
            elif kind == "stat":
                self.stat_var.set(payload)
            elif kind == "progress":
                self._update_progress(*payload)
            elif kind == "models":
                self._apply_models(payload)
            elif kind == "test_done":
                self.test_btn.configure(state=tk.NORMAL, text="测试连接")
            elif kind == "fetch_done":
                self.fetch_btn.configure(state=tk.NORMAL, text="获取模型")
            elif kind == "failed":
                if payload > 0:
                    self.retry_btn.configure(state=tk.NORMAL)
                    self._log(f"有 {payload} 条失败，可点「重试失败项」")
            elif kind == "result":
                total, done, failed, elapsed = payload
                self.progress_var.set(100 if total else 0)
                self.stat_var.set(
                    f"完成：{done}/{total} 成功，{failed} 失败，耗时 {elapsed:.0f} 秒")
            elif kind == "finish":
                self._finish()
        if self.winfo_exists():
            self.after(100, self._poll)

    def _update_progress(self, pct, done, total, failed, speed, remain):
        self.progress_var.set(pct)
        m, s = divmod(int(remain), 60)
        self.stat_var.set(
            f"{done}/{total}（{pct:.1f}%）  速度 {speed:.1f} 条/秒  "
            f"剩余 {m}分{s}秒  失败 {failed}")

    def _stop(self):
        # 先清暂停标志，避免子进程停在等待循环里
        try:
            if os.path.exists(self.pause_flag):
                os.remove(self.pause_flag)
        except Exception:
            pass
        self.paused = False
        if self.proc:
            try:
                self.proc.terminate()
                self._log("已停止")
            except Exception:
                pass

    def _retry_failed(self):
        """只重试上次失败的条目。"""
        if not os.path.isfile(self.failed_file):
            messagebox.showinfo("提示", "没有失败记录", parent=self)
            return
        try:
            with open(self.failed_file, encoding="utf-8") as f:
                failed = json.load(f)
        except Exception as e:
            messagebox.showerror("错误", f"读取失败记录出错：{e}", parent=self)
            return
        if not failed:
            messagebox.showinfo("提示", "失败记录为空", parent=self)
            return
        if not messagebox.askyesno(
                "重试失败项", f"将重试 {len(failed)} 条失败条目，继续？", parent=self):
            return

        retry_path = os.path.join(HERE, ".translate_retry.json")
        with open(retry_path, "w", encoding="utf-8") as f:
            json.dump(failed, f, ensure_ascii=False, indent=2)

        self._log(f"重试 {len(failed)} 条失败项")
        src_backup = self.in_var.get()
        self.in_var.set(retry_path)
        self._start()
        self.in_var.set(src_backup)

    def _finish(self):
        # 清理暂停标志与按钮状态
        try:
            if os.path.exists(self.pause_flag):
                os.remove(self.pause_flag)
        except Exception:
            pass
        self.paused = False
        self.start_btn.configure(state=tk.NORMAL)
        self.stop_btn.configure(state=tk.DISABLED)
        self.pause_btn.configure(state=tk.DISABLED, text="暂停")
        if self.progress_var.get() >= 100:
            self.stat_var.set("翻译完成")
        if os.path.isfile(self.failed_file):
            self.retry_btn.configure(state=tk.NORMAL)
        dst = self.out_var.get().strip()
        if dst and os.path.isfile(dst):
            self._log(f"译文已保存：{dst}")
            if messagebox.askyesno(
                    "翻译结束",
                    f"译文已保存：\n{dst}\n\n是否把它设为当前翻译文件？",
                    parent=self):
                self.app.mtool_var.set(dst)
                self.app.status_var.set("已载入新译文")

    def destroy(self):
        self._stop()
        super().destroy()


def main():
    # 跟随系统亮/暗主题（来自 GitHub: rdbende/Sun-Valley 的 darkdetect 方案）
    initial_theme = "bootstrap-light"
    if HAS_DARKDETECT:
        try:
            if str(darkdetect.theme()).lower() == "dark":
                initial_theme = "bootstrap-dark"
        except Exception:
            pass

    if HAS_TTKBOOTSTRAP and HAS_DND:
        # ttkbootstrap 与 tkinterdnd2 都是 Tk 子类，用 mixin 组合
        class Root(TkinterDnD.DnDWrapper, ttk.App):
            pass
        root = Root(title="RPG Maker 一键汉化工具", themename=initial_theme)
        TkinterDnD._require(root)
    elif HAS_TTKBOOTSTRAP:
        root = ttk.App(title="RPG Maker 一键汉化工具", themename=initial_theme)
    elif HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
