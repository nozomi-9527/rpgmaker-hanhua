"""批量翻译 MTool 格式的 JSON 文件（{原文: 译文}）。

由用户本人在自己的终端运行，调用用户自己的 API Key 与账号。
脚本本身不内置任何密钥、不发起任何自动翻译；翻译动作完全由使用者发起。

用法：
  # 1) 设置环境变量（PowerShell 示例）
  $env:TRANSLATE_API_KEY  = "你的key"
  $env:TRANSLATE_BASE_URL = "https://api.deepseek.com/v1"
  $env:TRANSLATE_MODEL    = "deepseek-chat"

  # 2) 运行
  python translate_batch.py 待翻译.json -o 译文.json

  # 3) 中断后继续
  python translate_batch.py 待翻译.json -o 译文.json --resume

特性：
  - 批量翻译，减少 API 调用次数
  - 断点续传，中断后不重复翻译
  - 保留 RPG Maker 控制符（\\F[..]、\\F5[..]、\\{..} 等）与占位符
  - 保留换行符 \\n
  - 失败自动重试，逐批写盘
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from openai import OpenAI
except ImportError:
    print("缺少依赖：请先运行 pip install openai")
    sys.exit(1)

# 需要原样保留的片段：RPG Maker 控制符（含 \\F5[..] 这类带数字的形式）、
# 花括号变量、百分号变量
PROTECT_RE = re.compile(r"(\\[A-Za-z]\d*(?:\[[^\]]*\])?|\{[^}]*\}|\d+%|\\n)")

SYSTEM_PROMPT = """你是游戏本地化翻译助手。把用户给出的日文文本逐条翻译成简体中文。

规则（必须严格遵守）：
1. 每行一条，输入与输出严格一一对应，行数、顺序完全一致。
2. 只输出译文，不要编号、不要解释、不要多余空行。
3. 文本中的控制符、变量名、占位符必须原样保留，不得翻译或改动。
   例如 \\F5[luna100]、\\F[..]、\\{..}、{0}、%1、\\n 等。
