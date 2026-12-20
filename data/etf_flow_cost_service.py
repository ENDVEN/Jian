"""国家队跟踪 · 成本跟踪数据服务（★2.53 / ETF-COST-TRACKING P2）。

只读本地数据湖/配置，不联网：
  · `load_cost_page_data()`：全池统一轮次 + 选中轮次成本（NAV/VWAP、指数点、核心/宽区间、
    指数组/成员 ETF 只读明细）+ 历史出金分布 + 当前浮盈位置 + 累计曲线（供边界弹窗）；
  · `save_round_boundary_override()` / `reset_round_boundaries()`：只写独立轮次覆盖 JSON，
    不改 ETF 池/原始份额数据；
  · 内存缓存按池 + 数据文件 mtime + 覆盖文件 mtime + rules 签名失效；历史回看严格 as-of。
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from datetime import datetime

import numpy as np
import pandas as pd

from config import settings
from core.etf_cost_metrics import (
    COST_CONFIDENCE_RULES, COST_ROUND_RULES, COST_RULES_VERSION,
    apply_cost_confidence, apply_round_overrides, compute_exit_behavior,
    compute_round_cost, detect_pool_rounds, exit_position_vs_history,
    pool_daily_flow, prepare_etf_flow_frame, rounds_from_partition,
)
from data import index_registry
from data.etf_flow_common import (BENCHMARK_CODE, BENCHMARK_NAME, file_mtime,
                                  load_benchmark_history)
from data.etf_flow_store import (
    ROUND_OVERRIDES_FILE, clear_round_overrides, load_pool,
    load_round_overrides, save_round_overrides,
)
from data.index_valuation_history import load_history as load_index_history
from data.lake_cache import load_shared_data
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = [
    "load_cost_page_data", "save_round_boundary_override", "save_round_partition",
    "reset_round_boundaries", "cost_pool_signature",
    "invalidate_cost_cache",
    "BENCHMARK_NAME", "BENCHMARK_CODE",
]

_CONTEXT_CACHE: dict = {"key": None, "value": None}
_RESULT_CACHE: dict[tuple, dict] = {}


def invalidate_cost_cache() -> None:
    _CONTEXT_CACHE["key"] = None
    _CONTEXT_CACHE["value"] = None
    _RESULT_CACHE.clear()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _date_str(v) -> str:
    if v is None:
        return ""
    try:
        if hasattr(v, "strftime"):
            return v.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        pass
    return str(v)[:10]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _fmt_sig(pool) -> str:
    parts = []
    for e in pool or []:
        if not isinstance(e, dict) or not e.get("enabled", True):
            continue
        parts.append("|".join(str(e.get(k) or "") for k in ("symbol", "index", "group", "name")))
    raw = "\n".join(sorted(parts))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def cost_pool_signature(pool=None) -> str:
    return _fmt_sig(pool if pool is not None else load_pool())


def _index_code_map() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for row in index_registry.all_indices():
            name = str(row.get("name") or "").strip()
            code = str(row.get("code") or "").strip()
            if name and code and name not in out:
                out[name] = code
    except Exception:  # noqa: BLE001
        pass
    return out


def _data_signature(pool, lake, index_codes) -> tuple:
    sig = [file_mtime(os.path.join(settings.USER_DATA_DIR, "etf_flow_pool.json")),
           file_mtime(os.path.join(settings.USER_DATA_DIR, ROUND_OVERRIDES_FILE))]
    share_dir = getattr(lake, "zones", {}).get("etf_share_daily", "")
    daily_dir = getattr(lake, "zones", {}).get("etf_daily", "")
    for e in pool:
        code = str(e.get("symbol") or "").strip()
        if not code or not e.get("enabled", True):
            continue
        sig.append(file_mtime(os.path.join(share_dir, f"{code}.parquet")))
        sig.append(file_mtime(os.path.join(daily_dir, f"{code}.parquet")))
    hist_dir = getattr(lake, "zones", {}).get("index_valuation_history", "")
    for code in index_codes:
        sig.append(file_mtime(os.path.join(hist_dir, f"{code}.parquet")))
    return tuple(sorted(sig))


def _build_prepared_frame(pool, as_of: str = "") -> pd.DataFrame:
    lake = get_lake()
    frames = []
    for e in pool:
        code = str(e.get("symbol") or "").strip()
        if not code:
            continue
        sh = load_shared_data(lake, "etf_share_daily", code)
        dl = load_shared_data(lake, "etf_daily", code)
        if sh is None or dl is None or len(sh) == 0 or len(dl) == 0:
            continue
        sh = sh.copy()
        dl = dl.copy()
        sh["date"] = sh["date"].astype(str).str.slice(0, 10)
        dl["date"] = dl["date"].astype(str).str.slice(0, 10)
        keep = ["date"] + [c for c in ("close", "amount", "volume") if c in dl.columns]
        merged = sh.merge(dl[keep], on="date", how="left")
        merged["code"] = code
        merged["index"] = str(e.get("index") or "")
        merged["name"] = str(e.get("name") or code)
        if as_of:
            merged = merged.loc[merged["date"] <= as_of]
        f = prepare_etf_flow_frame(merged)
        if len(f):
            frames.append(f)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["_etf_order"] = out["code"].astype(str)
    out = out.sort_values(["_etf_order", "date"]).drop(columns=["_etf_order"]).reset_index(drop=True)
    return out


def _fallback_group_series(etf_df: pd.DataFrame, group: str) -> pd.Series:
    """无本地指数点位时：组内成员净值归一化（首日=1000）的均值序列（明确标注 fallback）。"""
    if etf_df is None or len(etf_df) == 0 or "index" not in etf_df.columns:
        return pd.Series(dtype=float)
    sub = etf_df.loc[etf_df["index"].astype(str) == str(group)]
    if len(sub) == 0:
        return pd.Series(dtype=float)
    try:
        pv = sub.pivot_table(index="date", columns="code", values="nav_used", aggfunc="last").sort_index()
        for col in pv.columns:
            s = pd.to_numeric(pv[col], errors="coerce").dropna()
            if len(s) and float(s.iloc[0]) > 0:
                pv[col] = pd.to_numeric(pv[col], errors="coerce") / float(s.iloc[0]) * 1000.0
        return pv.mean(axis=1).dropna().sort_index()
    except Exception:  # noqa: BLE001
        return pd.Series(dtype=float)


def _load_index_data(etf_df: pd.DataFrame, pool, as_of: str = "") -> dict:
    """构建指数组点位序列（优先本地指数历史 close；缺失组用成员净值归一化 fallback）。"""
    lake = get_lake()
    cmap = _index_code_map()
    groups = sorted({str(e.get("index") or "") for e in pool if e.get("enabled", True) and e.get("symbol")})
    out: dict[str, dict] = {}
    for group in groups:
        code = cmap.get(group, "")
        ser = pd.Series(dtype=float)
        if code:
            try:
                hist = load_index_history(lake, code)
                if hist is not None and len(hist) and "close" in hist.columns:
                    h = hist.copy()
                    h["date"] = h["date"].astype(str).str.slice(0, 10)
                    if as_of:
                        h = h.loc[h["date"] <= as_of]
                    cl = pd.to_numeric(h["close"], errors="coerce")
                    ok = cl.notna() & (cl > 0)
                    if ok.any():
                        ser = pd.Series(cl[ok].to_numpy(float), index=h.loc[ok, "date"].to_numpy())
                        ser = ser[~ser.index.duplicated(keep="last")].sort_index()
            except Exception:  # noqa: BLE001
                ser = pd.Series(dtype=float)
        if len(ser):
            out[group] = {"series": ser, "code": code, "source": "index_history"}
            continue
        fb = _fallback_group_series(etf_df, group)
        if len(fb):
            out[group] = {"series": fb, "code": "", "source": "group_nav_fallback"}
        else:
            out[group] = {"series": pd.Series(dtype=float), "code": code, "source": "missing"}
    return out


def _align_series(series: pd.Series, dates: list[str]) -> pd.Series:
    if not len(series) or not dates:
        return pd.Series(dtype=float)
    s = series.copy()
    s.index = [str(x)[:10] for x in s.index]
    s = s[~s.index.duplicated(keep="last")].sort_index()
    full = sorted(set(s.index) | {str(d)[:10] for d in dates})
    s2 = s.reindex(full).ffill().bfill()
    return s2.reindex([str(d)[:10] for d in dates])


def _weighted_quantile(values, weights, q: float):
    pairs = sorted((float(v), float(w)) for v, w in zip(values, weights)
                   if v is not None and w is not None
                   and math.isfinite(float(v)) and math.isfinite(float(w)) and float(w) > 0)
    if not pairs:
        return None
    if len(pairs) == 1:
        return pairs[0][0]
    total = sum(w for _v, w in pairs)
    if total <= 0:
        return None
    target = max(0.0, min(1.0, float(q))) * total
    acc = 0.0
    for i, (v, w) in enumerate(pairs):
        if acc + w >= target:
            if i == 0 or target <= acc:
                return v
            prev_v, prev_acc = pairs[i - 1]
            frac = (target - prev_acc) / w if w > 0 else 0.0
            return prev_v * (1.0 - frac) + v * frac
        acc += w
    return pairs[-1][0]


def _index_groups(etf_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """按指数组预拆分（日期规整为 YYYY-MM-DD 字符串），供组级富化/上一轮流出复用。

    ★2.59 性能：避免每一轮对全表反复 `astype(str)` 扫描（切换轮次主要热点）。
    """
    if etf_df is None or len(etf_df) == 0 or "index" not in etf_df.columns:
        return {}
    df = etf_df.copy()
    if "date" in df.columns:
        df["date"] = df["date"].map(_date_str)
    idx = df["index"].astype(str)
    return {str(name): sub for name, sub in df.groupby(idx, sort=False)}


def _enrich_group_points(etf_df: pd.DataFrame, cost: dict, index_data: dict,
                         groups_by_index: dict | None = None) -> list[dict]:
    """给指数组行补指数点口径成本（NAV/VWAP/区间/最新点位）与点位来源。"""
    start, end = str(cost.get("start") or "")[:10], str(cost.get("end") or "")[:10]
    if etf_df is None or len(etf_df) == 0 or not start or not end:
        return list(cost.get("groups") or [])
    out = []
    for g in cost.get("groups") or []:
        row = dict(g)
        gname = str(row.get("index_name") or "")
        if groups_by_index is not None:
            gdf = groups_by_index.get(gname)
            if gdf is not None and len(gdf):
                gsub = gdf.loc[(gdf["date"] >= start) & (gdf["date"] <= end)].copy()
            else:
                gsub = etf_df.iloc[0:0]
        else:
            gsub = etf_df.loc[
                (etf_df["index"].astype(str) == gname)
                & (etf_df["date"].astype(str).str.slice(0, 10) >= start)
                & (etf_df["date"].astype(str).str.slice(0, 10) <= end)].copy()
        info = index_data.get(gname) or {}
        ser = info.get("series")
        point_source = str(info.get("source") or "missing")
        point_code = str(info.get("code") or "")
        latest_point = None
        cost_nav_point = cost_vwap_point = range_low = range_high = None
        if len(gsub) and isinstance(ser, pd.Series) and len(ser):
            gdate_col = (gsub["date"] if groups_by_index is not None
                         else gsub["date"].astype(str).str.slice(0, 10))
            gdates = sorted(gdate_col.unique().tolist())
            aligned = _align_series(ser, gdates)
            pmap = {d: float(v) for d, v in zip(gdates, aligned.values) if pd.notna(v)}
            gsub["_idx_point"] = gdate_col.map(pmap)
            gsub["net_sub_yi"] = pd.to_numeric(gsub.get("net_sub_yi"), errors="coerce")
            valid = gsub.loc[
                gsub["net_sub_yi"].notna() & gsub["_idx_point"].notna()
                & (pd.to_numeric(gsub["_idx_point"], errors="coerce") > 0)].copy()
            if len(valid):
                valid["_idx_point"] = pd.to_numeric(valid["_idx_point"], errors="coerce")
                net_nav = float(valid["net_sub_yi"].sum())
                units_nav = float((valid["net_sub_yi"] / valid["_idx_point"]).sum())
                if net_nav > 0 and units_nav > 0:
                    cost_nav_point = float(net_nav / units_nav)
                # VWAP 指数点 = 指数点位 ×（VWAP/NAV）
                try:
                    nav = pd.to_numeric(valid.get("nav_used"), errors="coerce")
                    vw = pd.to_numeric(valid.get("vwap"), errors="coerce")
                    ratio = (vw / nav).where((nav > 0) & (vw > 0))
                    idx_vw = valid["_idx_point"] * ratio
                    vv = valid.loc[ratio.notna() & (ratio > 0)].copy()
                    if len(vv):
                        vv["_idx_vw"] = idx_vw.loc[vv.index]
                        net_vw = float(vv["net_sub_yi"].sum())
                        units_vw = float((vv["net_sub_yi"] / vv["_idx_vw"]).sum())
                        if net_vw > 0 and units_vw > 0:
                            cost_vwap_point = float(net_vw / units_vw)
                except Exception:  # noqa: BLE001
                    pass
                pos = valid.loc[valid["net_sub_yi"] > 0]
                if len(pos):
                    conf = (pd.to_numeric(pos.get("conf"), errors="coerce").fillna(0.25)
                            if "conf" in pos.columns else pd.Series(0.25, index=pos.index))
                    wqs = (pos["net_sub_yi"].astype(float)
                           * conf.clip(lower=0.25, upper=1.0).astype(float)).to_numpy()
                    pts = pos["_idx_point"].astype(float).to_numpy()
                    range_low = _weighted_quantile(pts, wqs, 0.25)
                    range_high = _weighted_quantile(pts, wqs, 0.75)
            # 最新点位：截至本轮截止日（不发生未来泄漏）
            try:
                s = ser.copy()
                s.index = [str(x)[:10] for x in s.index]
                s = s[~s.index.duplicated(keep="last")].sort_index()
                s_le = s.loc[s.index <= end]
                if len(s_le):
                    latest_point = float(s_le.iloc[-1])
            except Exception:  # noqa: BLE001
                latest_point = pmap.get(gdates[-1]) if pmap else None
        # 区间兜底：至少用 NAV/VWAP 两点构成可读区间
        vals = [v for v in (cost_nav_point, cost_vwap_point) if v is not None]
        if vals:
            if range_low is None:
                range_low = min(vals)
            if range_high is None:
                range_high = max(vals)
        row.update({
            "point_code": point_code,
            "point_source": point_source,
            "cost_nav_point": round(cost_nav_point, 4) if cost_nav_point is not None else None,
            "cost_vwap_point": round(cost_vwap_point, 4) if cost_vwap_point is not None else None,
            "cost_range_low": round(float(range_low), 4) if range_low is not None else None,
            "cost_range_high": round(float(range_high), 4) if range_high is not None else None,
            "latest_point": round(float(latest_point), 4) if latest_point is not None else None,
        })
        out.append(row)
    return out


def _enrich_selected_cost(etf_df: pd.DataFrame, rounds: list[dict], round_rec: dict,
                          cost: dict, index_data: dict,
                          groups_by_index: dict | None = None) -> dict:
    """补指数点行、上一轮出货净流出与回流比例（全池/指数组）。"""
    idx = int(round_rec.get("index") or 0)
    prev = next((r for r in rounds if int(r.get("index") or 0) == idx - 1), None)
    if prev is not None and prev.get("completed"):
        dist = float(prev.get("dist_yi") or 0.0)
        prev_out_total = -dist if dist > 0 else None
    else:
        prev_out_total = None
    groups = _enrich_group_points(etf_df, cost, index_data, groups_by_index)
    # 组级：上一轮出货阶段净流出 = 峰值→轮次结束日该组净申赎之和（需为负）
    if etf_df is not None and len(etf_df) and prev is not None:
        p_start = str(prev.get("peak") or prev.get("start") or "")[:10]
        p_end = str(prev.get("end") or "")[:10]
        for g in groups:
            gname = str(g.get("index_name") or "")
            if p_start and p_end:
                if groups_by_index is not None:
                    gdf = groups_by_index.get(gname)
                    if gdf is not None and len(gdf):
                        psub = gdf.loc[(gdf["date"] >= p_start) & (gdf["date"] <= p_end)]
                    else:
                        psub = etf_df.iloc[0:0]
                else:
                    psub = etf_df.loc[
                        (etf_df["index"].astype(str) == gname)
                        & (etf_df["date"].astype(str).str.slice(0, 10) >= p_start)
                        & (etf_df["date"].astype(str).str.slice(0, 10) <= p_end)]
                psum = float(pd.to_numeric(psub.get("net_sub_yi"), errors="coerce").sum()) if len(psub) else 0.0
            else:
                psum = 0.0
            prev_out = round(psum, 4) if psum < 0 else None
            g["prev_outflow_yi"] = prev_out
            net_g = _num(g.get("net_inflow_yi"))
            g["reflux_ratio"] = (round(net_g / abs(prev_out), 4)
                                 if (prev_out is not None and prev_out < 0
                                     and net_g is not None and net_g > 0) else None)
    else:
        for g in groups:
            g["prev_outflow_yi"] = None
            g["reflux_ratio"] = None
    cost = dict(cost or {})
    cost["groups"] = groups
    cost["previous_round_index"] = prev.get("index") if prev is not None else None
    cost["previous_outflow_yi"] = round(prev_out_total, 4) if prev_out_total is not None else None
    net_all = _num(cost.get("net_inflow_yi"))
    cost["reflux_ratio"] = (round(net_all / abs(prev_out_total), 4)
                            if (prev_out_total is not None and prev_out_total < 0
                                and net_all is not None and net_all > 0) else None)
    return cost


def _split_events(etf_df: pd.DataFrame) -> list[dict]:
    if etf_df is None or len(etf_df) == 0 or "split_day" not in etf_df.columns:
        return []
    sub = etf_df.loc[etf_df["split_day"].astype(bool), ["date", "code", "index", "split_factor"]]
    out = []
    for r in sub.itertuples(index=False):
        out.append({
            "date": str(getattr(r, "date", ""))[:10],
            "code": str(getattr(r, "code", "")),
            "index": str(getattr(r, "index", "")),
            "factor": round(float(getattr(r, "split_factor", 1.0) or 1.0), 4),
        })
    return out


def _curve_payload(pool_daily: pd.DataFrame) -> list[dict]:
    if pool_daily is None or len(pool_daily) == 0:
        return []
    out = []
    for r in pool_daily[["date", "net_sub_yi", "aum_yi", "cum_yi"]].itertuples(index=False):
        out.append({
            "date": str(r.date)[:10],
            "net_yi": round(float(r.net_sub_yi), 2) if pd.notna(r.net_sub_yi) else None,
            "aum_yi": round(float(r.aum_yi), 1) if pd.notna(r.aum_yi) else None,
            "cum_yi": round(float(r.cum_yi), 2) if pd.notna(r.cum_yi) else None,
        })
    return out


def _empty_cost_result(pool, as_of: str, rule_version: str, reason: str,
                       daily=None, etf_df=None) -> dict:
    return {
        "ok": False, "reason": reason,
        "as_of": as_of or "", "data_date": "",
        "rounds": [], "pool": pool, "cost": {}, "exit_behavior": {},
        "exit_position": {}, "curve": _curve_payload(daily) if daily is not None else [],
        "split_events": _split_events(etf_df) if etf_df is not None else [],
        "rule_version": rule_version,
    }


def load_cost_page_data(pool=None, as_of_date: str | None = None,
                        round_index: int | None = None,
                        rules: dict | None = None) -> dict:
    """成本跟踪页首屏 + 轮次切换数据（只读本地；同步；上下文缓存 + 结果缓存）。

    重数据（读湖/拆分/置信度/自动分段/出金行为/指数点位）按数据签名缓存；
    切换轮次只重算选中轮次成本与组级指数点（<0.3s）。
    """
    pool = list(pool) if pool is not None else load_pool()
    enabled = [e for e in pool if isinstance(e, dict) and e.get("enabled", True)]
    as_of = str(as_of_date or "")[:10] or None
    rule = dict(COST_ROUND_RULES)
    if isinstance(rules, dict):
        for k in rule:
            if k in rules and rules.get(k) is not None:
                rule[k] = rules[k]
    lake = get_lake()
    cmap = _index_code_map()
    idx_codes = sorted(({cmap.get(str(e.get("index") or ""), "") for e in enabled} - {""})
                       | {BENCHMARK_CODE})
    ov_meta = load_round_overrides()
    sig = _fmt_sig(pool)
    ctx_key = (
        sig, as_of, json.dumps(rule, sort_keys=True, ensure_ascii=False),
        _data_signature(enabled, lake, idx_codes),
        json.dumps(ov_meta, sort_keys=True, ensure_ascii=False),
        getattr(settings, "USER_DATA_DIR", ""),
    )
    try:
        ctx = _CONTEXT_CACHE.get("value") if _CONTEXT_CACHE.get("key") == ctx_key else None
        if ctx is None:
            etf_df = _build_prepared_frame(enabled, as_of or "")
            if len(etf_df) == 0:
                return _empty_cost_result(
                    pool, as_of or "", rule["version"],
                    "池内暂无本地 ETF 份额/行情数据（先刷新数据）")
            daily = pool_daily_flow(etf_df)
            etf_df = apply_cost_confidence(etf_df, daily, COST_CONFIDENCE_RULES)
            rounds_out = detect_pool_rounds(daily, rule)
            rounds_auto = [dict(r) for r in (rounds_out.get("rounds") or [])]
            rounds = [dict(r) for r in rounds_auto]
            ov_pool_sig = str(ov_meta.get("pool_sig") or "")
            ov_rule = str(ov_meta.get("rule_version") or "")
            overrides = ov_meta.get("overrides") if isinstance(ov_meta.get("overrides"), list) else []
            raw_partition = ov_meta.get("rounds") if isinstance(ov_meta.get("rounds"), list) else []
            if ov_rule and ov_rule != str(rule["version"]):
                overrides = []
                raw_partition = []
            if ov_pool_sig and ov_pool_sig != sig:
                overrides = []
                raw_partition = []
            manual_partition = False
            if raw_partition:
                norm_part = [
                    {"start": str(x.get("start") or "")[:10],
                     "end": str(x.get("end") or "")[:10]}
                    for x in raw_partition
                    if isinstance(x, dict) and x.get("start") and x.get("end")
                ]
                if norm_part:
                    built = rounds_from_partition(daily, norm_part, rule)
                    built_rounds = [dict(r) for r in (built.get("rounds") or [])]
                    if built_rounds:
                        rounds = built_rounds
                        manual_partition = True
            if overrides and not manual_partition:
                rounds = apply_round_overrides(rounds, overrides)
            data_date = str(etf_df["date"].max())[:10]
            history_start = str(etf_df["date"].min())[:10]
            if not rounds:
                return _empty_cost_result(
                    pool, as_of or data_date, rule["version"],
                    "暂无足够的全池份额历史，无法生成轮次", daily=daily, etf_df=etf_df)
            index_data = _load_index_data(etf_df, enabled, as_of or "")
            benchmark = load_benchmark_history(
                lake, as_of or data_date, log_label="成本跟踪中证全指基准")
            completed = [r for r in rounds if r.get("completed")]
            exit_beh = compute_exit_behavior(completed, etf_df)
            usable = int(exit_beh.get("usable_rounds") or 0)
            exit_beh["sample_warn"] = usable < 8
            exit_beh["three_view"] = {
                "median": exit_beh.get("median"),
                "p25": exit_beh.get("p25"),
                "p75": exit_beh.get("p75"),
                "amount_weighted": exit_beh.get("amount_weighted"),
                "sample_rounds": usable,
                "vwap_median": exit_beh.get("vwap_median"),
            }
            manual_flag = bool(ov_rule == str(rule["version"])
                               and (not ov_pool_sig or ov_pool_sig == sig)
                               and (manual_partition or overrides))
            ctx = {
                "pool": pool, "rules": rule, "rule_version": rule["version"],
                "as_of": as_of or data_date, "data_date": data_date,
                "history_start": history_start, "etf_df": etf_df, "daily": daily,
                "rounds": rounds, "rounds_auto": rounds_auto,
                "overrides": overrides, "manual_flag": manual_flag,
                "manual_partition": manual_partition,
                "groups_by_index": _index_groups(etf_df),
                "index_data": index_data, "exit_behavior": exit_beh,
                "benchmark": benchmark,
                "curve": _curve_payload(daily), "split_events": _split_events(etf_df),
                "pool_sig": sig, "ctx_key": ctx_key,
            }
            _CONTEXT_CACHE["key"] = ctx_key
            _CONTEXT_CACHE["value"] = ctx
            _RESULT_CACHE.clear()
        else:
            # 使用上下文时确认池变量为缓存版本（id 保持一致）
            pool = ctx.get("pool", pool)
            sig = ctx.get("pool_sig", sig)
            rule = ctx.get("rules", rule)
        rounds = ctx["rounds"]
        selected = None
        if round_index is not None:
            try:
                want = int(round_index)
                selected = next((r for r in rounds if int(r.get("index") or 0) == want), None)
            except (TypeError, ValueError):
                selected = None
        if selected is None:
            selected = rounds[-1]
        sel_idx = int(selected.get("index") or 0)
        res_key = (ctx_key, sel_idx)
        if res_key in _RESULT_CACHE:
            cached = _RESULT_CACHE[res_key]
            # 输出引用会在 UI 端按当前轮更新；返回缓存安全副本的浅层结构
            return cached
        etf_df = ctx["etf_df"]
        cost = compute_round_cost(etf_df, selected, as_of=as_of or None)
        cost = _enrich_selected_cost(etf_df, rounds, selected, cost,
                                     ctx["index_data"],
                                     ctx.get("groups_by_index"))
        exit_beh = ctx["exit_behavior"]
        exit_pos = exit_position_vs_history(cost.get("cost_dev_nav"), exit_beh)
        rounds_view = []
        auto_by_idx = {int(r.get("index") or 0): r for r in (ctx.get("rounds_auto") or [])}
        manual_partition = bool(ctx.get("manual_partition"))
        for r in rounds:
            rr = dict(r)
            auto_rec = auto_by_idx.get(int(r.get("index") or 0))
            if not manual_partition and auto_rec is not None:
                rr["auto_start"] = auto_rec.get("start")
                rr["auto_end"] = auto_rec.get("end")
                rr["auto_peak"] = auto_rec.get("peak")
            if ctx["manual_flag"]:
                rr["manual"] = bool(r.get("manual")) or manual_partition or any(
                    int(o.get("round_index") or 0) == int(r.get("index") or 0)
                    for o in ctx["overrides"] if isinstance(o, dict))
            rr["is_selected"] = int(r.get("index") or 0) == sel_idx
            rounds_view.append(rr)
        selected_view = next((r for r in rounds_view
                              if int(r.get("index") or 0) == sel_idx), dict(selected))
        out = {
            "ok": True,
            "pool": ctx["pool"],
            "rule_version": ctx["rule_version"],
            "rules": ctx["rules"],
            "confidence_rules": dict(COST_CONFIDENCE_RULES),
            "as_of": ctx["as_of"],
            "data_date": ctx["data_date"],
            "history_start": ctx["history_start"],
            "rounds": rounds_view,
            "auto_rounds": [dict(r) for r in (ctx.get("rounds_auto") or [])],
            "selected_round": selected_view,
            "selected_index": sel_idx,
            "active_round": next((r for r in rounds_view if not r.get("completed")), None),
            "cost": cost,
            "exit_behavior": exit_beh,
            "exit_position": exit_pos,
            "curve": ctx["curve"],
            "benchmark": ctx.get("benchmark") or {
                "name": BENCHMARK_NAME, "code": BENCHMARK_CODE,
                "source": "missing", "series": []},
            "split_events": ctx["split_events"],
            "manual_override_active": ctx["manual_flag"],
            "manual_partition": manual_partition,
            "pool_sig": ctx["pool_sig"],
            "point_sources": {k: {"code": v.get("code"), "source": v.get("source")}
                              for k, v in ctx["index_data"].items()},
        }
        _RESULT_CACHE[res_key] = out
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("成本跟踪数据服务失败：%s", exc)
        return {
            "ok": False, "reason": f"成本数据计算失败：{exc}",
            "as_of": as_of or "", "data_date": "", "rounds": [],
            "pool": pool, "cost": {}, "exit_behavior": {}, "exit_position": {},
            "curve": [], "split_events": [], "rule_version": rule["version"],
        }


def save_round_partition(rounds, pool=None,
                         rule_version: str = COST_RULES_VERSION) -> dict:
    """保存完整轮次分区（v2 覆盖；轮次数量可变、支持拆分/合并后的区间列表）。

    只写 `etf_flow_round_overrides.json`（原子写、池签名/规则版本隔离），不改池配置与
    原始份额数据；区间须按时间升序且不重叠（交界处共享边界日）。
    """
    pool = list(pool) if pool is not None else load_pool()
    sig = _fmt_sig(pool)
    items = []
    for rec in rounds or []:
        if not isinstance(rec, dict):
            continue
        s = str(rec.get("start") or "")[:10]
        e = str(rec.get("end") or "")[:10]
        if not s or not e or s > e:
            return {"ok": False, "reason": "轮次边界无效（需 start ≤ end）"}
        items.append({"start": s, "end": e})
    if not items:
        return {"ok": False, "reason": "轮次列表不能为空"}
    items.sort(key=lambda x: x["start"])
    for i in range(1, len(items)):
        if items[i]["start"] < items[i - 1]["end"]:
            return {"ok": False, "reason": "轮次区间存在重叠"}
    payload = {
        "version": 2,
        "rule_version": str(rule_version),
        "pool_sig": sig,
        "rounds": items,
        "updated_at": _now(),
    }
    ok = save_round_overrides(payload)
    invalidate_cost_cache()
    return {"ok": bool(ok), "payload": payload,
            "reason": "" if ok else "写入轮次覆盖配置失败"}


def save_round_boundary_override(round_index: int, start: str, end: str,
                                 pool=None, rule_version: str = COST_RULES_VERSION) -> dict:
    """保存某轮手动边界覆盖（独立 JSON；不写池/原始数据）。"""
    pool = list(pool) if pool is not None else load_pool()
    sig = _fmt_sig(pool)
    existing = load_round_overrides()
    items = []
    if (existing and str(existing.get("rule_version") or "") == str(rule_version)
            and str(existing.get("pool_sig") or "") == sig):
        items = [dict(x) for x in (existing.get("overrides") or []) if isinstance(x, dict)]
    try:
        ridx = int(round_index)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "轮次号无效"}
    s = str(start or "")[:10]
    e = str(end or "")[:10]
    if not s or not e or s > e:
        return {"ok": False, "reason": "边界日期无效（需 start ≤ end）"}
    items = [x for x in items if int(x.get("round_index") or 0) != ridx]
    items.append({"round_index": ridx, "start": s, "end": e})
    items.sort(key=lambda x: int(x.get("round_index") or 0))
    payload = {
        "version": 1,
        "rule_version": str(rule_version),
        "pool_sig": sig,
        "overrides": items,
        "updated_at": _now(),
    }
    ok = save_round_overrides(payload)
    invalidate_cost_cache()
    return {"ok": bool(ok), "payload": payload,
            "reason": "" if ok else "写入轮次覆盖配置失败"}


def reset_round_boundaries() -> bool:
    ok = clear_round_overrides()
    invalidate_cost_cache()
    return bool(ok)
