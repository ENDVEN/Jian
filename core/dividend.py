"""分红送转事件规范化（★2.51 / INDEX-VALUATION S3）。

【边界】纯整形、不联网/不读写盘/不依赖 Qt：
  · 统一列：`symbol, ex_date, cash_div, stock_div, transfer_div, source, fetched_at`
  · 金额/比例一律**每股口径**（元/股、股/股）；巨潮源按“每 10 股”÷10；
  · `ex_date` 为除权除息日（近 12 月股息率按它落窗）；缺日期/全为 0 的事件丢弃；
  · 同一除权日去重（保留最后一条）；空表返回带完整列的空 DataFrame。
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from core.index_valuation import as_float

__all__ = [
    "DIVIDEND_COLUMNS", "SOURCE_CNINFO", "SOURCE_HITHINK",
    "ms_to_date_str", "normalize_cninfo_dividends", "normalize_hithink_events",
]

DIVIDEND_COLUMNS = ["symbol", "ex_date", "cash_div", "stock_div",
                    "transfer_div", "source", "fetched_at"]
SOURCE_CNINFO = "cninfo_dividend"
SOURCE_HITHINK = "hithink_api"


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean_symbol(value) -> str:
    from data.asset_codes import normalize_code  # noqa: PLC0415
    text = str(value or "").strip().upper()
    if "." in text:
        base, suffix = text.split(".", 1)
        if suffix in ("SH", "SZ", "BJ") and len(base) == 6 and base.isdigit():
            return base
        return ""
    if text[:2] in ("SH", "SZ", "BJ") and len(text) == 8 and text[2:].isdigit():
        text = text[2:]
    return normalize_code(text) or ""


def _day_str(value) -> str:
    if value is None:
        return ""
    try:
        ts = pd.Timestamp(value)
    except Exception:  # noqa: BLE001
        return ""
    if pd.isna(ts):
        return ""
    return ts.strftime("%Y-%m-%d")


def _frame_from_records(records: list[dict]) -> pd.DataFrame:
    if not records:
        return pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
    df = pd.DataFrame(records, columns=list(DIVIDEND_COLUMNS))
    df["ex_date"] = df["ex_date"].astype(str).str.slice(0, 10)
    for col in ("cash_div", "stock_div", "transfer_div"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    df = df[(df["cash_div"] > 0) | (df["stock_div"] > 0) | (df["transfer_div"] > 0)]
    if len(df) == 0:
        return pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
    df = df.drop_duplicates("ex_date", keep="last").sort_values("ex_date")
    return df[list(DIVIDEND_COLUMNS)].reset_index(drop=True)


def normalize_cninfo_dividends(df, symbol: str = "",
                               fetched_at: str | None = None,
                               source: str = SOURCE_CNINFO) -> pd.DataFrame:
    """巨潮资讯 `stock_dividend_cninfo` → 标准分红事件（每 10 股口径 ÷10）。"""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
    if "除权日" not in df.columns:
        return pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
    stamp = str(fetched_at or _now_str())
    sym = _clean_symbol(symbol)

    records = []
    for i, rec in df.iterrows():
        day = _day_str(rec.get("除权日"))
        if len(day) != 10:
            continue
        cash = as_float(rec.get("派息比例") if "派息比例" in df.columns else 0.0)
        stock = as_float(rec.get("送股比例") if "送股比例" in df.columns else 0.0)
        transfer = as_float(rec.get("转增比例") if "转增比例" in df.columns else 0.0)
        records.append({
            "symbol": sym,
            "ex_date": day,
            "cash_div": (float(cash) if cash is not None else 0.0) / 10.0,
            "stock_div": (float(stock) if stock is not None else 0.0) / 10.0,
            "transfer_div": (float(transfer) if transfer is not None else 0.0) / 10.0,
            "source": source,
            "fetched_at": stamp,
        })
    return _frame_from_records(records)


def ms_to_date_str(value) -> str:
    """毫秒 Unix 时间戳（Asia/Shanghai 零点）→ YYYY-MM-DD；非法返回空串。"""
    num = as_float(value)
    if num is None or num <= 0:
        return ""
    try:
        ts = pd.to_datetime(num, unit="ms", utc=True).tz_convert("Asia/Shanghai")
        return ts.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return ""


def normalize_hithink_events(items, symbol: str = "",
                             fetched_at: str | None = None,
                             source: str = SOURCE_HITHINK) -> pd.DataFrame:
    """同花顺除权除息 item[] → 标准分红事件（dividend_per_share 为元/股税前）。"""
    stamp = str(fetched_at or _now_str())
    sym = _clean_symbol(symbol)
    records = []
    for raw in (items or []):
        if not isinstance(raw, dict):
            continue
        day = ms_to_date_str(raw.get("ex_date_ms"))
        if len(day) != 10:
            continue
        cash = as_float(raw.get("dividend_per_share"))
        bonus = as_float(raw.get("per_share_bonus"))
        records.append({
            "symbol": sym,
            "ex_date": day,
            "cash_div": float(cash) if cash is not None and cash > 0 else 0.0,
            "stock_div": float(bonus) if bonus is not None and bonus > 0 else 0.0,
            "transfer_div": 0.0,      # 同花顺接口未区分送股/转增，不猜
            "source": source,
            "fetched_at": stamp,
        })
    return _frame_from_records(records)
