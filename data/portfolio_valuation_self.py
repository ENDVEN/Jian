"""组合本地自算估值历史与分位（★2.52 / INDEX-VALUATION S3 收尾）。

【职责】
  · 组合行已由 `IndexValuationService._portfolio_rows` 按成员个股自算结果聚合出
    PE/PB/股息率/ROE；本模块把**组合级聚合值按日幂等落盘**到独立 derived 分区
    `portfolio_valuation_self`（从启用日按日积累，不混外部指数历史、不进离线包）；
  · 自算分位按该组合自身历史重算（≥20 个交易日才展示），不足时返回 None（不填 0）；
  · 只读写本地 parquet，同步调用绝不联网；联网补成员数据在维护/补数脚本侧。
"""
from __future__ import annotations

import logging
from datetime import datetime

import pandas as pd

from core.index_valuation import as_float
from core.index_valuation_detail import percentile_rank
from core.stock_valuation import MIN_SELF_HISTORY_POINTS, SELF_CALC_SOURCE
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_PORTFOLIO_VALUATION_SELF", "PORTFOLIO_SELF_COLUMNS",
    "portfolio_file_id", "PortfolioValuationSelfService",
]

ZONE_PORTFOLIO_VALUATION_SELF = "portfolio_valuation_self"
PORTFOLIO_SELF_COLUMNS = (
    "date", "portfolio_id", "pe", "pb", "xilv", "roe",
    "components", "pe_count", "pb_count", "roe_count", "xilv_count",
    "source", "fetched_at",
)


def portfolio_file_id(portfolio_id) -> str:
    pid = str(portfolio_id or "").strip()
    return "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in pid)


class PortfolioValuationSelfService:
    def __init__(self, lake=None, now_fn=None):
        self._lake = lake
        self._now_fn = now_fn

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _now_str(self) -> str:
        try:
            now = self._now_fn() if callable(self._now_fn) else datetime.now()
        except Exception:  # noqa: BLE001
            now = datetime.now()
        return now.strftime("%Y-%m-%d %H:%M:%S")

    def load_history(self, portfolio_id) -> pd.DataFrame:
        fid = portfolio_file_id(portfolio_id)
        if not fid:
            return pd.DataFrame(columns=list(PORTFOLIO_SELF_COLUMNS))
        try:
            df = self._lake_obj().load_data(ZONE_PORTFOLIO_VALUATION_SELF, fid)
        except Exception:  # noqa: BLE001
            df = None
        if df is None or df.empty or "date" not in df.columns:
            return pd.DataFrame(columns=list(PORTFOLIO_SELF_COLUMNS))
        out = df.copy()
        out["date"] = out["date"].astype(str).str.slice(0, 10)
        for col in PORTFOLIO_SELF_COLUMNS:
            if col not in out.columns:
                out[col] = None
        out = out[list(PORTFOLIO_SELF_COLUMNS)]
        out = out[out["date"].str.len() == 10]
        out = out.drop_duplicates("date", keep="last").sort_values("date")
        return out.reset_index(drop=True)

    @staticmethod
    def _same_row(prev: pd.Series, rec: dict) -> bool:
        for col in ("pe", "pb", "xilv", "roe", "components",
                    "pe_count", "pb_count", "roe_count", "xilv_count"):
            a, b = as_float(prev.get(col)), as_float(rec.get(col))
            if a is None and b is None:
                continue
            if a is None or b is None or abs(a - b) > 1e-9:
                return False
        return True

    def record_snapshot(self, portfolio_id, date, agg: dict | None) -> str:
        """幂等记录组合当日聚合估值（同日期同值跳过、有变化覆盖、新日期追加）。"""
        fid = portfolio_file_id(portfolio_id)
        day = str(date or "").strip()[:10]
        if not fid or len(day) != 10 or not isinstance(agg, dict):
            return ""
        if not any(as_float(agg.get(k)) is not None for k in ("pe", "pb", "xilv", "roe")):
            return ""
        rec = {c: agg.get(c) for c in PORTFOLIO_SELF_COLUMNS}
        rec.update({
            "date": day,
            "portfolio_id": str(portfolio_id or ""),
            "source": SELF_CALC_SOURCE,
            "fetched_at": str(agg.get("fetched_at") or self._now_str()),
        })
        old = self.load_history(portfolio_id)
        status = "added"
        if len(old):
            same = old[old["date"] == day]
            if len(same):
                if self._same_row(same.iloc[-1], rec):
                    return "skipped"
                status = "updated"
                old = old[old["date"] != day]
        new = pd.DataFrame([rec], columns=list(PORTFOLIO_SELF_COLUMNS))
        merged = pd.concat([old, new], ignore_index=True) if len(old) else new.copy()
        merged = merged[list(PORTFOLIO_SELF_COLUMNS)].sort_values("date").reset_index(drop=True)
        try:
            ok = self._lake_obj().save_data(ZONE_PORTFOLIO_VALUATION_SELF, fid, merged)
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入组合自算历史失败 [%s]: %s", portfolio_id, exc)
            return ""
        return status if ok else ""

    def with_percentiles(self, portfolio_id, agg: dict | None) -> dict:
        """返回带 `history_n` 与自算分位（PE/PB/股息率）的聚合结果副本；不足 20 日置 None。"""
        out = dict(agg or {})
        hist = self.load_history(portfolio_id)
        n = len(hist)
        out["history_n"] = n
        out["pe_pct"] = None
        out["pb_pct"] = None
        out["xilv_pct"] = None
        if n < MIN_SELF_HISTORY_POINTS:
            return out
        for key, pct_key in (("pe", "pe_pct"), ("pb", "pb_pct"), ("xilv", "xilv_pct")):
            latest = as_float(out.get(key))
            if latest is None or latest <= 0:
                continue
            vals = pd.to_numeric(hist.get(key), errors="coerce").dropna()
            vals = vals[vals > 0].tolist()
            if len(vals) < MIN_SELF_HISTORY_POINTS:
                continue
            out[pct_key] = percentile_rank(latest, vals)
        return out
