"""交易系统专题共用小工具（★2.59 质量批次 1）。

集中原本在成本/救市/国家队只读服务中重复的本地小工具：
  · 基准指数（中证全指）收盘点位读取：本地 `index_valuation_history` 的 close，
    缺失/坏文件返回空序列不伪造；
  · 文件 mtime 安全读取。
均为纯只读、不联网、不依赖 Qt；返回结构与原实现逐字段一致。
"""
from __future__ import annotations

import logging
import os

import pandas as pd

from data.index_valuation_history import load_history as load_index_history

logger = logging.getLogger(__name__)

BENCHMARK_NAME = "中证全指"
BENCHMARK_CODE = "000985.CSI"

__all__ = ["BENCHMARK_NAME", "BENCHMARK_CODE", "file_mtime",
           "load_benchmark_history"]


def file_mtime(path: str) -> float:
    """文件最后修改时间（秒）；不存在/不可读返回 0.0。"""
    try:
        return float(os.path.getmtime(path))
    except OSError:
        return 0.0


def load_benchmark_history(lake, as_of: str = "", *,
                           name: str = BENCHMARK_NAME,
                           code: str = BENCHMARK_CODE,
                           log_label: str = "中证全指基准") -> dict:
    """中证全指日线收盘点位（本地指数估值历史 close；缺失返回空序列，不伪造）。"""
    out = {"name": name, "code": code, "source": "missing", "series": []}
    try:
        hist = load_index_history(lake, code)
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
        logger.debug("%s读取失败：%s", log_label, exc)
    return out
