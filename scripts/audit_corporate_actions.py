# scripts/audit_corporate_actions.py
"""P5 除权除息只读审计（不联网、不写盘）。"""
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
    from data.corporate_action import audit_adjustments
    from data.market_db import get_lake

    ap = argparse.ArgumentParser(description="Jian 除权除息只读审计")
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--limit", type=int, default=0, help="只审前 N 个 qfq/raw 配对")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()
    report = audit_adjustments(get_lake(), max_symbols=args.limit,
                               symbols=args.symbols)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(f"qfq {report['qfq_files']} · raw {report['raw_files']} · "
          f"配对 {report['both']} · 已审 {report['scanned']}")
    print(f"raw 滞后 {report['raw_stale']} · 比率跳变 {report['ratio_jump_symbols']} 只/"
          f"{report['ratio_jump_total']} 次 · 缺配对 {report['missing_pair']}")
    print(report["note"])
    for row in report["rows"][:20]:
        if row.get("jumps", 0):
            print(f"  {row['symbol']}: jumps={row['jumps']} "
                  f"raw_last={row.get('raw_last')} qfq_last={row.get('qfq_last')}")
    if report["etf"]:
        print("ETF meta：")
        for row in report["etf"]:
            print(f"  {row['symbol']} adjust={row['adjust']} "
                  f"events={row['events']} reason={row['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
