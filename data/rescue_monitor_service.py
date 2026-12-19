"""救市监测数据服务（P0 验证；只读本地缓存 + 显式刷新走 margin_feed）。

页面读取 `load_rescue_page_data()` 不联网；刷新由上层 worker/按钮调用
`refresh_rescue_data()`（经 `data.margin_feed.refresh_margin_cache`）。
"""
from __future__ import annotations

from datetime import datetime
import logging

from core.rescue_metrics import (RESCUE_RULES, RESCUE_RULES_VERSION,
                                 detect_pressure_episodes, enrich_rescue_events,
                                 summarize_margin_series)
from data.margin_feed import (MARGIN_SOURCE_INFO, load_margin_cache,
                              refresh_margin_cache)

logger = logging.getLogger(__name__)

__all__ = [
    "CURATED_RESCUE_EVENTS", "load_rescue_page_data",
    "refresh_rescue_data", "invalidate_rescue_cache",
]

# 可选参考注记（来自用户截图/公开公告梳理；**不要求长期人工维护完整事件表**，
# 正式页面主表改为 `detect_pressure_episodes` 自动识别的数据驱动压力区段；
# 这些公开事件仅作为可选参照/用户备注，缺失或新增不影响系统正确性）。
# 说明：截图中「2025-10-30 245.6%」对应市场实际数据匹配日期为 2026-10-30（245.56%）。
CURATED_RESCUE_EVENTS: list[dict] = [
    {"date": "2023-10-23", "kind": "announcement", "manual": True,
     "label": "汇金首次公告买入ETF",
     "source": "公开公告/截图整理"},
    {"date": "2025-04-07", "kind": "announcement", "manual": True,
     "label": "“对等关税”冲击，汇金公告买入ETF",
     "source": "公开公告/截图整理"},
    {"date": "2026-10-30", "kind": "inferred", "manual": True,
     "label": "随后几个交易日宽基ETF成交量持续放大，疑似加大救市力度",
     "source": "用户截图参考（截图标注年份与实际数值匹配日期有出入，已按数据校准到 2026-10-30）"},
    {"date": "2026-11-20", "kind": "inferred", "manual": True,
     "label": "汇金当天出手（公众隔日才可看到数据，不排除盘中可获实时数据）",
     "source": "用户截图参考"},
    {"date": "2026-11-23", "kind": "observation", "manual": True,
     "label": "参考观察值（截图时点：仍处下降趋势，日益逼近出手线）",
     "source": "用户截图参考"},
]

_CACHE: dict = {"mtime": None, "data": None}


def invalidate_rescue_cache() -> None:
    _CACHE["mtime"] = None
    _CACHE["data"] = None


def _cache_mtime(lake) -> float:
    try:
        return float(lake.file_mtime("margin_daily", "A_SHARE"))
    except Exception:  # noqa: BLE001
        return 0.0


def load_rescue_page_data(as_of: str = "", rules: dict | None = None,
                          lake=None) -> dict:
    """读取缓存的两融账户统计，返回救市监测页所需的只读数据（不联网）。"""
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    rt = {**RESCUE_RULES, **(rules or {})}
    mtime = _cache_mtime(lake)
    key = (mtime, str(as_of or ""), str(rt.get("version")))
    if _CACHE.get("mtime") == key and isinstance(_CACHE.get("data"), dict):
        return _CACHE["data"]
    df = load_margin_cache(lake)
    if df is not None and len(df) and as_of:
        df = df.loc[df["date"] <= str(as_of)[:10]].reset_index(drop=True)
    summary = summarize_margin_series(df, rt)
    if not summary.get("ok"):
        out = {
            "ok": False,
            "reason": summary.get("reason") or "暂无两融账户统计数据",
            "rule_version": str(rt.get("version") or RESCUE_RULES_VERSION),
            "rules": rt,
            "source": dict(MARGIN_SOURCE_INFO),
            "cache_rows": int(len(df)) if df is not None else 0,
            "series": [],
            "events": enrich_rescue_events(df, CURATED_RESCUE_EVENTS, rt),
            "episodes": [],
            "summary": summary,
        }
        _CACHE["mtime"] = key
        _CACHE["data"] = out
        return out

    series: list[dict] = []
    if df is not None and len(df):
        for r in df.itertuples(index=False):
            series.append({
                "date": str(getattr(r, "date", ""))[:10],
                "ratio": (None if getattr(r, "avg_guarantee_ratio", None) is None
                          or getattr(r, "avg_guarantee_ratio") != getattr(r, "avg_guarantee_ratio")
                          else round(float(getattr(r, "avg_guarantee_ratio")), 4)),
                "fin_balance": (None if getattr(r, "fin_balance", None) is None
                                or getattr(r, "fin_balance") != getattr(r, "fin_balance")
                                else round(float(getattr(r, "fin_balance")), 4)),
                "loan_balance": (None if getattr(r, "loan_balance", None) is None
                                 or getattr(r, "loan_balance") != getattr(r, "loan_balance")
                                 else round(float(getattr(r, "loan_balance")), 4)),
                "fin_buy_amt": (None if getattr(r, "fin_buy_amt", None) is None
                                or getattr(r, "fin_buy_amt") != getattr(r, "fin_buy_amt")
                                else round(float(getattr(r, "fin_buy_amt")), 4)),
                "total_guarantee": (None if getattr(r, "total_guarantee", None) is None
                                    or getattr(r, "total_guarantee") != getattr(r, "total_guarantee")
                                    else round(float(getattr(r, "total_guarantee")), 4)),
            })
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
                   "rows_with_ratio": summary.get("rows_with_ratio")},
        "data_date": summary.get("date"),
        "summary": summary,
        "series": series,
        "events": events,
        "episodes": detect_pressure_episodes(df, rt, as_of=as_of),
        "cache_rows": int(len(df)),
    }
    _CACHE["mtime"] = key
    _CACHE["data"] = out
    return out


def refresh_rescue_data(lake=None, session=None, fetcher=None,
                        timeout: float = 15.0, workers: int = 4,
                        fetched_at: str = "") -> dict:
    """显式刷新两融账户统计缓存；失败返回 ok=False 且保留旧缓存。"""
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    res = refresh_margin_cache(lake=lake, session=session, fetcher=fetcher,
                               timeout=timeout, workers=workers,
                               fetched_at=fetched_at)
    if res.get("ok"):
        invalidate_rescue_cache()
    return res
