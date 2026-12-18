"""个股自算估值数据补齐与对账工具（★2.47 / INDEX-VALUATION 阶段 B）。

用途：
  1) 补季度财报 `fin_report/<报告期>.parquet`（默认最近 6 个报告期，覆盖 TTM 公式）；
  2) 补目标个股不复权日线 `kline_daily_raw`（PB = 不复权收盘 ÷ 每股净资产）；
  3) 生成当日自算历史（`stock_valuation_self`，按日幂等追加）；
  4) 可选：与 `valuation/<日期>.parquet` 外部快照同日对账并输出 JSON。

默认只处理「现有自选股 + 组合成分」中的 A 股个股（避免一次给全市场 5000 只补不复权日线）；
可用 `--symbols 600519,000001` 指定，`--limit` 分批。
用法（仓库根目录；默认使用真实用户数据目录 ~/.jian_data）：
    python scripts/backfill_stock_valuation.py --limit 20
    python scripts/backfill_stock_valuation.py --symbols 600519,000001 --audit out/audit.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data.asset_codes import is_fund_code, normalize_code  # noqa: E402
from data.dividends import (  # noqa: E402
    DIVIDEND_TTL_HOURS, DividendService,
)
from data.fundamentals import latest_report_date  # noqa: E402
from data.market_db import get_lake  # noqa: E402
from data.stock_valuation_service import (  # noqa: E402
    StockValuationService, universe_symbols,
)

__all__ = ["quarter_ends", "backfill_fin_reports", "backfill_raw_daily",
           "backfill_dividends", "run_backfill", "main"]

_QUARTERS = ((3, 31), (6, 30), (9, 30), (12, 31))


def _quarter_end_for(d: date) -> date:
    for m, day in _QUARTERS:
        if (d.month, d.day) <= (m, day):
            return date(d.year, m, day)
    return date(d.year, 12, 31)


def quarter_ends(end_date, count: int = 6) -> list[str]:
    """从 end_date 所在报告期往前取 count 个季度末（升序 YYYY-MM-DD）。"""
    try:
        ts = datetime.strptime(str(end_date)[:10], "%Y-%m-%d").date()
    except Exception:  # noqa: BLE001
        ts = date.today()
    cur = _quarter_end_for(ts)
    out = []
    for _ in range(max(1, int(count))):
        out.append(cur.strftime("%Y-%m-%d"))
        y, m, _d = cur.year, cur.month, cur.day
        # 上一个季度末
        if m == 3:
            cur = date(y - 1, 12, 31)
        elif m == 6:
            cur = date(y, 3, 31)
        elif m == 9:
            cur = date(y, 6, 30)
        else:
            cur = date(y, 9, 30)
    return sorted(set(out))


def _clean_symbols(items) -> list[str]:
    out, seen = [], set()
    for raw in items or []:
        sym = normalize_code(raw)
        if not sym or is_fund_code(sym) or sym in seen:
            continue
        seen.add(sym)
        out.append(sym)
    return out


def backfill_fin_reports(quarters: list[str], *, lake=None, sync=None,
                         skip_existing: bool = True) -> list[dict]:
    lake = lake or get_lake()
    if sync is None:
        from data.sync_service import MarketSyncService
        sync = MarketSyncService()
    results = []
    for q in quarters:
        if skip_existing and lake.exists("fin_report", q):
            results.append({"quarter": q, "ok": True, "skipped": True,
                            "message": "本地已有财报，跳过"})
            continue
        try:
            res = sync.refresh_fin_report(q)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "reason": "exception", "message": str(exc)}
        out = dict(res or {})
        out["quarter"] = q
        results.append(out)
    return results


def backfill_raw_daily(symbols: list[str], *, lake=None, sync=None,
                       min_date: str = "20100101") -> list[dict]:
    lake = lake or get_lake()
    if sync is None:
        from data.sync_service import MarketSyncService
        sync = MarketSyncService()
    from data.sync_service import ZONE_KLINE_RAW
    results = []
    for sym in symbols:
        try:
            res = sync.refresh_one(str(sym), zone=ZONE_KLINE_RAW,
                                   min_date=min_date)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "symbol": sym, "reason": "exception",
                   "message": str(exc)}
        out = dict(res or {})
        out["symbol"] = str(sym)
        results.append(out)
    return results


def backfill_dividends(symbols: list[str], *, lake=None, prefer: str = "auto",
                       force: bool = False,
                       max_age_hours: float = DIVIDEND_TTL_HOURS,
                       service=None, providers=None,
                       hithink_client=None) -> dict:
    """刷新目标池分红底稿（常规巨潮 / 可选同花顺优先；单只失败不阻断）。"""
    svc = service or DividendService(
        lake=lake or get_lake(), prefer=prefer, providers=providers,
        hithink_client=hithink_client)
    return svc.refresh_symbols(symbols, force=force,
                               max_age_hours=max_age_hours)


def run_backfill(symbols=None, *, limit: int = 0, offset: int = 0,
                 quarters: int = 6, fetch_reports: bool = True,
                 fetch_raw: bool = True, fetch_dividends: bool = True,
                 dividend_source: str = "auto", force_dividends: bool = False,
                 audit_benchmark: str = "auto", audit_path: str = "",
                 lake=None, sync=None, now_fn=None,
                 dividend_service=None, dividend_providers=None) -> dict:
    """执行补齐 + 自算记录 +（可选）对账；返回可 JSON 化的汇总。"""
    lake = lake or get_lake()
    syms = _clean_symbols(symbols if symbols is not None else universe_symbols())
    if offset:
        syms = syms[int(offset):]
    if limit and int(limit) > 0:
        syms = syms[:int(limit)]
    svc = StockValuationService(lake=lake, now_fn=now_fn)
    local_q = svc.report_quarters()
    latest_local = max(local_q) if local_q else ""
    try:
        default_q = latest_report_date().strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        default_q = latest_local or datetime.now().strftime("%Y-%m-%d")
    end_date = max(latest_local, default_q) if latest_local else default_q
    q_list = quarter_ends(end_date, count=quarters)

    out = {
        "symbols": syms, "quarters": q_list,
        "reports": [], "raw": [], "dividends": {},
        "recorded": 0, "audit": None,
    }
    if fetch_reports:
        out["reports"] = backfill_fin_reports(q_list, lake=lake, sync=sync)
    if fetch_raw and syms:
        out["raw"] = backfill_raw_daily(syms, lake=lake, sync=sync)
    if fetch_dividends and syms:
        try:
            out["dividends"] = backfill_dividends(
                syms, lake=lake, prefer=dividend_source,
                force=force_dividends, service=dividend_service,
                providers=dividend_providers)
        except Exception as exc:  # noqa: BLE001 —— 分红刷新失败不影响 PE/PB/ROE
            out["dividends"] = {"targets": len(syms), "error": str(exc)[:200],
                               "counts": {"ok": 0, "failed": len(syms),
                                          "skipped": 0, "events": 0}}
    vals = svc.latest_valuations(syms, record=True)
    out["recorded"] = sum(
        1 for r in vals.values()
        if any(r.get(k) is not None for k in ("pe", "pb", "roe", "xilv")))
    out["xilv_ok"] = sum(1 for r in vals.values() if r.get("xilv") is not None)
    out["calc_ok"] = out["recorded"]
    out["calc_total"] = len(vals)
    audit_syms = syms if syms else None
    audit = svc.audit(audit_syms, benchmark=audit_benchmark)
    out["audit"] = audit
    if audit_path:
        try:
            parent = os.path.dirname(os.path.abspath(audit_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(audit_path, "w", encoding="utf-8") as fh:
                json.dump(audit, fh, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            out["audit_path_error"] = str(exc)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="补齐并核对本地个股自算估值（阶段 B）")
    parser.add_argument("--symbols", default="", help="指定代码，逗号分隔（默认自选+组合池）")
    parser.add_argument("--limit", type=int, default=0, help="本次最多处理多少只（0=不限）")
    parser.add_argument("--offset", type=int, default=0, help="跳过前 N 只")
    parser.add_argument("--quarters", type=int, default=6, help="补齐最近几个季度财报（默认 6）")
    parser.add_argument("--skip-reports", action="store_true", help="不补财报，只用本地")
    parser.add_argument("--skip-raw", action="store_true", help="不补不复权日线，只用本地")
    parser.add_argument("--skip-dividends", action="store_true",
                        help="不刷新分红底稿（默认：常规巨潮；配置同花顺 Key 时优先同花顺）")
    parser.add_argument("--dividend-source", default="auto",
                        choices=("auto", "cninfo", "hithink"),
                        help="分红底稿来源：auto（有同花顺 Key 优先，否则巨潮）/ cninfo / hithink")
    parser.add_argument("--force-dividends", action="store_true",
                        help="即使底稿仍在 24h 有效期内也重新拉取分红事件")
    parser.add_argument("--audit-benchmark", default="auto",
                        choices=("auto", "local", "hithink"),
                        help="对账基准：auto（有同花顺 Key 用 TTM 快照）/ local（本地估值快照）/ hithink")
    parser.add_argument("--audit", default="", help="对账 JSON 输出路径（可选）")
    parser.add_argument("--dry-run", action="store_true",
                        help="只打印目标与季度计划，不联网不写盘")
    args = parser.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()] or None
    if args.dry_run:
        syms = _clean_symbols(symbols if symbols is not None else universe_symbols())
        svc = StockValuationService()
        local_q = svc.report_quarters()
        end_date = max([q for q in local_q] + [latest_report_date().strftime("%Y-%m-%d")])
        print(json.dumps({
            "universe_count": len(syms),
            "symbols_preview": syms[:max(1, args.limit or 10)],
            "quarters": quarter_ends(end_date, args.quarters),
            "local_reports": local_q,
            "dividend_source": args.dividend_source,
            "audit_benchmark": args.audit_benchmark,
        }, ensure_ascii=False, indent=2))
        return 0
    t0 = time.time()
    res = run_backfill(
        symbols, limit=args.limit, offset=args.offset, quarters=args.quarters,
        fetch_reports=not args.skip_reports, fetch_raw=not args.skip_raw,
        fetch_dividends=not args.skip_dividends,
        dividend_source=args.dividend_source,
        force_dividends=args.force_dividends,
        audit_benchmark=args.audit_benchmark,
        audit_path=args.audit,
    )
    elapsed = round(time.time() - t0, 1)
    audit = res.get("audit") or {}
    div = res.get("dividends") or {}
    print(json.dumps({
        "targets": len(res.get("symbols") or []),
        "quarters": res.get("quarters"),
        "reports_ok": sum(1 for r in res.get("reports") or [] if r.get("ok")),
        "raw_ok": sum(1 for r in res.get("raw") or [] if r.get("ok")),
        "dividends": div.get("counts") if isinstance(div, dict) else None,
        "dividend_sources": div.get("by_source") if isinstance(div, dict) else None,
        "dividend_error": div.get("error") if isinstance(div, dict) else None,
        "calc_ok": res.get("calc_ok"),
        "xilv_ok": res.get("xilv_ok"),
        "audit_benchmark": audit.get("benchmark"),
        "audit_asof": audit.get("asof"),
        "audit_summary": audit.get("summary"),
        "audit_error": audit.get("error"),
        "elapsed": elapsed,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
