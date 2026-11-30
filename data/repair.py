# data/repair.py
"""P5 数据修复的**纯后端**：计划、闸门、备份、原子替换、回滚。

设计纪律：
- 只处理 OHLCV 日线分区；不碰分钟/财报/估值；
- 先校验新数据，再备份旧文件，最后原子替换；
- 新数据不通过或写盘后复检失败 ⇒ 恢复旧文件，旧文件绝不因“修复”变短/变坏；
- 不自动运行；调用方必须显式传入 fetch_fn 和 session 目录。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd

from config import settings
from data.quality import OHLCV_ZONES, check_ohlcv

_CATALOG_DATASET = {
    "kline_daily": "bar_daily",
    "etf_daily": "etf_daily",
    "futures_daily": "futures_daily",
}

_GB = 1024 ** 3


@dataclass(frozen=True)
class RepairPolicy:
    """默认值按 2026-11-27 用户拍板：5 个 session / 7 天 / 2GB / 90% 行数闸门。"""

    max_batch: int = 200
    retention_sessions: int = 5
    retention_days: int = 7
    max_backup_bytes: int = 2 * _GB
    min_rows_ratio: float = 0.90
    row_gate_min_old: int = 250
    short_history_drop: int = 5


@dataclass
class RepairCandidate:
    symbol: str
    problems: tuple[str, ...] = ()


@dataclass
class RepairPlan:
    zone: str
    candidates: list[RepairCandidate] = field(default_factory=list)
    review_symbols: list[str] = field(default_factory=list)
    deferred_symbols: list[str] = field(default_factory=list)
    blocked_symbols: list[str] = field(default_factory=list)
    deferred: int = 0
    review: int = 0
    blocked: int = 0
    total: int = 0

    def summary(self) -> str:
        return (f"{self.zone}: 待修 {self.total} 个，本批 {len(self.candidates)} 个，"
                f"延后 {self.deferred} 个，需人工确认 {self.review} 个，"
                f"阻断 {self.blocked} 个")


@dataclass
class RepairResult:
    symbol: str
    status: str                 # ok / blocked / failed / skipped
    reason: str = ""
    old_rows: int = 0
    new_rows: int = 0
    backup: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


_OHLC_ONLY = ("high < low", "high 低于", "low 高于")


def _needs_review(problems: tuple[str, ...], detail: dict | None) -> bool:
    """只有历史孤立的 OHLC 矛盾交给人工确认；最新一行坏了仍可自动修。

    期货主连历史里存在几十行低流动性旧数据（B0 的 2011~2014 行）；
    全量重拉通常也修不回，默认不把它们当“最新质量问题”反复下载。
    """
    if not problems:
        return True
    if any(not p.startswith(_OHLC_ONLY) for p in problems):
        return False
    if not detail:
        return True
    last = str(detail.get("last_date") or "")
    last_bad = str(detail.get("last_bad_date") or "")
    if last and last_bad and last_bad >= last:
        return False
    rows = int(detail.get("rows") or 0)
    bad = int(detail.get("bad_rows") or 0)
    return not (rows > 0 and bad / rows >= 0.05)


def build_repair_plan(report: dict, zone: str = None,
                      policy: RepairPolicy = None,
                      allow_review: bool = False) -> RepairPlan:
    """从质量体检报告生成计划；**不联网、不写盘**。

    `allow_review=True` 只给“用户显式点名标的”的场景用；默认历史孤立异常不自动修。
    """
    policy = policy or RepairPolicy()
    zone = str(zone or (report or {}).get("zone") or "")
    plan = RepairPlan(zone=zone)
    if zone not in OHLCV_ZONES:
        plan.blocked = 1
        return plan
    symbols = list((report or {}).get("bad_symbols") or [])
    issues = (report or {}).get("issues") or {}
    details = (report or {}).get("details") or {}
    if not symbols:
        symbols = [str(e.get("symbol")) for e in
                   ((report or {}).get("examples") or []) if e.get("symbol")]
        issues = {str(e.get("symbol")): e.get("problems") or []
                  for e in ((report or {}).get("examples") or [])}
    # 去重保序；没有明确问题的文件不放进“全部坏文件”批次。
    seen = set()
    unique = []
    for symbol in symbols:
        symbol = str(symbol or "").strip()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        unique.append(symbol)
    plan.total = len(unique)
    for symbol in unique:
        problems = tuple(issues.get(symbol) or ("质量体检标记为坏文件",))
        if not problems:
            plan.blocked += 1
            plan.blocked_symbols.append(symbol)
            continue
        if not allow_review and _needs_review(problems, details.get(symbol)):
            plan.review += 1
            plan.review_symbols.append(symbol)
            continue
        if len(plan.candidates) >= max(1, int(policy.max_batch)):
            plan.deferred += 1
            plan.deferred_symbols.append(symbol)
            continue
        plan.candidates.append(RepairCandidate(symbol=symbol, problems=problems))
    return plan


def validate_new(old: pd.DataFrame, new: pd.DataFrame,
                 policy: RepairPolicy = None) -> tuple[bool, str]:
    """新数据落盘前的硬闸门；返回 (是否允许, 原因)。"""
    policy = policy or RepairPolicy()
    if new is None or new.empty:
        return False, "新数据为空"
    problems = check_ohlcv(new)
    if problems:
        return False, "新数据质量不通过：" + "；".join(problems[:4])
    old_problems = [] if old is None or old.empty else check_ohlcv(old)
    if old is None or old.empty:
        return True, "旧文件为空，按首次写入"
    if old_problems:
        return True, "旧文件已有质量问题，允许替换为校验通过的新数据"
    try:
        old = old.copy()
        new = new.copy()
        old["date"] = pd.to_datetime(old["date"], errors="coerce")
        new["date"] = pd.to_datetime(new["date"], errors="coerce")
        old = old.dropna(subset=["date"]).sort_values("date")
        new = new.dropna(subset=["date"]).sort_values("date")
        old_rows, new_rows = len(old), len(new)
        if old_rows >= max(1, int(policy.row_gate_min_old)):
            min_rows = int(math.ceil(old_rows * float(policy.min_rows_ratio)))
        else:
            min_rows = max(1, old_rows - max(0, int(policy.short_history_drop)))
        if new_rows < min_rows:
            return False, f"新数据只有 {new_rows} 行，低于闸门 {min_rows} 行（旧 {old_rows} 行）"
        if new["date"].min() > old["date"].min():
            return False, "新数据起始日晚于旧数据（疑似缺早期历史）"
        if new["date"].max() < old["date"].max():
            return False, "新数据末日早于旧数据（疑似半截数据）"
    except Exception as e:  # noqa: BLE001 —— 判不了就拒绝，绝不拿旧长历史冒险
        return False, f"新旧数据范围无法校验：{type(e).__name__}: {e}"
    return True, "通过体量与日期范围闸门"


def _zone_file(lake, zone: str, symbol: str) -> str:
    return os.path.join(lake.folder_of(zone), f"{symbol}.parquet")


def _session_dir(root: str | Path, zone: str) -> Path:
    root = Path(root)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = root / f"{stamp}_{os.getpid()}_{zone}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backup_file(lake, zone: str, symbol: str, session_dir: str | Path) -> str:
    """备份旧文件；同盘优先硬链接，失败回退复制。返回备份路径（无旧文件则空）。"""
    source = _zone_file(lake, zone, symbol)
    if not os.path.exists(source):
        return ""
    target = Path(session_dir) / zone / f"{symbol}.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return str(target)


def restore_file(lake, zone: str, symbol: str, backup: str) -> bool:
    """用备份恢复旧文件（同目录临时文件 + 原子替换）。"""
    source = Path(backup)
    target = _zone_file(lake, zone, symbol)
    if not source.exists():
        return False
    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{symbol}_restore_", suffix=".tmp",
                                   dir=os.path.dirname(target))
        os.close(fd)
        shutil.copy2(source, tmp)
        os.replace(tmp, target)
        return True
    except OSError:
        return False
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _record_catalog(zone: str, symbol: str, frame: pd.DataFrame) -> None:
    dataset = _CATALOG_DATASET.get(zone)
    if not dataset:
        return
    try:
        from data.catalog import Catalog
        last = pd.to_datetime(frame["date"], errors="coerce").max()
        Catalog().record(dataset, symbol,
                         last_date=None if pd.isna(last) else last.strftime("%Y-%m-%d"),
                         rows=len(frame), source="repair")
    except Exception:  # noqa: BLE001 —— catalog 失败不影响已校验的数据
        pass


def repair_one(lake, zone: str, symbol: str, fetch_fn: Callable,
               policy: RepairPolicy = None, session_dir: str | Path = None,
               backup_root: str | Path = None) -> RepairResult:
    """修复单个标的：拉取 → 闸门 → 备份 → 原子替换 → 复检。"""
    policy = policy or RepairPolicy()
    old = lake.load_data(zone, symbol)
    old_rows = 0 if old is None or old.empty else len(old)
    if zone not in OHLCV_ZONES:
        return RepairResult(symbol, "blocked", "该分区不在 OHLCV 修复范围", old_rows)
    try:
        new = fetch_fn(symbol, zone)
    except Exception as e:  # noqa: BLE001 —— 单只失败不废整批
        return RepairResult(symbol, "failed", f"拉取失败：{type(e).__name__}: {e}", old_rows)
    allowed, reason = validate_new(old, new, policy)
    if not allowed:
        return RepairResult(symbol, "blocked", reason, old_rows,
                            new_rows=0 if new is None else len(new))
    root = backup_root or (Path(settings.USER_DATA_DIR) / "repair_backups")
    session = Path(session_dir) if session_dir else _session_dir(root, zone)
    backup = backup_file(lake, zone, symbol, session)
    if not lake.save_data(zone, symbol, new):
        return RepairResult(symbol, "failed", "落盘失败，旧文件未替换", old_rows,
                            new_rows=len(new), backup=backup)
    verify = lake.load_data(zone, symbol)
    problems = check_ohlcv(verify)
    if problems:
        if backup:
            restore_file(lake, zone, symbol, backup)
        else:
            lake.delete_data(zone, symbol)       # 旧文件为空：不留坏新文件
        return RepairResult(symbol, "failed",
                            "落盘后复检失败，已恢复：" + "；".join(problems[:3]),
                            old_rows, new_rows=len(new), backup=backup)
    _record_catalog(zone, symbol, verify)
    return RepairResult(symbol, "ok", reason, old_rows, len(verify), backup)


def apply_plan(lake, plan: RepairPlan, fetch_fn: Callable,
               policy: RepairPolicy = None, session_dir: str | Path = None,
               backup_root: str | Path = None, progress=None,
               should_stop=None) -> list[RepairResult]:
    """执行计划；调用方必须显式调用，默认不自动执行。

    `progress(done,total,symbol)`/`should_stop()` 只用于 UI 进度与协作取消；
    取消只在当前标的结束后生效，避免留下半截文件。
    """
    policy = policy or RepairPolicy()
    root = backup_root or (Path(settings.USER_DATA_DIR) / "repair_backups")
    session = Path(session_dir) if session_dir else _session_dir(root, plan.zone)
    session.mkdir(parents=True, exist_ok=True)
    results = []
    total = len(plan.candidates)
    for index, candidate in enumerate(plan.candidates):
        if should_stop is not None and should_stop():
            break
        if progress is not None:
            progress(index, total, candidate.symbol)
        results.append(repair_one(lake, plan.zone, candidate.symbol, fetch_fn,
                                  policy=policy, session_dir=session,
                                  backup_root=root))
        if progress is not None:
            progress(index + 1, total, candidate.symbol)
    manifest = {
        "session": session.name,
        "zone": plan.zone,
        "created": datetime.now().isoformat(timespec="seconds"),
        "policy": asdict(policy),
        "cancelled": bool(should_stop is not None and should_stop()),
        "results": [asdict(r) for r in results],
    }
    (session / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    prune_backups(root, policy, keep_session=session)
    return results


def rollback_session(lake, session_dir: str | Path, apply: bool = False) -> list[RepairResult]:
    """按 session manifest 回滚已成功修复的文件；默认只预演。

    安全闸：
    - 只回滚 `status=ok` 且有备份的条目；
    - 备份必须先通过 `check_ohlcv`；
    - 当前文件行数若与 `new_rows` 不一致（后续又被改过）⇒ blocked，不覆盖；
    - 恢复后重新写 catalog。
    """
    session = Path(session_dir)
    manifest_path = session / "manifest.json"
    if not manifest_path.exists():
        return [RepairResult("", "blocked", f"缺 manifest：{manifest_path}")]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [RepairResult("", "blocked", f"manifest 无法解析：{type(e).__name__}: {e}")]
    zone = str(manifest.get("zone") or "")
    if zone not in OHLCV_ZONES:
        return [RepairResult("", "blocked", f"分区不在回滚范围：{zone}")]
    out: list[RepairResult] = []
    for item in manifest.get("results") or []:
        symbol = str(item.get("symbol") or "")
        if not symbol:
            continue
        if str(item.get("status")) != "ok":
            out.append(RepairResult(symbol, "skipped", "该条修复未成功，无需回滚"))
            continue
        backup = str(item.get("backup") or "")
        if not backup or not Path(backup).exists():
            out.append(RepairResult(symbol, "blocked", "备份文件不存在"))
            continue
        try:
            old = pd.read_parquet(backup)
        except Exception as e:  # noqa: BLE001
            out.append(RepairResult(symbol, "blocked", f"备份无法读取：{type(e).__name__}: {e}"))
            continue
        problems = check_ohlcv(old)
        if problems:
            out.append(RepairResult(symbol, "blocked", "备份质量不通过：" + "；".join(problems[:3])))
            continue
        current = lake.load_data(zone, symbol)
        current_rows = 0 if current is None or current.empty else len(current)
        expected_rows = int(item.get("new_rows") or 0)
        if expected_rows and current_rows != expected_rows:
            out.append(RepairResult(
                symbol, "blocked",
                f"当前文件 {current_rows} 行 ≠ 修复后 {expected_rows} 行，可能已被改动"))
            continue
        if not apply:
            out.append(RepairResult(symbol, "planned", "预演：可回滚",
                                    old_rows=current_rows, new_rows=len(old),
                                    backup=backup))
            continue
        if restore_file(lake, zone, symbol, backup):
            _record_catalog(zone, symbol, old)
            out.append(RepairResult(symbol, "ok", "已回滚到修复前",
                                    old_rows=current_rows, new_rows=len(old),
                                    backup=backup))
        else:
            out.append(RepairResult(symbol, "failed", "回滚写入失败，当前文件未改"))
    try:
        (session / "rollback.json").write_text(json.dumps({
            "session": session.name,
            "zone": zone,
            "applied": bool(apply),
            "created": datetime.now().isoformat(timespec="seconds"),
            "results": [asdict(r) for r in out],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return out


def prune_backups(root: str | Path, policy: RepairPolicy = None,
                  keep_session: str | Path = None) -> None:
    """按 session 保留策略清理旧备份；当前 session 永不删除。"""
    policy = policy or RepairPolicy()
    root = Path(root)
    if not root.is_dir():
        return
    keep = Path(keep_session).name if keep_session else ""
    now = time.time()
    sessions = [p for p in root.iterdir() if p.is_dir() and p.name != keep]
    sessions.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    keep_n = max(1, int(policy.retention_sessions))
    max_age = max(1, int(policy.retention_days)) * 86400
    for index, path in enumerate(sessions):
        age = now - path.stat().st_mtime
        if index >= keep_n - 1 or age > max_age:
            shutil.rmtree(path, ignore_errors=True)
    # 总大小上限：从最旧 session 开始删，仍不碰当前 session。
    total = sum(_dir_size(p) for p in root.iterdir() if p.is_dir())
    for path in sorted((p for p in root.iterdir() if p.is_dir() and p.name != keep),
                       key=lambda p: p.stat().st_mtime):
        if total <= policy.max_backup_bytes:
            break
        size = _dir_size(path)
        shutil.rmtree(path, ignore_errors=True)
        total -= size


def _dir_size(path: Path) -> int:
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total
