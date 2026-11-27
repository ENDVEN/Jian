# scripts/audit_etf_actions.py
"""ETF 除权事件只读试点（不写盘、不联网落库）。"""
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
    from data.etf_action_audit import audit_etf_actions
    from data.market_db import get_lake
    from data.sync_service import ZONE_ETF

    ap = argparse.ArgumentParser(description="Jian ETF 除权事件只读审计")
    ap.add_argument("symbols", nargs="*", default=["510050", "510300"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    lake = get_lake()
    reports = []
    for symbol in args.symbols:
        try:
            raw = AkShareFeed.fetch_etf_daily(symbol)
            divs = AkShareFeed.fetch_etf_dividends(symbol)
            local = lake.load_data(ZONE_ETF, symbol)
            rep = audit_etf_actions(symbol, raw, divs, local)
            reports.append(rep)
        except Exception as e:  # noqa: BLE001 —— 单只失败不废试点
            reports.append({"symbol": symbol, "status": "failed",
                            "reason": f"{type(e).__name__}: {e}"})
    if args.json:
        print(json.dumps([r.to_dict() if hasattr(r, "to_dict") else r
                          for r in reports], ensure_ascii=False, indent=2))
        return 0
    for rep in reports:
        if isinstance(rep, dict):
            print(f"{rep.get('symbol')}: {rep.get('status')} - {rep.get('reason')}")
            continue
        print(f"\n{rep.symbol}: {rep.status}")
        print(f"  raw {rep.raw_rows} · local {rep.local_rows} · common {rep.common_rows} "
              f"· events {rep.event_count} · boundary {rep.boundary or '—'}")
        print(f"  max_abs_diff={rep.max_abs_diff:.8f} max_rel_diff={rep.max_rel_diff:.8f} "
              f"common_last={rep.common_last_date or '—'} "
              f"local_last={rep.local_last:.4f}@{rep.local_last_date or '—'} "
              f"rebuilt_last={rep.rebuilt_last:.4f}@{rep.rebuilt_last_date or '—'}")
        for ev in rep.events[-5:]:
            print(f"  {ev.ex_date} cash={ev.cash_div:.6f} prev={ev.prev_close:.4f} "
                  f"factor={ev.factor:.8f}")
        if rep.reason:
            print(f"  reason={rep.reason}")
    return 0 if all(getattr(r, "status", "failed") in ("ok", "rebuilt_only")
                    for r in reports) else 2


if __name__ == "__main__":
    raise SystemExit(main())
