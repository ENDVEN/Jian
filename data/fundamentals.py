# data/fundamentals.py
"""财报 / 每日估值的**纯数据整形**（★2.13 / DATA-PLATFORM P4-2）。

只做列名、单位、日期、代码标准化；不联网、不写盘、不依赖 Qt。
口径：
  · 财报按**报告期**存（report_date），保留 announce_date，便于追溯"当时知不知道"；
  · 估值是**当前值快照**，只按 asof 存一天，绝不向前回填历史 PE/PB。
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

__all__ = ["FIN_REPORT_COLUMNS", "VALUATION_COLUMNS", "latest_report_date",
           "normalize_fin_report", "normalize_valuation", "report_date_arg"]

FIN_REPORT_COLUMNS = (
    "symbol", "name", "report_date", "announce_date", "eps", "revenue",
    "revenue_yoy", "net_profit", "profit_yoy", "net_assets_ps", "roe",
    "ocf_ps", "gross_margin", "industry", "source", "fetched_at",
)
VALUATION_COLUMNS = ("symbol", "date", "pe", "pb", "total_mktcap",
                     "source", "fetched_at")


def _num(series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _symbol(series) -> pd.Series:
    return (series.astype(str).str.strip().str.lower()
            .str.replace(r"^(sh|sz|bj)", "", regex=True).str.zfill(6))


def latest_report_date(today: date | None = None) -> date:
    """当前时点**已过法定披露截止日**的最近报告期（不猜未披露的报告）。"""
    today = today or date.today()
    y = today.year
    candidates = [
        (date(y, 3, 31), date(y, 4, 30)),
        (date(y, 6, 30), date(y, 8, 31)),
        (date(y, 9, 30), date(y, 10, 31)),
        (date(y - 1, 12, 31), date(y, 4, 30)),
    ]
    passed = [d for d, deadline in candidates if today >= deadline]
    return max(passed) if passed else date(y - 1, 9, 30)


def report_date_arg(value) -> str:
    """任意报告期写法 → 东财接口需要的 `YYYYMMDD`。"""
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise ValueError(f"无效报告期: {value!r}")
    return stamp.strftime("%Y%m%d")


def normalize_fin_report(df: pd.DataFrame, report_date) -> pd.DataFrame:
    """东财 `stock_yjbb_em` → 标准财报列；缺列记空，数值非法记 NaN（不填 0）。"""
    if df is None or df.empty:
        return pd.DataFrame(columns=list(FIN_REPORT_COLUMNS))
    src = df.copy()
    mapping = {
        "股票代码": "symbol", "股票简称": "name", "最新公告日期": "announce_date",
        "每股收益": "eps", "营业总收入-营业总收入": "revenue",
        "营业总收入-同比增长": "revenue_yoy", "净利润-净利润": "net_profit",
        "净利润-同比增长": "profit_yoy", "每股净资产": "net_assets_ps",
        "净资产收益率": "roe", "每股经营现金流量": "ocf_ps",
        "销售毛利率": "gross_margin", "所处行业": "industry",
    }
    src = src.rename(columns={k: v for k, v in mapping.items() if k in src.columns})
    if "symbol" not in src.columns:
        return pd.DataFrame(columns=list(FIN_REPORT_COLUMNS))
    out = pd.DataFrame(index=src.index)
    out["symbol"] = _symbol(src["symbol"])
    for col in ("name", "industry"):
        out[col] = src[col].fillna("").astype(str).str.strip() if col in src else ""
    report_iso = pd.Timestamp(report_date).strftime("%Y-%m-%d")
    out["report_date"] = report_iso
    if "announce_date" in src.columns:
        out["announce_date"] = (pd.to_datetime(src["announce_date"], errors="coerce")
                                .dt.strftime("%Y-%m-%d").fillna(""))
    else:
        out["announce_date"] = ""
    for col in ("eps", "revenue", "revenue_yoy", "net_profit", "profit_yoy",
                "net_assets_ps", "roe", "ocf_ps", "gross_margin"):
        out[col] = _num(src[col]) if col in src.columns else pd.NA
    out["source"] = "eastmoney_yjbb"
    out["fetched_at"] = datetime.now().isoformat(timespec="seconds")
    out = out[out["symbol"].str.match(r"^\d{6}$")]
    out = out.drop_duplicates("symbol", keep="last")
    return out[list(FIN_REPORT_COLUMNS)].reset_index(drop=True)


def normalize_valuation(df: pd.DataFrame, asof) -> pd.DataFrame:
    """当前估值快照 → 标准列；`date` 只写 asof，绝不补历史。"""
    if df is None or df.empty or "symbol" not in df.columns:
        return pd.DataFrame(columns=list(VALUATION_COLUMNS))
    src = df.copy()
    out = pd.DataFrame(index=src.index)
    out["symbol"] = _symbol(src["symbol"])
    out["date"] = pd.Timestamp(asof).strftime("%Y-%m-%d")
    for col in ("pe", "pb", "total_mktcap"):
        out[col] = _num(src[col]) if col in src.columns else pd.NA
    out["source"] = "eastmoney_ulist"
    out["fetched_at"] = datetime.now().isoformat(timespec="seconds")
    out = out[out["symbol"].str.match(r"^\d{6}$")]
    return out.drop_duplicates("symbol", keep="last")[list(VALUATION_COLUMNS)] \
        .reset_index(drop=True)