4. 保留原文中的换行符 \\n（如果输入里有）。
5. 人名、地名等专有名词保持全篇一致。
6. 译文用简体中文，语气自然，符合游戏对话语境。
"""


def load_glossary(path):
    """加载术语表。支持 JSON {原文:译名} 或 每行 原文=译名。"""
    if not path or not os.path.isfile(path):
        return {}
    try:
        if path.lower().endswith(".json"):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return {str(k): str(v) for k, v in data.items()}
        result = {}
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip():
                    result[k.strip()] = v.strip()
        return result
    except Exception as e:
        print(f"术语表加载失败（忽略）：{e}")
        return {}


def apply_glossary(text, glossary, source_text=""):
    """术语表兜底：把译文里残留的原文术语替换成指定译名。

    只处理「源文本包含该术语」的情况——说明这条确实涉及该专名，
    若模型没按术语表翻（译文里仍是原文），强制纠正。
    按长度降序替换，避免短词拆坏长词（ルナ / ルナリア）。
    """
    if not glossary:
        return text
    for term in sorted(glossary, key=len, reverse=True):
        expected = glossary[term]
        if not expected:
            continue
        # 仅在源文本确实含此术语时才纠正，避免误伤无关译文
        if source_text and term not in source_text:
            continue
        # 译文里仍残留原文术语就替换（按长度降序，长词先处理）
        if term in text:
            text = text.replace(term, expected)
    return text


LANG_NAMES = {
    "auto": "原文语言", "ja": "日文", "zh-CN": "简体中文", "zh-TW": "繁体中文",
    "en": "英文", "ko": "韩文", "ru": "俄文",
}


def build_context_prompt(glossary, context_lines, source="ja", target="zh-CN"):
    """构建系统提示词：语言方向 + 术语表 + 上下文参考。"""
    src_name = LANG_NAMES.get(source, source)
    tgt_name = LANG_NAMES.get(target, target)
    prompt = SYSTEM_PROMPT.replace(
        "把用户给出的日文文本逐条翻译成简体中文",
        f"把用户给出的{src_name}文本逐条翻译成{tgt_name}")
    prompt = prompt.replace("译文用简体中文", f"译文用{tgt_name}")
    if glossary:
        # 只把已填译名的术语交给模型；留空的跳过
        lines = [f"{k} → {v}" for k, v in glossary.items() if v][:200]
        if lines:
            prompt += ("\n【术语表·强制】以下专有名词必须严格按照给定译名翻译，"
                       "不得意译或改写：\n" + "\n".join(lines))
    if context_lines:
        prompt += ("\n【上下文参考】以下是前文内容，仅用于理解语境，"
                   "不要翻译或输出它们：\n" + context_lines)
    return prompt


def protect(text: str):
    """把需要保留的片段替换为占位符，返回 (处理后文本, 占位符表)。"""
    store = []

    def repl(m):
        token = m.group(0)
        store.append(token)
        return f"\uE000{len(store) - 1}\uE001"

    return PROTECT_RE.sub(repl, text), store


def restore(text: str, store):
    """把占位符还原为原片段。"""
    def repl(m):
        idx = int(m.group(1))
        return store[idx] if 0 <= idx < len(store) else m.group(0)
    return re.sub(r"\uE000(\d+)\uE001", repl, text)


def translate_batch(client, model, texts, retries=3, system_prompt=None):
    """翻译一批文本，返回译文列表。"""
    protected = [protect(t) for t in texts]
    body = "\n".join(p[0] for p in protected)
    if not body.strip():
        return list(texts)

    last_err = None
    for attempt in range(retries):
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
                    {"role": "user", "content": body},
                ],
                temperature=0.3,
            )
            out = resp.choices[0].message.content.strip()
            lines = out.split("\n")
            if len(lines) != len(texts):
                raise ValueError(
                    f"返回行数 {len(lines)} 与输入 {len(texts)} 不一致，整批重试"
                )
            return [restore(line.strip(), p[1]) for line, p in zip(lines, protected)]
        except Exception as e:
            last_err = e
            print(f"  第 {attempt + 1}/{retries} 次失败：{e}")
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"批次翻译失败：{last_err}")


def main():
    ap = argparse.ArgumentParser(description="批量翻译 MTool 格式 JSON（用户自行运行）")
    ap.add_argument("input", help="输入 JSON（{原文: 原文}）")
    ap.add_argument("-o", "--output", help="输出 JSON 路径")
    ap.add_argument("--base-url", default=os.getenv("TRANSLATE_BASE_URL", "https://api.deepseek.com/v1"))
    ap.add_argument("--model", default=os.getenv("TRANSLATE_MODEL", "deepseek-chat"))
    ap.add_argument("--batch-size", type=int, default=20, help="每批条数，默认 20")
    ap.add_argument("--resume", action="store_true", help="从已有输出文件继续（跳过已翻译条目）")
    ap.add_argument("--glossary", help="术语表（JSON {原文:译名} 或每行 原文=译名）")
    ap.add_argument("--cache", default="translation_cache.json",
                    help="翻译缓存文件，相同原文只翻一次（默认 translation_cache.json）")
    ap.add_argument("--context", type=int, default=0,
                    help="上下文参考行数，0 关闭（默认 0）")
    ap.add_argument("--workers", type=int, default=1,
                    help="并发批次数，默认 1（LLM 建议 4-8）")
    ap.add_argument("--max-chars", type=int, default=1500,
                    help="每批最大字符数，0 表示不限制（默认 1500）")
    ap.add_argument("--source", default="ja", help="源语言，默认 ja（auto 表示自动）")
    ap.add_argument("--target", default="zh-CN", help="目标语言，默认 zh-CN")
    ap.add_argument("--retries", type=int, default=3, help="失败重试次数，默认 3")
    ap.add_argument("--pause-flag", help="暂停标志文件路径：存在时暂停，删除后继续")
    ap.add_argument("--failed-out", help="失败条目输出 JSON 路径")
    ap.add_argument("--price", type=float, default=0.0,
                    help="每百万字符单价（元），用于费用预估，0 表示不预估")
    args = ap.parse_args()

    api_key = os.getenv("TRANSLATE_API_KEY")
    if not api_key:
        print("错误：请先设置环境变量 TRANSLATE_API_KEY")
        print("PowerShell: $env:TRANSLATE_API_KEY = '你的key'")
        sys.exit(1)

    output = args.output or (os.path.splitext(args.input)[0] + "_translated.json")

    with open(args.input, encoding="utf-8") as f:
        src = json.load(f)
    items = list(src.items())

    result = {}
    if args.resume and os.path.exists(output):
        with open(output, encoding="utf-8") as f:
            result = json.load(f)
        print(f"断点续传：已有 {len(result)} 条译文")

    # 翻译缓存：相同原文只翻一次
    cache = {}
    if args.cache and os.path.exists(args.cache):
        try:
            with open(args.cache, encoding="utf-8") as f:
                cache = json.load(f)
            print(f"缓存：{len(cache)} 条")
        except Exception:
            cache = {}

    glossary = load_glossary(args.glossary)
    if glossary:
        print(f"术语表：{len(glossary)} 条")

    todo = [(k, v) for k, v in items if k not in result or result[k] == k]
    print(f"待翻译 {len(todo)} 条 / 共 {len(items)} 条")
    if not todo:
        print("没有待翻译条目。")
        return

    # 费用预估
    total_chars = sum(len(v) for _, v in todo)
    est_cost = total_chars / 1_000_000 * args.price if args.price > 0 else 0
    if args.price > 0:
        print(f"ESTIMATE chars={total_chars} price={args.price} "
              f"cost={est_cost:.2f}", flush=True)
        print(f"费用预估：{total_chars} 字符 × {args.price} 元/百万字符 ≈ {est_cost:.2f} 元")
    else:
        print(f"ESTIMATE chars={total_chars} price=0 cost=0", flush=True)

    client = OpenAI(api_key=api_key, base_url=args.base_url)
    done = 0
    start = time.time()

    def save():
        with open(output, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        if args.cache:
            with open(args.cache, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)

    # 分批处理，批内命中缓存则跳过
    pending = []
    for k, v in todo:
        if v in cache:
            result[k] = cache[v]
            done += 1
        else:
            pending.append((k, v))

    if done:
        save()
        print(f"缓存命中 {done} 条")
        print(f"PROGRESS done={done} total={len(todo)} "
              f"percent={done / len(todo) * 100:.1f} failed=0 speed=0 remain=0",
              flush=True)

    # 按"条数 + 字符数"双阈值切批
    batches = []
    cur, cur_chars = [], 0
    for k, v in pending:
        add = len(v)
        if cur and (len(cur) >= args.batch_size
                    or (args.max_chars and cur_chars + add > args.max_chars)):
            batches.append(cur)
            cur, cur_chars = [], 0
        cur.append((k, v))
        cur_chars += add
    if cur:
        batches.append(cur)

    base_prompt = build_context_prompt(glossary, "", args.source, args.target)
    total = len(todo)
    failed = []
    lock = threading.Lock()
    started = time.time()
    paused_reported = [False]

    def wait_if_paused():
        """暂停标志文件存在时阻塞等待，删除后继续。"""
        if not args.pause_flag:
            return
        if not os.path.exists(args.pause_flag):
            paused_reported[0] = False
            return
        if not paused_reported[0]:
            print("PAUSED", flush=True)
            print("已暂停（等待继续指令）")
            paused_reported[0] = True
        while os.path.exists(args.pause_flag):
            time.sleep(0.3)
        print("RESUMED", flush=True)
        print("已继续")
        paused_reported[0] = False

    def run_one(chunk):
        wait_if_paused()
        keys = [k for k, _ in chunk]
        texts = [v for _, v in chunk]
        try:
            translated = translate_batch(client, args.model, texts,
                                         retries=args.retries,
                                         system_prompt=base_prompt)
            out = []
            for k, src, t in zip(keys, texts, translated):
                out.append((k, src, apply_glossary(t, glossary, src)))
            return out, None
        except Exception as e:
            return None, (keys, str(e))

    def commit(out):
        nonlocal done
        for k, src, t2 in out:
            result[k] = t2
            cache[src] = t2
        done += len(out)
        save()
        elapsed = time.time() - started
        speed = done / elapsed if elapsed > 0 else 0
        remain = (total - done) / speed if speed > 0 else 0
        print(f"PROGRESS done={done} total={total} "
              f"percent={done / total * 100:.1f} failed={len(failed)} "
              f"speed={speed:.1f} remain={remain:.0f}", flush=True)
        print(f"进度 {done}/{total} ({done / total * 100:.1f}%)  "
              f"{speed:.1f}条/秒  剩余约{remain:.0f}秒  失败{len(failed)}")

    if args.workers <= 1:
        for chunk in batches:
            out, err = run_one(chunk)
            if out:
                commit(out)
            else:
                keys, msg = err
                failed.extend(keys)
                print(f"批次失败（{len(keys)}条）：{msg}")
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run_one, c): c for c in batches}
            for fut in as_completed(futs):
                out, err = fut.result()
                with lock:
                    if out:
                        commit(out)
                    else:
                        keys, msg = err
                        failed.extend(keys)
                        print(f"批次失败（{len(keys)}条）：{msg}")

    elapsed = time.time() - started
    print(f"完成：{output}")
    print(f"共 {len(result)} 条，成功 {done}，失败 {len(failed)}，总耗时 {elapsed:.0f}s")
    print(f"RESULT total={total} done={done} failed={len(failed)} "
          f"elapsed={elapsed:.0f} output={output}")
    if failed:
        print(f"有 {len(failed)} 条失败，已保留原文")
        if args.failed_out:
            try:
                with open(args.failed_out, "w", encoding="utf-8") as f:
                    json.dump({k: k for k in failed}, f,
                              ensure_ascii=False, indent=2)
                print(f"失败条目已写入：{args.failed_out}")
                print(f"FAILED_OUT path={args.failed_out} count={len(failed)}",
                      flush=True)
            except Exception as e:
                print(f"写入失败条目时出错：{e}")


if __name__ == "__main__":
    main()
