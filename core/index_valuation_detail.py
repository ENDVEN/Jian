"""指数详情页纯计算（★2.46 / INDEX-VALUATION S2）。

【边界】不依赖 Qt / 网络 / 磁盘；输入为本地历史表（date/pe/pb/xilv/roe/close +
可选 yield_10y）与快照行 dict，返回可测试的图表/表格/头卡数据结构。

【口径】
· 窗口默认近 10 年（不足用全部并标 `*`）；5 档阈值 10/30/70/90；方向：
  PE/PB 低分位便宜、股息率/风险溢价高分位便宜（反向）；ROE 仅历史分位不判贵贱。
· 分位对齐：主列表与详情头卡共用 `align_percentile()` —— 用本地历史重算分位，
  与快照接口分位相差超过 `PERCENTILE_DIFF_LIMIT`（5pp）或本地历史缺失/样本不足/
  滞后于快照日期时回退快照分位；`pct_source` 记录 `history / snapshot_fallback / snapshot`。
· 风险溢价（股债）：差值 = 1/PE − 10Y 国债收益率（百分点）；比值 = 1/PE ÷ 10Y（倍数）。
· 阶段/月度/季度/年度涨幅与涨跌天数按日收盘计算；指数业绩按区间起点前一日为基期。
· 涨跌沿用软件约定：positive=涨（绿）、negative=跌（红）。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from core.index_valuation import (
    BAND_LABELS, as_float, band_from_expensive_pct, main_metric,
)
from core.index_valuation_quality import sanitize_history_frame

__all__ = [
    "PERCENTILE_DIFF_LIMIT", "MIN_HISTORY_POINTS", "BOND_LOOKBACK_DAYS",
    "RANGE_OPTIONS", "QUOTE_RANGES", "PERFORMANCE_RANGES", "PERFORMANCE_LABELS",
    "STAGE_TABS", "STAGE_DEFS", "METRIC_META",
    "prepare_history", "join_bond_yield", "attach_risk_premium", "slice_by_range",
    "metric_meta", "metric_values", "percentile_rank", "quantile", "band_stats",
    "valuation_band_for_pct", "chart_band_for_metric", "align_percentile",
    "align_row_percentiles", "align_row_with_context", "build_percentile_context",
    "header_payload", "metric_chart_payload",
    "quote_payload", "performance_payload", "stage_payload", "info_payload",
    "fmt_num", "fmt_signed", "tone_of",
]

PERCENTILE_DIFF_LIMIT = 5.0
MIN_HISTORY_POINTS = 20
BOND_LOOKBACK_DAYS = 7

RANGE_OPTIONS = (("all", "全部"), ("3", "近3年"), ("5", "近5年"), ("10", "近10年"))
QUOTE_RANGES = (("1y", "近1年"), ("3y", "近3年"), ("10y", "近10年"))
PERFORMANCE_RANGES = (
    ("ytd", "今年"), ("1m", "近1月"), ("3m", "近3月"), ("6m", "近6月"),
    ("1y", "近1年"), ("3y", "近3年"), ("5y", "近5年"), ("10y", "近10年"),
)
PERFORMANCE_LABELS = {
    "ytd": "今年来", "1m": "近1月", "3m": "近3月", "6m": "近6月",
    "1y": "近1年", "3y": "近3年", "5y": "近5年", "10y": "近10年",
}
STAGE_TABS = (
    ("stage", "阶段涨幅"), ("month", "月度涨幅"),
    ("quarter", "季度涨幅"), ("year", "年度涨幅"),
)
STAGE_DEFS = (
    ("近1周", 5), ("近1月", 21), ("近3月", 63), ("近6月", 126),
    ("近1年", 242), ("近2年", 484), ("近3年", 726), ("近4年", 968),
    ("近5年", 1210), ("近10年", 2428), ("成立来", 99999),
)

METRIC_META = {
    "pe": {"label": "市盈率(PE)", "short": "PE", "suffix": "", "digits": 2,
           "direction": "low", "has_cheap": True},
    "pb": {"label": "市净率(PB)", "short": "PB", "suffix": "", "digits": 2,
           "direction": "low", "has_cheap": True},
    "xilv": {"label": "股息率", "short": "股息率", "suffix": "%", "digits": 2,
             "direction": "high", "has_cheap": True},
    "rp": {"label": "风险溢价(股债)", "short": "风险溢价", "suffix": "%", "digits": 2,
           "direction": "high", "has_cheap": True},
    "roe": {"label": "ROE", "short": "ROE", "suffix": "%", "digits": 2,
            "direction": "asc", "has_cheap": False},
}

_BASE_COLS = ("date", "pe", "pb", "xilv", "roe", "close")
_NUM_COLS = ("pe", "pb", "xilv", "roe", "close", "yield_10y")


def fmt_num(v, digits: int = 2, suffix: str = "") -> str:
    x = as_float(v)
    return "—" if x is None else f"{x:.{digits}f}{suffix}"


def fmt_signed(v, digits: int = 2, suffix: str = "%") -> str:
    x = as_float(v)
    if x is None:
        return "—"
    if x > 0.005:
        return f"+{x:.{digits}f}{suffix}"
    if x < -0.005:
        return f"−{abs(x):.{digits}f}{suffix}"
    return f"{0.0:.{digits}f}{suffix}"


def tone_of(v) -> str:
    """数值 → positive（涨/绿）/ negative（跌/红）/ flat（中性/缺值）。"""
    x = as_float(v)
    if x is None:
        return "flat"
    if x > 0.005:
        return "positive"
    if x < -0.005:
        return "negative"
    return "flat"


def _clean(history) -> pd.DataFrame:
    """规整输入：统一列/日期/数值/排序；空表返回带列空表。"""
    if history is None:
        return pd.DataFrame(columns=[*_BASE_COLS, "source", "fetched_at"])
    if not isinstance(history, pd.DataFrame):
        try:
            history = pd.DataFrame(history)
        except Exception:  # noqa: BLE001
            return pd.DataFrame(columns=[*_BASE_COLS, "source", "fetched_at"])
    out = history.copy()
    for col in ("date", "pe", "pb", "xilv", "roe", "close", "yield_10y",
                "rp_diff", "rp_ratio", "source", "fetched_at"):
        if col not in out.columns:
            out[col] = None
    out["date"] = out["date"].astype(str).str.strip().str.slice(0, 10)
    out = out[out["date"].str.len() == 10]
    if len(out) == 0:
        return pd.DataFrame(columns=["date", "pe", "pb", "xilv", "roe", "close",
                                     "yield_10y", "rp_diff", "rp_ratio",
                                     "source", "fetched_at"])
    for col in _NUM_COLS:
        if not pd.api.types.is_numeric_dtype(out[col]):
            out[col] = pd.to_numeric(out[col], errors="coerce")
    if not out["date"].is_monotonic_increasing:
        out = out.sort_values("date")
    if out["date"].duplicated().any():
        out = out.drop_duplicates("date", keep="last")
    out = sanitize_history_frame(out)
    return out.reset_index(drop=True)


def attach_risk_premium(history) -> pd.DataFrame:
    """由 pe 与 yield_10y 计算风险溢价差值/比值（已有列则保留，不混口径）。

    · 差值 = 100/PE − yield_10y（百分点；两者同按百分数口径）
    · 比值 = (100/PE) ÷ yield_10y（倍数；yield_10y<=0 或 PE<=0 ⇒ 空）
    """
    out = _clean(history)
    if len(out) == 0:
        return out
    has_yield = out["yield_10y"].notna().any()
    if has_yield:
        pe = out["pe"]
        y = out["yield_10y"]
        ey = (100.0 / pe).where(pe > 0)
        out["rp_diff"] = (ey - y).where(ey.notna() & y.notna())
        out["rp_ratio"] = (ey / y).where(ey.notna() & y.notna() & (y > 1e-6))
    else:
        for col in ("rp_diff", "rp_ratio"):
            out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def _clean_yield(bond_yield) -> pd.DataFrame:
    if bond_yield is None:
        return pd.DataFrame(columns=["date", "yield_10y"])
    if not isinstance(bond_yield, pd.DataFrame):
        try:
            bond_yield = pd.DataFrame(bond_yield)
        except Exception:  # noqa: BLE001
            return pd.DataFrame(columns=["date", "yield_10y"])
    if len(bond_yield) == 0 or "date" not in bond_yield.columns:
        return pd.DataFrame(columns=["date", "yield_10y"])
    out = bond_yield.copy()
    if "yield_10y" not in out.columns:
        return pd.DataFrame(columns=["date", "yield_10y"])
    out["date"] = out["date"].astype(str).str.strip().str.slice(0, 10)
    out["yield_10y"] = pd.to_numeric(out["yield_10y"], errors="coerce")
    out = out[out["date"].str.len() == 10].dropna(subset=["yield_10y"])
    if len(out) == 0:
        return pd.DataFrame(columns=["date", "yield_10y"])
    return (out[["date", "yield_10y"]].sort_values("date")
            .drop_duplicates("date", keep="last").reset_index(drop=True))


def join_bond_yield(history, bond_yield) -> pd.DataFrame:
    """把 10Y 国债收益率按日期对齐到历史（向后最多借 7 天，缺则留空）并算风险溢价。"""
    hist = _clean(history).drop(columns=["yield_10y"], errors="ignore")
    yields = _clean_yield(bond_yield)
    if len(hist) == 0:
        return attach_risk_premium(hist)
    if len(yields) == 0:
        hist["yield_10y"] = None
        return attach_risk_premium(hist)
    h = hist.copy()
    h["_dt"] = pd.to_datetime(h["date"], errors="coerce")
    y = yields.copy()
    y["_dt"] = pd.to_datetime(y["date"], errors="coerce")
    y = y.dropna(subset=["_dt"]).sort_values("_dt")
    h = h.dropna(subset=["_dt"]).sort_values("_dt")
    merged = pd.merge_asof(h, y[["_dt", "yield_10y"]], on="_dt",
                           direction="backward",
                           tolerance=pd.Timedelta(BOND_LOOKBACK_DAYS, unit="D"))
    merged = merged.drop(columns=["_dt"]).sort_values("date").reset_index(drop=True)
    return attach_risk_premium(merged)


def prepare_history(history) -> pd.DataFrame:
    """统一入口：规整 + 风险溢价（若输入已有 rp 列则保留）。"""
    return attach_risk_premium(history)


def _shift_date(date_str: str, years: int = 0, months: int = 0) -> str:
    ts = pd.Timestamp(str(date_str)[:10])
    if years:
        ts = ts - pd.DateOffset(years=int(years))
    if months:
        ts = ts - pd.DateOffset(months=int(months))
    return ts.strftime("%Y-%m-%d")


def _slice_prepared(hist, range_key: str = "10") -> pd.DataFrame:
    """对已 `prepare_history` 的历史按窗口切片（不再重复清洗/复制）。"""
    if len(hist) == 0:
        return hist
    key = str(range_key or "10").strip().lower()
    if key in ("all", "", "0"):
        return hist
    years = {"3": 3, "5": 5, "10": 10}.get(key)
    if years is None:
        return hist
    latest = str(hist["date"].iloc[-1])
    cutoff = _shift_date(latest, years=years)
    out = hist[hist["date"] >= cutoff]
    if len(out) == 0:
        out = hist.tail(min(len(hist), years * 242))
    return out.reset_index(drop=True)


def slice_by_range(history, range_key: str = "10") -> pd.DataFrame:
    """按窗口切历史：all/10/5/3（相对最新日期向前 N 年；不足则全取）。"""
    return _slice_prepared(prepare_history(history), range_key)


def metric_meta(metric: str, rp_mode: str = "diff") -> dict:
    key = str(metric or "pb").strip().lower()
    meta = dict(METRIC_META.get(key, METRIC_META["pb"]))
    if key == "rp" and str(rp_mode or "diff").lower() == "ratio":
        meta = dict(meta)
        meta["label"] = "风险溢价(股债·比值)"
        meta["short"] = "风险溢价"
        meta["suffix"] = ""
        meta["digits"] = 2
    return meta


def _raw_metric_value(row: pd.Series, metric: str, rp_mode: str = "diff") -> float | None:
    if metric == "pe":
        return as_float(row.get("pe"))
    if metric == "pb":
        return as_float(row.get("pb"))
    if metric == "xilv":
        return as_float(row.get("xilv"))
    if metric == "roe":
        v = as_float(row.get("roe"))
        return None if v is None else v * 100.0
    if metric == "close":
        return as_float(row.get("close"))
    if metric == "rp":
        col = "rp_ratio" if str(rp_mode or "diff").lower() == "ratio" else "rp_diff"
        return as_float(row.get(col))
    return None


def metric_values(frame: pd.DataFrame, metric: str, rp_mode: str = "diff") -> list:
    """按行返回某指标数值（ROE 换算为百分数；风险溢价按差值/比值）。"""
    if frame is None or len(frame) == 0:
        return []
    metric = str(metric or "pb").strip().lower()
    return [_raw_metric_value(row, metric, rp_mode)
            for _idx, row in frame.iterrows()]


def percentile_rank(value, values) -> float | None:
    """≤ value 的样本占比（%）；空值/空样本返回 None。"""
    v = as_float(value)
    if v is None or values is None:
        return None
    vals = []
    for x in values:
        if isinstance(x, (int, float)) and not isinstance(x, bool):
            fx = float(x)
            if math.isnan(fx) or math.isinf(fx):
                continue
            vals.append(fx)
        else:
            fx = as_float(x)
            if fx is not None:
                vals.append(fx)
    if not vals:
        return None
    cnt = sum(1 for x in vals if x <= v + 1e-12)
    return cnt / len(vals) * 100.0


def quantile(sorted_vals, p: float) -> float:
    """线性插值分位数（sorted_vals 已升序）。"""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    pos = (n - 1) * float(p)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo))


def band_stats(values) -> dict:
    vals = [float(x) for x in (values or []) if as_float(x) is not None]
    if not vals:
        return {"avg": None, "std": None, "p10": None, "p30": None,
                "p70": None, "p90": None, "n": 0}
    s = sorted(vals)
    avg = sum(vals) / len(vals)
    var = sum((x - avg) ** 2 for x in vals) / len(vals)
    return {
        "avg": avg, "std": math.sqrt(var) if len(vals) > 1 else None,
        "p10": quantile(s, 0.10), "p30": quantile(s, 0.30),
        "p70": quantile(s, 0.70), "p90": quantile(s, 0.90), "n": len(vals),
    }


def valuation_band_for_pct(metric: str, pct) -> str:
    """按指标方向把分位映射成估值档位（股息率/风险溢价反向）。"""
    p = as_float(pct)
    if p is None:
        return "na"
    key = str(metric or "").strip().lower()
    expensive = (100.0 - p) if key in ("xilv", "rp") else p
    return band_from_expensive_pct(expensive)


def chart_band_for_metric(metric: str, pct) -> str:
    p = as_float(pct)
    if p is None:
        return "na"
    key = str(metric or "").strip().lower()
    if key == "roe":
        return band_from_expensive_pct(p)
    return valuation_band_for_pct(key, p)


def _align_shell(key: str, range_key: str, snap_value, snap_pct) -> dict:
    return {"metric": key, "range_key": str(range_key or "10"),
            "value": snap_value, "pct": snap_pct, "pct_source": "snapshot",
            "history_pct": None, "history_value": None, "latest_date": "",
            "n": 0, "insufficient": False}


def _metric_series(frame, key: str) -> tuple[list, float | None, str]:
    """列向量化提取指标样本（等价于旧逐行 `_raw_metric_value`，不构造 Series）。"""
    if frame is None or len(frame) == 0 or key not in frame.columns:
        return [], None, ""
    dates = frame["date"].tolist() if "date" in frame.columns else [""] * len(frame)
    try:
        arr = frame[key].to_numpy(dtype=float, na_value=np.nan)
    except Exception:  # noqa: BLE001 —— 非数值坏列再走保守逐值转换
        arr = None
    if arr is not None:
        mask = np.isfinite(arr)
        if not mask.any():
            return [], None, ""
        vals = arr[mask].tolist()
        if key == "roe":
            vals = [v * 100.0 for v in vals]
        last_idx = int(np.flatnonzero(mask)[-1])
        return vals, vals[-1], str(dates[last_idx] or "")
    values = frame[key].tolist()
    vals_all: list[float] = []
    latest_val = None
    latest_date = ""
    for i, raw in enumerate(values):
        v = as_float(raw)
        if v is None:
            continue
        if key == "roe":
            v = v * 100.0
        vals_all.append(v)
        latest_val = v
        latest_date = str(dates[i] or "")
    return vals_all, latest_val, latest_date


def _align_early(key: str, range_key: str, snap_value, snap_pct) -> dict:
    out = _align_shell(key, range_key, snap_value, snap_pct)
    out["pct_source"] = "snapshot" if snap_pct is not None else "missing"
    return out


def _align_from_series(key: str, vals_all, latest_val, latest_date, n_rows, *,
                       range_key: str, snap_value, snap_pct, diff_limit: float,
                       min_points: int, as_of_date: str) -> dict:
    out = _align_shell(key, range_key, snap_value, snap_pct)
    out.update({
        "history_value": latest_val, "latest_date": str(latest_date or ""),
        "n": len(vals_all),
        "insufficient": int(n_rows) < 2400,
    })
    if snap_value is None and latest_val is not None:
        out["value"] = latest_val
    if len(vals_all) < max(2, int(min_points)):
        out["pct_source"] = "snapshot" if snap_pct is not None else "missing"
        return out
    if as_of_date and latest_date and latest_date < str(as_of_date)[:10]:
        out["pct_source"] = "snapshot" if snap_pct is not None else "missing"
        return out
    rank_value = snap_value if snap_value is not None else latest_val
    hist_pct = percentile_rank(rank_value, vals_all)
    out["history_pct"] = hist_pct
    if hist_pct is None:
        out["pct_source"] = "snapshot" if snap_pct is not None else "missing"
        return out
    if snap_pct is not None and abs(hist_pct - snap_pct) > float(diff_limit) + 1e-9:
        out["pct"] = snap_pct
        out["pct_source"] = "snapshot_fallback"
        return out
    out["pct"] = hist_pct
    out["pct_source"] = "history"
    return out


def _align_on_window(key: str, rng, *, range_key: str, snap_value, snap_pct,
                     diff_limit: float, min_points: int, as_of_date: str) -> dict:
    """在同一份已切片历史上完成单指标分位对齐（供单指标/多指标复用）。"""
    if rng is None or key not in ("pe", "pb", "xilv", "roe"):
        return _align_early(key, range_key, snap_value, snap_pct)
    vals_all, latest_val, latest_date = _metric_series(rng, key)
    return _align_from_series(
        key, vals_all, latest_val, latest_date, len(rng),
        range_key=range_key, snap_value=snap_value, snap_pct=snap_pct,
        diff_limit=diff_limit, min_points=min_points, as_of_date=as_of_date)


def build_percentile_context(history, range_key: str = "10", *,
                             already_clean: bool = False) -> dict:
    """预处理一份历史在指定窗口的各指标样本，供多行/跨分类复用。

    返回 {"range_key", "empty", "n_rows", "insufficient", "series"}；
    `series[metric]` 为 `{"vals", "latest_val", "latest_date"}`。
    口径与 `align_percentile` / `slice_by_range` 完全一致；
    `already_clean=True` 仅允许传入 `load_history` 已规整的表（日期/数值/排序去重），
    供服务层避免重复清洗（缺省仍走完整 `prepare_history`）。
    """
    key = str(range_key or "10")
    hist = history if already_clean else prepare_history(history)
    if hist is None or len(hist) == 0:
        return {"range_key": key, "empty": True, "n_rows": 0,
                "insufficient": False, "series": {}}
    rng = _slice_prepared(hist, key)
    series = {}
    for metric in ("pe", "pb", "xilv", "roe"):
        vals_all, latest_val, latest_date = _metric_series(rng, metric)
        series[metric] = {"vals": vals_all, "latest_val": latest_val,
                          "latest_date": latest_date}
    return {"range_key": key, "empty": False, "n_rows": len(rng),
            "insufficient": len(rng) < 2400, "series": series}


def align_percentile(metric: str, history, snapshot_value=None,
                     snapshot_pct=None, range_key: str = "10",
                     diff_limit: float = PERCENTILE_DIFF_LIMIT,
                     min_points: int = MIN_HISTORY_POINTS,
                     as_of_date: str = "") -> dict:
    """主列表与详情头卡共用的分位对齐 helper。

    · 本地历史可用（样本 ≥ min_points、不过期）⇒ 用本地历史重算分位；
    · 与快照接口分位差 > diff_limit 个百分点 ⇒ 回退快照分位（snapshot_fallback）；
    · 历史缺失/样本不足/滞后于快照数据日 ⇒ 回退快照分位（snapshot）；
    · 两者都无 ⇒ pct=None（missing）。
    """
    key = str(metric or "").strip().lower()
    snap_value = as_float(snapshot_value)
    snap_pct = as_float(snapshot_pct)
    hist = prepare_history(history)
    if len(hist) == 0 or key not in ("pe", "pb", "xilv", "roe"):
        return _align_early(key, range_key, snap_value, snap_pct)
    rng = _slice_prepared(hist, range_key)
    return _align_on_window(
        key, rng, range_key=range_key, snap_value=snap_value, snap_pct=snap_pct,
        diff_limit=diff_limit, min_points=min_points, as_of_date=as_of_date)


def align_row_with_context(row: dict | None, context: dict,
                           range_key: str = "10",
                           diff_limit: float = PERCENTILE_DIFF_LIMIT,
                           min_points: int = MIN_HISTORY_POINTS) -> dict:
    """主列表行：基于 `build_percentile_context` 的预处理窗口对齐一行的 PE/PB/股息率分位。"""
    src = row or {}
    out = dict(src)
    sources: dict[str, str] = {}
    recalc: dict[str, float | None] = {}
    if str(src.get("kind") or "index") != "index" or src.get("not_applicable"):
        out["pct_source"] = sources
        out["pct_source_main"] = ""
        out["pct_recalc"] = recalc
        return out
    ctx = context if isinstance(context, dict) else {}
    as_of = str(src.get("update_time") or "")[:10]
    if ctx.get("empty"):
        for metric in ("pe", "pb", "xilv"):
            res = _align_early(metric, range_key,
                               as_float(src.get(metric)),
                               as_float(src.get(f"{metric}_pct")))
            out[f"{metric}_pct"] = res.get("pct")
            sources[metric] = str(res.get("pct_source") or "snapshot")
            recalc[metric] = res.get("history_pct")
        out["pct_source"] = sources
        out["pct_source_main"] = sources.get(main_metric(src), "")
        out["pct_recalc"] = recalc
        return out
    n_rows = int(ctx.get("n_rows") or 0)
    series_map = ctx.get("series") or {}
    for metric in ("pe", "pb", "xilv"):
        s = series_map.get(metric) or {}
        res = _align_from_series(
            metric, s.get("vals") or [], s.get("latest_val"),
            s.get("latest_date") or "", n_rows, range_key=range_key,
            snap_value=as_float(src.get(metric)),
            snap_pct=as_float(src.get(f"{metric}_pct")),
            diff_limit=diff_limit, min_points=min_points, as_of_date=as_of)
        out[f"{metric}_pct"] = res.get("pct")
        sources[metric] = str(res.get("pct_source") or "snapshot")
        recalc[metric] = res.get("history_pct")
    out["pct_source"] = sources
    out["pct_source_main"] = sources.get(main_metric(src), "")
    out["pct_recalc"] = recalc
    return out


def align_row_percentiles(row: dict | None, history,
                          range_key: str = "10",
                          diff_limit: float = PERCENTILE_DIFF_LIMIT,
                          min_points: int = MIN_HISTORY_POINTS) -> dict:
    """主列表行：用本地历史重算 PE/PB/股息率分位并带回退来源（不改原始数值）。"""
    context = build_percentile_context(history, range_key)
    return align_row_with_context(
        row, context, range_key=range_key, diff_limit=diff_limit,
        min_points=min_points)


def header_payload(row: dict | None, history, range_key: str = "10",
                   diff_limit: float = PERCENTILE_DIFF_LIMIT) -> dict:
    """详情头卡：名称/代码/角标/等级/主指标值/分位/中性说明/数据日期。"""
    row = row or {}
    name = str(row.get("name") or row.get("code") or "—")
    code = str(row.get("code") or "")
    metric = main_metric(row)
    meta = metric_meta(metric)
    rec = str(row.get("recommand") or "").strip().lower()
    rec_label = {"pb": "荐PB", "xilv": "荐股息"}.get(rec, "")
    as_of = str(row.get("update_time") or "")[:10]
    if row.get("not_applicable"):
        align = {"value": row.get(metric), "pct": None, "pct_source": "snapshot",
                 "history_pct": None, "insufficient": False}
    else:
        align = align_percentile(
            metric, history, snapshot_value=row.get(metric),
            snapshot_pct=row.get(f"{metric}_pct"), range_key=range_key,
            diff_limit=diff_limit, as_of_date=as_of)
    pct = as_float(align.get("pct"))
    band = "na" if row.get("not_applicable") else valuation_band_for_pct(metric, pct)
    level = BAND_LABELS.get(band, "估值不适用")
    value = as_float(align.get("value"))
    if value is None:
        value = as_float(row.get(metric))
    insufficient = bool(row.get("insufficient"))
    start_date = str(row.get("start_date") or "")
    if row.get("not_applicable"):
        desc = "该指数不适用 PE / PB / 股息率估值口径（数据缺失显示「—」，不填 0）。"
    elif pct is None:
        desc = f"近 10 年来看，{name} {meta['short']} 暂无足够历史数据，估值等级：{level}。"
    else:
        desc = (f"近 10 年来看，{name} {meta['short']} 处于历史 {pct:.2f}% 分位，"
                f"估值等级：{level}（数据更新：{as_of or '—'}）。")
    note = "历史分位只反映过去 10 年的统计位置，不预测未来收益；数据缺失/不适用时显示「—」，不填 0。"
    if insufficient:
        note += f" 该指数成立不足 10 年，按全部历史（起始于 {start_date or '—'}）计算。"
    if align.get("pct_source") == "snapshot_fallback":
        note += " 本地历史重算与快照分位差异超过 5 个百分点，已回退快照分位。"
    return {
        "name": name, "code": code, "kind": str(row.get("kind") or "index"),
        "recommand": rec, "recommand_label": rec_label,
        "main_metric": metric, "metric_label": meta["short"],
        "metric_name": meta["label"], "unit": meta["suffix"],
        "value": value, "pct": pct, "band": band, "level": level,
        "pct_source": str(align.get("pct_source") or "snapshot"),
        "history_pct": align.get("history_pct"),
        "desc": desc, "note": note,
        "update_time": as_of or str(row.get("update_time") or ""),
        "source": str(row.get("source") or ""),
        "stale": bool(row.get("stale")), "insufficient": insufficient,
        "start_date": start_date, "not_applicable": bool(row.get("not_applicable")),
        "range_key": str(range_key or "10"),
    }


def metric_chart_payload(history, metric: str = "pb", range_key: str = "10",
                         rp_mode: str = "diff") -> dict:
    """估值走势 / ROE 图表数据：区间内样本、5 档分位统计、均值/标准差/70MA。"""
    key = str(metric or "pb").strip().lower()
    meta = metric_meta(key, rp_mode)
    df = slice_by_range(history, range_key)
    rows = []
    values = []
    closes = []
    for _idx, row in df.iterrows():
        v = _raw_metric_value(row, key, rp_mode)
        if v is None:
            continue
        c = as_float(row.get("close"))
        rows.append({"date": str(row.get("date") or ""), "value": v, "close": c})
        values.append(v)
        closes.append(c)
    if not rows:
        return {"empty": True, "metric": key, "rp_mode": str(rp_mode or "diff"),
                "meta": meta, "rows": [], "latest": None, "avg": None, "std": None,
                "p10": None, "p30": None, "p70": None, "p90": None,
                "pct": None, "band": "na", "first_date": "", "last_date": "",
                "range_n": 0, "has_close": False, "n": 0}
    stats = band_stats(values)
    latest = values[-1]
    pct = percentile_rank(latest, values)
    band = chart_band_for_metric(key, pct)
    ma70 = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= 70:
            running -= values[i - 70]
        ma70.append((running / 70.0) if i >= 69 else None)
    for i, item in enumerate(rows):
        item["ma70"] = ma70[i]
    has_close = any(c is not None for c in closes)
    return {
        "empty": False, "metric": key, "rp_mode": str(rp_mode or "diff"),
        "meta": meta, "rows": rows, "latest": latest,
        "avg": stats["avg"], "std": stats["std"],
        "p10": stats["p10"], "p30": stats["p30"],
        "p70": stats["p70"], "p90": stats["p90"],
        "pct": pct, "band": band,
        "first_date": rows[0]["date"], "last_date": rows[-1]["date"],
        "range_n": len(rows), "has_close": has_close, "n": stats["n"],
    }


def _valid_close_rows(history) -> pd.DataFrame:
    hist = prepare_history(history)
    if len(hist) == 0:
        return hist
    out = hist[hist["close"].notna() & (hist["close"] > 0)]
    return out.reset_index(drop=True)


def quote_payload(history, range_key: str = "1y") -> dict:
    """指数行情卡：最新收盘/当日涨跌/涨跌幅/数据日期 + 日线收盘走势。"""
    df = _valid_close_rows(history)
    if len(df) == 0:
        return {"ok": False, "latest_date": "", "latest_close": None,
                "prev_close": None, "change": None, "change_pct": None,
                "series": [], "first_date": "", "range_key": str(range_key or "1y")}
    last = df.iloc[-1]
    latest_close = as_float(last.get("close"))
    latest_date = str(last.get("date") or "")
    prev_close = as_float(df["close"].iloc[-2]) if len(df) >= 2 else None
    change = (latest_close - prev_close
              if latest_close is not None and prev_close is not None else None)
    change_pct = ((latest_close / prev_close - 1.0) * 100.0
                  if change is not None and prev_close else None)
    key = str(range_key or "1y").strip().lower()
    years = {"1y": 1, "3y": 3, "10y": 10}.get(key, 1)
    cutoff = _shift_date(latest_date, years=years)
    sub = df[df["date"] >= cutoff]
    if len(sub) == 0:
        sub = df
    series = [{"date": str(r.get("date") or ""), "close": as_float(r.get("close"))}
              for _i, r in sub.iterrows()]
    return {"ok": True, "latest_date": latest_date, "latest_close": latest_close,
            "prev_close": prev_close, "change": change, "change_pct": change_pct,
            "series": series, "first_date": series[0]["date"],
            "range_key": key, "range_n": len(series)}


def _perf_cutoff(latest_date: str, range_key: str) -> str:
    key = str(range_key or "ytd").strip().lower()
    if key == "ytd":
        return f"{latest_date[:4]}-01-01"
    if key in ("1m", "3m", "6m"):
        return _shift_date(latest_date, months={"1m": 1, "3m": 3, "6m": 6}[key])
    if key in ("1y", "3y", "5y", "10y"):
        return _shift_date(latest_date, years={"1y": 1, "3y": 3, "5y": 5, "10y": 10}[key])
    return latest_date


def performance_payload(history, range_key: str = "ytd") -> dict:
    """指数业绩：区间收益/最大回撤/净值与回撤序列（区间前一日为基期）。"""
    df = _valid_close_rows(history)
    key = str(range_key or "ytd").strip().lower()
    label = PERFORMANCE_LABELS.get(key, "今年来")
    if len(df) == 0:
        return {"ok": False, "range_key": key, "label": label, "return_pct": None,
                "max_drawdown": None, "base_close": None, "last_close": None,
                "start_date": "", "end_date": "", "n_days": 0, "series": []}
    latest_date = str(df["date"].iloc[-1])
    cutoff = _perf_cutoff(latest_date, key)
    hits = df.index[df["date"] >= cutoff].tolist()
    start_idx = hits[0] if hits else len(df) - 1
    if start_idx > 0:
        start_idx -= 1            # 取区间前一日为基期（区间起点只作展示时首行）
    sub = df.iloc[start_idx:].reset_index(drop=True)
    base = as_float(sub["close"].iloc[0])
    last_close = as_float(sub["close"].iloc[-1])
    series = []
    peak = None
    max_dd = None
    if base and base > 0:
        for _i, r in sub.iterrows():
            close = as_float(r.get("close"))
            if close is None:
                continue
            net = close / base * 100.0
            peak = net if peak is None else max(peak, net)
            dd = (net / peak - 1.0) * 100.0 if peak else None
            if dd is not None:
                max_dd = dd if max_dd is None else min(max_dd, dd)
            series.append({"date": str(r.get("date") or ""),
                           "net": net, "drawdown": dd, "close": close})
    total_ret = ((last_close / base - 1.0) * 100.0
                 if base and last_close is not None else None)
    return {
        "ok": bool(series), "range_key": key, "label": label,
        "return_pct": total_ret, "max_drawdown": max_dd,
        "base_close": base, "last_close": last_close,
        "start_date": series[0]["date"] if series else "",
        "end_date": series[-1]["date"] if series else "",
        "n_days": max(0, len(series) - 1), "series": series,
    }


def _calc_stage_slice(closes: list[float], start_idx: int) -> tuple:
    n = len(closes)
    start_idx = max(0, min(n - 1, int(start_idx)))
    base_idx = max(0, start_idx - 1)
    base = closes[base_idx]
    end = closes[-1]
    up = down = 0
    for i in range(base_idx + 1, n):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            up += 1
        elif diff < 0:
            down += 1
    pct = ((end / base - 1.0) * 100.0) if base else None
    return pct, up, down


def stage_payload(history, kind: str = "stage") -> list[dict]:
    """阶段涨幅/月度/季度/年度：涨跌幅 + 上涨天数 + 下跌天数（日收盘口径）。"""
    df = _valid_close_rows(history)
    if len(df) == 0:
        return []
    dates = [str(x) for x in df["date"].tolist()]
    closes = [float(x) for x in df["close"].tolist()]
    kind = str(kind or "stage").strip().lower()
    if kind == "stage":
        out = []
        n = len(closes)
        for label, days in STAGE_DEFS:
            start_idx = max(0, n - int(days))
            pct, up, down = _calc_stage_slice(closes, start_idx)
            out.append({"label": label, "pct": pct, "up": up, "down": down})
        last_year = dates[-1][:4]
        ytd_idx = next((i for i, d in enumerate(dates) if d[:4] == last_year),
                       len(dates) - 1)
        pct, up, down = _calc_stage_slice(closes, ytd_idx)
        out.insert(len(out) - 1, {"label": "今年来", "pct": pct, "up": up, "down": down})
        return out
    groups = []
    cur_key = ""
    cur_start = cur_end = 0
    for i, d in enumerate(dates):
        y = d[:4]
        mo = int(d[5:7]) if len(d) >= 7 and d[5:7].isdigit() else 1
        if kind == "month":
            key = d[:7]
        elif kind == "quarter":
            key = f"{y}Q{(mo - 1) // 3 + 1}"
        else:
            key = y
        if key != cur_key:
            if cur_key:
                groups.append((cur_key, cur_start, cur_end))
            cur_key, cur_start, cur_end = key, i, i
        else:
            cur_end = i
    if cur_key:
        groups.append((cur_key, cur_start, cur_end))
    out = []
    for key, start_idx, end_idx in reversed(groups):
        base_idx = max(0, start_idx - 1)
        base = closes[base_idx]
        end = closes[end_idx]
        pct = ((end / base - 1.0) * 100.0) if base else None
        up = down = 0
        for i in range(start_idx, end_idx + 1):
            prev = closes[i - 1] if i > 0 else closes[i]
            diff = closes[i] - prev
            if diff > 0:
                up += 1
            elif diff < 0:
                down += 1
        out.append({"label": key, "pct": pct, "up": up, "down": down})
    return out


def info_payload(history, row: dict | None = None) -> list[dict]:
    """估值信息表 6 行：指标 / 平均值(近10年) / 最新值 / 当前百分位。"""
    row = row or {}
    df = slice_by_range(history, "10")
    if len(df) == 0:
        df = prepare_history(history)
    last = df.iloc[-1] if len(df) else None
    rec = str(row.get("recommand") or "").strip().lower()
    pb_hint = "越低越便宜 · 当前主指标（荐PB）" if rec == "pb" else "越低越便宜"
    specs = (
        ("pe", "市盈率 PE(TTM)", "越低越便宜（PE 分位低→绿，高→红）", "", "band"),
        ("pb", "市净率 PB(LF)", pb_hint, "", "band"),
        ("xilv", "股息率", "越高越便宜（方向反向：高分位绿、低分位红）", "%", "band"),
        ("rp", "风险溢价（股债）", "1/PE − 10Y 国债（差值主口径）；走势图可切换差值 / 比值", "%", "band"),
        ("roe", "ROE", "净资产收益率（历史分位）", "%", "neutral"),
        ("close", "收盘价", "指数点位 · 不计算估值百分位", "", "na"),
    )
    out = []
    for key, name, hint, suffix, pct_style in specs:
        vals = []
        for _i, r in df.iterrows():
            v = _raw_metric_value(r, key, "diff")
            if v is not None:
                vals.append(v)
        avg = (sum(vals) / len(vals)) if vals else None
        latest = _raw_metric_value(last, key, "diff") if last is not None else None
        pct = percentile_rank(latest, vals) if pct_style != "na" else None
        if pct_style == "neutral":
            band = "neutral"
        elif pct_style == "na" or pct is None:
            band = "na"
        else:
            band = valuation_band_for_pct(key, pct)
        out.append({"key": key, "name": name, "hint": hint,
                    "avg": avg, "latest": latest, "pct": pct,
                    "pct_style": pct_style, "band": band, "suffix": suffix})
    return out
