"""宽基 ETF 份额专题 · 成本跟踪纯计算（★2.53 / ETF-COST-TRACKING P0-P1 初始）。

范围：
  · 份额/净值事件规整（拆分/折算/合并识别 + 净申赎金额 + VWAP）；
  · 全池累计净流入曲线 → 自动波次轮次（滚动 252 日均规模 8% 反转 + 出货 30% 关闭）；
  · 轮次成本/浮盈亏/成本偏离（净申赎份额单位法，NAV/VWAP 双口径；与用户参考截图口径一致）；
  · 已完成轮次的出金行为（per-ETF 配对进出收益分布，等权中位/分位 + 金额加权）。

纪律：纯计算，不联网、不依赖 Qt、不读用户目录；缺失不填 0、不编造；默认参数来自
2026-12-19 本机 2018-01-02~2026-12-17 全池原型校准，可在规则 dict 中覆盖。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

__all__ = [
    "COST_ROUND_RULES", "COST_RULES_VERSION",
    "prepare_etf_flow_frame", "pool_daily_flow", "detect_pool_rounds",
    "compute_round_cost", "compute_exit_behavior",
    "exit_position_vs_history",
]

COST_RULES_VERSION = "etf_cost_rules_v1"
COST_ROUND_RULES: dict = {
    "version": COST_RULES_VERSION,
    "round_threshold_pct": 8.0,    # 反转阈值：滚动 252 日均 AUM 的 8%
    "scale_window": 252,           # 规模基准：252 交易日均 AUM
    "scale_min_periods": 60,
    "close_ratio": 0.30,           # 出货回撤 ≥ 本轮累计净流入 30% 才关闭轮次
    "min_round_days": 20,          # 轮次最短交易日数（防极短噪声）
}


def _num(series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _merge_rules(rules: dict | None) -> dict:
    out = dict(COST_ROUND_RULES)
    if isinstance(rules, dict):
        for key in out:
            if key in rules and rules.get(key) is not None:
                out[key] = rules[key]
    return out


def _date_str(value) -> str:
    text = str(value or "").strip().replace("/", "-")
    return text[:10] if len(text) >= 10 else text


def prepare_etf_flow_frame(frame, code: str = "", index: str = "") -> pd.DataFrame:
    """单只 ETF 份额+行情 → 规整日表（含拆分调整、净申赎金额、VWAP）。

    输入列：`date, shares, nav`（必需）；可选 `amount, volume, close, name, code, index`。
    · 拆分/折算/合并：份额与净值反向大幅变化且 `r_sh*r_nav≈1`（0.85~1.15）时，
      当日把前一日份额按 `r_sh` 换算到新份额单位，真实净申购 = shares - prev_shares*r_sh；
      拆分日仍保留标志 `split_day=True`，不制造假巨额流入/流出；
    · NAV 缺失时退回收盘价并标 `nav_fallback`；VWAP=成交额/成交量，缺失退收盘价并标
      `vwap_fallback`；仍缺则 None，不填 0；
    · `net_sub_yi = shares_diff × nav_used / 1e8`（亿元），`aum_yi = shares × nav_used /1e8`。
    """
    if frame is None or len(frame) == 0:
        return pd.DataFrame()
    df = pd.DataFrame(frame).copy()
    if "date" not in df.columns or "shares" not in df.columns or "nav" not in df.columns:
        return pd.DataFrame()
    df["date"] = df["date"].map(_date_str)
    parsed = pd.to_datetime(df["date"], format="%Y-%m-%d", errors="coerce")
    df = df.loc[parsed.notna()].copy()
    if len(df) == 0:
        return pd.DataFrame()
    df["date"] = parsed.loc[parsed.notna()].dt.strftime("%Y-%m-%d")
    if "code" not in df.columns:
        df["code"] = str(code or "")
    else:
        df["code"] = df["code"].fillna(str(code or "")).astype(str)
    if "index" not in df.columns:
        df["index"] = str(index or "")
    else:
        df["index"] = df["index"].fillna(str(index or "")).astype(str)
    if "name" not in df.columns:
        df["name"] = ""
    df["shares"] = _num(df["shares"])
    df["nav"] = _num(df["nav"])
    for col in ("amount", "volume", "close"):
        if col in df.columns:
            df[col] = _num(df[col])
        else:
            df[col] = np.nan
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)

    shares_prev = df["shares"].shift(1)
    nav_prev = df["nav"].shift(1)
    r_sh = df["shares"] / shares_prev.where(shares_prev > 0)
    r_nav = df["nav"] / nav_prev.where(nav_prev > 0)
    prod = r_sh * r_nav
    maybe_split = (
        shares_prev.notna() & nav_prev.notna()
        & (shares_prev > 0) & (nav_prev > 0)
        & ((r_sh >= 1.25) | (r_sh <= 0.8))
    )
    split_mask = maybe_split & prod.notna() & prod.between(0.85, 1.15)
    split_factor = pd.Series(np.where(split_mask, r_sh, 1.0), index=df.index, dtype=float)
    split_factor = split_factor.where(split_mask, 1.0)
    split_day = split_mask & (split_factor != 1.0)

    nav_ok = df["nav"] > 0
    close_ok = df["close"] > 0
    nav_used = df["nav"].where(nav_ok, df["close"].where(close_ok))
    nav_fallback = (~nav_ok) & close_ok
    shares_diff = df["shares"] - shares_prev * split_factor
    df["shares_prev"] = shares_prev
    df["nav_prev"] = nav_prev
    df["nav_used"] = nav_used
    df["nav_fallback"] = nav_fallback.fillna(False)
    df["split_factor"] = split_factor
    df["split_day"] = split_day.fillna(False)
    df["shares_diff"] = shares_diff
    df["net_sub_yi"] = shares_diff * nav_used / 1e8
    df["aum_yi"] = df["shares"] * nav_used / 1e8
    amount_ok = df["amount"] > 0
    vol_ok = df["volume"] > 0
    vwap = df["amount"].where(amount_ok) / df["volume"].where(vol_ok)
    vwap = vwap.where(vwap > 0)
    vwap_fallback = vwap.isna() & close_ok
    df["vwap"] = vwap.where(vwap.notna(), df["close"].where(close_ok))
    df["vwap_fallback"] = vwap_fallback.fillna(False)
    return df[[
        "date", "code", "index", "name", "shares", "nav", "nav_used",
        "nav_fallback", "close", "amount", "volume", "vwap", "vwap_fallback",
        "shares_prev", "nav_prev", "split_factor", "split_day", "shares_diff",
        "net_sub_yi", "aum_yi",
    ]].reset_index(drop=True)


def pool_daily_flow(etf_df) -> pd.DataFrame:
    """已规整的 ETF 日表（可多只）→ 全池按日净申赎/规模（不填 0 伪造缺失）。"""
    if etf_df is None or len(etf_df) == 0:
        return pd.DataFrame(columns=[
            "date", "net_sub_yi", "aum_yi", "n_valid", "n_pos", "n_neg",
            "n_groups", "cum_yi"])
    df = pd.DataFrame(etf_df).copy()
    if "date" not in df.columns:
        return pd.DataFrame()
    df["date"] = df["date"].map(_date_str)
    if "net_sub_yi" not in df.columns or "aum_yi" not in df.columns:
        return pd.DataFrame()
    rows = []
    for date, g in df.groupby("date", sort=True):
        flow = g["net_sub_yi"]
        valid = flow.notna()
        aum_vals = g["aum_yi"].dropna() if "aum_yi" in g.columns else pd.Series(dtype=float)
        pos_groups = (
            g.loc[valid & (g["net_sub_yi"] > 0), "index"].nunique()
            if "index" in g.columns else 0
        )
        rows.append({
            "date": str(date)[:10],
            "net_sub_yi": float(flow[valid].sum()) if valid.any() else None,
            "aum_yi": float(aum_vals.sum()) if len(aum_vals) else None,
            "n_valid": int(valid.sum()),
            "n_pos": int((flow > 0).sum()),
            "n_neg": int((flow < 0).sum()),
            "n_groups": int(pos_groups),
        })
    out = pd.DataFrame(rows)
    if len(out):
        out["cum_yi"] = out["net_sub_yi"].fillna(0.0).cumsum()
    return out


def _pool_scale(aum: pd.Series, window: int, min_periods: int) -> pd.Series:
    s = pd.to_numeric(aum, errors="coerce")
    roll = s.rolling(max(1, int(window)), min_periods=max(1, int(min_periods))).mean()
    return roll.bfill().ffill().fillna(0.0)


def _zigzag_extrema(dates: list[str], cum: np.ndarray, scale: np.ndarray,
                    threshold_pct: float) -> list[list]:
    """累计净流入曲线的滞回极值序列（trough/peak 交替，升序）。"""
    n = len(cum)
    if n == 0:
        return []
    pivots: list[tuple[int, float, str]] = []
    ext_i = 0
    ext_val = float(cum[0])
    direction = 0
    for i in range(1, n):
        val = float(cum[i])
        thr = max(1e-9, abs(float(scale[i])) * float(threshold_pct) / 100.0)
        if direction == 0:
            if abs(val - ext_val) >= thr:
                direction = 1 if val > ext_val else -1
                pivots.append((0, ext_val, "start"))
                ext_i = i
                ext_val = val
            continue
        if direction > 0:
            if val > ext_val:
                ext_i = i
                ext_val = val
            elif val <= ext_val - max(1e-9, abs(float(scale[i])) * float(threshold_pct) / 100.0):
                pivots.append((ext_i, ext_val, "peak"))
                direction = -1
                ext_i = i
                ext_val = val
        else:
            if val < ext_val:
                ext_i = i
                ext_val = val
            elif val >= ext_val + max(1e-9, abs(float(scale[i])) * float(threshold_pct) / 100.0):
                pivots.append((ext_i, ext_val, "trough"))
                direction = 1
                ext_i = i
                ext_val = val
    if not pivots:
        pivots.append((0, ext_val, "start"))
    if ext_i != pivots[-1][0]:
        kind = "final_up" if direction > 0 else "final_down" if direction < 0 else "none"
        pivots.append((ext_i, ext_val, kind))

    pts: list[list] = []
    for i, val, kind in pivots:
        if pts and i == pts[-1][0]:
            continue
        pts.append([i, val, kind])
    if pts and pts[0][2] == "start":
        nxt = next((x for x in pts[1:] if x[2] in ("peak", "trough")), None)
        if nxt and nxt[2] == "peak":
            pts[0][2] = "trough"
        elif nxt and nxt[2] == "trough":
            pts[0][2] = "peak"

    ext: list[list] = []
    for i, val, kind in pts:
        if kind not in ("peak", "trough"):
            continue
        if ext and ext[-1][2] == kind:
            if ((kind == "peak" and val >= ext[-1][1])
                    or (kind == "trough" and val <= ext[-1][1])):
                ext[-1] = [i, val, kind]
        else:
            ext.append([i, val, kind])
    return ext


def detect_pool_rounds(pool_daily, rules: dict | None = None) -> dict:
    """全池累计净流入曲线 → 统一波次轮次（自动分段；不联网）。

    返回 `{rule_version, rules, scale_basis, rounds, latest_date}`；
    rounds 升序（最老→最新），每项含：
      `index, start, end, peak, status(completed|active), completed,
       accum_yi, dist_yi, close_ratio_actual, duration_days, start_value, peak_value, end_value`。
    轮次边界按极值日期；完成条件：自峰值回撤 `dist >= close_ratio × accum` 且持续
    至少 `min_round_days` 个交易日；不足则合并到后续吸筹（避免小回撤切碎大轮）。
    """
    rule = _merge_rules(rules)
    df = (pd.DataFrame() if pool_daily is None else pd.DataFrame(pool_daily).copy())
    if len(df) == 0 or "date" not in df.columns or "cum_yi" not in df.columns:
        return {"rule_version": rule["version"], "rules": rule,
                "scale_basis": "rolling_mean_aum", "rounds": [], "latest_date": ""}
    df["date"] = df["date"].map(_date_str)
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    dates = df["date"].tolist()
    cum = _num(df["cum_yi"]).fillna(0.0).to_numpy(dtype=float)
    aum = _num(df["aum_yi"]) if "aum_yi" in df.columns else pd.Series(np.nan, index=df.index)
    scale_series = _pool_scale(aum, int(rule["scale_window"]), int(rule["scale_min_periods"]))
    scale = scale_series.to_numpy(dtype=float)
    pct = float(rule["round_threshold_pct"])
    close_ratio = float(rule["close_ratio"])
    min_days = int(rule["min_round_days"])
    ext = _zigzag_extrema(dates, cum, scale, pct)

    rounds: list[dict] = []
    i = 0
    while i < len(ext):
        if ext[i][2] != "trough":
            i += 1
            continue
        start_i = int(ext[i][0])
        start_val = float(ext[i][1])
        run_peak_i = None
        run_peak_val = start_val
        j = i + 1
        closed = False
        while j < len(ext):
            if ext[j][2] == "peak":
                if run_peak_i is None or float(ext[j][1]) >= run_peak_val:
                    run_peak_val = float(ext[j][1])
                    run_peak_i = int(ext[j][0])
                if j + 1 < len(ext) and ext[j + 1][2] == "trough":
                    trough_i = int(ext[j + 1][0])
                    accum = run_peak_val - start_val
                    dist = run_peak_val - float(ext[j + 1][1])
                    dur = trough_i - start_i
                    if accum > 0 and dist >= close_ratio * accum and dur >= min_days:
                        rounds.append({
                            "start": dates[start_i],
                            "end": dates[trough_i],
                            "peak": dates[run_peak_i] if run_peak_i is not None else "",
                            "completed": True,
                            "status": "completed",
                            "accum_yi": round(accum, 4),
                            "dist_yi": round(dist, 4),
                            "close_ratio_actual": (round(dist / accum, 4)
                                                   if accum > 0 else None),
                            "duration_days": int(dur),
                            "start_value": round(start_val, 4),
                            "peak_value": round(run_peak_val, 4),
                            "end_value": round(float(ext[j + 1][1]), 4),
                        })
                        i = j + 1
                        closed = True
                        break
                    j += 2
                    continue
                j += 1
                continue
            j += 1
        if not closed:
            last_i = len(dates) - 1
            rounds.append({
                "start": dates[start_i],
                "end": dates[last_i],
                "peak": dates[run_peak_i] if run_peak_i is not None else "",
                "completed": False,
                "status": "active",
                "accum_yi": round(run_peak_val - start_val, 4),
                "dist_yi": 0.0,
                "close_ratio_actual": None,
                "duration_days": int(last_i - start_i),
                "start_value": round(start_val, 4),
                "peak_value": round(run_peak_val, 4),
                "end_value": round(float(cum[last_i]), 4),
            })
            break
    if not rounds and dates:
        rounds.append({
            "start": dates[0], "end": dates[-1], "peak": "",
            "completed": False, "status": "active", "accum_yi": 0.0,
            "dist_yi": 0.0, "close_ratio_actual": None,
            "duration_days": max(0, len(dates) - 1),
            "start_value": round(float(cum[0]), 4),
            "peak_value": round(float(cum[0]), 4),
            "end_value": round(float(cum[-1]), 4),
        })
    for n, rec in enumerate(rounds, start=1):
        rec["index"] = n
    return {
        "rule_version": rule["version"],
        "rules": rule,
        "scale_basis": "rolling_mean_aum",
        "latest_date": dates[-1] if dates else "",
        "rounds": rounds,
    }


def _slice_round(sub: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    if len(sub) == 0 or "date" not in sub.columns:
        return sub.iloc[0:0].copy()
    dates = sub["date"].astype(str).str.slice(0, 10)
    return sub.loc[(dates >= str(start)[:10]) & (dates <= str(end)[:10])].copy()


def _latest_metric_map(etf_df: pd.DataFrame, end: str, col: str) -> dict[str, float]:
    out: dict[str, float] = {}
    if etf_df is None or len(etf_df) == 0 or col not in etf_df.columns:
        return out
    dates = etf_df["date"].astype(str).str.slice(0, 10)
    sub = etf_df.loc[dates <= str(end)[:10], ["code", "date", col]].copy()
    sub[col] = _num(sub[col])
    sub = sub.dropna(subset=[col])
    sub = sub.loc[sub[col] > 0]
    if len(sub) == 0:
        return out
    sub = sub.sort_values("date").drop_duplicates("code", keep="last")
    for r in sub.itertuples(index=False):
        out[str(r.code)] = float(getattr(r, col))
    return out


def _round_metrics_for_slice(
    sub: pd.DataFrame,
    etf_df: pd.DataFrame,
    end: str,
    *,
    nav_latest: dict[str, float],
    vwap_latest: dict[str, float],
) -> dict:
    """按净申赎份额单位法计算一组行情的成本/现值/浮盈亏（单次口径）。"""
    out = {
        "net_inflow_yi": 0.0, "positive_inflow_yi": 0.0,
        "negative_outflow_yi": 0.0,
        "current_value_nav_yi": None, "pnl_nav_yi": None, "cost_dev_nav": None,
        "current_value_vwap_yi": None, "pnl_vwap_yi": None,
        "cost_dev_vwap": None,
        "nav_coverage_pct": 0.0, "vwap_coverage_pct": 0.0,
    }
    if len(sub) == 0 or "net_sub_yi" not in sub.columns:
        return out
    valid = sub.loc[sub["net_sub_yi"].notna()].copy()
    if len(valid) == 0:
        return out
    valid["net_sub_yi"] = _num(valid["net_sub_yi"])
    total_abs = float(valid["net_sub_yi"].abs().sum())
    out["net_inflow_yi"] = round(float(valid["net_sub_yi"].sum()), 4)
    out["positive_inflow_yi"] = round(float(valid.loc[valid["net_sub_yi"] > 0, "net_sub_yi"].sum()), 4)
    out["negative_outflow_yi"] = round(float(-valid.loc[valid["net_sub_yi"] < 0, "net_sub_yi"].sum()), 4)

    # NAV 口径：net_sub / nav_used 折算份额，现值 = 份额 × 最新 NAV
    if "nav_used" in valid.columns:
        nav_valid = valid.copy()
        nav_valid["nav_used"] = _num(nav_valid["nav_used"])
        nav_valid = nav_valid.loc[nav_valid["nav_used"] > 0]
        nav_valid["code"] = nav_valid["code"].astype(str)
        nav_valid = nav_valid.loc[nav_valid["code"].isin(nav_latest)]
        covered_abs = float(nav_valid["net_sub_yi"].abs().sum()) if len(nav_valid) else 0.0
        out["nav_coverage_pct"] = round(covered_abs / total_abs * 100.0, 2) if total_abs > 0 else 0.0
        if len(nav_valid):
            nav_valid["_units"] = nav_valid["net_sub_yi"] / nav_valid["nav_used"]
            units_by_code = nav_valid.groupby("code")["_units"].sum()
            cur_val = float(sum(float(u) * float(nav_latest[c])
                                for c, u in units_by_code.items() if c in nav_latest))
            net_nav = float(nav_valid["net_sub_yi"].sum())
            out["current_value_nav_yi"] = round(cur_val, 4)
            out["pnl_nav_yi"] = round(cur_val - net_nav, 4)
            out["cost_dev_nav"] = (round((cur_val - net_nav) / net_nav, 6)
                                   if net_nav > 0 else None)

    # VWAP 口径：同样用净申赎份额单位法（缺失 vwap 的行不纳入）
    if "vwap" in valid.columns:
        vw_valid = valid.copy()
        vw_valid["vwap"] = _num(vw_valid["vwap"])
        vw_valid = vw_valid.loc[vw_valid["vwap"] > 0]
        vw_valid["code"] = vw_valid["code"].astype(str)
        vw_valid = vw_valid.loc[vw_valid["code"].isin(vwap_latest)]
        covered_abs = float(vw_valid["net_sub_yi"].abs().sum()) if len(vw_valid) else 0.0
        out["vwap_coverage_pct"] = round(covered_abs / total_abs * 100.0, 2) if total_abs > 0 else 0.0
        if len(vw_valid):
            vw_valid["_units"] = vw_valid["net_sub_yi"] / vw_valid["vwap"]
            units_by_code = vw_valid.groupby("code")["_units"].sum()
            cur_val = float(sum(float(u) * float(vwap_latest[c])
                                for c, u in units_by_code.items() if c in vwap_latest))
            net_vw = float(vw_valid["net_sub_yi"].sum())
            out["current_value_vwap_yi"] = round(cur_val, 4)
            out["pnl_vwap_yi"] = round(cur_val - net_vw, 4)
            out["cost_dev_vwap"] = (round((cur_val - net_vw) / net_vw, 6)
                                    if net_vw > 0 else None)
    return out


def compute_round_cost(etf_df, round_rec: dict, *, as_of: str | None = None) -> dict:
    """计算一轮的成本/现值/浮盈亏（NAV/VWAP 双口径）+ 指数组/ETF 明细。

    输入 `etf_df` 为 `prepare_etf_flow_frame` 结果按池拼接；缺失不填 0。
    现值采用参考截图同源的「净申赎份额单位法」：units = Σ net_sub/NAV，
    现值 = units × 最新 NAV；浮盈亏 = 现值 − 净流入；成本偏离 = 浮盈亏 ÷ 净流入。
    """
    if etf_df is None or len(etf_df) == 0:
        return {"ok": False, "error": "无 ETF 日表", "groups": [], "etfs": []}
    df = pd.DataFrame(etf_df).copy()
    if "date" not in df.columns:
        return {"ok": False, "error": "缺少 date 列", "groups": [], "etfs": []}
    df["date"] = df["date"].map(_date_str)
    start = str(round_rec.get("start") or "")[:10]
    completed = bool(round_rec.get("completed"))
    end_raw = str(round_rec.get("end") or "")[:10]
    max_date = str(df["date"].max())[:10]
    if as_of:
        as_of = str(as_of)[:10]
    if completed and end_raw:
        end = min(end_raw, as_of) if as_of else end_raw
    else:
        end = min(as_of or max_date, max_date)
    if not start or not end:
        return {"ok": False, "error": "轮次起止为空", "groups": [], "etfs": []}
    sub = _slice_round(df, start, end)
    if len(sub) == 0:
        return {"ok": False, "error": "轮次区间无数据", "start": start, "end": end,
                "groups": [], "etfs": []}
    nav_latest = _latest_metric_map(df, end, "nav_used")
    vwap_latest = _latest_metric_map(df, end, "vwap")
    summary = _round_metrics_for_slice(
        sub, df, end, nav_latest=nav_latest, vwap_latest=vwap_latest)
    summary.update({
        "ok": True, "start": start, "end": end,
        "completed": completed, "status": round_rec.get("status") or
        ("completed" if completed else "active"),
        "index": int(round_rec.get("index") or 0),
        "peak": str(round_rec.get("peak") or ""),
    })

    # 指数组 / ETF 明细
    group_codes_all: dict[str, set[str]] = {}
    if "index" in df.columns:
        for code, idx in df[["code", "index"]].drop_duplicates().itertuples(index=False):
            group_codes_all.setdefault(str(idx or ""), set()).add(str(code or ""))
    groups = []
    etfs = []
    group_keys = []
    if "index" in sub.columns:
        group_keys = sorted({str(x or "") for x in sub["index"].dropna().tolist()})
    for g in group_keys:
        gsub = sub.loc[sub["index"].astype(str) == g]
        gmet = _round_metrics_for_slice(
            gsub, df, end, nav_latest=nav_latest, vwap_latest=vwap_latest)
        active_codes = sorted({
            str(r.code) for r in gsub.loc[gsub["net_sub_yi"] > 0, ["code"]].drop_duplicates().itertuples(index=False)
        }) if "net_sub_yi" in gsub.columns else []
        total_codes = group_codes_all.get(g) or set(gsub["code"].astype(str).unique())
        gmet.update({
            "index_name": g,
            "members_active": len(active_codes),
            "members_total": len(total_codes),
            "active_member_codes": active_codes,
            "member_codes": sorted(total_codes),
        })
        groups.append(gmet)
    if "code" in sub.columns:
        for code in sorted({str(x) for x in sub["code"].dropna().unique()}):
            csub = sub.loc[sub["code"].astype(str) == code]
            cmet = _round_metrics_for_slice(
                csub, df, end, nav_latest=nav_latest, vwap_latest=vwap_latest)
            pos = csub.loc[csub["net_sub_yi"] > 0] if "net_sub_yi" in csub.columns else csub.iloc[0:0]
            cost_nav = cost_vwap = None
            if len(pos) and "nav_used" in pos.columns:
                w = _num(pos["net_sub_yi"])
                nv = _num(pos["nav_used"])
                ok = w.notna() & nv.notna() & (nv > 0)
                if ok.any() and float(w[ok].sum()) > 0:
                    cost_nav = float((w[ok] * nv[ok]).sum() / w[ok].sum())
            if len(pos) and "vwap" in pos.columns:
                w = _num(pos["net_sub_yi"])
                vw = _num(pos["vwap"])
                ok = w.notna() & vw.notna() & (vw > 0)
                if ok.any() and float(w[ok].sum()) > 0:
                    cost_vwap = float((w[ok] * vw[ok]).sum() / w[ok].sum())
            first = csub.iloc[0]
            cmet.update({
                "code": code,
                "name": str(first.get("name") or code),
                "index_name": str(first.get("index") or ""),
                "cost_nav": round(cost_nav, 4) if cost_nav is not None else None,
                "cost_vwap": round(cost_vwap, 4) if cost_vwap is not None else None,
                "latest_nav": round(float(nav_latest[code]), 4) if code in nav_latest else None,
                "latest_vwap": round(float(vwap_latest[code]), 4) if code in vwap_latest else None,
                "active": bool(float(pos["net_sub_yi"].sum()) > 0) if len(pos) else False,
            })
            etfs.append(cmet)
    groups.sort(key=lambda r: float(r.get("net_inflow_yi") or 0.0), reverse=True)
    etfs.sort(key=lambda r: float(r.get("net_inflow_yi") or 0.0), reverse=True)
    summary["groups"] = groups
    summary["etfs"] = etfs
    return summary


def _weighted_avg(values, weights) -> float | None:
    pairs = [(float(v), float(w)) for v, w in zip(values, weights)
             if v is not None and w is not None and math.isfinite(float(v))
             and math.isfinite(float(w)) and float(w) > 0]
    total = sum(w for _v, w in pairs)
    if not pairs or total <= 0:
        return None
    return sum(v * w for v, w in pairs) / total


def _quantile(values: list[float], q: float) -> float | None:
    vals = sorted(float(v) for v in values if v is not None and math.isfinite(float(v)))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = max(0.0, min(1.0, float(q))) * (len(vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return vals[lo]
    frac = pos - lo
    return vals[lo] * (1.0 - frac) + vals[hi] * frac


def compute_exit_behavior(completed_rounds, etf_df) -> dict:
    """已完成轮次出金行为统计（per-ETF 配对进出，NAV/VWAP 双口径）。

    · 单轮单 ETF：entry = 正净申购金额加权 NAV/VWAP，exit = 负净赎回金额加权 NAV/VWAP；
      return = exit/entry - 1；匹配权重 = min(流入金额, 流出金额)（避免某 ETF 仅大额赎回、
      无本轮建仓样本时失真）；
    · 每轮返回按匹配权重加权；跨轮统计给出等权中位/P25/P75/min/max 与金额加权综合值；
    · 收益均为小数（0.0192 = 1.92%）；无有效样本返回 None，不填 0。
    """
    if etf_df is None or len(etf_df) == 0 or not completed_rounds:
        return {
            "n_rounds": len(completed_rounds or []), "usable_rounds": 0,
            "median": None, "p25": None, "p75": None, "min": None, "max": None,
            "amount_weighted": None, "vwap_median": None, "per_round": [],
        }
    df = pd.DataFrame(etf_df).copy()
    df["date"] = df["date"].map(_date_str)
    per_round = []
    ret_nav_vals: list[float] = []
    ret_vwap_vals: list[float] = []
    ret_weights: list[float] = []
    for rec in completed_rounds:
        if not rec.get("completed"):
            continue
        start = str(rec.get("start") or "")[:10]
        end = str(rec.get("end") or "")[:10]
        sub = _slice_round(df, start, end)
        round_nav = []
        round_vwap = []
        round_weights = []
        for code, g in sub.groupby("code", sort=False):
            if "net_sub_yi" not in g.columns:
                continue
            g = g.copy()
            g["net_sub_yi"] = _num(g["net_sub_yi"])
            pos = g.loc[g["net_sub_yi"] > 0]
            neg = g.loc[g["net_sub_yi"] < 0]
            if len(pos) == 0 or len(neg) == 0:
                continue
            w_in = float(pos["net_sub_yi"].sum())
            w_out = float(-neg["net_sub_yi"].sum())
            weight = min(w_in, w_out)
            if weight <= 0:
                continue
            en = ex = ev = xv = None
            if "nav_used" in g.columns:
                pn = _num(pos["nav_used"]); xn = _num(neg["nav_used"])
                okp = pn.notna() & (pn > 0)
                okx = xn.notna() & (xn > 0)
                if okp.any() and okx.any() and float(pos.loc[okp, "net_sub_yi"].sum()) > 0 \
                        and float(-neg.loc[okx, "net_sub_yi"].sum()) > 0:
                    en = _weighted_avg(pn[okp], pos.loc[okp, "net_sub_yi"])
                    ex = _weighted_avg(xn[okx], -neg.loc[okx, "net_sub_yi"])
            if en and ex and en > 0 and ex > 0:
                r = ex / en - 1.0
                round_nav.append((r, weight))
            if "vwap" in g.columns:
                pv = _num(pos["vwap"]); xv_s = _num(neg["vwap"])
                okp = pv.notna() & (pv > 0)
                okx = xv_s.notna() & (xv_s > 0)
                if okp.any() and okx.any() and float(pos.loc[okp, "net_sub_yi"].sum()) > 0 \
                        and float(-neg.loc[okx, "net_sub_yi"].sum()) > 0:
                    ev = _weighted_avg(pv[okp], pos.loc[okp, "net_sub_yi"])
                    xv = _weighted_avg(xv_s[okx], -neg.loc[okx, "net_sub_yi"])
                    if ev and xv and ev > 0 and xv > 0:
                        round_vwap.append((xv / ev - 1.0, weight))
        rv = vv = None
        if round_nav:
            rv = _weighted_avg([r for r, _w in round_nav], [w for _r, w in round_nav])
            # 统一用本轮匹配权重做跨轮加权（避免 ETF 数目不同导致权重口径漂移）
            mw = sum(w for _r, w in round_nav)
            if rv is not None and mw > 0:
                ret_nav_vals.append(float(rv))
                ret_weights.append(float(mw))
        if round_vwap:
            vv = _weighted_avg([r for r, _w in round_vwap], [w for _r, w in round_vwap])
            if vv is not None:
                ret_vwap_vals.append(float(vv))
        per_round.append({
            "index": rec.get("index"),
            "start": start, "end": end,
            "exit_return_nav": round(rv, 6) if rv is not None else None,
            "exit_return_vwap": round(vv, 6) if vv is not None else None,
            "n_etf": len(round_nav),
            "matched_yi": round(sum(w for _r, w in round_nav), 2) if round_nav else 0.0,
        })
    usable = len(ret_nav_vals)
    return {
        "n_rounds": len(completed_rounds),
        "usable_rounds": usable,
        "median": _quantile(ret_nav_vals, 0.5),
        "p25": _quantile(ret_nav_vals, 0.25),
        "p75": _quantile(ret_nav_vals, 0.75),
        "min": min(ret_nav_vals) if ret_nav_vals else None,
        "max": max(ret_nav_vals) if ret_nav_vals else None,
        "amount_weighted": _weighted_avg(ret_nav_vals, ret_weights),
        "vwap_median": _quantile(ret_vwap_vals, 0.5) if ret_vwap_vals else None,
        "per_round": per_round,
    }


def exit_position_vs_history(current_cost_dev: float | None,
                             behavior: dict | None) -> dict:
    """当前轮浮盈（成本偏离小数）放在历史出金获利分布中的位置（客观刻度）。"""
    b = behavior if isinstance(behavior, dict) else {}
    vals = []
    for rec in b.get("per_round") or []:
        r = rec.get("exit_return_nav")
        if r is not None and math.isfinite(float(r)):
            vals.append(float(r))
    if current_cost_dev is None or not vals:
        return {"percentile": None, "zone": "", "sample_n": len(vals)}
    cur = float(current_cost_dev)
    pct = sum(1 for v in vals if v <= cur) / len(vals) * 100.0
    med = b.get("median")
    p75 = b.get("p75")
    if med is not None and cur >= float(med):
        zone = "已高于历史出金中位"
    elif p75 is not None and cur >= float(p75) * 0.8:
        zone = "接近历史出金区间"
    else:
        zone = "尚未接近历史出金区"
    return {"percentile": round(pct, 1), "zone": zone, "sample_n": len(vals)}
