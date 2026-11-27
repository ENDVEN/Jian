# data/compaction.py
"""P5 快照压实（只处理 `snapshots/bar_daily` 中转/审计层）。

原则：
- 默认只生成计划，不移动/删除；
- 真正执行只把旧快照移到 compaction_backups/<session>/，不直接删；
- 历史 symbol.parquet 不动；M2/M3 读历史仍走原路径。
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from config import settings
from data.daily_store import snapshot_dir


@dataclass(frozen=True)
class SnapshotPolicy:
    keep_files: int = 20
    keep_days: int = 30


@dataclass
class SnapshotEntry:
    date: str
    path: str
    bytes: int = 0


@dataclass
class SnapshotPlan:
    keep: list[SnapshotEntry] = field(default_factory=list)
    prune: list[SnapshotEntry] = field(default_factory=list)
    total_bytes: int = 0

    @property
    def prune_bytes(self) -> int:
        return sum(e.bytes for e in self.prune)

    def summary(self) -> str:
        return (f"快照 {len(self.keep) + len(self.prune)} 个 · 保留 {len(self.keep)} · "
                f"可移走 {len(self.prune)}（{self.prune_bytes / 1024 / 1024:.2f} MB）")


def snapshot_inventory(root: str | Path = None) -> list[SnapshotEntry]:
    folder = Path(root) if root else Path(snapshot_dir())
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("*.parquet")):
        try:
            day = pd.Timestamp(path.stem).normalize()
            if pd.isna(day):
                continue
            out.append(SnapshotEntry(day.strftime("%Y-%m-%d"), str(path),
                                     int(path.stat().st_size)))
        except (ValueError, OSError):
            continue
    return out


def build_snapshot_plan(policy: SnapshotPolicy = None, *,
                        now=None, root: str | Path = None) -> SnapshotPlan:
    """保留最近 N 个 + 近 M 天（取并集），其余进入 prune；绝不因计划删文件。"""
    policy = policy or SnapshotPolicy()
    entries = snapshot_inventory(root)
    if not entries:
        return SnapshotPlan()
    keep_n = max(1, int(policy.keep_files))
    keep_days = max(1, int(policy.keep_days))
    cutoff = (pd.Timestamp(now).normalize() if now is not None
              else pd.Timestamp.now().normalize()) - pd.Timedelta(keep_days, unit="D")
    recent = {e.date for e in entries if pd.Timestamp(e.date) >= cutoff}
    latest = {e.date for e in entries[-keep_n:]}
    keep_dates = recent | latest
    plan = SnapshotPlan(total_bytes=sum(e.bytes for e in entries))
    for entry in entries:
        (plan.keep if entry.date in keep_dates else plan.prune).append(entry)
    return plan


def _session_dir(root: str | Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = Path(root) / f"{stamp}_{os.getpid()}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def apply_snapshot_plan(plan: SnapshotPlan, policy: SnapshotPolicy = None,
                        *, backup_root: str | Path = None,
                        session_dir: str | Path = None) -> dict:
    """把 prune 项移动到备份 session；返回 manifest。绝不直接删除。"""
    policy = policy or SnapshotPolicy()
    root = Path(backup_root) if backup_root else (
        Path(settings.USER_DATA_DIR) / "compaction_backups")
    session = Path(session_dir) if session_dir else _session_dir(root)
    session.mkdir(parents=True, exist_ok=True)
    target_dir = session / "snapshots"
    target_dir.mkdir(parents=True, exist_ok=True)
    moved = []
    failed = []
    for entry in plan.prune:
        source = Path(entry.path)
        target = target_dir / source.name
        try:
            if target.exists():
                target = target_dir / f"{source.stem}_{os.getpid()}.parquet"
            shutil.move(str(source), str(target))
            moved.append({"date": entry.date, "source": str(source),
                          "target": str(target), "bytes": entry.bytes})
        except OSError as e:
            failed.append({"date": entry.date, "source": str(source),
                           "error": f"{type(e).__name__}: {e}"})
    manifest = {
        "session": session.name,
        "created": datetime.now().isoformat(timespec="seconds"),
        "policy": asdict(policy),
        "moved": moved,
        "failed": failed,
        "kept": [e.date for e in plan.keep],
    }
    (session / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
