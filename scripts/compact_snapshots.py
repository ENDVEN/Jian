# scripts/compact_snapshots.py
"""P5 快照压实入口（默认只预演）。

只处理 `data_lake/snapshots/bar_daily/*.parquet`：
- 保留最近 N 个 + 近 M 天（并集）；
- 旧快照移动到 `compaction_backups/<session>/snapshots/`，不直接删；
- 历史 symbol.parquet 不动。
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

for _stream in (sys.stdout, sys.stderr):
    _reconf = getattr(_stream, "reconfigure", None)
    if callable(_reconf):
        try:
            _reconf(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    from data.compaction import (SnapshotPolicy, apply_snapshot_plan,
                                 build_snapshot_plan)

    ap = argparse.ArgumentParser(description="Jian 日快照压实（默认 dry-run）")
    ap.add_argument("--keep-files", type=int, default=20)
    ap.add_argument("--keep-days", type=int, default=30)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    args = ap.parse_args()

    policy = SnapshotPolicy(keep_files=max(1, args.keep_files),
                            keep_days=max(1, args.keep_days))
    plan = build_snapshot_plan(policy)
    print(plan.summary())
    for entry in plan.prune[:20]:
        print(f"  待移走 {entry.date}  {entry.bytes / 1024:.1f} KB")
    if len(plan.prune) > 20:
        print(f"  … 另有 {len(plan.prune) - 20} 个")
    if not plan.prune:
        print("没有需要压实的旧快照。")
        return 0
    if not args.apply:
        print("\n预演结束：未移动任何文件。确认后加 `--apply --yes`。")
        return 0
    if not args.yes:
        print("\n拒绝执行：`--apply` 必须同时给 `--yes`。")
        return 2
    manifest = apply_snapshot_plan(plan, policy)
    print(f"\n已移动 {len(manifest['moved'])} 个 · 失败 {len(manifest['failed'])} 个")
    print(f"备份 session：{manifest['session']}")
    return 0 if not manifest["failed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
