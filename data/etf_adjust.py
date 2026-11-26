# data/etf_adjust.py
"""场内 ETF/LOF 的**本地等比前复权**（★2.12 / ETF-LOF P1-7）。

只做纯计算 + 元数据读写，不联网、不依赖 Qt。
口径见 docs/plans/active/ETF-LOF.md §2.2：
  d_e = 累计分红(e) − 累计分红(上一事件)
  p_e = 除息日前一交易日的不复权收盘
  f_t = Π_{e > t} (1 − d_e / p_e)      # 最新日 f = 1
  P'_t = P_t × f_t

可信度闸门不通过时**整段退回不复权**并写 `adjust="raw"`，绝不猜。
"""
from __future__ import annotations

import json
import os
import tempfile

import numpy as np
import pandas as pd

__all__ = ["compute_etf_qfq", "read_etf_adjust_meta", "write_etf_adjust_meta",
           "delete_etf_adjust_meta", "ETF_RAW_REASON_LABELS", "etf_adjust_reason_text"]

_META_SUFFIX = ".meta.json"
_PRICE_COLS = ("open", "high", "low", "close")

ETF_RAW_REASON_LABELS = {
    "dividend_fetch_failed": "分红表取数失败",
    "dividend_not_monotonic": "累计分红不单调",
    "dividend_table_incomplete": "分红表起点不完整",
    "missing_prev_close": "除息日前收盘缺失",
    "dividend_ratio_invalid": "分红比例异常",
    "suspected_split": "疑似份额拆分/折算",
    "no_dividends": "无分红事件",
}


def etf_adjust_reason_text(reason: str) -> str:
    return ETF_RAW_REASON_LABELS.get(str(reason or ""), "复权闸门未通过")


def _raw_meta(reason: str, boundary: str = "", detail: str = "") -> dict:
    return {"adjust": "raw", "reason": reason, "detail": detail,
            "div_last": "", "boundary": boundary, "events": 0}


def _normalize_dividends(dividends) -> pd.DataFrame:
    if dividends is None:
        return pd.DataFrame(columns=["date", "cumdiv"])
    d = dividends.copy()
    if "日期" in d.columns:
        d = d.rename(columns={"日期": "date"})
    if "累计分红" in d.columns:
        d = d.rename(columns={"累计分红": "cumdiv"})
    if "date" not in d.columns or "cumdiv" not in d.columns:
        return pd.DataFrame(columns=["date", "cumdiv"])
    d["date"] = pd.to_datetime(d["date"], errors="coerce").dt.normalize()
    d["cumdiv"] = pd.to_numeric(d["cumdiv"], errors="coerce")
    d = d.dropna(subset=["date", "cumdiv"]).sort_values("date")
    return d.drop_duplicates("date", keep="last").reset_index(drop=True)


def _suspected_split_date(daily: pd.DataFrame) -> str:
    """单日价格比例 ≈0.5 / ≈2 ⇒ 疑似份额拆分/折算；返回日期文本或空串。"""
    close = pd.to_numeric(daily["close"], errors="coerce")
    ratio = close / close.shift(1)
    bad = ((ratio >= 0.45) & (ratio <= 0.55)) | ((ratio >= 1.80) & (ratio <= 2.20))
    if not bad.any():
        return ""
    idx = int(np.flatnonzero(bad.to_numpy())[0])
    return str(pd.Timestamp(daily["date"].iloc[idx]).date())


def compute_etf_qfq(daily: pd.DataFrame, dividends) -> tuple[pd.DataFrame, dict]:
    """返回 `(调整后日线, 元数据)`；闸门失败时返回原始日线 + `adjust=raw`。"""
    if daily is None or daily.empty:
        return pd.DataFrame(), _raw_meta("empty")
    out = daily.copy()
    if "date" not in out.columns or "close" not in out.columns:
        return out, _raw_meta("missing_date_or_close")
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    out = out.dropna(subset=["date"]).sort_values("date")
    out = out.drop_duplicates("date", keep="last").reset_index(drop=True)
    if out.empty:
        return out, _raw_meta("empty")

    split_date = _suspected_split_date(out)
    if split_date:
        return out, _raw_meta("suspected_split", boundary=split_date,
                              detail="单日价格比例接近 0.5/2，停止复权")

    divs = _normalize_dividends(dividends)
    if divs.empty:
        return out, {"adjust": "qfq", "reason": "no_dividends", "detail": "",
                     "div_last": "", "boundary": "", "events": 0}

    vals = divs["cumdiv"].to_numpy(dtype=float)
    if np.any(np.diff(vals) < -1e-9):
        return out, _raw_meta("dividend_not_monotonic")
    if not np.isfinite(vals[0]) or vals[0] <= 0:
        return out, _raw_meta("dividend_table_incomplete")

    close = pd.to_numeric(out["close"], errors="coerce")
    dates = out["date"].to_numpy(dtype="datetime64[ns]")
    factors = np.ones(len(out), dtype=float)
    events = 0
    boundary = None
    prev_cum = 0.0
    for row in divs.itertuples(index=False):
        event_date = pd.Timestamp(row.date).normalize()
        cum = float(row.cumdiv)
        delta = cum - prev_cum
        prev_cum = cum
        if delta <= 1e-12:
            continue
        pos = int(np.searchsorted(dates, np.datetime64(event_date), side="left"))
        if pos <= 0 or pos >= len(out):
            # 事件在本地序列起点之前 / 最新一根之后：都不影响当前序列的相对收益。
            continue
        prev_close = close.iloc[pos - 1]
        if not np.isfinite(prev_close) or prev_close <= 0:
            return out, _raw_meta("missing_prev_close", boundary=str(event_date.date()))
        ratio = 1.0 - delta / float(prev_close)
        if not np.isfinite(ratio) or ratio <= 0:
            return out, _raw_meta("dividend_ratio_invalid",
                                  boundary=str(event_date.date()))
        factors[:pos] *= ratio
        events += 1
        if boundary is None and event_date > out["date"].iloc[0]:
            boundary = event_date

    if boundary is not None:
        # 表从首个事件才完整：更早区间保持不复权，卡面用 boundary 标注分界日。
        bpos = int(np.searchsorted(dates, np.datetime64(boundary), side="left"))
        factors[:bpos] = 1.0

    for col in _PRICE_COLS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce") * factors

    meta = {
        "adjust": "qfq",
        "reason": "partial_start" if boundary is not None else "",
        "detail": "",
        "div_last": str(pd.Timestamp(divs["date"].iloc[-1]).date()),
        "boundary": str(boundary.date()) if boundary is not None else "",
        "events": int(events),
    }
    return out, meta


def _meta_path(folder: str, symbol: str) -> str:
    return os.path.join(folder, f"{str(symbol).strip()}{_META_SUFFIX}")


def read_etf_adjust_meta(folder: str, symbol: str) -> dict:
    """读 `<folder>/<symbol>.meta.json`；缺失/坏文件 ⇒ 空 dict。"""
    try:
        with open(_meta_path(folder, symbol), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def write_etf_adjust_meta(folder: str, symbol: str, meta: dict) -> bool:
    """原子写元数据；失败只返回 False，不影响行情落盘。"""
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{symbol}_", suffix=".meta.tmp", dir=folder)
        os.close(fd)
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(meta or {}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, _meta_path(folder, symbol))
            return True
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    except Exception:  # noqa: BLE001
        return False


def delete_etf_adjust_meta(folder: str, symbol: str) -> None:
    try:
        os.remove(_meta_path(folder, symbol))
    except OSError:
        pass
