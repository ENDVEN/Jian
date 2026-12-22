# -*- coding: utf-8 -*-
"""版本号自动递增提交：py scripts/version_commit.py "短词组 短词组" [--push]。

纪律（§9-A / §11.5）：
  · 版本号 == 最近一次提交 message 首词；每次提交在上一版基础上 +0.01；
  · 三处同批同步：commit 首词 · config/settings.py:APP_VERSION · version.json；
  · 备注 = 版本号 + 2~4 个短词组，总长 ≤40 字，不用标点/套话；
  · 已推送的提交永不 amend，只能追加新提交并顺推版本号（§11.5）。
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from datetime import date

from ast import parse as _ast_parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_JSON = os.path.join(ROOT, "version.json")
SETTINGS = os.path.join(ROOT, "config", "settings.py")
STATUS = os.path.join(ROOT, "docs", "STATUS.md")
RULES = os.path.join(ROOT, "docs", "RULES.md")

FORBIDDEN = set("，。；：、！？,.;:!?（）()[]【】《》“”‘’\"'")


def _force_utf8_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=ROOT, check=True, text=True,
        encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return proc.stdout.strip()


def read(path: str) -> str:
    with io.open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def write(path: str, text: str) -> None:
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def bump(version: str) -> str:
    parts = str(version).strip().split(".")
    if not parts or not all(p.isdigit() for p in parts):
        raise ValueError(f"无法解析版本号: {version!r}")
    parts[-1] = str(int(parts[-1]) + 1)
    return ".".join(parts)


def validate_desc(desc: str) -> str:
    desc = " ".join(str(desc or "").strip().split())
    if not desc:
        raise ValueError("缺少提交简述")
    if len(desc) > 40:
        raise ValueError(f"提交简述超长（{len(desc)} > 40 字）")
    if any(ch in FORBIDDEN for ch in desc):
        raise ValueError("提交简述不得含标点或引号，只用空格分隔短词组")
    tokens = desc.split()
    if not 2 <= len(tokens) <= 4:
        raise ValueError("提交简述需 2~4 个短词组（空格分隔）")
    return desc


def sub_once(text: str, pattern: str, repl: str, path: str) -> str:
    out, count = re.subn(pattern, repl, text, count=1, flags=re.M)
    if count != 1:
        raise RuntimeError(f"未匹配到预期文本：{os.path.relpath(path, ROOT)} :: {pattern}")
    return out


def preflight() -> None:
    """提交前本地护栏（与 CI static 同源）：语法 + MODULE_INDEX/文档契约。

    2.61 事故：本地忽略文件 `_tmp_probe.py` 被写进 MODULE_INDEX，push 后 CI
    干净检出缺该文件而 gen_codemap --check 必红。除 gen_codemap 改为只收 git
    可见文件外，这里在改动版本号前再拦一次，避免带病提交。
    """
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import gen_codemap
        for rel, full in gen_codemap.iter_py_files(ROOT):
            try:
                _ast_parse(read(full), filename=rel)
            except SyntaxError as exc:
                raise RuntimeError(
                    f"语法检查失败：{rel}:{exc.lineno}: {exc.msg}") from exc
    finally:
        sys.path.pop(0)
    proc = subprocess.run(
        [sys.executable, os.path.join("scripts", "check_docs.py")],
        cwd=ROOT, text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    if proc.returncode != 0:
        print(proc.stdout.strip())
        raise RuntimeError(
            "提交前检查失败（scripts/check_docs.py）—— 先修复再提交"
            "（改了 .py 先跑 py scripts/gen_codemap.py）")


def main() -> int:
    _force_utf8_stdout()
    args = sys.argv[1:]
    do_push = "--push" in args
    args = [a for a in args if a != "--push"]
    desc = validate_desc(" ".join(args))
    preflight()

    with io.open(VERSION_JSON, encoding="utf-8") as fh:
        meta = json.load(fh)
    old = str(meta["version"]).strip()
    new = bump(old)
    today = date.today().isoformat()
    old_subject = git("log", "-1", "--pretty=%s")
    old_desc = " ".join(old_subject.split(maxsplit=1)[1:]) if old_subject.startswith(old) else old_subject

    meta["version"] = new
    meta["notes"] = f"{str(meta.get('notes', '')).rstrip()}\n· {desc}".strip()
    version_text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"

    settings = read(SETTINGS)
    settings = sub_once(
        settings,
        r'^APP_VERSION\s*=\s*["\']' + re.escape(old) + r'["\']\s*\r?$',
        f'APP_VERSION = "{new}"',
        SETTINGS,
    )

    push_cell = "✅ 已推送 origin/main" if do_push else "⬜ 本版已提交、待推送"
    status = read(STATUS)
    status = sub_once(
        status,
        r'^(\| 版本 \| \*\*)' + re.escape(old) + r'(\*\*（[^）]*） \|)\r?$',
        lambda m: m.group(1) + new + m.group(2),
        STATUS,
    )
    status = sub_once(
        status,
        r'^(\| HEAD \| 本版提交（`git log -1`）· `)[^`]*(` \|)\r?$',
        lambda m: m.group(1) + f"{new} {desc}" + m.group(2),
        STATUS,
    )
    status = sub_once(
        status,
        r'^\| 推送 \|.*\|\r?$',
        f"| 推送 | {push_cell} |",
        STATUS,
    )

    rules = read(RULES)
    rules = sub_once(
        rules,
        r'^(\| APP 版本 \| \*\*`' + re.escape(old) + r'`\*\*).*\|\r?$',
        f"| APP 版本 | **`{new}`**（三处同步 §9-A）。**版本详情不抄在这里** —— 见 `docs/STATUS.md` §1 与 `docs/history/recent.md`。 |",
        RULES,
    )
    rules = sub_once(
        rules,
        r'^\| 上一版记录（滚动） \|.*\|\r?$',
        f"| 上一版记录（滚动） | **{old}** {old_desc} · 更早见 `docs/history/recent.md`。 |",
        RULES,
    )
    rules = sub_once(
        rules,
        r'^\| 最近三版 \|.*\|\r?$',
        f"| 最近三版 | **{new}** {desc} · **{old}** {old_desc} · 更早见 `docs/history/recent.md`。 |",
        RULES,
    )
    rules = sub_once(
        rules,
        r'^(\| \*\*断点\*\* \| \*\*v)' + re.escape(old) + r' [^。]*。',
        lambda m: m.group(1) + f"{new} 已推送（{today}）= {desc}。" if do_push else m.group(1) + f"{new} 已提交、待推送（{today}）= {desc}。",
        RULES,
    )

    with io.open(VERSION_JSON, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(version_text)
    write(SETTINGS, settings)
    write(STATUS, status)
    write(RULES, rules)

    git("add", "version.json", "config/settings.py", "docs/STATUS.md", "docs/RULES.md")
    subject = f"{new} {desc}"
    print(git("commit", "-m", subject))

    if do_push:
        branch = git("branch", "--show-current") or "HEAD"
        print(git("push", "origin", branch))
    else:
        print(f"已提交：{subject}（未推送；需要时加 --push）")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        raise SystemExit(1)
