# RPG Maker 一键汉化工具

把 MTool 等工具导出的翻译文件**写回游戏本体**，让游戏脱离外部工具独立运行。

支持 RPG Maker MV / MZ / VX Ace / XP / VX（2000 / 2003 已适配但未实测），覆盖「复用已有译文」和「从零翻译」两种场景。

> ⚠️ 仅供个人学习与合法的本地化 / Modding 使用。请遵守所处理游戏的许可协议。

![主界面](docs/screenshots/main.png)

---

## 为什么需要它

MTool 这类工具是**运行时注入**：启动游戏时挂载一个 DLL，在内存里替换文字。离开它，游戏就变回原文。

本工具做的是另一件事——**把译文直接写进游戏的数据文件**，得到一个可以独立运行、可以分享、可以备份的汉化版。

两者解决的问题不同，也可以配合使用。

---

## 功能

### 核心

- **翻译文件写回**：读取 MTool 格式的 `{原文: 译文}` JSON，写回 `data/*.json`（MV/MZ）或 `Data/*.rvdata`（XP 系）
- **片段级桥接**：MTool 按「显示片段」翻译（平均键长 17 字符），本工具把它拼回完整游戏文本，覆盖率远高于精确匹配
- **中文字体注入**：MV/MZ 自动安装中文子集字体并改写 CSS，避免显示方块
- **原地覆盖 / 副本输出**：可直接改原游戏（自动备份 + 一键还原），也可生成独立副本

### 辅助

| 功能 | 说明 |
|---|---|
| 导出待翻译 | 不依赖 MTool，直接从游戏提取 `{原文: 原文}` |
| 术语表提取 | 从游戏数据与文本中自动抽取人名/专有名词 |
| 翻译 | 内置并发翻译（OpenAI 兼容接口），支持断点续译、缓存、术语表、暂停 |
| 质量报告 | 检查未翻译、残留假名、控制符丢失、长度异常、术语不一致 |
| 校对 | 表格界面逐条查看/编辑译文 |
| 精修 | 只对低质量条目用强模型重翻 |
| 简繁转换 | 简体 ↔ 繁体 / 台湾正体 |
| 迭代补翻 | 汉化后自动重新导出剩余文本，反复收敛 |
| 游戏诊断 | 识别引擎、加密状态、字体情况，给出建议 |

---

## 快速开始

### 方式一：直接用 exe（推荐）

从仓库的 **Releases** 页面下载 `RPGMaker汉化工具.zip`，解压后双击 `RPGMaker汉化工具.exe`。

无需安装 Python 或任何依赖。

![翻译设置](docs/screenshots/translate.png)

### 方式二：源码运行

```bash
git clone https://github.com/nozomi-9527/rpgmaker-hanhua.git
cd rpgmaker-hanhua
pip install -r requirements.txt
python app.py
```

需要 **Python 3.10+**。

---

## 使用流程

### 有现成译文（复用 MTool 文件）

```
① 选游戏目录  →  ② 选翻译文件  →  ③ 预检覆盖率  →  ④ 开始汉化
```

汉化版默认生成在 `输出目录/汉化版游戏/`；若勾选「输出在游戏目录内」，则为 `游戏目录/汉化输出/汉化版游戏/`。双击其中的 `Game.exe` 即可。

### 从零翻译

```
① 导出待翻译  →  ② 生成术语表（填译名）  →  ③ 翻译
     →  ④ 质量报告  →  ⑤ 校对/精修  →  ⑥ 一键汉化
```

### 迭代补翻（追求完整度）

```
汉化 → 自动导出剩余 → 补翻 → 再汉化 → ……
```

「迭代汉化」按钮一次完成「汉化 + 导出剩余」，直到剩余条目只剩插件参数等不该翻的内容。

![校对界面](docs/screenshots/proofread.png)

---

## 常用设置

| 选项 | 说明 |
|---|---|
| 输出在游戏目录内 | 输出到 `游戏目录/汉化输出/`，否则输出到同级目录 |
| 直接覆盖原游戏文件 | 原地汉化，写回前自动备份，可用「还原原文件」回滚 |
| 断点续译 | 中断后继续，不重复翻译 |

---

