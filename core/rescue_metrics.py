"""救市监测 · 纯计算（市场平均担保比例 / 阈值状态 / 趋势 / 参考事件对照）。

口径（2026-12-19 P0 验证）：
  · 指标：东方财富数据中心披露的「平均维持担保比例」（%），是账户/投资者平均口径；
    不由担保物总价值 ÷ 融资余额重算，且缺失保持缺失、不填 0；
  · 历史观察区间（用户提供参考）：230%~240% 附近为历史救市/宽基放量观察区；
    >260% 偏安全；240%~260% 为关注区；≤230% 为极值高压力区；
  · 这是宏观杠杆压力/外部事件触发层的**行为参照**，不是交易信号，
    样本少、非必然规律、非投资建议。
"""
from __future__ import annotations

from datetime import datetime
import re

import numpy as np
import pandas as pd

__all__ = [
    "RESCUE_RULES_VERSION", "RESCUE_RULES", "RESCUE_STATES",
    "classify_rescue_state", "summarize_margin_series",
    "enrich_rescue_events", "detect_pressure_episodes",
]

RESCUE_RULES_VERSION = "rescue_rules_v1"
RESCUE_RULES: dict = {
    "version": RESCUE_RULES_VERSION,
    "ratio_deep_line": 230.0,     # ≤230% 高压力区
    "ratio_trigger_line": 240.0,  # 230%~240% 压力敏感区
    "ratio_safe_line": 260.0,     # >260% 缓冲区；240%~260% 观察区
    "short_window": 5,            # 5 个交易日变化
    "trend_window": 20,           # 20 个交易日趋势
    "min_history_days": 60,
    "threshold_names": {
        "ratio_deep_line": "高压阈值",
        "ratio_trigger_line": "敏感阈值",
        "ratio_safe_line": "缓冲阈值",
    },
    # 自动压力区段识别参数（数据驱动、零人工维护）
    "episode_threshold": 240.0,
    "episode_merge_gap_days": 10,
    "episode_min_days": 2,
}

RESCUE_STATES: dict = {
    "rescue_deep": {"label": "高压力区", "short": "≤230%", "tone": "negative",
                    "desc": "担保比例处于历史低位，两融强平压力较高"},
    "trigger_zone": {"label": "压力敏感区", "short": "230%~240%", "tone": "warning",
                     "desc": "历史观察中汇金加大宽基 ETF 买入的区间附近"},
    "watch": {"label": "观察区", "short": "240%~260%", "tone": "warning",
              "desc": "高于敏感区间，仍需观察变化趋势"},
    "safe": {"label": "缓冲区", "short": ">260%", "tone": "positive",
             "desc": "高于敏感区间，担保比例缓冲较充足"},
    "unknown": {"label": "数据不足", "short": "—", "tone": "neutral",
                "desc": "暂无可用的平均维持担保比例数据"},
}


def _to_date_str(v) -> str:
    if v is None:
        return ""
    try:
        if hasattr(v, "strftime"):
            return v.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        pass
    s = str(v).strip()
    if s.lower() in ("nan", "nat", "none", "null", ""):
        return ""
    s = s[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return ""
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return ""
    return s


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x or not np.isfinite(x):
        return None
    return x


def classify_rescue_state(ratio, rules: dict | None = None) -> dict:
    """按阈值划分状态：返回 `{key, label, short, tone, desc, ratio, ...}`。"""
    r = {**RESCUE_RULES, **(rules or {})}
    val = _num(ratio)
    if val is None:
        st = dict(RESCUE_STATES["unknown"])
        st.update({"key": "unknown", "ratio": None})
        return st
    deep = float(r["ratio_deep_line"])
    trig = float(r["ratio_trigger_line"])
    safe = float(r["ratio_safe_line"])
    if val <= deep:
        key = "rescue_deep"
    elif val <= trig:
        key = "trigger_zone"
    elif val <= safe:
        key = "watch"
    else:
        key = "safe"
    st = dict(RESCUE_STATES[key])
    st.update({"key": key, "ratio": round(val, 4)})
    return st


def _clean_series(df) -> pd.DataFrame:
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=["date", "avg_guarantee_ratio",
                                     "fin_balance", "loan_balance", "fin_buy_amt",
                                     "total_guarantee"])
    out = pd.DataFrame(df).copy()
    if "date" not in out.columns:
        return pd.DataFrame(columns=["date", "avg_guarantee_ratio"])
    out["date"] = out["date"].map(_to_date_str)
    out = out.loc[out["date"] != ""].copy()
    for col in ("avg_guarantee_ratio", "fin_balance", "loan_balance",
                "fin_buy_amt", "total_guarantee"):
        if col not in out.columns:
            out[col] = np.nan
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    return out


