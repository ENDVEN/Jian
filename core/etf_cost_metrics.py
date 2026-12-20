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
    "COST_ROUND_RULES", "COST_CONFIDENCE_RULES", "COST_RULES_VERSION",
    "prepare_etf_flow_frame", "pool_daily_flow", "apply_cost_confidence",
    "detect_pool_rounds", "apply_round_overrides", "rounds_from_partition",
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
    # 置信度/边界强度基准：本轮振幅达到滚动规模基准的 40% 记满分（0-100 因子）
    "confidence_scale_pct": 40.0,
    # 轮次置信度四因子权重（规模 / 广度 / 持续度 / 证据质量）
    "confidence_weights": {
        "scale": 0.30, "breadth": 0.25, "persistence": 0.25, "quality": 0.20,
    },
    # 轮次边界置信度四因子权重（流量强度 / 广度 / 持续度 / 数据质量）
    "boundary_weights": {
        "flow_strength": 0.35, "breadth": 0.30,
        "participation": 0.20, "data_quality": 0.15,
    },
}
COST_CONFIDENCE_RULES: dict = {
    "version": "etf_cost_confidence_v2",
    "vol_window": 20,
    "min_vol_days": 5,
    "local_explicit_v": 1.8,
    "local_explicit_f": 0.15,
    "local_watch_v": 1.3,
    "local_watch_f": 0.10,
    "share_only_f": 0.30,
    "local_conf_cap": 0.80,        # 单只局部明确即使不共振也计入，但置信度封顶
    "group_boost": 0.08,
    "pool_boost": 0.10,
    "core_conf_min": 0.70,         # 核心成本只取 high-conf 日
    "wide_conf_min": 0.25,         # 宽区间包含疑似/观察日；也是有效证据覆盖门槛
}


