# scripts/audit_stock_actions.py
"""A 股除权事件只读审计（巨潮源，不写盘）。"""
from __future__ import annotations

import argparse
import json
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
    from data.akshare_feed import AkShareFeed
    from data.market_db import get_lake
    from data.stock_action_audit import (audit_stock_actions,
                                         audit_stock_full,
                                         combine_corporate_events,
                                         normalize_allotments,
                                         normalize_cninfo_actions,
                                         normalize_share_changes)

    ap = argparse.ArgumentParser(description="Jian A 股除权事件只读审计")
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--full", action="store_true",
                    help="按指定股票做上市日以来全历史审计（不写盘）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.full:
        if not args.symbols:
            print("--full 必须同时给 --symbols，例如 --symbols 600000")
            return 2
        rows = []
        for symbol in args.symbols:
            try:
                raw = AkShareFeed.fetch_a_share_daily(
                    symbol, start_date="19900101", adjust="")
                qfq = AkShareFeed.fetch_a_share_daily(
                    symbol, start_date="19900101", adjust="qfq")
                actions = normalize_cninfo_actions(
                    AkShareFeed.fetch_cninfo_dividends(symbol), symbol)
                share_changes = normalize_share_changes(
                    AkShareFeed.fetch_cninfo_share_changes(symbol), symbol)
                allotments = normalize_allotments(
                    AkShareFeed.fetch_cninfo_allotments(symbol), symbol)
                corporate = combine_corporate_events(
                    None, share_changes, allotments)
                rows.append(audit_stock_full(symbol, raw, qfq, actions, corporate))
            except Exception as e:  # noqa: BLE001
                rows.append({"symbol": symbol, "status": "failed",
                             "reason": f"{type(e).__name__}: {e}"})
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        for row in rows:
            if row.get("status") == "failed":
                print(f"{row['symbol']}: failed - {row.get('reason', '')}")
                continue
            print(f"{row['symbol']}: {row['status']} · events {row['events']} "
                  f"(verified {row['verified_events']}, unverified {row['unverified_events']}, "
                  f"corporate {row.get('corporate_events', 0)})")
            print(f"  raw {row['raw_first']}~{row['raw_last']} · "
                  f"qfq {row['qfq_first']}~{row['qfq_last']} · "
                  f"event_first {row['event_first'] or '—'}")
            print(f"  common {row['common_rows']} · max_abs_diff={row['max_abs_diff']:.8f} "
                  f"max_rel_diff={row['max_rel_diff']:.8f}")
            for jump in row.get("unexplained_jumps", [])[:5]:
                print(f"  ⚠ 未解释跳变 {jump['date']} 变化 {jump['change']:.2%}")
            for jump in row.get("explained_jumps", [])[:5]:
                print(f"  ✓ 已解释跳变 {jump['date']} 变化 {jump['change']:.2%} "
                      f"← {jump.get('action_type')} ({jump.get('source')})")
            for mismatch in row.get("event_mismatches", [])[:5]:
                print(f"  ⚠ 事件因子不符 {mismatch['date']} "
                      f"actual={mismatch['actual']:.6f} expected={mismatch['expected']:.6f}")
        return 0
    report = audit_stock_actions(get_lake(), symbols=args.symbols,
                                 limit=args.limit)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(f"审计 {report['symbols']} 只 · 成功 {report['ok']} · 失败 {report['failed']}")
    print(f"事件 {report['events']} · raw 覆盖内 {report['verifiable']} "
          f"· raw 之后 {report['after_raw']}")
    print(report["note"])
    for row in report["rows"][:20]:
        if row.get("status") != "coverage_ok":
            print(f"  {row['symbol']}: {row.get('status')} {row.get('reason', '')}")
            continue
        print(f"  {row['symbol']}: events={row['events']} "
              f"raw={row['raw_first']}~{row['raw_last']} "
              f"verifiable={row['verifiable']} after_raw={row['after_raw']}")
    return 0 if not report["failed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
