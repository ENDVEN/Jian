# data/corporate_action.py
"""P5 除权除息审计（只读）。

**不提供 qfq/raw 比率反推因子**：实测 raw 滞后且两套来源不一致，比率跳变会把
数据缺口误判成除权事件。这里只做覆盖/跳变/ETF meta 告警，事件真源后续再接官方表。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from data.etf_adjust import etf_adjust_reason_text, read_etf_adjust_meta
from data.sync_service import ZONE_ETF, ZONE_KLINE, ZONE_KLINE_RAW

__all__ = ["CorporateAction", "normalize_actions", "audit_adjustments"]

_REQUIRED = ("symbol", "ex_date")


@dataclass(frozen=True)
class CorporateAction:
    symbol: str
    ex_date: str
    action_type: str = ""
    cash_div: float | None = None
    stock_div: float | None = None
    rights_ratio: float | None = None
    rights_price: float | None = None
    factor: float | None = None
    source: str = ""
    source_version: str = ""
    announce_date: str = ""
    record_date: str = ""
    pay_date: str = ""
    fetched_at: str = ""


def normalize_actions(df: pd.DataFrame) -> pd.DataFrame:
    """规整未来事件表输入；空/缺列返回空表，绝不猜事件。"""
    if df is None or df.empty or any(c not in df.columns for c in _REQUIRED):
        return pd.DataFrame(columns=list(CorporateAction.__dataclass_fields__))
    out = df.copy()
    out["symbol"] = out["symbol"].astype(str).str.strip()
    out["ex_date"] = pd.to_datetime(out["ex_date"], errors="coerce").dt.normalize()
    out = out.dropna(subset=["ex_date"])
    out = out[out["symbol"] != ""]
    out = out.sort_values(["symbol", "ex_date"]).drop_duplicates(
        subset=["symbol", "ex_date", "action_type"], keep="last")
    return out.reset_index(drop=True)


def _ratio_report(qfq: pd.DataFrame, raw: pd.DataFrame) -> dict:
    if qfq is None or qfq.empty or raw is None or raw.empty:
        return {"status": "missing_pair", "jumps": 0, "ratio": None}
    q = qfq[["date", "close"]].copy().rename(columns={"close": "qfq"})
    r = raw[["date", "close"]].copy().rename(columns={"close": "raw"})
    q["date"] = pd.to_datetime(q["date"], errors="coerce").dt.normalize()
    r["date"] = pd.to_datetime(r["date"], errors="coerce").dt.normalize()
    m = q.merge(r, on="date", how="inner").dropna(subset=["qfq", "raw"])
    m = m[m["raw"] > 0].sort_values("date")
    if m.empty:
        return {"status": "no_overlap", "jumps": 0, "ratio": None}
    ratio = m["qfq"] / m["raw"]
    jumps = int((ratio.pct_change().abs() > 0.001).sum())
    return {
        "status": "ok",
        "overlap": len(m),
        "jumps": jumps,
        "ratio_first": float(ratio.iloc[0]),
        "ratio_last": float(ratio.iloc[-1]),
        "first": m["date"].iloc[0].strftime("%Y-%m-%d"),
        "last": m["date"].iloc[-1].strftime("%Y-%m-%d"),
        "qfq_last": pd.to_datetime(qfq["date"], errors="coerce").max().strftime("%Y-%m-%d"),
        "raw_last": pd.to_datetime(raw["date"], errors="coerce").max().strftime("%Y-%m-%d"),
    }


def audit_adjustments(lake, *, max_symbols: int = 0, symbols=None) -> dict:
    """只读审计 qfq/raw 覆盖与 ETF meta；返回报告，不写盘。"""
    qfq = set(lake.list_zone(ZONE_KLINE))
    raw = set(lake.list_zone(ZONE_KLINE_RAW))
    both = sorted(qfq & raw)
    if symbols:
        want = {str(s).strip() for s in symbols if str(s).strip()}
        both = [s for s in both if s in want]
    if max_symbols:
        both = both[:max(0, int(max_symbols))]
    rows = []
    for symbol in both:
        rows.append({
            "symbol": symbol,
            **_ratio_report(lake.load_data(ZONE_KLINE, symbol),
                            lake.load_data(ZONE_KLINE_RAW, symbol)),
        })
    etf_rows = []
    etf_folder = lake.folder_of(ZONE_ETF)
    for symbol in sorted(lake.list_zone(ZONE_ETF)):
        if symbols and symbol not in {str(s).strip() for s in symbols}:
            continue
        meta = read_etf_adjust_meta(etf_folder, symbol)
        etf_rows.append({
            "symbol": symbol,
            "adjust": meta.get("adjust", ""),
            "reason": meta.get("reason", ""),
            "reason_text": etf_adjust_reason_text(meta.get("reason", "")),
            "events": int(meta.get("events") or 0),
            "boundary": meta.get("boundary", ""),
            "div_last": meta.get("div_last", ""),
        })
    jump_rows = [r for r in rows if r.get("jumps", 0) > 0]
    return {
        "qfq_files": len(qfq), "raw_files": len(raw),
        "both": len(qfq & raw),
        "scanned": len(rows),
        "raw_stale": sum(1 for r in rows
                         if r.get("raw_last") and r.get("qfq_last")
                         and r["raw_last"] < r["qfq_last"]),
        "ratio_jump_symbols": len(jump_rows),
        "ratio_jump_total": sum(r.get("jumps", 0) for r in rows),
        "missing_pair": sum(1 for r in rows if r.get("status") == "missing_pair"),
        "rows": rows,
        "etf": etf_rows,
        "note": "qfq/raw 比率跳变只作告警；禁止据此反推除权因子。",
    }
