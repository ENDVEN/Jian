"""救市监测数据服务（P0/P1；只读本地缓存 + 显式刷新走 margin_feed）。

职责：
  · `load_rescue_page_data()`：读取本地两融账户统计 + 当前宽基池（动态）；
    生成汇总、自动压力区段（含后 20 日全池净流入/成交额放大，随池自动重算）、
    中证全指基准、可选本地公开事件注记；不联网；
  · `refresh_rescue_data()`：显式增量刷新两融账户统计（只影响救市页），失败保留旧缓存；
  · 缓存 key 包含两融文件 mtime + 池签名 + 池内 ETF 日线/份额文件 mtime +
    as-of/规则版本 + 本地注记文件 mtime：池成员/数据/注记变化均自动失效重算；
  · 自动压力区段只读派生；用户公开事件注记独立存于 `data/rescue_notes_store.py`，
    两者不互相覆盖，缺失/损坏均安全降级。
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
import os

import pandas as pd

from config import settings
from core.etf_cost_metrics import pool_daily_flow, prepare_etf_flow_frame
from core.rescue_metrics import (RESCUE_RULES, RESCUE_RULES_VERSION,
                                 detect_pressure_episodes, enrich_rescue_events,
                                 summarize_margin_series)
from data.etf_flow_store import load_pool
from data.index_valuation_history import load_history as load_index_history
from data.margin_feed import (MARGIN_SOURCE_INFO, load_margin_cache,
                              refresh_margin_cache)
from data.rescue_notes_store import notes_mtime, load_notes_safe

logger = logging.getLogger(__name__)

__all__ = [
    "CURATED_RESCUE_EVENTS", "load_rescue_page_data", "refresh_rescue_data",
    "invalidate_rescue_cache", "pool_flow_series", "enrich_episode_windows",
    "pool_signature", "rescue_pool_signature",
    "BENCHMARK_NAME", "BENCHMARK_CODE",
]

BENCHMARK_NAME = "中证全指"
BENCHMARK_CODE = "000985.CSI"

# 可选参考注记（来自用户截图/公开公告梳理；不要求长期人工维护完整事件表；
# 正式页面主表为自动识别的数据驱动压力区段；用户本地注记见 rescue_notes_store）。
CURATED_RESCUE_EVENTS: list[dict] = [
    {"date": "2023-10-23", "kind": "announcement", "manual": True,
     "label": "汇金首次公告买入ETF", "source": "公开公告/截图整理"},
    {"date": "2025-04-07", "kind": "announcement", "manual": True,
     "label": "“对等关税”冲击，汇金公告买入ETF", "source": "公开公告/截图整理"},
    {"date": "2026-10-30", "kind": "inferred", "manual": True,
     "label": "随后几个交易日宽基ETF成交量持续放大，疑似加大救市力度",
     "source": "用户截图参考（已按数据校准到 2026-10-30）"},
    {"date": "2026-11-20", "kind": "inferred", "manual": True,
     "label": "汇金当天出手（公众隔日才可看到数据）", "source": "用户截图参考"},
    {"date": "2026-11-23", "kind": "observation", "manual": True,
     "label": "参考观察值（截图时点：仍处下降趋势，日益逼近出手线）",
     "source": "用户截图参考"},
]

_CACHE: dict = {"key": None, "data": None}
_WINDOW_DAYS = 20


def invalidate_rescue_cache() -> None:
    _CACHE["key"] = None
    _CACHE["data"] = None


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    return x


def _mtime(path: str) -> float:
    try:
        return float(os.path.getmtime(path))
    except OSError:
        return 0.0


def _margin_mtime(lake) -> float:
    try:
        return float(lake.file_mtime("margin_daily", "A_SHARE"))
    except Exception:  # noqa: BLE001
        return 0.0


def _enabled_pool(pool) -> list[dict]:
    return [e for e in (pool or [])
            if isinstance(e, dict) and e.get("enabled", True)
            and str(e.get("symbol") or "").strip()]


def rescue_pool_signature(pool=None) -> str:
    """当前池内容签名（包含停用项，池任意变更都会改变）；用于缓存失效与测试。"""
    entries = load_pool() if pool is None else pool
    parts: list[str] = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        parts.append("|".join([
            str(e.get("symbol") or "").strip(),
            str(e.get("name") or ""),
            str(e.get("index") or ""),
            str(e.get("group") or ""),
            "1" if e.get("enabled", True) else "0",
        ]))
    raw = "\n".join(sorted(parts))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


# 兼容旧命名
pool_signature = rescue_pool_signature


def _data_signature(lake, enabled, pool) -> tuple:
    zones = getattr(lake, "zones", {}) or {}
    share_dir = str(zones.get("etf_share_daily") or "")
    daily_dir = str(zones.get("etf_daily") or "")
    pool_file = os.path.join(settings.USER_DATA_DIR, "etf_flow_pool.json")
    sig: list = [_mtime(pool_file)]
    for e in sorted(enabled, key=lambda x: str(x.get("symbol") or "")):
        code = str(e.get("symbol") or "").strip()
        if not code:
            continue
        sig.append((code,
                    _mtime(os.path.join(share_dir, f"{code}.parquet")),
                    _mtime(os.path.join(daily_dir, f"{code}.parquet"))))
    return tuple(sig)


def pool_flow_series(pool=None, as_of: str = "", lake=None) -> dict:
    """读取当前启用池的 ETF 份额/行情，返回日度全池净流入与成交额（亿元）。

    返回 `{net_by_date, amount_by_date, codes, count, net_start, net_end,
    amount_start, amount_end, with_data}`；缺失成员跳过、不填 0；空池安全返回空。
    """
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    entries = load_pool() if pool is None else list(pool)
    enabled = _enabled_pool(entries)
    as_of = str(as_of or "")[:10]
    amount_by_date: dict[str, float] = {}
    frames = []
    with_data: list[str] = []
    for e in enabled:
        code = str(e.get("symbol") or "").strip()
        if not code:
            continue
        dl = lake.load_data("etf_daily", code)
        sh = lake.load_data("etf_share_daily", code)
        if dl is not None and len(dl) and "amount" in dl.columns:
            dd = dl[["date", "amount"]].copy()
            dd["date"] = dd["date"].astype(str).str.slice(0, 10)
            dd["amount"] = pd.to_numeric(dd["amount"], errors="coerce")
            if as_of:
                dd = dd.loc[dd["date"] <= as_of]
            dd = dd.dropna(subset=["amount"])
            for r in dd.itertuples(index=False):
                d = str(r.date)[:10]
                if d:
                    amount_by_date[d] = amount_by_date.get(d, 0.0) + float(r.amount) / 1e8
        if sh is None or dl is None or len(sh) == 0 or len(dl) == 0:
            continue
        sh = sh.copy()
        dl = dl.copy()
        if "date" not in sh.columns or "date" not in dl.columns:
            continue
        sh["date"] = sh["date"].astype(str).str.slice(0, 10)
        dl["date"] = dl["date"].astype(str).str.slice(0, 10)
        keep = ["date"] + [c for c in ("close", "amount", "volume") if c in dl.columns]
        merged = sh.merge(dl[keep], on="date", how="left")
        merged["code"] = code
        merged["index"] = str(e.get("index") or "")
        merged["name"] = str(e.get("name") or code)
        if as_of:
            merged = merged.loc[merged["date"] <= as_of]
        try:
            f = prepare_etf_flow_frame(merged)
        except Exception as exc:  # noqa: BLE001
            logger.debug("救市池 %s 份额规整失败：%s", code, exc)
            f = pd.DataFrame()
        if len(f):
            frames.append(f)
            with_data.append(code)
        else:
            # 只有行情没有份额：不制造假净流入，但成交额已计入
            logger.debug("救市池 %s 缺少可用份额/净值，跳过净流入", code)
    net_by_date: dict[str, float] = {}
    if frames:
        etf_df = pd.concat(frames, ignore_index=True)
        daily = pool_daily_flow(etf_df)
        if daily is not None and len(daily):
            for r in daily[["date", "net_sub_yi"]].itertuples(index=False):
                d = str(r.date)[:10]
                v = _num(r.net_sub_yi)
                if d and v is not None:
                    net_by_date[d] = float(v)
    net_dates = sorted(net_by_date)
    amount_dates = sorted(amount_by_date)
    return {
        "net_by_date": net_by_date,
        "amount_by_date": amount_by_date,
        "codes": [str(e.get("symbol") or "").strip() for e in enabled],
        "count": len(enabled),
        "with_data": sorted(with_data),
        "net_start": net_dates[0] if net_dates else "",
        "net_end": net_dates[-1] if net_dates else "",
        "amount_start": amount_dates[0] if amount_dates else "",
        "amount_end": amount_dates[-1] if amount_dates else "",
    }


def enrich_episode_windows(episodes, net_by_date: dict, amount_by_date: dict,
                           window_days: int = _WINDOW_DAYS) -> list[dict]:
    """给自动压力区段附上后 20 交易日全池净流入、前/后 20 日成交额放大倍数。

    规则：
      · 区段必须已结束（active=False）且其后有完整 `window_days` 个数据交易日，
        否则对应列返回 None（UI 显示 `—`，不用不完整窗口伪造）；
      · 净流入窗口 = 区段 end 之后的前 20 个有净流入序列的交易日；
      · 成交额放大 = end 之后 20 个交易日的日均全池成交额 / start 之前 20 个交易日的日均；
        任一窗口不足 20 个交易日或前值为 0 → None；
      · 区段之间相互独立；用户注记不参与本计算。
    """
    n = max(1, int(window_days or 20))
    net_dates = sorted(d for d in (net_by_date or {}) if d)
    amt_dates = sorted(d for d in (amount_by_date or {}) if d)
    out: list[dict] = []
    for raw in episodes or []:
        if not isinstance(raw, dict):
            continue
        ep = dict(raw)
        start = str(ep.get("start") or "")[:10]
        end = str(ep.get("end") or "")[:10]
        ep.setdefault("active", False)
        ep["net_20d_yi"] = None
        ep["amount_x"] = None
        if not ep.get("active") and start and end:
            post_net = [d for d in net_dates if d > end][:n]
            if len(post_net) >= n:
                vals = [net_by_date[d] for d in post_net
                        if _num(net_by_date.get(d)) is not None]
                if vals:
                    ep["net_20d_yi"] = round(float(sum(vals)), 2)
            pre_amt = [d for d in amt_dates if d < start][-n:]
            post_amt = [d for d in amt_dates if d > end][:n]
            if len(pre_amt) >= n and len(post_amt) >= n:
                pre_vals = [_num(amount_by_date.get(d)) for d in pre_amt]
                post_vals = [_num(amount_by_date.get(d)) for d in post_amt]
                pre_vals = [v for v in pre_vals if v is not None]
                post_vals = [v for v in post_vals if v is not None]
                if pre_vals and post_vals:
                    pre_avg = sum(pre_vals) / len(pre_vals)
                    post_avg = sum(post_vals) / len(post_vals)
                    if pre_avg > 0:
                        ep["amount_x"] = round(post_avg / pre_avg, 2)
        out.append(ep)
    return out


def submit_table_episodes(episodes) -> list[dict]:
    """选主表展示区段：有 ETF 量化数据的最近 6 段；若存在进行中区段则确保包含；
    完全没有池数据时回落最近 6 个自动区段（量化列显示 `—`）。"""
    eps = [dict(e) for e in (episodes or []) if isinstance(e, dict)]
    if not eps:
        return []
    with_metrics = [e for e in eps
                    if e.get("net_20d_yi") is not None or e.get("amount_x") is not None]
    if with_metrics:
        table = [dict(e) for e in with_metrics[-6:]]
        for a in eps:
            if a.get("active") and not any(
                    t.get("start") == a.get("start") and t.get("end") == a.get("end")
                    for t in table):
                table.append(dict(a))
        table.sort(key=lambda e: str(e.get("start") or ""))
        return table[-6:]
    return eps[-6:]


def _load_benchmark(lake, as_of: str = "") -> dict:
    out = {"name": BENCHMARK_NAME, "code": BENCHMARK_CODE,
           "source": "missing", "series": []}
    try:
        hist = load_index_history(lake, BENCHMARK_CODE)
        if hist is None or len(hist) == 0 or "close" not in hist.columns:
            return out
        h = hist.copy()
        h["date"] = h["date"].astype(str).str.slice(0, 10)
        if as_of:
            h = h.loc[h["date"] <= str(as_of)[:10]]
        cl = pd.to_numeric(h["close"], errors="coerce")
        ok = cl.notna() & (cl > 0)
        if not ok.any():
            return out
        h = h.loc[ok, ["date"]].copy()
        h["close"] = cl[ok].astype(float).round(4)
        h = h.drop_duplicates("date", keep="last").sort_values("date")
        out["series"] = [{"date": str(r.date)[:10], "close": float(r.close)}
                         for r in h.itertuples(index=False)]
        out["source"] = "index_valuation_history"
    except Exception as exc:  # noqa: BLE001
        logger.debug("救市监测中证全指基准读取失败：%s", exc)
    return out


def _series_payload(df) -> list[dict]:
    series: list[dict] = []
    if df is None or len(df) == 0:
        return series
    for r in df.itertuples(index=False):
        ratio = _num(getattr(r, "avg_guarantee_ratio", None))
        series.append({
            "date": str(getattr(r, "date", ""))[:10],
            "ratio": round(ratio, 4) if ratio is not None else None,
            "fin_balance": (round(float(v), 4)
                            if (v := _num(getattr(r, "fin_balance", None))) is not None else None),
            "loan_balance": (round(float(v), 4)
                             if (v := _num(getattr(r, "loan_balance", None))) is not None else None),
            "fin_buy_amt": (round(float(v), 4)
                            if (v := _num(getattr(r, "fin_buy_amt", None))) is not None else None),
            "total_guarantee": (round(float(v), 4)
                                if (v := _num(getattr(r, "total_guarantee", None))) is not None else None),
        })
    return series


def load_rescue_page_data(as_of: str = "", rules: dict | None = None,
                          lake=None, pool=None) -> dict:
    """读取救市监测页数据（只读本地；不联网；所有依赖变化自动失效缓存）。"""
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    rt = {**RESCUE_RULES, **(rules or {})}
    as_of_s = str(as_of or "")[:10]
    pool_entries = list(pool) if pool is not None else load_pool()
    enabled = _enabled_pool(pool_entries)
    pool_sig = rescue_pool_signature(pool_entries)
    margin_mtime = _margin_mtime(lake)
    notes_safe = load_notes_safe()
    notes = list(notes_safe.get("notes") or [])
    key = (
        margin_mtime, pool_sig, _data_signature(lake, enabled, pool_entries),
        as_of_s, json.dumps(rt, sort_keys=True, ensure_ascii=False),
        round(notes_mtime(), 6), str(getattr(settings, "USER_DATA_DIR", "")),
    )
    if _CACHE.get("key") == key and isinstance(_CACHE.get("data"), dict):
        return _CACHE["data"]

    df = load_margin_cache(lake)
    if df is not None and len(df) and as_of_s:
        df = df.loc[df["date"] <= as_of_s].reset_index(drop=True)
    summary = summarize_margin_series(df, rt, as_of=as_of_s)
    if not summary.get("ok"):
        out = {
            "ok": False,
            "reason": summary.get("reason") or "暂无两融账户统计数据",
            "rule_version": str(rt.get("version") or RESCUE_RULES_VERSION),
            "rules": rt,
            "source": {**MARGIN_SOURCE_INFO,
                       "pool_count": len(enabled)},
            "pool": {"count": len(enabled), "signature": pool_sig,
                     "with_data": [], "net_end": "", "amount_end": ""},
            "cache_rows": int(len(df)) if df is not None else 0,
            "series": [],
            "events": enrich_rescue_events(df, CURATED_RESCUE_EVENTS, rt),
            "episodes": [],
            "table_episodes": [],
            "notes": notes,
            "notes_error": notes_safe.get("error") or "",
            "benchmark": {"name": BENCHMARK_NAME, "code": BENCHMARK_CODE,
                          "source": "missing", "series": []},
            "summary": summary,
        }
        _CACHE["key"] = key
        _CACHE["data"] = out
        return out

    # 动态宽基池 → 净流入/成交额 → 自动区段窗口指标
    pool_flow = pool_flow_series(pool_entries, as_of=as_of_s, lake=lake)
    episodes_raw = detect_pressure_episodes(df, rt, as_of=as_of_s)
    episodes = enrich_episode_windows(
        episodes_raw, pool_flow["net_by_date"], pool_flow["amount_by_date"])
    table_episodes = submit_table_episodes(episodes)

    fetched = ""
    if df is not None and len(df) and "fetched_at" in df.columns:
        vals = [str(x) for x in df["fetched_at"].dropna().tolist() if str(x)]
        fetched = max(vals) if vals else ""
    events = enrich_rescue_events(df, CURATED_RESCUE_EVENTS, rt)
    out = {
        "ok": True,
        "rule_version": str(rt.get("version") or RESCUE_RULES_VERSION),
        "rules": rt,
        "source": {**MARGIN_SOURCE_INFO,
                   "fetched_at": fetched,
                   "last_update": summary.get("date"),
                   "rows": int(len(df)),
                   "rows_with_ratio": summary.get("rows_with_ratio"),
                   "pool_count": pool_flow["count"]},
        "pool": {
            "count": pool_flow["count"],
            "signature": pool_sig,
            "with_data": pool_flow["with_data"],
            "net_start": pool_flow["net_start"],
            "net_end": pool_flow["net_end"],
            "amount_start": pool_flow["amount_start"],
            "amount_end": pool_flow["amount_end"],
        },
        "data_date": summary.get("date"),
        "summary": summary,
        "series": _series_payload(df),
        "events": events,
        "episodes": episodes,
        "table_episodes": table_episodes,
        "notes": notes,
        "notes_error": notes_safe.get("error") or "",
        "benchmark": _load_benchmark(lake, as_of_s),
        "cache_rows": int(len(df)),
    }
    _CACHE["key"] = key
    _CACHE["data"] = out
    return out


def refresh_rescue_data(lake=None, session=None, fetcher=None,
                        timeout: float = 15.0, workers: int = 4,
                        fetched_at: str = "") -> dict:
    """显式刷新两融账户统计缓存（只影响救市页）；失败返回 ok=False 且保留旧缓存。"""
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    res = refresh_margin_cache(lake=lake, session=session, fetcher=fetcher,
                               timeout=timeout, workers=workers,
                               fetched_at=fetched_at)
    if res.get("ok"):
        invalidate_rescue_cache()
    return res
