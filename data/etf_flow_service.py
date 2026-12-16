"""宽基 ETF 份额专题 · 刷新编排与缓存读取（★2.30 / ETF-FLOW-TOPIC P1）。

- `load_cached_overview()`：只读本地数据湖/配置，不联网（页面首屏/测试用）。
- `refresh_pool()`：后台 worker 调用；抓日线/份额/净值/行情 → 落盘 → 写来源回执。
"""
from __future__ import annotations

import logging
import os
from datetime import datetime

import pandas as pd

from config import settings
from core.etf_flow_metrics import (available_overview_dates, compute_overview)
from core.etf_flow_state import EtfFlowFilterState
from data.etf_flow_feed import (EtfFlowCancelled, fetch_etf_daily_adjusted,
                                fetch_etf_nav, fetch_sse_shares,
                                fetch_szse_shares, fetch_tencent_quotes)
from data.etf_flow_store import (load_pool, load_quotes, load_source_receipts,
                                 save_quotes, save_source_receipts)
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = ["load_cached_overview", "available_history_dates", "refresh_pool",
           "backfill_history", "load_pool_overview_and_meta"]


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
        daily_map[code] = lake.load_data("etf_daily", code)
        share_map[code] = lake.load_data("etf_share_daily", code)
    return pool, daily_map, share_map


def load_cached_overview(pool=None, state: EtfFlowFilterState | None = None,
                         as_of_date: str | None = None) -> dict:
    """读本地缓存计算概览；无数据时返回 ok=False（不抛异常）。

    as_of_date 传入时按历史回看口径计算（只用截至该日的数据；非可用日只向前回退）。
    """
    pool, daily_map, share_map = _load_inputs(pool)
    quotes = load_quotes()
    version = state.signal_version if state is not None else "signal_v3"
    return compute_overview(pool, daily_map, share_map, quotes,
                            rule_version=version, as_of_date=as_of_date)


def available_history_dates(pool=None, state: EtfFlowFilterState | None = None) -> list[str]:
    """返回本地缓存中可回看的历史交易日（升序，按核心池覆盖率）。"""
    pool, daily_map, share_map = _load_inputs(pool)
    return available_overview_dates(pool, daily_map, share_map)


def load_pool_overview_and_meta(pool=None, state: EtfFlowFilterState | None = None,
                                as_of_date: str | None = None) -> dict:
    """页面用：概览 + 当前池 + 来源回执 + 可回看历史交易日。"""
    pool, daily_map, share_map = _load_inputs(pool)
    quotes = load_quotes()
    version = state.signal_version if state is not None else "signal_v3"
    overview = compute_overview(pool, daily_map, share_map, quotes,
                                rule_version=version, as_of_date=as_of_date)
    history_dates = available_overview_dates(pool, daily_map, share_map)
    trading_dates = sorted({d for df in daily_map.values() for d in _df_dates(df)})
    return {
        "pool": pool,
        "overview": overview,
        "receipts": load_source_receipts(),
        "quotes_meta": {"updated_at": str((quotes or {}).get("updated_at") or "")},
        "history_dates": history_dates,
        "trading_dates": trading_dates,
        "calendar_dates": _local_calendar_dates(),
    }


def _df_dates(df) -> list[str]:
    if df is None or getattr(df, "empty", True) or "date" not in getattr(df, "columns", []):
        return []
    return sorted({_date_str(x) for x in df["date"].tolist() if _date_str(x)})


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
    total = n + 4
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
    receipts["tencent_quote"] = _receipt(
        "腾讯行情快照（外盘/内盘）", "tencent",
        "ok" if quotes and not quote_err else ("partial" if quotes else "error"),
        rows=len(quotes),
        data_date=max((q.get("trade_date") or "") for q in quotes.values()) if quotes else "",
        error=quote_err, note="仅最新交易日；可选确认项")
    tick("最新行情")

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
            progress_cb(int(step), 4, str(msg))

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

    # 4) 合并落盘（保留已有更早历史）
    _check()
    _tick(4, "合并历史数据")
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
        "errors": errors,
    }


def _latest_date(daily_map: dict[str, pd.DataFrame]) -> str:
    vals = []
    for df in daily_map.values():
        if df is not None and not df.empty and "date" in df.columns:
            vals.extend(_date_str(x) for x in df["date"].tolist() if str(x))
    return max(vals) if vals else ""
