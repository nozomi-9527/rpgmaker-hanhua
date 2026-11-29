# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：RPG Maker 一键汉化工具。

用法：
    pyinstaller build.spec --noconfirm

产物：dist/RPGMaker汉化工具/RPGMaker汉化工具.exe（onedir，双击即用）
"""

import os

HERE = os.path.abspath('.')

# 功能脚本作为数据文件，运行时由 app.py 的 --script 分发加载
SCRIPTS = [
    'ui.py', '一键汉化.py', 'translate_batch.py', 'refine.py',
    'glossary_extract.py', 'quality_report.py', 'convert_zh.py',
    'diagnose.py', 'fontfix.py', 'mechanical_translation.py',
]

datas = [(f, '.') for f in SCRIPTS if os.path.isfile(f)]
datas += [
    ('assets/GameFont-zh.ttf', 'assets'),
    ('禁翻表.json', '.'),
    ('rvpacker-txt-rs.exe', '.'),
]

hiddenimports = [
    'ttkbootstrap', 'ttkbootstrap.style', 'ttkbootstrap.themes',
    'tkinterdnd2', 'darkdetect', 'pywinstyles',
    'openai', 'opencc',
]

a = Analysis(
    ['app.py'],
    pathex=[HERE],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'PyQt5', 'PySide2', 'PySide6',
              'pandas', 'numpy', 'lxml', 'cv2', 'notebook', 'jupyter',
              'IPython', 'pytest', 'sphinx'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='RPGMaker汉化工具',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # 双击不弹黑框
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='RPGMaker汉化工具',
)