## 命令行

```bash
# 预检覆盖率
python 一键汉化.py --dry-run <游戏目录> <翻译.json> <输出目录>

# 汉化
python 一键汉化.py <游戏目录> <翻译.json> <输出目录>

# 原地覆盖（自动备份）
python 一键汉化.py --inplace <游戏目录> <翻译.json> <输出目录>

# 还原
python 一键汉化.py --restore <游戏目录> <备份目录>

# 导出待翻译
python 一键汉化.py --export <游戏目录> <输出.json> [已有译文.json]

# 迭代汉化
python 一键汉化.py --iterate <游戏目录> <翻译.json> <输出目录>

# 合并译文
python 一键汉化.py --merge <译文.json> <目标.json>
```

使用打包版 exe 时，把 `python 一键汉化.py` 换成 `RPGMaker汉化工具.exe --script 一键汉化.py`，参数不变。

---

## 支持的引擎

| 引擎 | 数据位置 | 状态 |
|---|---|---|
| MV / MZ | `data/*.json` + `js/` | ✅ 已实测 |
| VX Ace | `Data/*.rvdata2` | ✅ 已实测 |
| XP / VX | `Data/*.rvdata` | ✅ 结构相同（未单独实测） |
| 2000 / 2003 | `RPG_RT.ldb` | ⚠️ 代码适配（未实测） |
| Wolf RPG | `Data/*.wolf` | ❌ 不支持（会明确提示） |

选完游戏目录后会自动诊断，不支持的引擎会直接告诉你。

---

## 常见问题

**Q：汉化后文字显示成方块？**

中文字体缺失。MV/MZ 会自动注入字体；XP/VX/VXAce 需在 `Game.ini` 里指定系统中文字体。

**Q：覆盖率只有 90% 多，怎么提高？**

先看「已排除」提示——插件参数、资源名、坐标本来就不需要翻译，不计入分母。剩余部分用「迭代汉化」导出后补翻。

**Q：会改坏原游戏吗？**

默认生成副本，原游戏只读。若开启「直接覆盖」，写回前会自动备份到 `原文件备份_时间戳/`，可随时还原。

**Q：支持 Wolf RPG / Ren'Py / Kirikiri 吗？**

不支持。这些引擎可用 [MTool](https://mtool.app) 或 [LinguaGacha](https://github.com/neavo/LinguaGacha) 处理。

---

## 工作原理（简述）

1. 用 [rvpacker-txt-rs](https://github.com/RPG-Maker-Translation-Tools/rvpacker-txt-rs) 把游戏文本提取为 `.txt`
2. 把 MTool 译文按「精确命中 → 片段拼接」两级策略填进右栏
3. 交回 rvpacker 写回游戏原始格式
4. 注入中文字体，生成可玩目录

覆盖率按「玩家可见文本」计算，自动排除控制符、插件参数、装饰线。

---

## 依赖

源码运行需要：

```
ttkbootstrap  darkdetect  pywinstyles  tkinterdnd2  openai  opencc-python-reimplemented
```

详见 `requirements.txt`。

打包使用 PyInstaller，配置文件见 `build.spec`。

---

## 致谢

- [rvpacker-txt-rs](https://github.com/RPG-Maker-Translation-Tools/rvpacker-txt-rs) — 文本提取与写回引擎（WTFPL），随本仓库分发的 `rvpacker-txt-rs.exe` 即其官方 Release
- 中文字体方案参考 [Sugarcane233/mtool-hanhua](https://github.com/Sugarcane233/mtool-hanhua)
- 术语表与增量翻译思路参考 [LinguaGacha](https://github.com/neavo/LinguaGacha)
- 界面主题 [ttkbootstrap](https://github.com/israel-dryer/ttkbootstrap)

第三方组件的许可证与校验信息见 [`third-party/`](third-party/)。

---

## 许可

[MIT](LICENSE)

---

## 免责声明

本工具仅用于个人学习、研究与获得授权的本地化 / Modding。

使用者应自行确保对所处理游戏拥有合法使用权，并遵守其许可协议。请勿将本工具用于任何形式的侵权、盗版或商业牟利行为。作者不对因使用本工具产生的任何法律后果负责。
