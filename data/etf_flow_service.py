"""宽基 ETF 份额专题 · 刷新编排与缓存读取（★2.30 / ETF-FLOW-TOPIC P1）。

- `load_cached_overview()`：只读本地数据湖/配置，不联网（页面首屏/测试用）。
- `refresh_pool()`：后台 worker 调用；抓日线/份额/净值/行情 → 落盘 → 写来源回执。
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta

import pandas as pd

from config import settings
from core.etf_flow_metrics import (DEFAULT_RULE_VERSION,
                                   available_overview_dates,
                                   available_view_dates,
                                   compute_overview,
                                   compute_structure_series,
                                   compute_trend_series)
from core.etf_flow_state import EtfFlowFilterState
from data.etf_flow_contracts import HISTORY_EARLIEST_DATE
from data.etf_flow_feed import (EtfFlowCancelled, fetch_eastmoney_fflow,
                                fetch_etf_daily_adjusted,
                                fetch_etf_nav, fetch_sse_shares,
                                fetch_szse_shares, fetch_tencent_quotes)
from data.etf_flow_store import (append_quotes_history,
                                 load_moneyflow_history, load_pool,
                                 load_quote_history, load_quotes,
                                 load_source_receipts,
                                 merge_moneyflow_history,
                                 save_quotes, save_source_receipts)
from data.lake_cache import load_shared_data
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = ["load_cached_overview", "available_history_dates", "refresh_pool",
           "backfill_history", "load_pool_overview_and_meta",
           "history_coverage", "backfill_range",
           "load_structure_data", "load_trend_data"]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _date_str(v) -> str:
    try:
        if hasattr(v, "strftime"):
            return v.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        pass
    return str(v)[:10]


def _local_calendar_dates() -> list[str]:
    """只读本机交易日历缓存（不联网）；用于区分“非交易日”与“交易日但数据未补齐”。"""
    try:
        from data.trade_calendar import load_or_fetch
        path = os.path.join(settings.USER_DATA_DIR, "trade_calendar.json")
        calendar = load_or_fetch(fetch_fn=lambda: None, cache_path=path)
        return sorted({_date_str(d) for d in (calendar or []) if _date_str(d)})
    except Exception:  # noqa: BLE001
        return []


def _load_inputs(pool=None):
    pool = pool if pool is not None else load_pool()
    entries = [e for e in (pool or []) if e.get("enabled", True)]
    lake = get_lake()
    daily_map = {}
    share_map = {}
    for e in entries:
        code = str(e.get("symbol") or "")
        if not code:
            continue
        daily_map[code] = load_shared_data(lake, "etf_daily", code)
        share_map[code] = load_shared_data(lake, "etf_share_daily", code)
    return pool, daily_map, share_map


def load_cached_overview(pool=None, state: EtfFlowFilterState | None = None,
                         as_of_date: str | None = None) -> dict:
    """读本地缓存计算概览；无数据时返回 ok=False（不抛异常）。

    as_of_date 传入时按历史回看口径计算（只用截至该日的数据；非可用日只向前回退）。
    所有面板统一按同一数据日对齐（份额未披露显示待披露，不借用前一日）。
    """
    pool, daily_map, share_map = _load_inputs(pool)
    quotes = load_quotes()
    quote_history = load_quote_history()
    moneyflow = load_moneyflow_history()
    version = state.signal_version if state is not None else DEFAULT_RULE_VERSION
    return compute_overview(pool, daily_map, share_map, quotes,
                            rule_version=version, as_of_date=as_of_date,
                            cache={}, quote_history=quote_history,
                            moneyflow=moneyflow)


def available_history_dates(pool=None, state: EtfFlowFilterState | None = None) -> list[str]:
    """返回本地缓存中可回看的历史交易日（升序，按核心池覆盖率）。"""
    pool, daily_map, share_map = _load_inputs(pool)
    return available_overview_dates(pool, daily_map, share_map, cache={})


def load_structure_data(pool=None, as_of_date: str | None = None,
                        days: int = 20) -> dict:
    """③ 资金结构 · 20 日全景（只读本地缓存；as_of_date 历史回看不泄漏未来）。"""
    pool, daily_map, share_map = _load_inputs(pool)
    cache: dict = {}
    avail = available_overview_dates(pool, daily_map, share_map, cache=cache)
    return compute_structure_series(pool, daily_map, share_map,
                                    end_date=as_of_date, days=days,
                                    available_dates=avail, cache=cache)


def load_trend_data(pool=None, as_of_date: str | None = None,
                    days: int = 260) -> dict:
    """② 资金走势：逐只份额/净申购序列（只读本地缓存；分组由配置聚合）。"""
    pool, daily_map, share_map = _load_inputs(pool)
    cache: dict = {}
    avail = available_overview_dates(pool, daily_map, share_map, cache=cache)
    return compute_trend_series(pool, daily_map, share_map,
                                end_date=as_of_date, days=days,
                                available_dates=avail, cache=cache)


def load_pool_overview_and_meta(pool=None, state: EtfFlowFilterState | None = None,
                                as_of_date: str | None = None) -> dict:
    """页面用：概览 + 当前池 + 来源回执 + 可回看历史交易日 + M2 数据。

    ★性能：一次刷新只建一个 `cache`，四个计算函数共用 —— 同一批 DataFrame 的
    行字典 / 日期集合 / 最早份额日只算一次（实测 6.6s → 见 `tests/unit/test_etf_flow_metrics.py`）。
    """
    pool, daily_map, share_map = _load_inputs(pool)
    cache: dict = {}
    quotes = load_quotes()
    quote_history = load_quote_history()
    moneyflow = load_moneyflow_history()
    version = state.signal_version if state is not None else DEFAULT_RULE_VERSION
    overview = compute_overview(pool, daily_map, share_map, quotes,
                                rule_version=version, as_of_date=as_of_date,
                                cache=cache, quote_history=quote_history,
                                moneyflow=moneyflow)
    history_dates = available_overview_dates(pool, daily_map, share_map, cache=cache)
    view_dates = available_view_dates(pool, daily_map, share_map, quotes,
                                      quote_history=quote_history, cache=cache)
    trading_dates = sorted(set(
        {d for df in daily_map.values() for d in _df_dates(df, cache)}
        | set(view_dates)))
    target_for_m2 = str(overview.get("target_date") or as_of_date or "")
    structure = compute_structure_series(
        pool, daily_map, share_map, end_date=target_for_m2 or None, days=20,
        available_dates=history_dates, cache=cache)
    trend = compute_trend_series(
        pool, daily_map, share_map, end_date=target_for_m2 or None, days=260,
        available_dates=history_dates, cache=cache)
    return {
        "pool": pool,
        "overview": overview,
        "receipts": load_source_receipts(),
        "quotes_meta": {"updated_at": str((quotes or {}).get("updated_at") or "")},
        "history_dates": history_dates,
        "view_dates": view_dates,
        "latest_view_date": view_dates[-1] if view_dates else "",
        "latest_share_date": (
            str(overview.get("latest_share_date")
                or (history_dates[-1] if history_dates else ""))),
        "trading_dates": trading_dates,
        "calendar_dates": _local_calendar_dates(),
        "coverage": _coverage_summary(pool, daily_map, share_map, history_dates,
                                      cache=cache),
        "structure": structure,
        "trend": trend,
    }


def _df_dates(df, cache: dict | None = None) -> list[str]:
    """日期集合（同一批 DataFrame 在一次刷新里只扫一遍）。"""
    if df is None or getattr(df, "empty", True) or "date" not in getattr(df, "columns", []):
        return []
    bucket = cache.setdefault('dates', {}) if cache is not None else None
    if bucket is not None:
        hit = bucket.get(id(df))
        if hit is not None and hit[0] is df:
            return hit[1]
    found = set()
    for x in df["date"].tolist():
        if x is None:
            continue
        s = str(x)[:10]
        if s:
            found.add(s)
    dates = sorted(found)
    if bucket is not None:
        bucket[id(df)] = (df, dates)
    return dates


def _coverage_summary(pool, daily_map: dict, share_map: dict,
                      available_dates=None, cache: dict | None = None) -> dict:
    """历史覆盖摘要（本地日线 / 份额 / 可回看交易日 / 缺失区间）。"""
    entries = [e for e in (pool or []) if isinstance(e, dict) and e.get("enabled", True)]
    earliest = HISTORY_EARLIEST_DATE
    if not entries:
        return {
            "earliest": earliest, "daily_start": "", "daily_end": "",
            "share_start": "", "share_end": "",
            "available_start": "", "available_end": "", "available_count": 0,
            "target_days": 0, "missing_days": 0, "missing_ranges": [],
            "missing_first": "", "missing_last": "", "missing_by_year": {},
            "pool_size": 0,
        }
    daily_dates = {str(e.get("symbol")): set(_df_dates(daily_map.get(e.get("symbol")), cache))
                   for e in entries}
    share_dates = {str(e.get("symbol")): set(_df_dates(share_map.get(e.get("symbol")), cache))
                   for e in entries}
    all_daily = sorted({d for ds in daily_dates.values() for d in ds})
    all_share = sorted({d for ds in share_dates.values() for d in ds})
    if available_dates is None:
        available_dates = available_overview_dates(pool, daily_map, share_map, cache=cache)
    available = sorted({_date_str(d) for d in (available_dates or []) if _date_str(d)})
    avail_set = set(available)
    target_dates = [d for d in all_daily if d >= earliest]
    missing = [d for d in target_dates if d not in avail_set]

    ranges: list[dict] = []
    prev_is_missing = False
    for d in target_dates:
        is_miss = d not in avail_set
        if is_miss:
            if not prev_is_missing:
                ranges.append({"start": d, "end": d, "days": 1})
            elif ranges:
                ranges[-1]["end"] = d
                ranges[-1]["days"] += 1
        prev_is_missing = is_miss

    by_year: dict[str, int] = {}
    for d in missing:
        y = d[:4]
        by_year[y] = by_year.get(y, 0) + 1
    return {
        "earliest": earliest,
        "daily_start": all_daily[0] if all_daily else "",
        "daily_end": all_daily[-1] if all_daily else "",
        "share_start": all_share[0] if all_share else "",
        "share_end": all_share[-1] if all_share else "",
        "available_start": available[0] if available else "",
        "available_end": available[-1] if available else "",
        "available_count": len(available),
        "target_days": len(target_dates),
        "missing_days": len(missing),
        "missing_ranges": ranges[:50],
        "missing_range_count": len(ranges),
        "missing_first": missing[0] if missing else "",
        "missing_last": missing[-1] if missing else "",
        "missing_by_year": dict(sorted(by_year.items())),
        "pool_size": len(entries),
    }


def history_coverage(pool=None, start_date: str = "", end_date: str = "") -> dict:
    """页面用：计算本地历史份额/可回看覆盖与缺失区间（只读，不联网）。"""
    pool, daily_map, share_map = _load_inputs(pool)
    cache: dict = {}
    avail = available_overview_dates(pool, daily_map, share_map, cache=cache)
    cov = _coverage_summary(pool, daily_map, share_map, avail, cache=cache)
    if not start_date and not end_date:
        return cov
    start = max(_date_str(start_date) or HISTORY_EARLIEST_DATE, HISTORY_EARLIEST_DATE)
    end = _date_str(end_date) or cov.get("daily_end") or ""
    if not end:
        return cov
    all_daily = sorted({d for code in (daily_map or {})
                        for d in _df_dates(daily_map.get(code), cache)})
    target = [d for d in all_daily if start <= d <= end]
    avail_set = set(avail)
    missing = [d for d in target if d not in avail_set]
    out = dict(cov)
    out.update({
        "requested_start": start, "requested_end": end,
        "requested_days": len(target), "requested_missing_days": len(missing),
        "requested_available": len(target) - len(missing),
    })
    return out


def _merge_share_rows(existing_df, new_rows) -> pd.DataFrame:
    """把新抓的份额/净值行合并进已有分区（保留更早历史，不覆盖旧日期）。"""
    merged: dict[str, dict] = {}
    if existing_df is not None and not getattr(existing_df, "empty", True):
        for rec in existing_df.to_dict("records"):
            d = _date_str(rec.get("date"))
            if not d:
                continue
            merged[d] = {
                "date": d,
                "shares": rec.get("shares"),
                "nav": rec.get("nav"),
                "nav_source": rec.get("nav_source") or "",
                "shares_source": rec.get("shares_source") or "",
                "fetched_at": rec.get("fetched_at") or "",
            }
    for row in new_rows or []:
        d = _date_str(row.get("date"))
        if not d:
            continue
        base = merged.get(d, {
            "date": d, "shares": None, "nav": None,
            "nav_source": "", "shares_source": "", "fetched_at": "",
        })
        for k in ("shares", "nav"):
            v = row.get(k)
            if v is not None:
                base[k] = v
        for k in ("nav_source", "shares_source", "fetched_at"):
            v = row.get(k)
            if v:
                base[k] = v
        merged[d] = base
    if not merged:
        return pd.DataFrame(columns=["date", "shares", "nav", "nav_source",
                                     "shares_source", "fetched_at"])
    return pd.DataFrame([merged[d] for d in sorted(merged)]).reset_index(drop=True)


def _receipt(name: str, provider: str, status: str, *, rows: int = 0,
             data_date: str = "", error: str = "", note: str = "") -> dict:
    return {
        "name": name, "provider": provider, "status": status,
        "rows": int(rows), "data_date": data_date, "error": error,
        "note": note, "updated_at": _now(),
    }


def refresh_pool(pool=None, lookback: int = 120, progress_cb=None,
                 cancel_cb=None) -> dict:
    """刷新池数据并落盘；返回摘要（页面随后 load_cached_overview 重算）。"""
    pool = pool if pool is not None else load_pool()
    entries = [e for e in (pool or []) if e.get("enabled", True)]
    if not entries:
        raise RuntimeError("ETF 池为空或全部停用，请先在「编辑池」里添加")
    codes = [str(e.get("symbol")) for e in entries]
    lake = get_lake()
    n = len(codes)
    total = n + 5
    done = 0
    errors: dict[str, list[str]] = {}
    receipts: dict[str, dict] = {}

    def tick(msg: str) -> None:
        nonlocal done
        done = min(total, done + 1)
        if progress_cb:
            progress_cb(done, total, msg)

    # 1) 日线/成交额（新浪 + 本地前复权；AkShare 解码非线程安全，串行）
    daily_map: dict[str, pd.DataFrame] = {}
    daily_errors: list[str] = []
    for e in entries:
        if cancel_cb and cancel_cb():
            raise EtfFlowCancelled("已取消刷新")
        code = str(e.get("symbol"))
        try:
            df = fetch_etf_daily_adjusted(code)
        except Exception as exc:  # noqa: BLE001
            df = pd.DataFrame()
            daily_errors.append(f"{code}: {type(exc).__name__}: {str(exc)[:80]}")
        if df is not None and not df.empty:
            lake.save_data("etf_daily", code, df)
            meta = getattr(df, "attrs", {}).get("etf_adjust")
            if isinstance(meta, dict):
                try:
                    lake.save_etf_adjust_meta(code, meta)
                except Exception:  # noqa: BLE001
                    pass
            daily_map[code] = df
        else:
            if not any(err.startswith(code) for err in daily_errors):
                daily_errors.append(f"{code}: 空数据")
            old = lake.load_data("etf_daily", code)
            if old is not None and not old.empty:
                daily_map[code] = old
        tick(f"日线 {code}")
    errors["sina_daily"] = daily_errors
    daily_ok = sum(1 for df in daily_map.values() if df is not None and not df.empty)
    receipts["sina_daily"] = _receipt(
        "新浪 ETF 日线", "sina", "ok" if daily_ok == n else ("partial" if daily_ok else "error"),
        rows=daily_ok, data_date=_latest_date(daily_map),
        error="; ".join(daily_errors[:3]), note=f"{daily_ok}/{n} 只")

    # 2) 交易日列表（取日线并集最近 lookback 天）
    all_dates = sorted({_date_str(d) for df in daily_map.values()
                        if df is not None and not df.empty and "date" in df.columns
                        for d in df["date"].tolist()})
    all_dates = [d for d in all_dates if d]
    if not all_dates:
        raise RuntimeError("未获取到任何 ETF 日线数据，无法抓取份额")
    dates = all_dates[-max(2, int(lookback or 120)):]
    start_date, end_date = dates[0], dates[-1]

    # 3) 上交所份额
    sse_codes = [c for c in codes if c[0] in "56"]
    sse_data, sse_err = ({}, [])
    if sse_codes:
        if cancel_cb and cancel_cb():
            raise EtfFlowCancelled("已取消刷新")
        try:
            sse_data, sse_err = fetch_sse_shares(
                dates, sse_codes,
                progress_cb=(lambda i, n, msg: progress_cb(done, total, msg)
                             if progress_cb else None),
                cancel_cb=cancel_cb)
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            sse_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    sse_rows = sum(len(v) for v in sse_data.values())
    errors["sse_share"] = sse_err
    receipts["sse_share"] = _receipt(
        "上交所 ETF 份额", "sse_official",
        "skipped" if not sse_codes else ("ok" if sse_rows and not sse_err else
                                         ("partial" if sse_rows else "error")),
        rows=sse_rows, data_date=max(sse_data) if sse_data else "",
        error="; ".join(sse_err[:3]), note=f"{len(sse_data)} 个交易日")
    tick("上交所份额")

    # 4) 深交所份额（90 天分块）
    szse_codes = [c for c in codes if c not in sse_codes]
    szse_data, szse_err = ({}, [])
    if szse_codes:
        if cancel_cb and cancel_cb():
            raise EtfFlowCancelled("已取消刷新")
        try:
            szse_data, szse_err = fetch_szse_shares(
                start_date, end_date, szse_codes,
                progress_cb=(lambda i, n, msg: progress_cb(done, total, msg)
                             if progress_cb else None),
                cancel_cb=cancel_cb)
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            szse_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    szse_rows = sum(len(v) for v in szse_data.values())
    errors["szse_share"] = szse_err
    receipts["szse_share"] = _receipt(
        "深交所 ETF 份额", "szse_official",
        "skipped" if not szse_codes else ("ok" if szse_rows and not szse_err else
                                         ("partial" if szse_rows else "error")),
        rows=szse_rows, data_date=max(szse_data) if szse_data else "",
        error="; ".join(szse_err[:3]), note=f"{len(szse_data)} 个交易日")
    tick("深交所份额")

    # 5) 历史净值（东财，每页 20 行；并发在 feed 内）
    if cancel_cb and cancel_cb():
        raise EtfFlowCancelled("已取消刷新")
    nav_data, nav_err = ({}, [])
    try:
        nav_data, nav_err = fetch_etf_nav(
            codes, start_date, end_date,
            progress_cb=(lambda i, n, msg: progress_cb(done, total, msg)
                         if progress_cb else None),
            cancel_cb=cancel_cb)
    except EtfFlowCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        nav_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    errors["eastmoney_nav"] = nav_err
    nav_ok = len(nav_data)
    receipts["eastmoney_nav"] = _receipt(
        "东财历史净值", "eastmoney_fund",
        "ok" if nav_ok == n and not nav_err else ("partial" if nav_ok else "error"),
        rows=sum(len(v) for v in nav_data.values()), data_date=end_date,
        error="; ".join(nav_err[:3]), note=f"{nav_ok}/{n} 只")
    tick("历史净值")

    # 6) 最新行情快照（腾讯：外盘/内盘可选确认项）
    if cancel_cb and cancel_cb():
        raise EtfFlowCancelled("已取消刷新")
    quotes: dict[str, dict] = {}
    quote_err = ""
    try:
        quotes = fetch_tencent_quotes(codes)
    except Exception as exc:  # noqa: BLE001
        quote_err = f"{type(exc).__name__}: {str(exc)[:80]}"
    errors["tencent_quote"] = [quote_err] if quote_err else []
    if quotes:
        save_quotes({"updated_at": _now(), "quotes": quotes})
        try:
            append_quotes_history(quotes, updated_at=_now())
        except Exception as exc:  # noqa: BLE001
            errors["tencent_quote"].append(f"快照归档失败: {type(exc).__name__}: {str(exc)[:80]}")
    receipts["tencent_quote"] = _receipt(
        "腾讯行情快照（外盘/内盘）", "tencent",
        "ok" if quotes and not quote_err else ("partial" if quotes else "error"),
        rows=len(quotes),
        data_date=max((q.get("trade_date") or "") for q in quotes.values()) if quotes else "",
        error=quote_err,
        note="仅最新交易日；明线盘面（外盘−内盘/量价），按日归档本地历史；可选确认项")
    tick("最新行情")

    # 6.5) 东财历史资金流（明线代理：近约 120 交易日；优先本地归档后逐步积累外盘−内盘）
    if cancel_cb and cancel_cb():
        raise EtfFlowCancelled("已取消刷新")
    flow_data, flow_err = ({}, [])
    try:
        flow_data, flow_err = fetch_eastmoney_fflow(
            codes, cancel_cb=cancel_cb,
            progress_cb=(lambda i, n, msg: progress_cb(done, total, msg)
                         if progress_cb else None))
    except EtfFlowCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        flow_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    flow_rows = sum(len(v) for v in flow_data.values())
    flow_merged = 0
    if flow_data:
        try:
            _ok, flow_merged = merge_moneyflow_history(flow_data, fetched_at=_now())
        except Exception as exc:  # noqa: BLE001
            flow_err.append(f"落盘失败: {type(exc).__name__}: {str(exc)[:80]}")
    flow_dates = [d for rows in flow_data.values() for d in rows]
    errors["eastmoney_fflow"] = list(flow_err or [])
    receipts["eastmoney_fflow"] = _receipt(
        "东财历史资金流（明线代理）", "eastmoney_fflow",
        "ok" if flow_data and not flow_err else ("partial" if flow_data else "error"),
        rows=flow_rows, data_date=max(flow_dates) if flow_dates else "",
        error="; ".join(flow_err[:3]),
        note=f"{len(flow_data)}/{n} 只 · 近约 120 交易日 · 主力=超大单+大单（订单拆分口径，非外盘−内盘）")
    tick("历史资金流")

    # 7) 合并份额 + 净值并落盘（每只一个 parquet）
    fetched_at = _now()
    share_ok = 0
    for e in entries:
        code = str(e.get("symbol"))
        src = "sse" if code in sse_codes else "szse"
        share_days = sse_data if src == "sse" else szse_data
        navs = nav_data.get(code, {})
        rows = []
        for d in dates:
            sh = (share_days.get(d) or {}).get(code)
            if sh is None:
                continue
            nav = navs.get(d)
            rows.append({
                "date": d,
                "shares": float(sh),
                "nav": float(nav) if nav is not None else None,
                "nav_source": "eastmoney" if nav is not None else "",
                "shares_source": src,
                "fetched_at": fetched_at,
            })
        if rows:
            existing = lake.load_data("etf_share_daily", code)
            df = _merge_share_rows(existing, rows)
            if lake.save_data("etf_share_daily", code, df):
                share_ok += 1

    receipts["pool"] = {
        "name": "ETF 池", "provider": "local",
        "status": "ok" if share_ok == n else ("partial" if share_ok else "error"),
        "rows": share_ok, "data_date": end_date, "error": "",
        "note": f"{share_ok}/{n} 只已落盘；回看 {len(dates)} 个交易日",
        "updated_at": fetched_at,
    }
    receipts["updated_at"] = fetched_at
    save_source_receipts(receipts)
    return {
        "codes": n, "daily_ok": daily_ok, "share_ok": share_ok,
        "nav_ok": nav_ok, "quotes": len(quotes), "dates": len(dates),
        "moneyflow_ok": len(flow_data), "moneyflow_merged": flow_merged,
        "start_date": start_date, "end_date": end_date,
        "errors": errors,
    }


def backfill_history(pool=None, target_date: str = "", lookback: int = 45,
                     progress_cb=None, cancel_cb=None) -> dict:
    """按需回补历史（C）：为所选日期及之前约 lookback 个交易日补份额/净值。

    - 日线已覆盖时直接使用；缺失则补抓（新浪全历史）。
    - 份额：沪市按交易日、深市 90 天分块；净值：东财分页并发。
    - 合并进 `etf_share_daily`（保留已有更早历史，不覆盖旧日期）。
    """
    def _tick(step: int, msg: str) -> None:
        if progress_cb:
            progress_cb(int(step), 5, str(msg))

    def _check() -> None:
        if cancel_cb and cancel_cb():
            raise EtfFlowCancelled("已取消历史回补")

    pool = pool if pool is not None else load_pool()
    entries = [e for e in (pool or []) if e.get("enabled", True)]
    if not entries:
        raise RuntimeError("ETF 池为空或全部停用，请先编辑池")
    requested = _date_str(target_date)
    if not requested or len(requested) != 10:
        raise ValueError("日期格式应为 YYYY-MM-DD")
    codes = [str(e.get("symbol")) for e in entries]
    lake = get_lake()
    errors: dict[str, list[str]] = {
        "sina_daily": [], "sse_share": [], "szse_share": [], "eastmoney_nav": [],
        "eastmoney_fflow": [],
    }

    # 1) 日线覆盖检查/补齐（通常刷新时已抓全历史，无需再抓）
    _check()
    _tick(1, "检查历史日线")
    daily_map = {code: lake.load_data("etf_daily", code) for code in codes}

    def _union_dates() -> list[str]:
        return sorted({d for df in daily_map.values() for d in _df_dates(df)
                       if d <= requested})

    if not _union_dates():
        for e in entries:
            _check()
            code = str(e.get("symbol"))
            try:
                df = fetch_etf_daily_adjusted(code)
                if df is not None and not df.empty:
                    lake.save_data("etf_daily", code, df)
                    meta = getattr(df, "attrs", {}).get("etf_adjust")
                    if isinstance(meta, dict):
                        try:
                            lake.save_etf_adjust_meta(code, meta)
                        except Exception:  # noqa: BLE001
                            pass
                    daily_map[code] = df
                else:
                    errors["sina_daily"].append(f"{code}: 空数据")
            except Exception as exc:  # noqa: BLE001
                errors["sina_daily"].append(f"{code}: {type(exc).__name__}: {str(exc)[:80]}")
            _tick(1, f"补日线 {code}")
        if not _union_dates():
            raise RuntimeError("所选日期及之前无日线数据，无法回补")

    target = _union_dates()[-1]
    # 个别标的缺目标日/前一日日线时补抓
    for e in entries:
        _check()
        code = str(e.get("symbol"))
        ds = [d for d in _df_dates(daily_map.get(code)) if d <= target]
        if target in ds and len(ds) >= 2:
            continue
        try:
            df = fetch_etf_daily_adjusted(code)
            if df is not None and not df.empty:
                lake.save_data("etf_daily", code, df)
                daily_map[code] = df
        except Exception as exc:  # noqa: BLE001
            errors["sina_daily"].append(f"{code}: {type(exc).__name__}: {str(exc)[:80]}")
    all_dates = sorted({d for df in daily_map.values() for d in _df_dates(df)
                        if d <= target})
    window_dates = all_dates[-max(2, int(lookback or 45)):]
    start_date, end_date = window_dates[0], window_dates[-1]

    # 2) 交易所份额
    _check()
    _tick(2, "抓取历史份额")
    sse_codes = [c for c in codes if c[0] in "56"]
    szse_codes = [c for c in codes if c not in sse_codes]
    sse_data, sse_err = ({}, [])
    if sse_codes:
        try:
            sse_data, sse_err = fetch_sse_shares(
                window_dates, sse_codes,
                progress_cb=lambda i, n, msg: _tick(2, msg),
                cancel_cb=cancel_cb)
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            sse_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    errors["sse_share"] = list(sse_err or [])
    szse_data, szse_err = ({}, [])
    if szse_codes:
        try:
            szse_data, szse_err = fetch_szse_shares(
                start_date, end_date, szse_codes,
                progress_cb=lambda i, n, msg: _tick(2, msg),
                cancel_cb=cancel_cb)
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            szse_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    errors["szse_share"] = list(szse_err or [])

    # 3) 历史净值
    _check()
    _tick(3, "抓取历史净值")
    nav_data, nav_err = ({}, [])
    try:
        nav_data, nav_err = fetch_etf_nav(
            codes, start_date, end_date,
            progress_cb=lambda i, n, msg: _tick(3, msg),
            cancel_cb=cancel_cb)
    except EtfFlowCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        nav_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    errors["eastmoney_nav"] = list(nav_err or [])

    # 3.5) 东财历史资金流（明线代理；仅覆盖近约 120 交易日，合并进本地归档）
    _check()
    _tick(4, "抓取历史资金流")
    flow_data, flow_err = ({}, [])
    try:
        flow_data, flow_err = fetch_eastmoney_fflow(
            codes, cancel_cb=cancel_cb,
            progress_cb=(lambda i, n, msg: _tick(4, msg)))
    except EtfFlowCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        flow_err = [f"{type(exc).__name__}: {str(exc)[:80]}"]
    errors["eastmoney_fflow"] = list(flow_err or [])
    flow_merged = 0
    if flow_data:
        try:
            _ok, flow_merged = merge_moneyflow_history(flow_data, fetched_at=_now())
        except Exception as exc:  # noqa: BLE001
            errors["eastmoney_fflow"].append(
                f"落盘失败: {type(exc).__name__}: {str(exc)[:80]}")

    # 4) 合并落盘（保留已有更早历史）
    _check()
    _tick(5, "合并历史数据")
    fetched_at = _now()
    share_ok = 0
    for e in entries:
        code = str(e.get("symbol"))
        src = "sse" if code in sse_codes else "szse"
        share_days = sse_data if src == "sse" else szse_data
        navs = nav_data.get(code, {})
        rows = []
        for d in window_dates:
            sh = (share_days.get(d) or {}).get(code)
            if sh is None:
                continue
            nav = navs.get(d)
            rows.append({
                "date": d,
                "shares": float(sh),
                "nav": float(nav) if nav is not None else None,
                "nav_source": "eastmoney" if nav is not None else "",
                "shares_source": src,
                "fetched_at": fetched_at,
            })
        if rows:
            existing = lake.load_data("etf_share_daily", code)
            df = _merge_share_rows(existing, rows)
            if lake.save_data("etf_share_daily", code, df):
                share_ok += 1
    return {
        "ok": bool(share_ok),
        "requested_date": requested,
        "target_date": target,
        "start_date": start_date,
        "end_date": end_date,
        "dates": len(window_dates),
        "codes": len(codes),
        "share_ok": share_ok,
        "nav_ok": len(nav_data),
        "moneyflow_ok": len(flow_data), "moneyflow_merged": flow_merged,
        "errors": errors,
    }


def _num_pos(v) -> bool:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return False
    return x == x and x > 0


def _split_date_chunks(start_date: str, end_date: str, span_days: int = 90):
    """按自然日把区间切成 <=span_days 的块；返回 [(a, b), ...]。"""
    try:
        cur = datetime.strptime(_date_str(start_date), "%Y-%m-%d").date()
        last = datetime.strptime(_date_str(end_date), "%Y-%m-%d").date()
    except ValueError:
        return []
    out = []
    while cur <= last:
        ce = min(last, cur + timedelta(days=max(1, int(span_days)) - 1))
        out.append((cur.strftime("%Y-%m-%d"), ce.strftime("%Y-%m-%d")))
        cur = ce + timedelta(days=1)
    return out


def backfill_range(pool=None, start_date: str = "", end_date: str = "",
                   include_nav: bool = True, progress_cb=None,
                   cancel_cb=None) -> dict:
    """批量回补历史份额/净值（按当时已上市成分；分块提交、断点续传、可取消）。

    - 跳过已覆盖的日期/分块；每批（上交所约20个交易日 / 深交所90天块 / 净值180天块）
      合并落盘后才继续 ⇒ 取消/失败不会丢掉已完成的块，再次调用从缺口续传；
    - 日线仅在标的完全缺区间日线时才补抓；
    - 净值可选；缺失不阻塞份额入库，概览自动走 close_fallback 并标注；
    - 回执写入 `etf_flow_sources.json` 的 `backfill` 项。
    """
    started_at = datetime.now()

    def _check() -> None:
        if callable(cancel_cb) and cancel_cb():
            raise EtfFlowCancelled("已取消批量回补")

    def _emit(done: int, total: int, msg: str) -> None:
        if callable(progress_cb):
            progress_cb(int(done), max(1, int(total)), str(msg))

    pool = pool if pool is not None else load_pool()
    entries = [e for e in (pool or []) if isinstance(e, dict) and e.get("enabled", True)]
    if not entries:
        raise RuntimeError("ETF 池为空或全部停用，请先编辑池")
    codes = [str(e.get("symbol")) for e in entries]
    lake = get_lake()
    daily_map = {c: lake.load_data("etf_daily", c) for c in codes}
    share_map = {c: lake.load_data("etf_share_daily", c) for c in codes}
    daily_dates_map = {c: set(_df_dates(daily_map.get(c))) for c in codes}
    share_dates_map = {c: set(_df_dates(share_map.get(c))) for c in codes}
    all_daily = sorted({d for ds in daily_dates_map.values() for d in ds})
    if not all_daily:
        raise RuntimeError("尚无 ETF 日线数据，无法批量回补；请先刷新数据")
    req_start = _date_str(start_date) or HISTORY_EARLIEST_DATE
    if len(req_start) != 10:
        raise ValueError("开始日期格式应为 YYYY-MM-DD")
    start = max(req_start, HISTORY_EARLIEST_DATE)
    req_end = _date_str(end_date) or all_daily[-1]
    end = min(req_end, all_daily[-1])
    if end < start:
        raise ValueError("结束日期早于开始日期")

    cov_before = _coverage_summary(pool, daily_map, share_map)
    errors: dict[str, list[str]] = {"daily": [], "sse": [], "szse": [], "nav": []}
    daily_fetched: list[str] = []
    share_rows_added = 0
    nav_rows_added = 0
    nav_codes_ok: set[str] = set()

    # 1) 日线：仅对所选区间完全没有日线的标的补抓（通常本地已覆盖）
    missing_daily = [c for c in codes
                     if not any(start <= d <= end for d in daily_dates_map.get(c, ()))]
    for idx, code in enumerate(missing_daily):
        _check()
        try:
            df = fetch_etf_daily_adjusted(code)
            if df is not None and not df.empty:
                lake.save_data("etf_daily", code, df)
                meta = getattr(df, "attrs", {}).get("etf_adjust")
                if isinstance(meta, dict):
                    try:
                        lake.save_etf_adjust_meta(code, meta)
                    except Exception:  # noqa: BLE001
                        pass
                daily_map[code] = df
                daily_dates_map[code] = set(_df_dates(df))
                daily_fetched.append(code)
            else:
                errors["daily"].append(f"{code}: 空数据")
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            errors["daily"].append(f"{code}: {type(exc).__name__}: {str(exc)[:80]}")
        _emit(idx + 1, max(1, len(missing_daily)), f"日线 {code}")

    all_daily = sorted({d for ds in daily_dates_map.values() for d in ds})
    end = min(req_end, all_daily[-1]) if all_daily else end
    if end < start:
        raise ValueError("所选区间内无日线数据")
    trading_dates = [d for d in all_daily if start <= d <= end]
    if not trading_dates:
        raise RuntimeError("所选区间内无交易日数据")

    sse_codes = [c for c in codes if c[0] in "56"]
    szse_codes = [c for c in codes if c not in sse_codes]

    def _merge_rows(code: str, rows: list[dict]) -> bool:
        if not rows:
            return False
        existing = share_map.get(code)
        if existing is None:
            existing = lake.load_data("etf_share_daily", code)
        df = _merge_share_rows(existing, rows)
        if not lake.save_data("etf_share_daily", code, df):
            return False
        share_map[code] = df
        share_dates_map[code] = set(_df_dates(df))
        return True

    # 2) 计算缺口：上交所逐交易日；深交所 90 天块（只统计当时已上市成分）
    needed_sse: list[str] = []
    for d in trading_dates:
        listed = [c for c in sse_codes if d in daily_dates_map.get(c, ())]
        if listed and any(d not in share_dates_map.get(c, ()) for c in listed):
            needed_sse.append(d)

    needed_szse: list[tuple[str, str, list[str]]] = []
    for a, b in _split_date_chunks(start, end, 90):
        chunk_dates = [d for d in trading_dates if a <= d <= b]
        if not chunk_dates:
            continue
        need = False
        for d in chunk_dates:
            listed = [c for c in szse_codes if d in daily_dates_map.get(c, ())]
            if listed and any(d not in share_dates_map.get(c, ()) for c in listed):
                need = True
                break
        if need:
            needed_szse.append((a, b, chunk_dates))

    nav_chunks_all = _split_date_chunks(start, end, 180) if include_nav else []
    total_units = len(needed_sse) + len(needed_szse) + len(nav_chunks_all)
    done_units = 0
    sse_ok_dates = 0
    szse_ok_chunks = 0
    nav_work_chunks = 0

    # 3) 上交所份额：按约 20 个交易日提交一批
    batch_size = 20
    for bi in range(0, len(needed_sse), batch_size):
        _check()
        batch = needed_sse[bi:bi + batch_size]
        base_done = done_units

        def _sse_prog(i, _n, msg, _base=base_done):
            _emit(min(total_units, _base + int(i)), total_units, msg)

        try:
            sse_data, sse_err = fetch_sse_shares(
                batch, sse_codes, progress_cb=_sse_prog, cancel_cb=cancel_cb)
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            sse_data, sse_err = {}, [f"{type(exc).__name__}: {str(exc)[:80]}"]
        errors["sse"].extend(list(sse_err or []))
        fetched_at = _now()
        for code in sse_codes:
            rows = []
            for d in batch:
                sh = (sse_data.get(d) or {}).get(code)
                if sh is not None:
                    rows.append({
                        "date": d, "shares": float(sh), "nav": None, "nav_source": "",
                        "shares_source": "sse", "fetched_at": fetched_at,
                    })
            if rows and _merge_rows(code, rows):
                share_rows_added += len(rows)
        got = sum(1 for d in batch if sse_data.get(d))
        sse_ok_dates += got
        done_units = min(total_units, done_units + len(batch))
        _emit(done_units, total_units,
              f"上交所份额 {min(bi + batch_size, len(needed_sse))}/{len(needed_sse)}")

    # 4) 深交所份额：按 90 天块抓取并合并
    for a, b, chunk_dates in needed_szse:
        _check()

        def _szse_prog(_i, _n, msg):
            _emit(min(total_units, done_units), total_units, msg)

        try:
            szse_data, szse_err = fetch_szse_shares(
                a, b, szse_codes, progress_cb=_szse_prog, cancel_cb=cancel_cb)
        except EtfFlowCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            szse_data, szse_err = {}, [f"{type(exc).__name__}: {str(exc)[:80]}"]
        errors["szse"].extend(list(szse_err or []))
        fetched_at = _now()
        for code in szse_codes:
            rows = []
            for d in chunk_dates:
                sh = (szse_data.get(d) or {}).get(code)
                if sh is not None:
                    rows.append({
                        "date": d, "shares": float(sh), "nav": None, "nav_source": "",
                        "shares_source": "szse", "fetched_at": fetched_at,
                    })
            if rows and _merge_rows(code, rows):
                share_rows_added += len(rows)
        if any(szse_data.get(d) for d in chunk_dates):
            szse_ok_chunks += 1
        done_units = min(total_units, done_units + 1)
        _emit(done_units, total_units, f"深交所份额 {a}~{b}")

    # 5) 历史净值：按 180 天块；仅抓有份额但缺净值的标的
    if include_nav:
        for a, b in nav_chunks_all:
            _check()
            chunk_dates = [d for d in trading_dates if a <= d <= b]
            if not chunk_dates:
                done_units = min(total_units, done_units + 1)
                continue
            codes_need: list[str] = []
            for code in codes:
                sd = share_dates_map.get(code, set())
                share_have = [d for d in chunk_dates if d in sd]
                if not share_have:
                    continue
                df = share_map.get(code)
                nav_ok: set[str] = set()
                if df is not None and not getattr(df, "empty", True) and "nav" in df.columns:
                    want = set(share_have)
                    for rec in df.to_dict("records"):
                        d = _date_str(rec.get("date"))
                        if d in want and _num_pos(rec.get("nav")):
                            nav_ok.add(d)
                if any(d not in nav_ok for d in share_have):
                    codes_need.append(code)
            if not codes_need:
                done_units = min(total_units, done_units + 1)
                _emit(done_units, total_units, f"历史净值 {a}~{b}（已覆盖）")
                continue
            nav_work_chunks += 1

            def _nav_prog(_i, _n, msg):
                _emit(min(total_units, done_units), total_units, msg)

            try:
                nav_data, nav_err = fetch_etf_nav(
                    codes_need, a, b, progress_cb=_nav_prog, cancel_cb=cancel_cb)
            except EtfFlowCancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                nav_data, nav_err = {}, [f"{type(exc).__name__}: {str(exc)[:80]}"]
            errors["nav"].extend(list(nav_err or []))
            fetched_at = _now()
            for code in codes_need:
                navs = nav_data.get(code) or {}
                rows = []
                for d in chunk_dates:
                    if d not in share_dates_map.get(code, set()):
                        continue
                    nv = navs.get(d)
                    try:
                        fv = float(nv) if nv is not None else None
                    except (TypeError, ValueError):
                        fv = None
                    if fv is not None and fv > 0:
                        rows.append({
                            "date": d, "nav": fv, "nav_source": "eastmoney",
                            "fetched_at": fetched_at,
                        })
                if rows and _merge_rows(code, rows):
                    nav_rows_added += len(rows)
                    nav_codes_ok.add(code)
            done_units = min(total_units, done_units + 1)
            _emit(done_units, total_units, f"历史净值 {a}~{b}")

    _emit(total_units, total_units, "合并历史数据")
    cov_after = _coverage_summary(pool, daily_map, share_map)
    elapsed = round((datetime.now() - started_at).total_seconds(), 1)
    has_errors = any(errors.get(k) for k in errors)
    nothing_to_do = not (needed_sse or needed_szse or nav_work_chunks or missing_daily)
    receipt_status = "ok" if not has_errors else (
        "partial" if (share_rows_added or nav_rows_added or nothing_to_do) else "error")
    try:
        receipts = load_source_receipts()
        receipts["backfill"] = {
            "name": "批量历史回补",
            "provider": "sse_official / szse_official / eastmoney_fund",
            "status": receipt_status,
            "rows": int(share_rows_added + nav_rows_added),
            "data_date": end,
            "error": "; ".join(f"{k}: {len(v)}" for k, v in errors.items() if v)[:200],
            "note": (f"{start}~{end} · 交易日 {len(trading_dates)} · "
                     f"上交所 {sse_ok_dates}/{len(needed_sse)} 日 · "
                     f"深交所 {szse_ok_chunks}/{len(needed_szse)} 块 · "
                     f"净值 {len(nav_codes_ok)} 只 · "
                     f"可回看 {cov_before.get('available_count', 0)}→"
                     f"{cov_after.get('available_count', 0)} 日"),
            "updated_at": _now(),
            "range": [start, end],
        }
        save_source_receipts(receipts)
    except Exception:  # noqa: BLE001 —— 回执失败不影响已落盘数据
        logger.exception("写入批量回补回执失败")

    return {
        "ok": True,
        "nothing_to_do": bool(nothing_to_do),
        "start_date": start,
        "end_date": end,
        "trading_dates": len(trading_dates),
        "daily_fetched": daily_fetched,
        "sse_dates": len(needed_sse),
        "sse_ok": sse_ok_dates,
        "szse_chunks": len(needed_szse),
        "szse_ok": szse_ok_chunks,
        "nav_chunks": len(nav_chunks_all) if include_nav else 0,
        "nav_codes_ok": len(nav_codes_ok),
        "share_rows_added": share_rows_added,
        "nav_rows_added": nav_rows_added,
        "errors": {k: list(v) for k, v in errors.items() if v},
        "coverage_before": cov_before,
        "coverage_after": cov_after,
        "elapsed_s": elapsed,
    }


def _latest_date(daily_map: dict[str, pd.DataFrame]) -> str:
    vals = []
    for df in daily_map.values():
        if df is not None and not df.empty and "date" in df.columns:
            vals.extend(_date_str(x) for x in df["date"].tolist() if str(x))
    return max(vals) if vals else ""
