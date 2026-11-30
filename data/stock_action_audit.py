# data/stock_action_audit.py
"""P5 A 股除权事件只读审计（巨潮事件源）。

边界：
- 只用巨潮/官方事件，不用东财单源，不用 qfq/raw 比率反推；
- 只统计事件与本地 qfq/raw 的覆盖关系；
- 不建事件表、不生成/改写 qfq。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from data.akshare_feed import AkShareFeed
from data.sync_service import ZONE_KLINE, ZONE_KLINE_RAW

__all__ = ["normalize_cninfo_actions", "normalize_share_changes",
           "normalize_allotments", "combine_corporate_events",
           "audit_stock_actions", "audit_stock_symbol", "build_stock_events",
           "audit_stock_full"]


def normalize_cninfo_actions(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """巨潮列 → 标准事件；比例按“每 10 股”÷10 成“每股”。"""
    cols = ["symbol", "ex_date", "action_type", "cash_div", "stock_div",
            "transfer_div", "rights_ratio", "rights_price", "record_date",
            "pay_date", "source", "reason"]
    if df is None or df.empty or "除权日" not in df.columns:
        return pd.DataFrame(columns=cols)

    def _num(name):
        if name not in df.columns:
            return pd.Series(0.0, index=df.index)
        return pd.to_numeric(df[name], errors="coerce").fillna(0)

    def _date(name):
        if name not in df.columns:
            return pd.Series(pd.NaT, index=df.index)
        return pd.to_datetime(df[name], errors="coerce").dt.normalize()

    out = pd.DataFrame({
        "symbol": str(symbol),
        "ex_date": pd.to_datetime(df["除权日"], errors="coerce").dt.normalize(),
        "action_type": (df["分红类型"].astype(str) if "分红类型" in df.columns
                        else pd.Series("", index=df.index)),
        "cash_div": _num("派息比例") / 10,
        "stock_div": _num("送股比例") / 10,
        "transfer_div": _num("转增比例") / 10,
        "rights_ratio": 0.0,
        "rights_price": 0.0,
        "record_date": _date("股权登记日"),
        "pay_date": _date("派息日"),
        "source": "cninfo_dividend",
        "reason": (df["分红类型"].astype(str) if "分红类型" in df.columns
                   else pd.Series("", index=df.index)),
    })
    out = out.dropna(subset=["ex_date"])
    out = out[(out[["cash_div", "stock_div", "transfer_div"]].abs().sum(axis=1) > 0)]
    return out.sort_values("ex_date").reset_index(drop=True)


def normalize_share_changes(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """巨潮股本变动 → 公司行为事件（股改/送转/增发/配股上市等）。

    “定期报告”不是公司行为，不参与跳变解释；其余事件只解释日期，不猜因子。
    """
    cols = ["symbol", "ex_date", "action_type", "cash_div", "stock_div",
            "transfer_div", "rights_ratio", "rights_price", "record_date",
            "pay_date", "source", "reason"]
    if df is None or df.empty or "变动日期" not in df.columns:
        return pd.DataFrame(columns=cols)
    reason = df.get("变动原因", pd.Series("", index=df.index)).astype(str)
    mask = ~reason.str.contains("定期报告", na=False)
    out = pd.DataFrame({
        "symbol": str(symbol),
        "ex_date": pd.to_datetime(df["变动日期"], errors="coerce").dt.normalize(),
        "action_type": reason,
        "cash_div": 0.0, "stock_div": 0.0, "transfer_div": 0.0,
        "rights_ratio": 0.0, "rights_price": 0.0,
        "record_date": pd.NaT, "pay_date": pd.NaT,
        "source": "cninfo_share_change",
        "reason": reason,
    })
    out = out.loc[mask].dropna(subset=["ex_date"])
    return out.sort_values("ex_date").reset_index(drop=True)


def normalize_allotments(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """巨潮配股方案 → 公司行为事件；比例按“每 10 股”归一为每股。"""
    cols = ["symbol", "ex_date", "action_type", "cash_div", "stock_div",
            "transfer_div", "rights_ratio", "rights_price", "record_date",
            "pay_date", "source", "reason"]
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    date_col = ("除权基准日" if "除权基准日" in df.columns
                else "股权登记日" if "股权登记日" in df.columns else None)
    if not date_col:
        return pd.DataFrame(columns=cols)
    ratio = pd.to_numeric(df.get("配股比例"), errors="coerce").fillna(0) / 10
    price = pd.to_numeric(df.get("配股价格"), errors="coerce").fillna(0)
    out = pd.DataFrame({
        "symbol": str(symbol),
        "ex_date": pd.to_datetime(df[date_col], errors="coerce").dt.normalize(),
        "action_type": "配股",
        "cash_div": 0.0, "stock_div": 0.0, "transfer_div": 0.0,
        "rights_ratio": ratio, "rights_price": price,
        "record_date": pd.to_datetime(df.get("股权登记日"), errors="coerce").dt.normalize()
                       if "股权登记日" in df.columns else pd.NaT,
        "pay_date": pd.NaT,
        "source": "cninfo_allotment",
        "reason": "配股实施方案",
    })
    out = out.dropna(subset=["ex_date"])
    out = out[(out["rights_ratio"] > 0) | (out["rights_price"] > 0)]
    return out.sort_values("ex_date").reset_index(drop=True)


def combine_corporate_events(actions: pd.DataFrame = None,
                             share_changes: pd.DataFrame = None,
                             allotments: pd.DataFrame = None) -> pd.DataFrame:
    """合并分红送配 + 股本变动 + 配股，按日期/类型去重；只读。"""
    frames = [f for f in (actions, share_changes, allotments)
              if f is not None and not f.empty]
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True, sort=False)
    out["ex_date"] = pd.to_datetime(out.get("ex_date"), errors="coerce")
    out = out.dropna(subset=["ex_date"])
    out = out.drop_duplicates(subset=["ex_date", "action_type"], keep="last")
    return out.sort_values("ex_date").reset_index(drop=True)


def _range(series) -> tuple[str, str]:
    dates = pd.to_datetime(series, errors="coerce").dropna()
    if dates.empty:
        return "", ""
    return str(dates.min().date()), str(dates.max().date())


def audit_stock_symbol(lake, symbol: str, actions: pd.DataFrame = None) -> dict:
    qfq = lake.load_data(ZONE_KLINE, symbol)
    raw = lake.load_data(ZONE_KLINE_RAW, symbol)
    qfq_first, qfq_last = _range(qfq["date"] if qfq is not None else [])
    raw_first, raw_last = _range(raw["date"] if raw is not None else [])
    if actions is None:
        actions = normalize_cninfo_actions(
            AkShareFeed.fetch_cninfo_dividends(symbol), symbol)
    events = actions.copy() if actions is not None else pd.DataFrame()
    if events is None or events.empty:
        return {
            "symbol": symbol, "status": "no_events", "events": 0,
            "qfq_first": qfq_first, "qfq_last": qfq_last,
            "raw_first": raw_first, "raw_last": raw_last,
            "in_qfq": 0, "in_raw": 0, "after_raw": 0, "before_qfq": 0,
            "verifiable": 0,
        }
    dates = pd.to_datetime(events["ex_date"], errors="coerce")
    in_qfq = int(((dates >= pd.Timestamp(qfq_first)) &
                  (dates <= pd.Timestamp(qfq_last))).sum()) if qfq_first else 0
    in_raw = int(((dates >= pd.Timestamp(raw_first)) &
                  (dates <= pd.Timestamp(raw_last))).sum()) if raw_first else 0
    after_raw = int((dates > pd.Timestamp(raw_last)).sum()) if raw_last else len(events)
    before_qfq = int((dates < pd.Timestamp(qfq_first)).sum()) if qfq_first else 0
    return {
        "symbol": symbol, "status": "coverage_ok", "events": len(events),
        "qfq_first": qfq_first, "qfq_last": qfq_last,
        "raw_first": raw_first, "raw_last": raw_last,
        "in_qfq": in_qfq, "in_raw": in_raw,
        "after_raw": after_raw, "before_qfq": before_qfq,
        "verifiable": in_raw,
    }


def build_stock_events(raw: pd.DataFrame, actions: pd.DataFrame):
    """按全历史 raw + 巨潮事件重建 qfq。

    factor = (prev_close - 每股现金) / (prev_close × (1 + 送股 + 转增))
    配股等未建模事件不在这里猜，交给调用方标记。
    """
    if raw is None or raw.empty or "date" not in raw.columns or "close" not in raw.columns:
        return [], pd.DataFrame(), "缺原始日线"
    data = raw.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce").dt.normalize()
    data = data.dropna(subset=["date"]).sort_values("date").drop_duplicates(
        "date", keep="last").reset_index(drop=True)
    if data.empty:
        return [], data, "原始日线为空"
    if actions is None or actions.empty:
        return [], data, "无事件"
    close = pd.to_numeric(data["close"], errors="coerce")
    dates = data["date"].to_numpy(dtype="datetime64[ns]")
    factors = np.ones(len(data), dtype=float)
    events = []
    boundary = None
    for row in actions.itertuples(index=False):
        event_date = pd.Timestamp(row.ex_date).normalize()
        pos = int(np.searchsorted(dates, np.datetime64(event_date), side="left"))
        if pos <= 0 or pos >= len(data):
            continue
        prev_close = float(close.iloc[pos - 1])
        if not np.isfinite(prev_close) or prev_close <= 0:
            continue
        cash = float(getattr(row, "cash_div", 0) or 0)
        stock = float(getattr(row, "stock_div", 0) or 0)
        transfer = float(getattr(row, "transfer_div", 0) or 0)
        denom = prev_close * (1.0 + stock + transfer)
        factor = (prev_close - cash) / denom if denom > 0 else 0.0
        if not np.isfinite(factor) or factor <= 0:
            continue
        factors[:pos] *= factor
        events.append({
            "ex_date": str(event_date.date()), "cash_div": cash,
            "stock_div": stock, "transfer_div": transfer,
            "prev_close": prev_close, "factor": factor,
        })
        if boundary is None and event_date > data["date"].iloc[0]:
            boundary = event_date
    # 全历史审计的事件源从上市日开始；这里不再把首个事件前的价格重置为 1。
    # （ETF 的 partial_start 是分红表起点可能不完整，A 股全历史模式不沿用该折扣。）
    rebuilt = data.copy()
    for col in ("open", "high", "low", "close"):
        if col in rebuilt.columns:
            rebuilt[col] = pd.to_numeric(rebuilt[col], errors="coerce") * factors
    return events, rebuilt, str(boundary.date()) if boundary is not None else ""


def _compare_full(local: pd.DataFrame, rebuilt: pd.DataFrame):
    if local is None or local.empty or rebuilt is None or rebuilt.empty:
        return 0, 0.0, 0.0
    l = local[["date", "close"]].copy().rename(columns={"close": "local"})
    r = rebuilt[["date", "close"]].copy().rename(columns={"close": "rebuilt"})
    l["date"] = pd.to_datetime(l["date"], errors="coerce").dt.normalize()
    r["date"] = pd.to_datetime(r["date"], errors="coerce").dt.normalize()
    m = l.merge(r, on="date", how="inner").dropna(subset=["local", "rebuilt"])
    if m.empty:
        return 0, 0.0, 0.0
    diff = (m["local"] - m["rebuilt"]).abs()
    rel = diff / m["rebuilt"].abs().clip(lower=1e-12)
    return len(m), float(diff.max()), float(rel.max())


def _event_diagnostics(raw: pd.DataFrame, qfq: pd.DataFrame,
                       actions: pd.DataFrame, corporate_events: pd.DataFrame = None,
                       threshold: float = 0.03,
                       tol: float = 0.005) -> tuple[list, list, list]:
    """返回 (未解释跳变, 事件因子不符, 已由公司行为解释的跳变)；只读。"""
    if raw is None or qfq is None or raw.empty or qfq.empty:
        return [], [], []
    r = raw[["date", "close"]].rename(columns={"close": "raw"})
    q = qfq[["date", "close"]].rename(columns={"close": "qfq"})
    m = r.merge(q, on="date").sort_values("date").reset_index(drop=True)
    if m.empty:
        return [], [], []
    m["ratio"] = m["qfq"] / m["raw"]
    m["chg"] = m["ratio"].pct_change()
    events = combine_corporate_events(actions, corporate_events) if (
        corporate_events is not None and not corporate_events.empty) else actions
    event_rows = []
    if events is not None and not events.empty:
        for event in events.itertuples(index=False):
            event_rows.append((
                pd.Timestamp(getattr(event, "ex_date")),
                str(getattr(event, "action_type", "") or ""),
                str(getattr(event, "source", "") or ""),
                str(getattr(event, "reason", "") or ""),
            ))
    unexplained = []
    explained = []
    for index, row in enumerate(m.itertuples(index=False)):
        if index == 0 or not np.isfinite(row.chg) or abs(float(row.chg)) <= threshold:
            continue
        day = pd.Timestamp(row.date)
        near = [(e, kind, source, reason) for e, kind, source, reason in event_rows
                if abs((day - e).days) <= (30 if source == "cninfo_allotment" else 5)]
        item = {"date": str(day.date()), "change": float(row.chg),
                "ratio": float(row.ratio)}
        if near:
            e, kind, source, reason = min(
                near, key=lambda x: abs((day - x[0]).days))
            item.update({"event_date": str(e.date()), "action_type": kind,
                         "source": source, "reason": reason})
            explained.append(item)
            continue
        # 早期 qfq 只有两位小数：0.28→0.27 就会让 qfq/raw 比率跳 3%。
        # 这类不是公司行为，也不应该当成“未解释跳变”。
        qfq_now = float(row.qfq)
        qfq_prev = float(m["qfq"].iloc[index - 1])
        precision_limit = 0.05 if qfq_now <= 0.5 else 0.0101
        if qfq_now <= 1.0 and abs(qfq_prev - qfq_now) <= precision_limit:
            item.update({"event_date": str(day.date()),
                         "action_type": "价格精度",
                         "source": "qfq_precision",
                         "reason": "早期 qfq 低价舍入"})
            explained.append(item)
            continue
        raw_now = float(row.raw)
        raw_prev = float(m["raw"].iloc[index - 1])
        raw_next = float(m["raw"].iloc[index + 1]) if index + 1 < len(m) else raw_now
        if (raw_prev > 0 and raw_now > 0 and
                abs(raw_now / raw_prev - 1) > 0.4 and
                abs(raw_next / raw_now - 1) > 0.4 and
                (raw_now - raw_prev) * (raw_next - raw_now) < 0):
            item.update({"event_date": str(day.date()),
                         "action_type": "价格异常",
                         "source": "raw_price_anomaly",
                         "reason": "单日跳变且次日反转，疑似源端坏价"})
            explained.append(item)
            continue
        unexplained.append(item)
    mismatches = []
    if actions is not None and not actions.empty:
        for row in actions.itertuples(index=False):
            pos = m["date"].searchsorted(pd.Timestamp(row.ex_date), side="left")
            if pos <= 0 or pos >= len(m):
                continue
            before = float(m["ratio"].iloc[pos - 1])
            after = float(m["ratio"].iloc[pos])
            if after == 0:
                continue
            actual = before / after
            prev = float(m["raw"].iloc[pos - 1])
            denom = prev * (1 + float(getattr(row, "stock_div", 0) or 0)
                            + float(getattr(row, "transfer_div", 0) or 0))
            expected = (prev - float(getattr(row, "cash_div", 0) or 0)) / denom if denom else 0
            qfq_after = abs(float(m["qfq"].iloc[pos]))
            tol_i = max(tol, min(0.05, 0.01 / max(qfq_after, 0.1)))
            if expected <= 0 or abs(actual - expected) > tol_i:
                mismatches.append({
                    "date": str(pd.Timestamp(row.ex_date).date()),
                    "actual": actual, "expected": expected,
                    "diff": actual - expected, "tol": tol_i,
                })
    return unexplained, mismatches, explained


def audit_stock_full(symbol: str, raw: pd.DataFrame, qfq: pd.DataFrame,
                     actions: pd.DataFrame,
                     corporate_events: pd.DataFrame = None) -> dict:
    """单只全历史审计；qfq/raw/事件由调用方提供，不联网、不写盘。"""
    events, rebuilt, boundary = build_stock_events(raw, actions)
    unexplained, mismatches, explained = _event_diagnostics(
        raw, qfq, actions, corporate_events)
    all_events = combine_corporate_events(actions, corporate_events)
    raw_first = str(pd.to_datetime(raw["date"], errors="coerce").min().date()) if raw is not None and not raw.empty else ""
    raw_last = str(pd.to_datetime(raw["date"], errors="coerce").max().date()) if raw is not None and not raw.empty else ""
    qfq_first = str(pd.to_datetime(qfq["date"], errors="coerce").min().date()) if qfq is not None and not qfq.empty else ""
    qfq_last = str(pd.to_datetime(qfq["date"], errors="coerce").max().date()) if qfq is not None and not qfq.empty else ""
    event_dates = pd.to_datetime(actions["ex_date"], errors="coerce") if actions is not None and not actions.empty else pd.Series(dtype="datetime64[ns]")
    event_first = str(event_dates.min().date()) if len(event_dates.dropna()) else ""
    verified = len(events)
    common, max_abs, max_rel = _compare_full(qfq, rebuilt)
    quality_sources = {"qfq_precision", "raw_price_anomaly"}
    has_quality_warning = any(
        str(j.get("source") or "") in quality_sources for j in explained)
    has_corporate_attribution = any(
        str(j.get("source") or "") not in ("cninfo_dividend", *quality_sources)
        for j in explained)
    reconciled = bool(common and max_rel <= 1e-6)
    if not common:
        status = "incomplete"
    elif unexplained:
        status = "unresolved"
    elif mismatches:
        status = "factor_mismatch"
    elif has_quality_warning:
        status = "data_quality_warning"
    elif has_corporate_attribution or not reconciled:
        status = "attributed_only"
    else:
        status = "verified"
    return {
        "symbol": symbol,
        "status": status,
        "raw_rows": 0 if raw is None else len(raw),
        "qfq_rows": 0 if qfq is None else len(qfq),
        "events": 0 if actions is None else len(actions),
        "corporate_events": len(all_events),
        "verified_events": verified,
        "unverified_events": max(0, (0 if actions is None else len(actions)) - verified),
        "raw_first": raw_first, "raw_last": raw_last,
        "qfq_first": qfq_first, "qfq_last": qfq_last,
        "event_first": event_first, "boundary": boundary,
        "common_rows": common,
        "max_abs_diff": max_abs, "max_rel_diff": max_rel,
        "unexplained_jumps": unexplained,
        "explained_jumps": explained,
        "event_mismatches": mismatches,
    }


def audit_stock_actions(lake, symbols=None, limit: int = 20) -> dict:
    both = sorted(set(lake.list_zone(ZONE_KLINE)) &
                  set(lake.list_zone(ZONE_KLINE_RAW)))
    if symbols:
        want = {str(s).strip() for s in symbols if str(s).strip()}
        both = [s for s in both if s in want]
    if limit:
        both = both[:max(0, int(limit))]
    rows = []
    for symbol in both:
        try:
            rows.append(audit_stock_symbol(lake, symbol))
        except Exception as e:  # noqa: BLE001 —— 单只失败不废整批
            rows.append({"symbol": symbol, "status": "failed",
                         "reason": f"{type(e).__name__}: {e}"})
    ok = [r for r in rows if r.get("status") == "coverage_ok"]
    return {
        "symbols": len(rows),
        "ok": len(ok),
        "failed": sum(1 for r in rows if r.get("status") == "failed"),
        "events": sum(int(r.get("events") or 0) for r in ok),
        "verifiable": sum(int(r.get("verifiable") or 0) for r in ok),
        "after_raw": sum(int(r.get("after_raw") or 0) for r in ok),
        "rows": rows,
        "note": "巨潮事件只读覆盖审计；raw 滞后部分不可验证，不据此生成/改写 qfq。",
    }