def _pct_rank(value: float, values: np.ndarray) -> float | None:
    if values is None or len(values) == 0 or value is None or value != value:
        return None
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return None
    return float((arr <= value).mean() * 100.0)


def summarize_margin_series(df, rules: dict | None = None,
                            as_of: str = "") -> dict:
    """汇总市场平均担保比例：最新值/变化/趋势/状态/阈值距离/历史分布。"""
    r = {**RESCUE_RULES, **(rules or {})}
    clean = _clean_series(df)
    if as_of:
        clean = clean.loc[clean["date"] <= str(as_of)[:10]].reset_index(drop=True)
    if len(clean) == 0:
        return {
            "ok": False, "reason": "暂无两融账户统计（市场平均担保比例）数据",
            "rule_version": str(r["version"]), "rules": r,
            "state": classify_rescue_state(None, r),
            "latest": None,
        }
    # 只保留有比例值的行来做趋势/分布；金额字段单独可缺失
    s = clean[["date", "avg_guarantee_ratio"]].dropna().reset_index(drop=True)
    if len(s) == 0:
        return {
            "ok": False, "reason": "平均维持担保比例字段全部缺失",
            "rule_version": str(r["version"]), "rules": r,
            "state": classify_rescue_state(None, r),
            "latest": None,
            "rows_total": int(len(clean)),
            "rows_with_ratio": 0,
        }
    vals = s["avg_guarantee_ratio"].astype(float)
    dates = s["date"].astype(str)
    latest_val = float(vals.iloc[-1])
    latest_date = str(dates.iloc[-1])
    state = classify_rescue_state(latest_val, r)

    def _change(window: int) -> float | None:
        if len(vals) > window:
            return float(vals.iloc[-1] - vals.iloc[-1 - window])
        return None

    short_w = int(r["short_window"])
    trend_w = int(r["trend_window"])
    chg_1d = float(vals.iloc[-1] - vals.iloc[-2]) if len(vals) >= 2 else None
    chg_short = _change(short_w)
    chg_trend = _change(trend_w)
    direction = "flat"
    if chg_trend is not None:
        if chg_trend <= -1.0:
            direction = "down"
        elif chg_trend >= 1.0:
            direction = "up"

    def _win_values(n: int) -> np.ndarray:
        return vals.iloc[-n:].to_numpy(dtype=float) if len(vals) else np.array([])

    all_arr = vals.to_numpy(dtype=float)
    w250 = _win_values(250)
    w60 = _win_values(60)
    trig = float(r["ratio_trigger_line"])
    deep = float(r["ratio_deep_line"])
    safe = float(r["ratio_safe_line"])
    # 连续低于阈值/连续下行
    below_trig_streak = 0
    for v in reversed(vals.to_numpy(dtype=float)):
        if v <= trig:
            below_trig_streak += 1
        else:
            break
    down_streak = 0
    for i in range(len(vals) - 1, 0, -1):
        if vals.iloc[i] < vals.iloc[i - 1]:
            down_streak += 1
        else:
            break
    latest_row = clean.iloc[-1].to_dict()
    return {
        "ok": True,
        "rule_version": str(r["version"]),
        "rules": r,
        "date": latest_date,
        "latest": round(latest_val, 4),
        "ratio": round(latest_val, 4),
        "state": state,
        "change_1d": round(chg_1d, 4) if chg_1d is not None else None,
        "change_5d": round(chg_short, 4) if chg_short is not None else None,
        "change_20d": round(chg_trend, 4) if chg_trend is not None else None,
        "trend_direction": direction,
        "down_streak": int(down_streak),
        "below_trigger_streak": int(below_trig_streak),
        "distance_to_trigger": round(latest_val - trig, 4),
        "distance_to_deep": round(latest_val - deep, 4),
        "distance_to_safe": round(latest_val - safe, 4),
        "percentile": round(_pct_rank(latest_val, all_arr) or 0.0, 2)
        if all_arr.size else None,
        "percentile_250": round(_pct_rank(latest_val, w250) or 0.0, 2)
        if w250.size else None,
        "min_all": round(float(np.min(all_arr)), 4) if all_arr.size else None,
        "max_all": round(float(np.max(all_arr)), 4) if all_arr.size else None,
        "min_60": round(float(np.min(w60)), 4) if w60.size else None,
        "max_60": round(float(np.max(w60)), 4) if w60.size else None,
        "min_250": round(float(np.min(w250)), 4) if w250.size else None,
        "max_250": round(float(np.max(w250)), 4) if w250.size else None,
        "history_start": str(dates.iloc[0]),
        "history_end": str(dates.iloc[-1]),
        "days_total": int(len(s)),
        "days_le_trigger": int((vals <= trig).sum()),
        "days_le_deep": int((vals <= deep).sum()),
        "pct_le_trigger": round(float((vals <= trig).mean() * 100.0), 2) if len(s) else None,
        "pct_le_deep": round(float((vals <= deep).mean() * 100.0), 2) if len(s) else None,
        "rows_total": int(len(clean)),
        "rows_with_ratio": int(len(s)),
        "latest_metrics": {
            "fin_balance": _num(latest_row.get("fin_balance")),
            "loan_balance": _num(latest_row.get("loan_balance")),
            "fin_buy_amt": _num(latest_row.get("fin_buy_amt")),
            "total_guarantee": _num(latest_row.get("total_guarantee")),
        },
    }


