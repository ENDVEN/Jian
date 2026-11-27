# data/quality.py
"""日线数据质量闸门（★2.07 修复 bootstrap 污染）。

只做本地数值/结构校验，不联网、不猜复权口径。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = ["check_ohlcv", "audit_ohlcv", "audit_zone", "OHLCV_ZONES"]

_REQUIRED = ("date", "open", "high", "low", "close", "volume")
# 只对这些分区做 OHLCV 质量体检；财报/估值是另一种列合约，不能套 OHLC。
OHLCV_ZONES = ("kline_daily", "kline_daily_raw", "etf_daily",
               "futures_daily", "index_daily")


def check_ohlcv(df: pd.DataFrame) -> list[str]:
    """返回问题清单；空列表 = 通过。

    拒收条件（任一）：
    - 缺列 / 空表；
    - OHLC 非正（负价会让涨跌幅/广度彻底失真）；
    - high < low / high < max(open,close) / low > min(open,close)；
    - date 重复或无法解析。
    """
    problems = []
    if df is None or df.empty:
        return ["空表"]
    missing = [c for c in _REQUIRED if c not in df.columns]
    if missing:
        return ["缺列: " + ",".join(missing)]
    data = df.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    if data["date"].isna().any():
        problems.append("date 有无法解析的值")
    if data["date"].duplicated().any():
        problems.append("date 重复")
    for col in ("open", "high", "low", "close"):
        vals = pd.to_numeric(data[col], errors="coerce")
        if vals.isna().any():
            problems.append(f"{col} 有非数值")
        if (vals <= 0).any():
            problems.append(f"{col} 有非正值")
    high = pd.to_numeric(data["high"], errors="coerce")
    low = pd.to_numeric(data["low"], errors="coerce")
    open_ = pd.to_numeric(data["open"], errors="coerce")
    close = pd.to_numeric(data["close"], errors="coerce")
    if (high < low).any():
        problems.append("high < low")
    if (high < pd.concat([open_, close], axis=1).max(axis=1)).any():
        problems.append("high 低于 open/close")
    if (low > pd.concat([open_, close], axis=1).min(axis=1)).any():
        problems.append("low 高于 open/close")
    return list(dict.fromkeys(problems))


def audit_ohlcv(df: pd.DataFrame) -> dict:
    """单表质量报告：问题清单 + 可定位的坏行数/日期范围。

    只做本地数值/结构检查，不联网、不判断复权口径。
    """
    out = {
        "rows": 0, "bad_rows": 0, "problems": [],
        "first_date": "", "last_date": "", "last_bad_date": "",
        "duplicate_dates": 0, "nonpositive_rows": 0, "invalid_ohlc_rows": 0,
    }
    if df is None or df.empty:
        out["problems"] = ["空表"]
        return out
    out["rows"] = len(df)
    out["problems"] = check_ohlcv(df)
    data = df.copy()
    if any(c not in data.columns for c in _REQUIRED):
        out["bad_rows"] = len(data)
        return out
    data["date"] = pd.to_datetime(data.get("date"), errors="coerce")
    bad = data["date"].isna()
    dup = data["date"].duplicated(keep=False) & data["date"].notna()
    out["duplicate_dates"] = int(dup.sum())
    bad |= dup
    nonpos = pd.Series(False, index=data.index)
    invalid = pd.Series(False, index=data.index)
    for col in ("open", "high", "low", "close"):
        if col in data.columns:
            vals = pd.to_numeric(data[col], errors="coerce")
            nonpos |= vals.isna() | (vals <= 0)
    if all(c in data.columns for c in ("open", "high", "low", "close")):
        high = pd.to_numeric(data["high"], errors="coerce")
        low = pd.to_numeric(data["low"], errors="coerce")
        open_ = pd.to_numeric(data["open"], errors="coerce")
        close = pd.to_numeric(data["close"], errors="coerce")
        invalid = ((high < low)
                   | (high < pd.concat([open_, close], axis=1).max(axis=1))
                   | (low > pd.concat([open_, close], axis=1).min(axis=1)))
    out["nonpositive_rows"] = int(nonpos.sum())
    out["invalid_ohlc_rows"] = int(invalid.sum())
    bad |= nonpos | invalid
    out["bad_rows"] = int(bad.sum())
    dates = data.loc[~bad, "date"].dropna()
    if len(dates):
        out["first_date"] = dates.min().strftime("%Y-%m-%d")
        out["last_date"] = dates.max().strftime("%Y-%m-%d")
    bad_dates = data.loc[bad, "date"].dropna()
    if len(bad_dates):
        out["last_bad_date"] = bad_dates.max().strftime("%Y-%m-%d")
    return out


def audit_zone(lake, zone: str, *, limit: int = 0, progress=None,
               should_stop=None, symbols=None) -> dict:
    """扫描一个数据湖分区，返回可展示的质量汇总（只读，不写盘、不联网）。"""
    items = lake.inventory(zone, with_dates=False)
    if symbols:
        wanted = {str(s).strip() for s in symbols if str(s).strip()}
        items = [item for item in items if str(item.get("name")) in wanted]
    if limit:
        items = items[:max(0, int(limit))]
    report = {
        "zone": str(zone), "scanned": 0, "ok": 0, "bad": 0,
        "rows": 0, "bad_rows": 0, "aborted": False,
        "problem_counts": {}, "examples": [],
        "bad_symbols": [], "issues": {}, "details": {},
    }
    total = len(items)
    for index, item in enumerate(items, start=1):
        if should_stop is not None and should_stop():
            report["aborted"] = True
            break
        sym = str(item.get("name") or "")
        try:
            frame = lake.load_data(zone, sym)
            result = audit_ohlcv(frame)
        except Exception as e:  # noqa: BLE001 —— 坏文件只记一条，不打断整区
            result = {"rows": 0, "bad_rows": 0,
                      "problems": [f"读取失败: {type(e).__name__}: {e}"]}
        report["scanned"] += 1
        report["rows"] += int(result.get("rows") or 0)
        report["bad_rows"] += int(result.get("bad_rows") or 0)
        if result.get("problems"):
            report["bad"] += 1
            report["bad_symbols"].append(sym)
            report["issues"][sym] = list(result["problems"])
            report["details"][sym] = {
                "rows": int(result.get("rows") or 0),
                "bad_rows": int(result.get("bad_rows") or 0),
                "last_date": str(result.get("last_date") or ""),
                "last_bad_date": str(result.get("last_bad_date") or ""),
            }
            for problem in result["problems"]:
                counts = report["problem_counts"]
                counts[problem] = counts.get(problem, 0) + 1
            if len(report["examples"]) < 10:
                report["examples"].append({"symbol": sym,
                                           "problems": result["problems"][:4]})
        else:
            report["ok"] += 1
        if progress is not None:
            progress(index, total, sym)
    return report
