# scripts/repair_data.py
"""P5 数据修复入口（默认只预演，不写盘）。

用法：
    py scripts/repair_data.py --zone kline_daily
    py scripts/repair_data.py --zone kline_daily --symbols 600000 000001
    py scripts/repair_data.py --zone kline_daily --apply --yes

安全规则：
- 默认 dry-run，只打印计划；
- 必须同时给 `--apply --yes` 才会替换文件；
- 新数据必须过 check_ohlcv + 90% 行数闸门 + 首末日期闸门；
- 替换前备份到 USER_DATA_DIR/repair_backups/<session>/；
- 落盘后复检失败自动恢复旧文件。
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
    from config import settings
    from data.market_db import get_lake
    from data.quality import OHLCV_ZONES, audit_zone
    from data.repair import (RepairPolicy, apply_plan, build_repair_plan,
                             rollback_session)
    from data.sync_service import MarketSyncService

    ap = argparse.ArgumentParser(description="Jian 数据修复（默认 dry-run）")
    ap.add_argument("--zone", default="kline_daily", choices=list(OHLCV_ZONES))
    ap.add_argument("--symbols", nargs="*", default=None,
                    help="只检查/修复指定代码；省略=整个分区")
    ap.add_argument("--limit", type=int, default=200,
                    help="单批最多修复数量（默认 200）")
    ap.add_argument("--rollback", metavar="SESSION", default=None,
                    help="按 session 名或目录回滚（默认只预演）")
    ap.add_argument("--apply", action="store_true", help="真正执行（默认只预演）")
    ap.add_argument("--yes", action="store_true", help="确认执行；必须与 --apply 同用")
    args = ap.parse_args()

    lake = get_lake()
    if args.rollback:
        session = os.path.expanduser(args.rollback)
        if not os.path.isdir(session):
            session = os.path.join(str(settings.USER_DATA_DIR),
                                   "repair_backups", args.rollback)
        if not os.path.isdir(session):
            print(f"回滚失败：找不到 session {args.rollback}")
            return 2
        if args.apply and not args.yes:
            print("拒绝回滚：`--apply` 必须同时给 `--yes`。")
            return 2
        results = rollback_session(lake, session, apply=bool(args.apply))
        print(f"session：{session}")
        for result in results:
            print(f"  {result.symbol or '—'}: {result.status} — {result.reason}")
        if not args.apply:
            print("\n预演结束：未改文件；确认后加 `--rollback SESSION --apply --yes`。")
            return 0
        bad = sum(1 for r in results if r.status in ("blocked", "failed"))
        return 0 if bad == 0 else 2

    policy = RepairPolicy(max_batch=max(1, args.limit))
    print(f"质量体检：{args.zone}（只读本地 parquet）…", flush=True)
    report = audit_zone(lake, args.zone, symbols=args.symbols)
    plan = build_repair_plan(report, args.zone, policy=policy,
                             allow_review=bool(args.symbols))
    print(plan.summary())
    print(f"扫描 {report.get('scanned', 0)} 个文件，"
          f"坏文件 {report.get('bad', 0)} 个，异常行 {report.get('bad_rows', 0)} 行")
    if plan.review:
        print(f"  其中 {plan.review} 个是历史孤立 OHLC 异常，默认只告警、不自动修；"
              "如确认要修，需先按标的单独指定。")
    for candidate in plan.candidates[:20]:
        print(f"  {candidate.symbol}: {'；'.join(candidate.problems[:3])}")
    if len(plan.candidates) > 20:
        print(f"  … 另有 {len(plan.candidates) - 20} 个候选")
    if plan.blocked:
        print(f"  ⚠ {plan.blocked} 个无法进入计划（分区不支持或问题不明）")
    if not plan.candidates:
        print("没有可修复候选。")
        return 0
    if not args.apply:
        print("\n预演结束：未写盘。确认后加 `--apply --yes` 才执行。")
        return 0
    if not args.yes:
        print("\n拒绝执行：`--apply` 必须同时给 `--yes`。")
        return 2

    service = MarketSyncService()

    def _fetch(symbol: str, zone: str):
        return service.fetch_for_repair(symbol, zone)

    print(f"\n开始修复 {len(plan.candidates)} 个（备份后原子替换）…", flush=True)
    results = apply_plan(lake, plan, _fetch, policy=policy)
    ok = sum(1 for r in results if r.ok)
    blocked = sum(1 for r in results if r.status == "blocked")
    failed = sum(1 for r in results if r.status == "failed")
    for result in results:
        print(f"  {result.symbol}: {result.status} — {result.reason}")
    print(f"\n完成：成功 {ok} · 阻断 {blocked} · 失败 {failed} · 总计 {len(results)}")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