def detect_pressure_episodes(df, rules: dict | None = None,
                             threshold: float | None = None,
                             merge_gap: int | None = None,
                             min_days: int | None = None,
                             as_of: str = "") -> list[dict]:
    """自动识别「压力区段」（数据驱动、零人工维护，替代长期人工维护事件表）。

    定义：平均维持担保比例 <= threshold（默认 240%）的连续交易日；若相邻两段间隔
    <= merge_gap 个交易日（默认 10）则合并为一段（过滤单日噪声）；只保留
    >= min_days（默认 2）个交易日的区段。返回按 start 升序的区段列表：
      `{index, start, end, days, min_ratio, min_date, active}`
    最后一段若延续到序列末尾标记 active=True（避免把进行中的区段写成已完成）。
    """
    r = {**RESCUE_RULES, **(rules or {})}
    th = float(threshold if threshold is not None else r.get("episode_threshold", 240.0))
    gap = int(merge_gap if merge_gap is not None else r.get("episode_merge_gap_days", 10))
    min_n = int(min_days if min_days is not None else r.get("episode_min_days", 2))
    clean = _clean_series(df)
    if as_of:
        clean = clean.loc[clean["date"] <= str(as_of)[:10]].reset_index(drop=True)
    rows = [(str(d), float(v)) for d, v in
            zip(clean["date"], clean["avg_guarantee_ratio"]) if v == v]
    if not rows:
        return []
    raw_eps: list[list[tuple[int, str, float]]] = []
    cur: list[tuple[int, str, float]] = []
    last_i: int | None = None
    for i, (d, v) in enumerate(rows):
        if v <= th:
            if cur and last_i is not None and i - last_i > gap:
                raw_eps.append(cur)
                cur = []
            cur.append((i, d, v))
            last_i = i
    if cur:
        raw_eps.append(cur)
    out: list[dict] = []
    n = len(rows)
    for ep in raw_eps:
        if len(ep) < max(1, min_n):
            continue
        min_item = min(ep, key=lambda x: x[2])
        start_i, end_i = ep[0][0], ep[-1][0]
        out.append({
            "index": len(out) + 1,
            "start": ep[0][1],
            "end": ep[-1][1],
            "days": int(len(ep)),
            "min_ratio": round(float(min_item[2]), 4),
            "min_date": str(min_item[1]),
            "active": bool(end_i >= n - 1),
        })
    return out


def enrich_rescue_events(df, events=None, rules: dict | None = None) -> list[dict]:
    """给人工参考事件附上当日/最近可得交易日的担保比例与状态。"""
    r = {**RESCUE_RULES, **(rules or {})}
    clean = _clean_series(df)
    s = clean[["date", "avg_guarantee_ratio"]].dropna().reset_index(drop=True)
    dates = s["date"].astype(str).tolist() if len(s) else []
    vals = s["avg_guarantee_ratio"].astype(float).tolist() if len(s) else []
    result: list[dict] = []
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        target = str(ev.get("date") or "")[:10]
        item = dict(ev)
        item["date"] = target
        item["ratio"] = None
        item["ratio_date"] = ""
        item["change_1d"] = None
        item["state"] = classify_rescue_state(None, r)
        if target and dates:
            # 事件日精确匹配，否则取 <= 事件的最近交易日（as-of；不取未来）
            idx = None
            for i, d in enumerate(dates):
                if d == target:
                    idx = i
                    break
            if idx is None:
                eligible = [i for i, d in enumerate(dates) if d <= target]
                if eligible:
                    idx = eligible[-1]
            if idx is not None:
                item["ratio"] = round(float(vals[idx]), 4)
                item["ratio_date"] = dates[idx]
                item["state"] = classify_rescue_state(vals[idx], r)
                if idx > 0:
                    item["change_1d"] = round(float(vals[idx] - vals[idx - 1]), 4)
        result.append(item)
    result.sort(key=lambda x: (str(x.get("date") or ""),))
    return result