def _num(series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _fast_num(series) -> pd.Series:
    """已是数值列时直接复用，避免重复 `pd.to_numeric` 全量转换（口径与 `_num` 一致）。"""
    if isinstance(series, pd.Series) and pd.api.types.is_numeric_dtype(series):
        return series
    return _num(series)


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


_POOL_DAILY_COLUMNS = [
    "date", "net_sub_yi", "aum_yi", "n_valid", "n_pos", "n_neg",
    "n_groups", "n_groups_pos", "n_groups_neg", "n_groups_total", "cum_yi",
]


def pool_daily_flow(etf_df) -> pd.DataFrame:
    """已规整的 ETF 日表（可多只）→ 全池按日净申赎/规模（不填 0 伪造缺失）。

    ★2.59 性能：整表向量化 groupby 聚合（原逐日 Python 循环在 24 只 × 2k 日上约 2s），
    口径与原逐日循环完全一致（空值不填 0、组数只统计有效方向）。
    """
    if etf_df is None or len(etf_df) == 0:
        return pd.DataFrame(columns=_POOL_DAILY_COLUMNS)
    df = pd.DataFrame(etf_df)
    if "date" not in df.columns:
        return pd.DataFrame()
    if "net_sub_yi" not in df.columns or "aum_yi" not in df.columns:
        return pd.DataFrame()
    dates = df["date"].map(_date_str)
    flow = _num(df["net_sub_yi"])
    aum = _num(df["aum_yi"])
    valid = flow.notna()
    pos = flow > 0
    neg = flow < 0
    work = pd.DataFrame({
        "date": dates.to_numpy(),
        "_flow": flow.to_numpy(),
        "_aum": aum.to_numpy(),
        "_valid": valid.to_numpy(dtype=bool),
        "_pos": pos.to_numpy(dtype=bool),
        "_neg": neg.to_numpy(dtype=bool),
    })
    grouped = work.groupby("date", sort=True)
    out = pd.DataFrame({
        "net_sub_yi": grouped["_flow"].sum(min_count=1),
        "aum_yi": grouped["_aum"].sum(min_count=1),
        "n_valid": grouped["_valid"].sum().astype(int),
        "n_pos": grouped["_pos"].sum().astype(int),
        "n_neg": grouped["_neg"].sum().astype(int),
    })
    if "index" in df.columns:
        idx_df = pd.DataFrame({
            "date": dates.to_numpy(),
            "_index": df["index"].to_numpy(),
            "_valid": valid.to_numpy(dtype=bool),
            "_pos": pos.to_numpy(dtype=bool),
            "_neg": neg.to_numpy(dtype=bool),
        })
        total_groups = idx_df.loc[idx_df["_valid"]].groupby("date")["_index"].nunique()
        pos_groups = idx_df.loc[idx_df["_pos"]].groupby("date")["_index"].nunique()
        neg_groups = idx_df.loc[idx_df["_neg"]].groupby("date")["_index"].nunique()
        out["n_groups"] = pos_groups.reindex(out.index).fillna(0).astype(int)
        out["n_groups_pos"] = out["n_groups"]
        out["n_groups_neg"] = neg_groups.reindex(out.index).fillna(0).astype(int)
        out["n_groups_total"] = total_groups.reindex(out.index).fillna(0).astype(int)
    else:
        for col in ("n_groups", "n_groups_pos", "n_groups_neg", "n_groups_total"):
            out[col] = 0
    out = out.reset_index()
    out["date"] = out["date"].astype(str).str.slice(0, 10)
    out = out[_POOL_DAILY_COLUMNS[:-1]]
    if len(out):
        out["cum_yi"] = out["net_sub_yi"].fillna(0.0).cumsum()
    else:
        out["cum_yi"] = pd.Series(dtype=float)
    return out[_POOL_DAILY_COLUMNS]


def apply_cost_confidence(etf_df, pool_daily=None, rules: dict | None = None) -> pd.DataFrame:
    """单 ETF 局部证据 → 指数组/全池共振 → 成本归因置信度（Promax 分层）。

    在已规整日表上追加：`conf`(0–1)、`conf_base`、`conf_label`、`conf_kind`
    (`strong/group/local/low`)、`conf_group_res`、`conf_pool_res`、`conf_quality`。
    关键原则：**池评分只做共振背景，不做唯一硬门控**；单只 ETF 局部明确即使全池不共振
    也计入成本，但置信度封顶 `local_conf_cap`（默认 0.80），标签「局部异动」；
    `share_only`（份额大增但未放量）只进观察/宽区间，不进核心成本；缺失/拆分日不伪造。
    """
    if etf_df is None or len(etf_df) == 0:
        return pd.DataFrame()
    rule = dict(COST_CONFIDENCE_RULES)
    if isinstance(rules, dict):
        for k in rule:
            if k in rules and rules.get(k) is not None:
                rule[k] = rules[k]
    df = pd.DataFrame(etf_df).copy()
    df["date"] = df["date"].map(_date_str)
    required = {"code", "date", "net_sub_yi"}
    if not required.issubset(df.columns):
        return df
    df["net_sub_yi"] = _num(df["net_sub_yi"])
    amount_yuan = _num(df["amount"]) if "amount" in df.columns else pd.Series(np.nan, index=df.index)
    df["_amount_yi"] = amount_yuan / 1e8
    nav_used = _num(df["nav_used"]) if "nav_used" in df.columns else pd.Series(np.nan, index=df.index)
    df["_nav_used"] = nav_used
    df["_price_ret"] = nav_used.groupby(df["code"].astype(str)).pct_change() \
        if "code" in df.columns else np.nan

    # ---- Layer 1：单 ETF 局部特征（按自身历史，不看池评分） ----
    v_col = np.full(len(df), np.nan, dtype=float)
    f_col = np.full(len(df), np.nan, dtype=float)
    p_col = np.ones(len(df), dtype=float)
    c_col = np.full(len(df), 0.5, dtype=float)
    df["_idx_pos"] = np.arange(len(df))
    for code, idxs in df.groupby("code", sort=False).groups.items():
        idx_list = list(idxs)
        g = df.loc[idx_list].sort_values("date")
        pos_idx = g.index.to_numpy()
        amt = _num(g["amount"]) / 1e8
        win = max(1, int(rule["vol_window"]))
        min_days = max(1, min(win, int(rule["min_vol_days"])))
        avg_amt = amt.rolling(win, min_periods=min_days).mean()
        v = amt / avg_amt.where(avg_amt > 0)
        f = _num(g["net_sub_yi"]) / amt.where(amt > 0)
        net_sub = _num(g["net_sub_yi"])
        p = net_sub.gt(0).rolling(5, min_periods=1).mean()
        ret = _num(g["nav_used"]).pct_change() if "nav_used" in g.columns else pd.Series(np.nan, index=g.index)
        c = pd.Series(np.where(
            (net_sub > 0) & (ret <= 0), 1.0,
            np.where((net_sub < 0) & (ret >= 0), 1.0, 0.5)), index=g.index)
        # 映射回原行索引位置
        df.loc[pos_idx, "_v"] = v.to_numpy(dtype=float)
        df.loc[pos_idx, "_f"] = f.to_numpy(dtype=float)
        df.loc[pos_idx, "_p"] = p.to_numpy(dtype=float)
        df.loc[pos_idx, "_c"] = c.to_numpy(dtype=float)

    v_s = _num(df["_v"])
    f_s = _num(df["_f"])
    p_s = _num(df["_p"]).fillna(1.0)
    c_s = _num(df["_c"]).fillna(0.5)
    net_s = _num(df["net_sub_yi"])
    abs_f = f_s.abs()
    active = net_s.notna() & (net_s != 0)
    direction = np.where(net_s > 0, 1.0, np.where(net_s < 0, -1.0, 0.0))
    direction = pd.Series(direction, index=df.index)
    # 数据质量：拆分日不参与；NAV/VWAP fallback 降权；缺量价数据降权
    quality = pd.Series(1.0, index=df.index)
    if "split_day" in df.columns:
        quality = quality.where(~df["split_day"].astype(bool), 0.0)
    if "nav_fallback" in df.columns:
        quality = quality.where(~df["nav_fallback"].astype(bool), quality * 0.70)
    if "vwap_fallback" in df.columns:
        quality = quality.where(~df["vwap_fallback"].astype(bool), quality * 0.90)
    quality = quality.where(v_s.notna() & f_s.notna(), quality * 0.60).fillna(1.0)

    # 局部状态与基础置信度（不共振封顶 ≤ local_conf_cap）
    share_only = active & (abs_f >= float(rule["share_only_f"])) & (
        (v_s < float(rule["local_watch_v"])) | v_s.isna())
    local_explicit = active & (
        ((v_s >= float(rule["local_explicit_v"])) & (abs_f >= float(rule["local_explicit_f"])))
        | ((v_s >= 2.5) & (abs_f >= 0.10)))
    local_watch = active & (~local_explicit) & (~share_only) & (
        v_s >= float(rule["local_watch_v"])) & (abs_f >= float(rule["local_watch_f"]))
    cap = float(rule["local_conf_cap"])
    conf_base = pd.Series(0.0, index=df.index)
    # 局部明确：0.72~0.80；局部疑似：0.40~0.65；份额异动：0.25~0.45；常规：≤0.30
    ex_val = (0.72 + 0.06 * ((v_s.clip(upper=3.0) - 1.8) / 1.2).clip(0, 1)
              + 0.04 * (abs_f / 0.30).clip(0, 1)).clip(upper=cap)
    wa_val = (0.40 + 0.10 * ((v_s.clip(lower=1.3, upper=1.8) - 1.3) / 0.5).clip(0, 1)
              + 0.10 * (abs_f / 0.25).clip(0, 1)).clip(upper=0.65)
    sh_val = (0.25 + 0.15 * (abs_f / 0.50).clip(0, 1)).clip(upper=0.45)
    norm_val = (0.12 + 0.12 * (abs_f / 0.10).clip(0, 1)
                + 0.04 * ((v_s.fillna(0).clip(lower=1.0, upper=1.3) - 1.0) / 0.3)).clip(upper=0.30)
    conf_base = conf_base.mask(share_only, sh_val)
    conf_base = conf_base.mask(local_watch, wa_val)
    conf_base = conf_base.mask(local_explicit, ex_val)
    conf_base = conf_base.mask(active & ~share_only & ~local_watch & ~local_explicit, norm_val)
    conf_base = conf_base.where(active, 0.0).clip(lower=0.0, upper=cap)

    # ---- Layer 2：指数组 / 全池共振（同向参与；向量化聚合，避免逐日逐组 Python 循环） ----
    # 注：`pool_daily` 参数保留供上层显式传入，但共振广度直接由同批次行聚合更一致、更快。
    _ = pool_daily
    df["_dir"] = direction
    df["_valid_flow"] = df["net_sub_yi"].notna().astype(float)
    df["_qual_ev"] = (
        (df["_dir"] != 0) & (v_s.fillna(0) >= 1.2) & (abs_f.fillna(0) >= 0.08)
    ).astype(float)
    group_res = pd.Series(False, index=df.index)
    if "index" in df.columns and len(df):
        gagg = df.groupby(["date", "index", "_dir"], sort=False).agg(
            ev_n=("_qual_ev", "sum"), total_n=("_valid_flow", "sum")).reset_index()
        gagg["_res"] = (
            (gagg["_dir"] != 0)
            & ((gagg["ev_n"] >= 2)
               | ((gagg["total_n"] >= 2)
                  & ((gagg["ev_n"] / gagg["total_n"].where(gagg["total_n"] > 0)) >= 0.5)))
        )
        gmp = gagg.set_index(["date", "index", "_dir"])["_res"]
        gidx = pd.MultiIndex.from_arrays([df["date"], df["index"], df["_dir"]])
        group_res = pd.Series(gidx.map(gmp), index=df.index).fillna(False).astype(bool)
    pool_res = pd.Series(False, index=df.index)
    if len(df):
        sagg = df.groupby(["date", "_dir"], sort=False)["_valid_flow"].sum().rename("n_same")
        ev_df = df.loc[df["_qual_ev"] > 0]
        if len(ev_df) and "index" in df.columns:
            grp = ev_df.groupby(["date", "_dir"], sort=False)["index"].nunique().rename("n_grp")
            sagg = sagg.to_frame().join(grp, how="left").fillna({"n_grp": 0})
        else:
            sagg = sagg.to_frame()
            sagg["n_grp"] = 0.0
        sagg["_res"] = (
            (sagg.index.get_level_values("_dir") != 0)
            & (sagg["n_same"] >= 3) & (sagg["n_grp"] >= 2)
        )
        smp = sagg["_res"]
        sidx = pd.MultiIndex.from_arrays([df["date"], df["_dir"]])
        pool_res = pd.Series(sidx.map(smp), index=df.index).fillna(False).astype(bool)

    # ---- Layer 3：合成置信度、标签、方向/共振 flags ----
    conf = conf_base * quality
    labels = pd.Series("低置信", index=df.index)
    kinds = pd.Series("low", index=df.index)
    labels = labels.mask(local_explicit | local_watch, "局部异动")
    kinds = kinds.mask(local_explicit | local_watch, "local")
    conf = conf.mask(local_explicit | local_watch, (conf + 0.0))
    # 共振加成只给非 share_only 的正/负向证据；share_only 保持 observation
    boost_group = pd.Series(0.0, index=df.index)
    boost_group = boost_group.mask(group_res & ~share_only & (conf_base >= 0.40), float(rule["group_boost"]))
    boost_pool = pd.Series(0.0, index=df.index)
    boost_pool = boost_pool.mask(pool_res & ~share_only & (conf_base >= 0.40), float(rule["pool_boost"]))
    conf = (conf + boost_group + boost_pool).clip(lower=0.0, upper=1.0)
    # 标签：全池确认 / 组内确认 / 局部异动 / 份额异动待确认 / 低置信
    group_tag = group_res & ~share_only & (conf_base >= 0.40)
    pool_tag = pool_res & ~share_only & (conf_base >= 0.40)
    labels = labels.mask(group_tag, "组内确认")
    kinds = kinds.mask(group_tag, "group")
    labels = labels.mask(pool_tag, "全池确认")
    kinds = kinds.mask(pool_tag, "strong")
    labels = labels.mask(share_only, "份额异动待确认")
    kinds = kinds.mask(share_only, "low")
    labels = labels.mask(active & ~share_only & ~local_explicit & ~local_watch & ~group_tag & ~pool_tag, "低置信")
    # 质量太低/conf 过低的非局部事件压回低置信
    weak = conf < 0.25
    labels = labels.mask(weak, "低置信")
    kinds = kinds.mask(weak, "low")

    df["conf"] = conf.round(4)
    df["conf_base"] = conf_base.round(4)
    df["conf_label"] = labels
    df["conf_kind"] = kinds
    df["conf_group_res"] = group_res.astype(bool)
    df["conf_pool_res"] = pool_res.astype(bool)
    df["conf_quality"] = quality.round(3)
    df["conf_v"] = v_s.round(4)
    df["conf_f"] = f_s.round(4)
    df["conf_dir"] = direction
    return df.drop(columns=["_amount_yi", "_nav_used", "_price_ret", "_idx_pos", "_v",
                            "_f", "_p", "_c", "_dir", "_valid_flow", "_qual_ev"],
                   errors="ignore")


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


def _attach_boundary_confidence(rounds, df: pd.DataFrame,
                                scale_series: pd.Series, rule: dict) -> None:
    """给轮次附加边界置信度四因子（就地写入 boundary_confidence / boundary_factors）。

    因子定义（0-1，0-100 加权）：
      · flow_strength：本轮振幅（建仓累计 + 出货回撤）相对滚动规模基准的比例；
        达到 confidence_scale_pct（默认 40% AUM）记满分，替换原先 /（阈值×8）的过严口径；
      · breadth：建仓阶段净流入的指数组占比 与 出货阶段净流出的指数组占比 的平均
        （进行中轮次只取建仓阶段）；
      · participation：建仓阶段全池净流入交易日占比 与 出货阶段净流出交易日占比 的平均；
      · data_quality：有有效份额/净值记录的交易日占比（0.5 + 0.45×有效占比）。
    """
    if not rounds:
        return
    n_valid_v = _num(df["n_valid"]) if "n_valid" in df.columns else None
    n_pos_v = _num(df["n_pos"]) if "n_pos" in df.columns else None
    n_neg_v = _num(df["n_neg"]) if "n_neg" in df.columns else None
    gp_v = _num(df["n_groups_pos"]) if "n_groups_pos" in df.columns else None
    gn_v = _num(df["n_groups_neg"]) if "n_groups_neg" in df.columns else None
    gt_v = _num(df["n_groups_total"]) if "n_groups_total" in df.columns else None
    old_g_v = _num(df["n_groups"]) if "n_groups" in df.columns else None
    weights = rule.get("boundary_weights") or COST_ROUND_RULES["boundary_weights"]
    scale_pct = max(1e-6, float(rule.get("confidence_scale_pct") or 40.0) / 100.0)
    for rec in rounds:
        r_start, r_end = str(rec.get("start") or ""), str(rec.get("end") or "")
        rsub = df.loc[(df["date"] >= r_start) & (df["date"] <= r_end)] if len(df) else df
        peak = str(rec.get("peak") or "")
        if not peak or peak < r_start or peak > r_end:
            peak = r_end
        if len(rsub) and "date" in rsub.columns:
            acc = rsub.loc[rsub["date"] <= peak]
            dist = rsub.loc[rsub["date"] > peak]
        else:
            acc, dist = rsub, rsub.iloc[0:0]
        scaled = scale_series.loc[rsub.index] if len(rsub) else pd.Series(dtype=float)
        scale_mean = float(scaled.mean()) if len(scaled) else 0.0
        amp = float(rec.get("accum_yi") or 0.0) + float(rec.get("dist_yi") or 0.0)
        strength = (min(1.0, max(0.0, amp / (scale_mean * scale_pct)))
                    if scale_mean > 0 else 0.5)

        def _breadth(part: pd.DataFrame, is_acc: bool) -> float | None:
            if len(part) == 0:
                return None
            if gp_v is not None and gn_v is not None and gt_v is not None:
                vals = (gp_v if is_acc else gn_v).loc[part.index]
                tot = gt_v.loc[part.index].replace(0, np.nan)
                if tot.notna().any():
                    return float((vals / tot).clip(lower=0, upper=1).mean())
            if old_g_v is not None and is_acc:
                return float((old_g_v.loc[part.index] / 4.0).clip(lower=0, upper=1).mean())
            return None

        b_vals = [v for v in (_breadth(acc, True), _breadth(dist, False)) if v is not None]
        breadth = float(np.mean(b_vals)) if b_vals else 0.5

        def _persist(part: pd.DataFrame, pos_side: bool) -> float | None:
            if len(part) == 0:
                return None
            side = n_pos_v if pos_side else n_neg_v
            if side is None or n_valid_v is None:
                return None
            nv = n_valid_v.loc[part.index].replace(0, np.nan)
            if not nv.notna().any():
                return None
            return float((side.loc[part.index] / nv).clip(lower=0, upper=1).mean())

        p_vals = [v for v in (_persist(acc, True), _persist(dist, False)) if v is not None]
        part_score = float(np.mean(p_vals)) if p_vals else 0.5

        if n_valid_v is not None and len(rsub):
            q_valid = float((n_valid_v.loc[rsub.index] > 0).mean())
        else:
            q_valid = 0.5
        quality = 0.5 + 0.45 * q_valid if q_valid > 0 else 0.5
        factors = {
            "flow_strength": round(float(strength), 3),
            "breadth": round(float(breadth), 3),
            "participation": round(float(part_score), 3),
            "data_quality": round(float(quality), 3),
        }
        conf_val = 100.0 * (
            float(weights.get("flow_strength", 0.35)) * strength
            + float(weights.get("breadth", 0.30)) * breadth
            + float(weights.get("participation", 0.20)) * part_score
            + float(weights.get("data_quality", 0.15)) * quality
        )
        rec["boundary_confidence"] = int(max(0, min(100, round(conf_val))))
        rec["boundary_factors"] = factors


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
            cur_val = float(cum[last_i])
            peak_val = max(run_peak_val, cur_val)
            peak_date = dates[run_peak_i] if run_peak_i is not None else dates[last_i]
            if cur_val > run_peak_val or run_peak_i is None:
                peak_date = dates[last_i]
            rounds.append({
                "start": dates[start_i],
                "end": dates[last_i],
                "peak": peak_date,
                "completed": False,
                "status": "active",
                "accum_yi": round(peak_val - start_val, 4),
                "dist_yi": 0.0,
                "close_ratio_actual": None,
                "duration_days": int(last_i - start_i),
                "start_value": round(start_val, 4),
                "peak_value": round(peak_val, 4),
                "end_value": round(cur_val, 4),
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
    _attach_boundary_confidence(rounds, df, scale_series, rule)
    return {
        "rule_version": rule["version"],
        "rules": rule,
        "scale_basis": "rolling_mean_aum",
        "latest_date": dates[-1] if dates else "",
        "rounds": rounds,
    }


def rounds_from_partition(pool_daily, partition, rules: dict | None = None) -> dict:
    """按用户显式轮次分区（区间列表）重建轮次记录（纯函数，不 IO）。

    partition: `[{"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}, ...]`；按时间排序后
    规整为从首个交易日到最新交易日的连续覆盖（首尾对齐、补足间隙）；每段以区间内
    累计净流入最高日为 peak；除最后一段外均为 completed，最后一段（截至数据日）为
    active。用于「调整轮次」自由增删/合并/拆分后重算成本与出金行为，不再依赖固定
    自动轮次数，避免叠加冲突。
    """
    rule = _merge_rules(rules)
    df = (pd.DataFrame() if pool_daily is None else pd.DataFrame(pool_daily).copy())
    if len(df) == 0 or "date" not in df.columns or "cum_yi" not in df.columns:
        return {"rule_version": rule["version"], "rules": rule,
                "scale_basis": "rolling_mean_aum", "rounds": [], "latest_date": ""}
    df["date"] = df["date"].map(_date_str)
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    dates = df["date"].tolist()
    n = len(dates)
    cum = _num(df["cum_yi"]).fillna(0.0).to_numpy(dtype=float)
    aum = _num(df["aum_yi"]) if "aum_yi" in df.columns else pd.Series(np.nan, index=df.index)
    scale_series = _pool_scale(aum, int(rule["scale_window"]), int(rule["scale_min_periods"]))
    import bisect

    def _snap(value) -> int:
        s = _date_str(value)
        if not s or not dates:
            return 0
        if s in dates:
            return dates.index(s)
        pos = bisect.bisect_left(dates, s)
        if pos <= 0:
            return 0
        if pos >= n:
            return n - 1
        return pos if dates[pos] == s else pos - 1

    recs: list[tuple[int, int]] = []
    for item in partition or []:
        if not isinstance(item, dict):
            continue
        s = _snap(item.get("start"))
        e = _snap(item.get("end"))
        if e < s:
            s, e = e, s
        if e <= s:
            continue
        recs.append((s, e))
    recs.sort(key=lambda x: (x[0], x[1]))
    intervals: list[tuple[int, int]] = []
    cur = 0
    for _s, e in recs:
        e = min(max(e, 0), n - 1)
        if e <= cur:
            continue
        intervals.append((cur, e))
        cur = e
        if cur >= n - 1:
            break
    if not intervals:
        intervals = [(0, n - 1)] if n > 1 else [(0, 0)]
    elif cur < n - 1:
        intervals[-1] = (intervals[-1][0], n - 1)
    rounds: list[dict] = []
    for idx, (si, ei) in enumerate(intervals, start=1):
        seg = cum[si:ei + 1]
        if len(seg) == 0:
            continue
        pi = si + int(np.argmax(seg))
        start_val = float(cum[si])
        peak_val = float(cum[pi])
        end_val = float(cum[ei])
        accum = max(0.0, peak_val - start_val)
        dist = max(0.0, peak_val - end_val)
        completed = bool(ei < n - 1)
        rounds.append({
            "index": idx,
            "start": dates[si],
            "end": dates[ei],
            "peak": dates[pi],
            "completed": completed,
            "status": "completed" if completed else "active",
            "accum_yi": round(accum, 4),
            "dist_yi": round(dist, 4),
            "close_ratio_actual": round(dist / accum, 4) if accum > 0 else None,
            "duration_days": int(ei - si),
            "start_value": round(start_val, 4),
            "peak_value": round(peak_val, 4),
            "end_value": round(end_val, 4),
            "manual": True,
        })
    _attach_boundary_confidence(rounds, df, scale_series, rule)
    return {
        "rule_version": rule["version"],
        "rules": rule,
        "scale_basis": "rolling_mean_aum",
        "latest_date": dates[-1] if dates else "",
        "rounds": rounds,
    }


def apply_round_overrides(rounds, overrides) -> list[dict]:
    """把手动轮次边界覆盖应用到自动分段结果（纯函数，不 IO）。

    overrides 支持 list[dict] 或 {轮次号: {...}}；每项可含 `round_index`（或 `index`）、
    `start`、`end`；边界非法/越界/顺序倒置时忽略该项；返回新列表（不修改入参）。
    """
    out = [dict(r) for r in (rounds or []) if isinstance(r, dict)]
    if not out or not overrides:
        return out
    items = []
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if isinstance(v, dict):
                it = dict(v)
                it.setdefault("round_index", k)
                items.append(it)
    else:
        items = [dict(x) for x in overrides if isinstance(x, dict)]
    by_idx = {int(r.get("index") or 0): r for r in out if r.get("index") is not None}
    prev_end_limit = {}
    # 先复制边界用于校验
    for it in items:
        try:
            idx = int(it.get("round_index", it.get("index")))
        except (TypeError, ValueError):
            continue
        target = by_idx.get(idx)
        if target is None:
            continue
        old_start = str(target.get("start") or "")[:10]
        old_end = str(target.get("end") or "")[:10]
        new_start = str(it.get("start") or "")[:10] or old_start
        new_end = str(it.get("end") or "")[:10] or old_end
        if not new_start or not new_end or new_start > new_end:
            continue
        # 与前一轮/后一轮保持不交叠
        prev = by_idx.get(idx - 1)
        nxt = by_idx.get(idx + 1)
        if prev is not None and str(prev.get("start") or "")[:10] > new_start:
            continue
        if nxt is not None and (new_end > str(nxt.get("end") or "")[:10]
                                or new_start > str(nxt.get("start") or "")[:10]):
            continue
        if prev is not None and new_start < str(prev.get("start") or "")[:10]:
            continue
        target["start"] = new_start
        target["end"] = new_end
        target["manual"] = True
        if prev is not None:
            prev["end"] = new_start
            prev["manual"] = True
        if nxt is not None:
            nxt["start"] = new_end
            nxt["manual"] = True
    return out


def _slice_round(sub: pd.DataFrame, start: str, end: str, *,
                 dates=None) -> pd.DataFrame:
    if len(sub) == 0 or "date" not in sub.columns:
        return sub.iloc[0:0].copy()
    if dates is None:
        dates = sub["date"].astype(str).str.slice(0, 10)
    else:
        dates = dates.reindex(sub.index)
    return sub.loc[(dates >= str(start)[:10]) & (dates <= str(end)[:10])].copy()


def _latest_metric_map(etf_df: pd.DataFrame, end: str, col: str, *,
                       dates=None) -> dict[str, float]:
    out: dict[str, float] = {}
    if etf_df is None or len(etf_df) == 0 or col not in etf_df.columns:
        return out
    if dates is None:
        dates = etf_df["date"].astype(str).str.slice(0, 10)
    else:
        dates = dates.reindex(etf_df.index)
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
    valid["net_sub_yi"] = _fast_num(valid["net_sub_yi"])
    total_abs = float(valid["net_sub_yi"].abs().sum())
    out["net_inflow_yi"] = round(float(valid["net_sub_yi"].sum()), 4)
    out["positive_inflow_yi"] = round(float(valid.loc[valid["net_sub_yi"] > 0, "net_sub_yi"].sum()), 4)
    out["negative_outflow_yi"] = round(float(-valid.loc[valid["net_sub_yi"] < 0, "net_sub_yi"].sum()), 4)

    # NAV 口径：net_sub / nav_used 折算份额，现值 = 份额 × 最新 NAV
    if "nav_used" in valid.columns:
        nav_valid = valid.copy()
        nav_valid["nav_used"] = _fast_num(nav_valid["nav_used"])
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
        vw_valid["vwap"] = _fast_num(vw_valid["vwap"])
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

    # 归因置信度（若上层已附 apply_cost_confidence 列；否则保持 None/低置信占位）
    out["conf_score"] = None
    out["conf_label"] = "低置信"
    out["conf_kind"] = "low"
    out["conf_factors"] = {"local": None, "group": None, "pool": None, "quality": None}
    if "conf" in valid.columns:
        w = valid["net_sub_yi"].abs().astype(float)
        w = w.where(w > 0, 0.0)
        total_w = float(w.sum())
        if total_w > 0:
            cf = _fast_num(valid["conf"]).fillna(0.0)
            out["conf_score"] = int(max(0, min(100, round(float((cf * w).sum() / total_w) * 100.0))))
            base = _fast_num(valid["conf_base"]) if "conf_base" in valid.columns else cf
            gr = valid["conf_group_res"].astype(float) if "conf_group_res" in valid.columns else pd.Series(0.0, index=valid.index)
            pr = valid["conf_pool_res"].astype(float) if "conf_pool_res" in valid.columns else pd.Series(0.0, index=valid.index)
            qu = _fast_num(valid["conf_quality"]).fillna(1.0) if "conf_quality" in valid.columns else pd.Series(1.0, index=valid.index)
            out["conf_factors"] = {
                "local": int(max(0, min(100, round(float((base.fillna(0) * w).sum() / total_w) * 100.0)))),
                "group": int(max(0, min(100, round(float((gr * w).sum() / total_w) * 100.0)))),
                "pool": int(max(0, min(100, round(float((pr * w).sum() / total_w) * 100.0)))),
                "quality": int(max(0, min(100, round(float((qu * w).sum() / total_w) * 100.0)))),
            }
            labels = valid["conf_label"] if "conf_label" in valid.columns else pd.Series("低置信", index=valid.index)
            kinds = valid["conf_kind"] if "conf_kind" in valid.columns else pd.Series("low", index=valid.index)
            w_by_label: dict[str, float] = {}
            for lbl, wt, cfv in zip(labels.fillna("低置信"), w, cf):
                if float(wt) <= 0 or float(cfv) <= 0:
                    continue
                key = str(lbl)
                w_by_label[key] = w_by_label.get(key, 0.0) + float(wt)
            if w_by_label:
                best = max(w_by_label.items(), key=lambda kv: kv[1])[0]
                out["conf_label"] = best
                kmap = {"全池确认": "strong", "组内确认": "group",
                        "局部异动": "local", "份额异动待确认": "low", "低置信": "low"}
                out["conf_kind"] = kmap.get(best, "low")
            if "conf_score" in out and out["conf_score"] is not None and out["conf_score"] < 25:
                out["conf_label"] = "低置信"
                out["conf_kind"] = "low"
    return out


def _round_phase_frames(df, start, end, peak=None, *, dates=None):
    """按轮次起止与峰值日切出 [建仓阶段, 出货阶段] 日表；缺 peak 时用区间内累计净流入最高日。"""
    if dates is None:
        dates = df["date"].astype(str).str.slice(0, 10)
    else:
        dates = dates.reindex(df.index)
    s = str(start or "")[:10]
    e = str(end or "")[:10]
    mask = (dates >= s) & (dates <= e)
    sub = df.loc[mask].copy()
    p = str(peak or "")[:10]
    if len(sub) == 0:
        return sub, sub, sub, p or e
    sub_dates = dates.loc[sub.index]
    if not p or p < s or p > e:
        if "net_sub_yi" in sub.columns:
            daily = _num(sub.groupby("date", sort=True)["net_sub_yi"].sum(min_count=1)).fillna(0.0)
            p = str(daily.cumsum().idxmax())[:10] if len(daily) else e
        else:
            p = e
    acc = sub.loc[sub_dates <= p]
    dist = sub.loc[(sub_dates > p) & (sub_dates <= e)]
    return sub, acc, dist, p


def _round_evidence_confidence(df: pd.DataFrame, start: str, end: str,
                               round_rec: dict, summary: dict, *,
                               dates=None) -> dict:
    """轮次级资金证据置信度（v2 四因子，0-100）。

    解决旧口径「按日局部证据加权平均」把持续多日的大额吸筹/出货稀释成 50~60 的问题：
      · scale 资金强度：本轮振幅（建仓累计+出货回撤）相对滚动规模基准的占比，
        达到 confidence_scale_pct（默认 40% AUM）记 100；
      · breadth 参与广度：建仓阶段净流入的指数组占比 与 出货阶段净流出的指数组占比 的平均；
      · persistence 持续度：建仓阶段全池日净流入交易日占比 与 出货阶段日净流出占比 的平均；
      · quality 证据质量：0.55×有效证据覆盖（阶段方向资金中 conf≥wide_conf_min 的金额占比）
        + 0.45×数据覆盖（NAV/VWAP 覆盖率）；无 conf 列时不惩罚证据项。
    """
    out = {"score": None, "factors": {"scale": None, "breadth": None,
                                      "persistence": None, "quality": None},
           "label": None, "kind": None, "peak": str(round_rec.get("peak") or "")[:10]}
    if df is None or len(df) == 0:
        return out
    sub, acc, dist, peak = _round_phase_frames(df, start, end,
                                               round_rec.get("peak"), dates=dates)
    out["peak"] = peak
    if len(sub) == 0:
        return out
    rule = COST_ROUND_RULES
    scale_pct = max(1e-6, float(rule.get("confidence_scale_pct") or 40.0) / 100.0)
    weights = rule.get("confidence_weights") or {
        "scale": 0.30, "breadth": 0.25, "persistence": 0.25, "quality": 0.20,
    }

    # 1) 资金强度
    amp = float(round_rec.get("accum_yi") or 0.0) + float(round_rec.get("dist_yi") or 0.0)
    if amp <= 0:
        amp = abs(float(summary.get("positive_inflow_yi") or 0.0)) \
            + abs(float(summary.get("negative_outflow_yi") or 0.0))
    scale_score = 50.0
    if "aum_yi" in df.columns:
        aum_by_date = _num(df.groupby("date", sort=True)["aum_yi"].sum(min_count=1)).dropna()
        phase_dates = set(sub["date"].astype(str).str.slice(0, 10))
        sel = aum_by_date.loc[[d for d in aum_by_date.index if str(d)[:10] in phase_dates]]
        if len(sel) == 0:
            sel = aum_by_date
        mean_aum = float(sel.mean()) if len(sel) else 0.0
        if mean_aum > 0:
            scale_score = 100.0 * min(1.0, max(0.0, (amp / mean_aum) / scale_pct))

    # 2) 参与广度
    breadth_score = 50.0
    if "index" in df.columns and "net_sub_yi" in sub.columns:
        total_groups = {str(x) for x in df["index"].dropna().astype(str).unique() if str(x)}
        ratios = []
        if len(total_groups) > 0:
            if len(acc):
                acc_grp = _num(acc.groupby(acc["index"].astype(str))["net_sub_yi"].sum(min_count=1))
                ratios.append(float((acc_grp > 0).sum()) / len(total_groups))
            if len(dist):
                dist_grp = _num(dist.groupby(dist["index"].astype(str))["net_sub_yi"].sum(min_count=1))
                ratios.append(float((dist_grp < 0).sum()) / len(total_groups))
        if ratios:
            breadth_score = 100.0 * float(sum(ratios) / len(ratios))

    # 3) 持续度（阶段方向一致交易日占比）
    def _day_frac(part: pd.DataFrame, positive: bool) -> float | None:
        if len(part) == 0 or "net_sub_yi" not in part.columns:
            return None
        daily = _num(part.groupby("date", sort=True)["net_sub_yi"].sum(min_count=1)).dropna()
        if len(daily) == 0:
            return None
        return float((daily > 0).mean() if positive else (daily < 0).mean())

    p_vals = [v for v in (_day_frac(acc, True),
                          _day_frac(dist, False) if len(dist) else None) if v is not None]
    persistence_score = 100.0 * float(sum(p_vals) / len(p_vals)) if p_vals else 50.0

    # 4) 证据质量 = 有效证据覆盖 + 数据覆盖
    phase_rows = sub.iloc[0:0]
    if "net_sub_yi" in sub.columns:
        acc_pos = acc.loc[_fast_num(acc["net_sub_yi"]) > 0] if len(acc) else acc
        dist_neg = dist.loc[_fast_num(dist["net_sub_yi"]) < 0] if len(dist) else dist
        phase_rows = pd.concat([acc_pos, dist_neg], ignore_index=False)
    wide_min = float(COST_CONFIDENCE_RULES["wide_conf_min"])
    ev_score = 100.0 if "conf" not in df.columns else 50.0
    if len(phase_rows) and "conf" in phase_rows.columns:
        w = _fast_num(phase_rows["net_sub_yi"]).abs().fillna(0.0)
        cf = _fast_num(phase_rows["conf"]).fillna(0.0)
        tot_w = float(w.sum())
        if tot_w > 0:
            ev_score = 100.0 * float((w * (cf >= wide_min).astype(float)).sum() / tot_w)
    cov_parts = []
    nav_cov = summary.get("nav_coverage_pct")
    vw_cov = summary.get("vwap_coverage_pct")
    if nav_cov is not None:
        cov_parts.append((float(nav_cov), 0.6))
    if vw_cov is not None:
        cov_parts.append((float(vw_cov), 0.4))
    data_score = (sum(v * wt for v, wt in cov_parts) / sum(wt for _v, wt in cov_parts)
                  if cov_parts else 50.0)
    quality_score = 0.55 * ev_score + 0.45 * data_score
    vals = {"scale": scale_score, "breadth": breadth_score,
            "persistence": persistence_score, "quality": quality_score}
    factors = {k: int(max(0, min(100, round(v)))) for k, v in vals.items()}
    score = int(max(0, min(100, round(sum(
        float(weights.get(k, 0.0)) * vals[k] for k in vals)))))
    out["score"] = score
    out["factors"] = factors

    # label/kind：按阶段方向资金金额加权的每日标签
    if len(phase_rows) and "conf_label" in phase_rows.columns:
        w = _fast_num(phase_rows["net_sub_yi"]).abs().fillna(0.0)
        lbl = phase_rows["conf_label"].fillna("低置信").astype(str)
        by_lbl = w.groupby(lbl).sum()
        by_lbl = by_lbl[by_lbl > 0]
        best = str(by_lbl.idxmax()) if len(by_lbl) else "低置信"
        kmap = {"全池确认": "strong", "组内确认": "group", "局部异动": "local",
                "份额异动待确认": "low", "低置信": "low"}
        out["label"] = best
        out["kind"] = kmap.get(best, "low")
    else:
        out["label"] = "低置信"
        out["kind"] = "low"
    if score < 25:
        out["label"] = "低置信"
        out["kind"] = "low"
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
    date_vec = df["date"]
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
    sub = _slice_round(df, start, end, dates=date_vec)
    if len(sub) == 0:
        return {"ok": False, "error": "轮次区间无数据", "start": start, "end": end,
                "groups": [], "etfs": []}
    nav_latest = _latest_metric_map(df, end, "nav_used", dates=date_vec)
    vwap_latest = _latest_metric_map(df, end, "vwap", dates=date_vec)
    summary = _round_metrics_for_slice(
        sub, df, end, nav_latest=nav_latest, vwap_latest=vwap_latest)
    summary.update({
        "ok": True, "start": start, "end": end,
        "completed": completed, "status": round_rec.get("status") or
        ("completed" if completed else "active"),
        "index": int(round_rec.get("index") or 0),
        "peak": str(round_rec.get("peak") or ""),
    })
    round_conf = _round_evidence_confidence(df, start, end, round_rec, summary,
                                            dates=date_vec)
    if round_conf.get("peak") and not summary.get("peak"):
        summary["peak"] = round_conf["peak"]
    if round_conf.get("score") is not None:
        summary["conf_score"] = round_conf["score"]
        summary["conf_factors"] = round_conf["factors"]
        summary["conf_label"] = round_conf.get("label") or "低置信"
        summary["conf_kind"] = round_conf.get("kind") or "low"

    # 指数组 / ETF 明细
    group_codes_all: dict[str, set[str]] = {}
    if "index" in df.columns:
        for code, idx in df[["code", "index"]].drop_duplicates().itertuples(index=False):
            group_codes_all.setdefault(str(idx or ""), set()).add(str(code or ""))
    groups = []
    etfs = []
    group_keys = []
    sub_index = None
    if "index" in sub.columns:
        sub_index = sub["index"].astype(str)
        group_keys = sorted({str(x or "") for x in sub["index"].dropna().tolist()})
    for g in group_keys:
        gsub = sub.loc[sub_index == g]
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
    sub_code = sub["code"].astype(str) if "code" in sub.columns else None
    if sub_code is not None:
        for code in sorted({str(x) for x in sub["code"].dropna().unique()}):
            csub = sub.loc[sub_code == code]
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
            # ---- 核心成本（高置信正流入日；缺 conf 时退回全部正流入）与宽区间 ----
            core_nav = core_vwap = None
            range_low = range_high = None
            if len(pos):
                pw = _num(pos["net_sub_yi"])
                good_w = pw.notna() & (pw > 0)
                if "conf" in pos.columns:
                    pcf = _num(pos["conf"]).fillna(0.0)
                else:
                    pcf = pd.Series(1.0, index=pos.index)
                core_mask = good_w & (pcf >= float(COST_CONFIDENCE_RULES["core_conf_min"]))
                if not core_mask.any():
                    core_mask = good_w
                cw = pw[core_mask] * pcf[core_mask].where(pcf[core_mask] > 0, 1.0)
                if "nav_used" in pos.columns:
                    nv = _num(pos["nav_used"])
                    ok = core_mask & nv.notna() & (nv > 0)
                    if ok.any() and float(cw[ok].sum()) > 0:
                        core_nav = float((cw[ok] * nv[ok]).sum() / cw[ok].sum())
                if "vwap" in pos.columns:
                    vw = _num(pos["vwap"])
                    ok = core_mask & vw.notna() & (vw > 0)
                    if ok.any() and float(cw[ok].sum()) > 0:
                        core_vwap = float((cw[ok] * vw[ok]).sum() / cw[ok].sum())
                if "nav_used" in pos.columns:
                    nv = _num(pos["nav_used"])
                    ok = good_w & nv.notna() & (nv > 0)
                    rw = (pw[ok] * pcf[ok].where(pcf[ok] > 0, 1.0)).to_numpy(dtype=float)
                    rv = nv[ok].to_numpy(dtype=float)
                    range_low = _weighted_quantile(rv, rw, 0.25)
                    range_high = _weighted_quantile(rv, rw, 0.75)
            cmet.update({
                "code": code,
                "name": str(first.get("name") or code),
                "index_name": str(first.get("index") or ""),
                "cost_nav": round(cost_nav, 4) if cost_nav is not None else None,
                "cost_vwap": round(cost_vwap, 4) if cost_vwap is not None else None,
                "cost_nav_core": round(core_nav, 4) if core_nav is not None else None,
                "cost_vwap_core": round(core_vwap, 4) if core_vwap is not None else None,
                "range_low": round(range_low, 4) if range_low is not None else None,
                "range_high": round(range_high, 4) if range_high is not None else None,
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


def _weighted_quantile(values, weights, q: float) -> float | None:
    pairs = sorted(
        (float(v), float(w)) for v, w in zip(values, weights)
        if v is not None and w is not None and math.isfinite(float(v))
        and math.isfinite(float(w)) and float(w) > 0)
    if not pairs:
        return None
    if len(pairs) == 1:
        return pairs[0][0]
    total = sum(w for _v, w in pairs)
    if total <= 0:
        return None
    target = max(0.0, min(1.0, float(q))) * total
    accum = 0.0
    for i, (v, w) in enumerate(pairs):
        if accum + w >= target:
            if i == 0 or target <= accum:
                return v
            prev_v = pairs[i - 1][0]
            prev_accum = accum
            frac = (target - prev_accum) / w if w > 0 else 0.0
            return prev_v * (1.0 - frac) + v * frac
        accum += w
    return pairs[-1][0]


def compute_exit_behavior(completed_rounds, etf_df) -> dict:
    """已完成轮次出金行为统计（建仓阶段 → 出货阶段，per-ETF 配对进出，NAV/VWAP 双口径）。

    口径修正（2026-12-19）：旧口径把整轮所有正流入日当建仓成本、所有负流出日当出货价，
    建仓与出货在时间上混在一起，收益被压到 1~2 个点；现改为按轮次峰日为界：
      · 建仓阶段 = [start, peak] 的正净申购日均价作为 entry；
      · 出货阶段 = (peak, end] 的负净赎回日均价作为 exit；
      · return = exit/entry - 1；匹配权重 = min(建仓阶段流入金额, 出货阶段流出金额)；
      · 若缺 peak 字段则用区间内日度净申赎累计最高日作为 peak；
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
    work_cols = ["date"] + [c for c in ("code", "net_sub_yi", "nav_used", "vwap")
                            if c in df.columns]
    work = df[work_cols].copy()
    for col in ("net_sub_yi", "nav_used", "vwap"):
        if col in work.columns:
            work[col] = _fast_num(work[col])
    date_vec = work["date"]
    per_round = []
    ret_nav_vals: list[float] = []
    ret_vwap_vals: list[float] = []
    ret_weights: list[float] = []
    for rec in completed_rounds:
        if not rec.get("completed"):
            continue
        start = str(rec.get("start") or "")[:10]
        end = str(rec.get("end") or "")[:10]
        _sub, acc, dist, peak = _round_phase_frames(
            work, start, end, rec.get("peak"), dates=date_vec)
        round_nav = []
        round_vwap = []
        if "net_sub_yi" in work.columns and len(acc) and len(dist) and "code" in work.columns:
            acc_by_code = {c: g for c, g in acc.groupby(acc["code"].astype(str), sort=False)}
            dist_by_code = {c: g for c, g in dist.groupby(dist["code"].astype(str), sort=False)}
            for code in sorted(set(acc_by_code) & set(dist_by_code)):
                a = acc_by_code[code]
                d = dist_by_code[code]
                pos = a.loc[a["net_sub_yi"] > 0]
                neg = d.loc[d["net_sub_yi"] < 0]
                if len(pos) == 0 or len(neg) == 0:
                    continue
                w_in = float(pos["net_sub_yi"].sum())
                w_out = float(-neg["net_sub_yi"].sum())
                weight = min(w_in, w_out)
                if weight <= 0:
                    continue
                en = ex = ev = xv = None
                if "nav_used" in work.columns:
                    pn = pos["nav_used"]
                    xn = neg["nav_used"]
                    okp = pn.notna() & (pn > 0)
                    okx = xn.notna() & (xn > 0)
                    if okp.any() and okx.any() and float(pos.loc[okp, "net_sub_yi"].sum()) > 0 \
                            and float(-neg.loc[okx, "net_sub_yi"].sum()) > 0:
                        en = _weighted_avg(pn[okp], pos.loc[okp, "net_sub_yi"])
                        ex = _weighted_avg(xn[okx], -neg.loc[okx, "net_sub_yi"])
                if en and ex and en > 0 and ex > 0:
                    round_nav.append((ex / en - 1.0, weight))
                if "vwap" in work.columns:
                    pv = pos["vwap"]
                    xv_s = neg["vwap"]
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
            "start": start, "end": end, "peak": peak,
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
