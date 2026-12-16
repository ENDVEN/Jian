"""宽基 ETF 份额专题 · 指标与自研评分（★2.30 / ETF-FLOW-TOPIC P0/P2；v4 两层模型）。

纯计算，无 IO、无 Qt：
  · 指标/评分规则注册表（可版本化）
  · 目标日选择（按核心池覆盖率，兼容交易所份额时滞）
  · 份额净申购（Δ份额 × 净值；缺净值用收盘价并标 close_fallback）
  · 自研评分：v1 四维 / v2 双向四态 / v3 七态 / v4 两层（七态门控 + 连续强度 0–100）
  · 概览数据（指标卡、双榜、明细行）
"""
from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from typing import Any

from data.etf_flow_contracts import SIGNAL_BANDS

__all__ = [
    "MetricSpec", "METRICS", "get_metric",
    "SIGNAL_RULES", "SIGNAL_V1", "SIGNAL_V2", "SIGNAL_V3", "SIGNAL_V4",
    "score_signal_v1", "score_signal_v2", "score_signal_v3", "score_signal_v4",
    "compute_overview", "metric_registry_snapshot",
    "available_overview_dates", "resolve_history_date",
    "STRUCTURE_ATTITUDE_THRESHOLDS", "compute_structure_series",
    "compute_trend_series", "build_trend_groups",
]


@dataclass(frozen=True)
class MetricSpec:
    id: str
    label: str
    unit: str = ""
    note: str = ""


METRICS: dict[str, MetricSpec] = {
    m.id: m for m in (
        MetricSpec("total_amount_yi", "合计成交额", "亿", "核心池当日成交额合计"),
        MetricSpec("avg20_amount_yi", "20日均成交额", "亿", "核心池前20个交易日均额"),
        MetricSpec("volume_ratio_20d", "放量倍数", "×", "当日成交额 ÷ 前20个交易日均额"),
        MetricSpec("active_net_buy_yi", "主动净买入", "亿",
                   "外盘−内盘推算，仅最新交易日可选确认项，不进主评分"),
        MetricSpec("weighted_pct", "池内加权涨跌", "%", "按份额×收盘价规模加权"),
        MetricSpec("net_subscription_yi", "当日份额净申购", "亿",
                   "Σ(Δ份额×净值)；缺净值用收盘价并标注 close_fallback"),
        MetricSpec("net_subscription_ratio", "当日净申购/成交额", "%", "份额净申购 ÷ 成交额"),
        MetricSpec("net_subscription_20d_yi", "20日份额净申购", "亿", "最近20个交易日累计"),
        MetricSpec("net_subscription_20d_ratio", "20日净申购/成交额", "%", "20日累计净申购 ÷ 20日累计成交额"),
        MetricSpec("signal_score", "信号强度", "/100", "自研两层评分 signal_v4（七态门控 + 连续强度；疑似国家队/宽基异动）"),
    )
}


def get_metric(metric_id: str) -> MetricSpec | None:
    return METRICS.get(str(metric_id or ""))


def metric_registry_snapshot() -> list[dict]:
    return [{"id": m.id, "label": m.label, "unit": m.unit, "note": m.note}
            for m in METRICS.values()]


# 自研评分 v1 规则（2026-12-16 用户认可；阈值保持整数、参数少、可解释）
SIGNAL_V1: dict[str, Any] = {
    "version": "signal_v1",
    "weights": {"V": 0.20, "F": 0.30, "P": 0.30, "C": 0.20},
    "thresholds": {
        "V": [(0.8, 0), (1.0, 20), (1.3, 50), (1.8, 80), (2.5, 100)],
        "F": [(0.0, 0), (0.01, 20), (0.03, 45), (0.06, 70), (0.10, 90), (0.15, 100)],
        "S20": [(0.0, 0), (0.02, 25), (0.05, 55), (0.10, 80), (0.18, 100)],
    },
    "caps": {"no_flow": 35, "no_volume": 45, "no_flow_or_20d": 20},
    "resonance_bonus": 10.0,
}
SIGNAL_RULES = {"signal_v1": SIGNAL_V1}

# ★2.33 / 评分 v2：双向 + 腾挪状态。保留 v1 作为旧规则，默认切到 v2。
#   进场/离场沿用 v1 的 V/F/P/C 语义；新增“腾挪/做T”独立评分与三态裁决。
SIGNAL_V2: dict[str, Any] = {
    "version": "signal_v2",
    "note": "V/F/P/C 双向 + T/A/Q 腾挪代理；进场/离场/腾挪/中性四态",
    "weights": {"V": 0.20, "F": 0.30, "P": 0.30, "C": 0.20},
    "turnover_weights": {"V": 0.25, "T": 0.35, "A": 0.25, "Q": 0.15},
    "thresholds": {
        "V": [(0.8, 0), (1.0, 20), (1.3, 50), (1.8, 80), (2.5, 100)],
        "F": [(0.0, 0), (0.01, 20), (0.03, 45), (0.06, 70), (0.10, 90), (0.15, 100)],
        "S20": [(0.0, 0), (0.02, 25), (0.05, 55), (0.10, 80), (0.18, 100)],
        "AMP": [(0.3, 0), (0.8, 30), (1.5, 65), (2.5, 100)],
    },
    "caps": {
        "no_flow": 35,
        "no_outflow": 35,
        "no_volume": 45,
        "no_20d_flow": 75,
        "no_20d_outflow": 75,
        "no_amplitude": 45,
        "directional_flow": 30,
        "turnover_no_volume": 40,
    },
    "resonance_bonus": 10.0,
    "turnover_f_max": 0.03,
    "min_state_score": 35.0,
}
SIGNAL_RULES["signal_v2"] = SIGNAL_V2

# ★2.34 / 评分 v3：七态 + 强事件直判。解决 v2 分数堆积 60、极值上不去、蓝色稀缺。
SIGNAL_V3: dict[str, Any] = {
    "version": "signal_v3",
    "note": "七态：明确进/离、疑似进/离、腾挪、常规申赎、中性；强事件直判给极端分",
    "weights": {"V": 0.30, "F": 0.40, "B": 0.20, "C": 0.10},
    "turnover_weights": {"V": 0.30, "T": 0.30, "A": 0.25, "Q": 0.15},
    "thresholds": {
        "V": [(0.8, 0), (1.0, 20), (1.3, 50), (1.8, 80), (2.5, 100)],
        "F": [(0.0, 0), (0.01, 20), (0.03, 45), (0.06, 70), (0.10, 90), (0.15, 100)],
        "S20": [(0.0, 0), (0.02, 25), (0.05, 55), (0.10, 80), (0.18, 100)],
        "AMP": [(0.3, 0), (0.8, 30), (1.5, 65), (2.5, 100)],
    },
    # 用户确认：中等门槛；红绿只给明确大动作
    "strong": {"vol_ratio": 1.8, "f_ratio": 0.06, "breadth": 0.50},
    "strong_extreme": {"vol_ratio": 2.5, "f_ratio": 0.12, "breadth": 0.30},
    # 高份额净变化 + 高广度但当日不放量：仍算明确动作（避免“明显日变疑似”）
    "strong_flow": {"f_ratio": 0.45, "breadth": 0.65, "vol_ratio": 1.0},
    "huge_flow": {"f_ratio": 0.60, "breadth": 0.50},
    "watch": {"vol_ratio": 1.30, "f_ratio": 0.03, "breadth": 0.30,
              "persistence": 2, "flow_f": 0.20, "flow_vol": 1.0,
              "flow_breadth": 0.25, "high_f": 0.15, "high_breadth": 0.45},
    "normal": {"f_ratio": 0.01, "s20_ratio": 0.02},
    "turnover": {"f_max": 0.03, "mixed_f_max": 0.25, "vol_ratio": 1.20,
                 "amplitude": 1.3, "active_ratio": 0.02, "mixed_breadth": 0.25},
    "score_bands": {
        "entry_strong": (88.0, 100.0), "exit_strong": (88.0, 100.0),
        "entry_watch": (58.0, 87.0), "exit_watch": (58.0, 87.0),
        "turnover": (60.0, 85.0), "normal": (25.0, 55.0), "neutral": (0.0, 24.0),
    },
}
SIGNAL_RULES["signal_v3"] = SIGNAL_V3

# ★2.35 / 评分 v4：两层模型（七态门控 + 连续强度 0–100）。
#   校准依据（本机 209 个可回看交易日真实分布）：V 中位 1.04 / 75 分位 1.33 / 90 分位 1.77；
#   F（净申购/成交额）中位 23% / 75 分位 41%，故 F 阈值整体上移，且“明确/疑似”必须放量；
#   高份额但无放量的日子单列 share_only（份额异动 · 待量能确认），不冒充放量确认。
SIGNAL_V4: dict[str, Any] = {
    "version": "signal_v4",
    "note": "七态门控 + 连续强度；放量硬门控；20日背景并入广度项；疑似/明确/腾挪互斥",
    "weights": {"V": 0.30, "F": 0.40, "P": 0.20, "C": 0.10},
    "turnover_weights": {"V": 0.30, "T": 0.30, "A": 0.25, "Q": 0.15},
    "thresholds": {
        "V": [(0.8, 0), (1.0, 20), (1.3, 50), (1.8, 80), (2.5, 100)],
        "F": [(0.0, 0), (0.05, 20), (0.10, 40), (0.20, 60), (0.35, 85), (0.50, 100)],
        "AMP": [(0.3, 0), (0.8, 30), (1.5, 65), (2.5, 100)],
    },
    "strong": {
        "main": {"vol_ratio": 1.8, "f_ratio": 0.15, "breadth": 0.50},
        "vol_extreme": {"vol_ratio": 2.5, "f_ratio": 0.10, "breadth": 0.35},
        "flow_high": {"vol_ratio": 1.5, "f_ratio": 0.35, "breadth": 0.70, "persistence": 2},
    },
    "watch": {"vol_ratio": 1.3, "f_ratio": 0.10, "breadth": 0.40,
              "persistence": 2, "high_f": 0.25},
    "share_only": {"vol_max": 1.3, "f_ratio": 0.30, "breadth": 0.60},
    "turnover": {"vol_ratio": 1.2, "f_max": 0.03, "mixed_f_max": 0.08,
                 "amplitude": 1.3, "active_ratio": 0.02, "mixed_breadth": 0.25},
    "neutral": {"f_ratio": 0.05, "vol_ratio": 1.0},
    "normal": {"f_deadband": 0.005},
    "bg_scale": 0.20,
}
SIGNAL_RULES["signal_v4"] = SIGNAL_V4
DEFAULT_RULE_VERSION = "signal_v4"


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return x


def _date(v) -> str:
    return str(v)[:10] if v is not None else ""


def _pw(x: float, pts) -> float:
    if x <= pts[0][0]:
        return float(pts[0][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return float(pts[-1][1])


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _frame_rows(df, cache: dict | None = None) -> dict[str, dict]:
    """DataFrame → {YYYY-MM-DD: row dict}；空表安全。

    ★性能：一次页面刷新里同一批 DataFrame 会被概览/历史日/结构/走势各转一遍
    （实测 184 次 `to_dict("records")` = 2.3s）。传同一个 `cache` 就只转一次；
    缓存项同时握住 df 强引用，id 不会在刷新期间被复用成别的对象的键。
    """
    if df is None or getattr(df, "empty", True):
        return {}
    bucket = cache.setdefault('rows', {}) if cache is not None else None
    if bucket is not None:
        hit = bucket.get(id(df))
        if hit is not None and hit[0] is df:
            return hit[1]
    out: dict[str, dict] = {}
    try:
        records = df.to_dict("records")
    except Exception:  # noqa: BLE001
        return {}
    for rec in records:
        value = rec.get("date")
        d = str(value)[:10] if value is not None else ""
        if d:
            out[d] = rec
    if bucket is not None:
        bucket[id(df)] = (df, out)
    return out


def _min_rows_date(rows: dict, cache: dict | None = None) -> str:
    """行字典的最早日期（覆盖率判据要用）—— 同样按对象身份缓存，避免每次 O(n) 重扫。"""
    if not rows:
        return ""
    bucket = cache.setdefault('min', {}) if cache is not None else None
    if bucket is not None:
        hit = bucket.get(id(rows))
        if hit is not None and hit[0] is rows:
            return hit[1]
    value = min(rows)
    if bucket is not None:
        bucket[id(rows)] = (rows, value)
    return value


def _band_of(score: float) -> tuple[str, str]:
    for lo, hi, label, tone in SIGNAL_BANDS:
        if lo <= score <= hi:
            return label, tone
    return SIGNAL_BANDS[-1][2], SIGNAL_BANDS[-1][3]


def _verdict_desc(label: str) -> str:
    return {
        "无动作": "没有明显放量或份额净流入，未见疑似国家队动作。",
        "平静": "略有动静，但放量/净申购不足以判定集体行动。",
        "小幅异动": "有一定异动，但尚未形成放量、净申购与持续性的共振。",
        "明显动向": "放量、份额净申购与持续性较强，疑似大资金承接。",
        "强信号": "放量、份额净申购、持续性与逆势承接共振，疑似国家队集中护盘。",
    }.get(label, "")


def score_signal_v1(*, vol_ratio: float | None, f_ratio: float | None,
                    p20_ratio: float | None, persistence: int,
                    breadth: float, weighted_pct: float | None) -> dict:
    """按 signal_v1 计算 0–100 分；分项与封顶/共振可解释。"""
    rule = SIGNAL_V1
    th = rule["thresholds"]
    v = _pw(float(vol_ratio or 0.0), th["V"])
    f = _pw(float(f_ratio or 0.0), th["F"])
    s20 = _pw(float(p20_ratio or 0.0), th["S20"])
    p = 0.5 * s20 + 0.3 * (_clamp(float(persistence) / 5.0) * 100) \
        + 0.2 * (_clamp(float(breadth)) * 100)
    pressure = _clamp(-(float(weighted_pct) if weighted_pct is not None else 0.0) / 2.0)
    support = _clamp((float(f_ratio) if f_ratio is not None else 0.0) / 0.05)
    c = 100.0 * pressure * support
    w = rule["weights"]
    base = w["V"] * v + w["F"] * f + w["P"] * p + w["C"] * c
    score = base
    caps = []
    if (f_ratio is not None and f_ratio <= 0) or f_ratio is None:
        if score > rule["caps"]["no_flow"]:
            caps.append("no_flow")
        score = min(score, rule["caps"]["no_flow"])
    if vol_ratio is None or vol_ratio < 0.8:
        if score > rule["caps"]["no_volume"]:
            caps.append("no_volume")
        score = min(score, rule["caps"]["no_volume"])
    if (p20_ratio is not None and p20_ratio <= 0) and (f_ratio is None or f_ratio <= 0):
        if score > rule["caps"]["no_flow_or_20d"]:
            caps.append("no_flow_or_20d")
        score = min(score, rule["caps"]["no_flow_or_20d"])
    resonance = _clamp((min(v, f, p, c) - 50.0) / 40.0)
    bonus = rule["resonance_bonus"] * resonance
    score = round(min(100.0, max(0.0, score + bonus)), 1)
    label, tone = _band_of(score)
    return {
        "score": score,
        "verdict": label,
        "tone": tone,
        "desc": _verdict_desc(label),
        "components": {"V": round(v, 1), "F": round(f, 1),
                       "P": round(p, 1), "C": round(c, 1)},
        "base": round(base, 1),
        "bonus": round(bonus, 1),
        "caps": caps,
        "rule_version": rule["version"],
    }


def score_signal_v2(*, vol_ratio: float | None, f_ratio: float | None,
                    p20_ratio: float | None, persistence: int,
                    breadth: float, weighted_pct: float | None,
                    outflow_persistence: int = 0,
                    outflow_breadth: float = 0.0,
                    amplitude_pct: float | None = None,
                    active_ratio: float | None = None) -> dict:
    """signal_v2：进场 / 离场 / 腾挪做T / 中性 四态评分（0–100）。

    - 进场/离场：V/F/P/C 对称评分，F 用带符号净申购占比的绝对值；
    - 腾挪：V 放量 + T 份额净变化小 + A 振幅大 + Q 主动买卖对冲（可选）；
      日频份额只能提供**代理证据**，不是逐笔 T+0 确认。
    """
    rule = SIGNAL_V2
    th = rule["thresholds"]
    w = rule["weights"]
    v = _pw(float(vol_ratio or 0.0), th["V"])

    def _side(f_abs: float, s20_abs: float, side_persistence: int,
              side_breadth: float, c_value: float, side: str):
        f_score = _pw(f_abs, th["F"])
        s20_score = _pw(s20_abs, th["S20"])
        p = (0.5 * s20_score + 0.3 * (_clamp(float(side_persistence) / 5.0) * 100)
             + 0.2 * (_clamp(float(side_breadth)) * 100))
        base = w["V"] * v + w["F"] * f_score + w["P"] * p + w["C"] * c_value
        score = base
        caps: list[str] = []
        if f_abs <= 0:
            score = min(score, rule["caps"]["no_flow" if side == "entry"
                                            else "no_outflow"])
            caps.append("no_flow" if side == "entry" else "no_outflow")
        if vol_ratio is None or vol_ratio < 0.8:
            score = min(score, rule["caps"]["no_volume"])
            caps.append("no_volume")
        if s20_abs <= 0 and f_abs > 0:
            key = "no_20d_flow" if side == "entry" else "no_20d_outflow"
            score = min(score, rule["caps"][key])
            caps.append(key)
        bonus = rule["resonance_bonus"] * _clamp(
            (min(v, f_score, p, c_value) - 50.0) / 40.0)
        score = round(min(100.0, max(0.0, score + bonus)), 1)
        comps = {"V": round(v, 1), "F": round(f_score, 1),
                 "P": round(p, 1), "C": round(c_value, 1)}
        return score, comps, caps, bonus, base

    f_in = max(0.0, float(f_ratio or 0.0))
    f_out = max(0.0, -float(f_ratio or 0.0))
    s20_in = max(0.0, float(p20_ratio or 0.0))
    s20_out = max(0.0, -float(p20_ratio or 0.0))
    c_in = 100.0 * _clamp(-(float(weighted_pct) if weighted_pct is not None else 0.0) / 2.0) \
        * _clamp(f_in / 0.05)
    c_out = 100.0 * _clamp(abs(float(weighted_pct) if weighted_pct is not None else 0.0) / 2.0) \
        * _clamp(f_out / 0.05)
    entry_score, entry_comps, entry_caps, entry_bonus, entry_base = _side(
        f_in, s20_in, persistence, breadth, c_in, "entry")
    exit_score, exit_comps, exit_caps, exit_bonus, exit_base = _side(
        f_out, s20_out, outflow_persistence, outflow_breadth, c_out, "exit")

    # 腾挪/做T：份额净变化小 + 放量 + 振幅大；主动买卖接近对冲是加分项
    abs_f = abs(float(f_ratio or 0.0))
    t_score = 100.0 * _clamp(
        (rule["turnover_f_max"] - abs_f) / rule["turnover_f_max"])
    a_score = _pw(float(amplitude_pct or 0.0), th["AMP"])
    if active_ratio is None:
        q_score = 50.0  # 无行情快照时中性，不凭空判定
    else:
        q_score = 100.0 * _clamp((0.05 - abs(float(active_ratio))) / 0.05)
    tw = rule["turnover_weights"]
    turnover_base = (tw["V"] * v + tw["T"] * t_score
                     + tw["A"] * a_score + tw["Q"] * q_score)
    turnover_score = turnover_base
    turnover_caps: list[str] = []
    if amplitude_pct is None or float(amplitude_pct) < 0.5:
        turnover_score = min(turnover_score, rule["caps"]["no_amplitude"])
        turnover_caps.append("no_amplitude")
    if abs_f > rule["turnover_f_max"]:
        turnover_score = min(turnover_score, rule["caps"]["directional_flow"])
        turnover_caps.append("directional_flow")
    if vol_ratio is None or vol_ratio < 1.2:
        turnover_score = min(turnover_score, rule["caps"]["turnover_no_volume"])
        turnover_caps.append("turnover_no_volume")
    turnover_score = round(min(100.0, max(0.0, turnover_score)), 1)
    turnover_comps = {"V": round(v, 1), "F": round(t_score, 1),
                      "P": round(a_score, 1), "C": round(q_score, 1)}

    # 状态裁决：腾挪优先识别“放量但方向不清”，否则取方向分更高者
    score = round(max(entry_score, exit_score, turnover_score), 1)
    if score < float(rule["min_state_score"]):
        state = "neutral"
    elif (turnover_score >= max(entry_score, exit_score)
          and abs_f <= rule["turnover_f_max"]
          and amplitude_pct is not None and float(amplitude_pct) >= 0.5):
        state = "turnover"
    elif abs_f <= 0.001 and s20_in <= 0.001 and s20_out <= 0.001:
        # 当日与 20 日都没有方向性份额变化：中性且无强度分
        state = "neutral"
        score = 0.0
    elif exit_score >= entry_score:
        state = "exit"
    else:
        state = "entry"

    label, band_tone = _band_of(score)
    if state == "exit":
        verdict = f"疑似离场 · {label}"
        desc = "放量与真实份额净赎回共振，疑似大资金离场/撤退；20日净赎回越强，信号越可信。"
        components, caps, bonus, base = exit_comps, exit_caps, exit_bonus, exit_base
    elif state == "entry":
        verdict = f"疑似进场 · {label}"
        desc = _verdict_desc(label)
        components, caps, bonus, base = entry_comps, entry_caps, entry_bonus, entry_base
    elif state == "turnover":
        verdict = f"疑似腾挪/做T · {label}"
        desc = ("放量但份额净变化很小、日内振幅较大，疑似场内腾挪/做T；"
                "这是日频代理判断，不是逐笔 T+0 确认。")
        components, caps, bonus, base = turnover_comps, turnover_caps, 0.0, turnover_base
    else:
        verdict = label
        desc = "未见放量与方向性份额流动共振，也未达到腾挪/做T代理阈值。"
        components, caps, bonus, base = entry_comps, sorted(set(entry_caps + exit_caps)), 0.0, entry_base

    return {
        "score": score,
        "state": state,
        "verdict": verdict,
        "tone": state,
        "band_tone": band_tone,
        "desc": desc,
        "entry_score": entry_score,
        "exit_score": exit_score,
        "turnover_score": turnover_score,
        "components": components,
        "base": round(float(base), 1),
        "bonus": round(float(bonus), 1),
        "caps": caps,
        "rule_version": rule["version"],
    }


def score_signal_v3(*, vol_ratio: float | None, f_ratio: float | None,
                    p20_ratio: float | None, persistence: int,
                    breadth: float, weighted_pct: float | None,
                    outflow_persistence: int = 0,
                    outflow_breadth: float = 0.0,
                    amplitude_pct: float | None = None,
                    active_ratio: float | None = None) -> dict:
    """signal_v3：七态评分（明确/疑似进场、明确/疑似离场、腾挪、常规、中性）。

    设计目标：红绿只给明确大动作；疑似用青蓝/琥珀；腾挪钴蓝；常规申赎石板灰；
    强事件直判到 88–100，避免 v2 的 60 分堆积与 85 分天花板。
    """
    rule = SIGNAL_V3
    th = rule["thresholds"]
    v_raw = float(vol_ratio or 0.0)
    v = _pw(v_raw, th["V"])
    f_in = max(0.0, float(f_ratio or 0.0))
    f_out = max(0.0, -float(f_ratio or 0.0))
    f_abs = max(f_in, f_out)
    s20_in = max(0.0, float(p20_ratio or 0.0))
    s20_out = max(0.0, -float(p20_ratio or 0.0))
    s20_abs = max(s20_in, s20_out)
    side = "entry" if f_in >= f_out else "exit"
    side_b = float(breadth if side == "entry" else outflow_breadth or 0.0)
    side_p = int(persistence if side == "entry" else outflow_persistence or 0)
    b_score = 100.0 * (0.70 * _clamp(side_b) + 0.30 * _clamp(float(side_p) / 5.0))
    f_score = _pw(f_abs, th["F"])
    c_in = 100.0 * _clamp(-(float(weighted_pct) if weighted_pct is not None else 0.0) / 2.0) \
        * _clamp(f_in / 0.05)
    c_out = 100.0 * _clamp(abs(float(weighted_pct) if weighted_pct is not None else 0.0) / 2.0) \
        * _clamp(f_out / 0.05)
    c = c_in if side == "entry" else c_out
    caps: list[str] = []

    strong = False
    if f_abs > 0:
        s = rule["strong"]
        x = rule["strong_extreme"]
        sf = rule["strong_flow"]
        hf = rule["huge_flow"]
        strong = (
            (v_raw >= float(s["vol_ratio"]) and f_abs >= float(s["f_ratio"])
             and side_b >= float(s["breadth"]))
            or (v_raw >= float(x["vol_ratio"]) and f_abs >= float(x["f_ratio"])
                and side_b >= float(x["breadth"]))
            or (f_abs >= float(sf["f_ratio"]) and side_b >= float(sf["breadth"])
                and v_raw >= float(sf["vol_ratio"]))
            or (f_abs >= float(hf["f_ratio"]) and side_b >= float(hf["breadth"]))
        )

    w = rule["watch"]
    watch = (f_abs >= float(w["f_ratio"])
             and ((v_raw >= float(w["vol_ratio"])
                   and (side_b >= float(w["breadth"]) or side_p >= int(w["persistence"])))
                  or (f_abs >= float(w["flow_f"]) and v_raw >= float(w["flow_vol"])
                      and side_b >= float(w["flow_breadth"]))
                  or (f_abs >= float(w["high_f"])
                      and side_b >= float(w["high_breadth"]))))

    # 腾挪/做T：①份额净变化小；②成分申赎方向混杂；均需放量 + 振幅/主动对冲代理
    tr = rule["turnover"]
    amp = float(amplitude_pct) if amplitude_pct is not None else None
    active = abs(float(active_ratio)) if active_ratio is not None else None
    mixed_breadth = (min(float(breadth), float(outflow_breadth or 0.0))
                     >= float(tr["mixed_breadth"]))
    t_score = 100.0 * _clamp(
        (float(tr["mixed_f_max"]) - f_abs) / float(tr["mixed_f_max"]))
    a_score = _pw(amp or 0.0, th["AMP"])
    q_score = 50.0 if active is None else 100.0 * _clamp((0.05 - active) / 0.05)
    low_flow_ready = (
        f_abs <= float(tr["f_max"])
        and ((amp is not None and amp >= float(tr["amplitude"]))
             or (active is not None and active <= float(tr["active_ratio"])
                 and (amp is None or amp >= 0.8)))
    )
    mixed_ready = (
        mixed_breadth and f_abs <= float(tr["mixed_f_max"])
        and amp is not None and amp >= float(tr["amplitude"]))
    turnover_ready = v_raw >= float(tr["vol_ratio"]) and (low_flow_ready or mixed_ready)
    turnover_low_conf = turnover_ready and not (
        amp is not None and amp >= float(tr["amplitude"]))
    tw = rule["turnover_weights"]
    turn_base = (tw["V"] * v + tw["T"] * t_score
                 + tw["A"] * a_score + tw["Q"] * q_score)
    turnover_score = (60.0 + 25.0 * _clamp((turn_base - 45.0) / 55.0)
                      if turnover_ready else 0.0)

    # 强事件：直接给 88–100，不再被 20 日项拉回 60
    if strong:
        state = "entry_strong" if side == "entry" else "exit_strong"
        boost = _clamp(
            0.35 * _clamp((v - 80.0) / 20.0)
            + 0.35 * _clamp((f_score - 70.0) / 30.0)
            + 0.20 * _clamp((b_score - 50.0) / 50.0)
            + 0.10 * _clamp((float(side_p) - 3.0) / 2.0))
        score = 88.0 + 12.0 * boost
    elif turnover_ready and (not watch or turnover_score >= 70.0 or mixed_ready):
        state = "turnover"
        score = turnover_score
        caps.append("turnover_low_conf" if turnover_low_conf else "turnover_signal")
    elif watch:
        state = "entry_watch" if side == "entry" else "exit_watch"
        score = 58.0 + 29.0 * _clamp(
            0.35 * (v / 100.0) + 0.40 * (f_score / 100.0) + 0.25 * (b_score / 100.0))
        caps.append("watch_gate")
    elif f_abs >= float(rule["normal"]["f_ratio"]) or s20_abs >= float(rule["normal"]["s20_ratio"]):
        state = "normal"
        score = 25.0 + 30.0 * _clamp(
            0.30 * (v / 100.0) + 0.50 * (f_score / 100.0) + 0.20 * (b_score / 100.0))
        caps.append("normal_flow")
    else:
        state = "neutral"
        score = min(24.0, 10.0 * (v / 100.0))
        caps.append("no_directional_flow")
    score = round(min(100.0, max(0.0, score)), 1)

    flow_direction = "in" if f_in >= f_out else "out"
    labels = {
        "entry_strong": "明确进场", "exit_strong": "明确离场",
        "entry_watch": "疑似进场", "exit_watch": "疑似离场",
        "turnover": "疑似腾挪/做T",
        "normal": "常规净申购" if flow_direction == "in" else "常规净赎回",
        "neutral": "无动作",
    }
    suffix = {
        "entry_strong": "强信号", "exit_strong": "强信号",
        "entry_watch": "待确认", "exit_watch": "待确认",
        "turnover": "低置信代理" if turnover_low_conf else "代理判断",
        "normal": "常规", "neutral": "平静",
    }
    verdict = f"{labels[state]} · {suffix[state]}"
    descs = {
        "entry_strong": "放量、大比例净申购与成分广度共振，判定为明确进场。",
        "exit_strong": "放量、大比例净赎回与成分广度共振，判定为明确离场。",
        "entry_watch": "有净申购与放量，但未达到明确进场门槛，疑似进场待确认。",
        "exit_watch": "有净赎回与放量，但未达到明确离场门槛，疑似离场待确认。",
        "turnover": ("放量、振幅较大且份额净变化小或成分申赎方向混杂，疑似场内腾挪/做T；"
                     + ("振幅证据不足，属低置信代理判断。" if turnover_low_conf
                        else "这是日频代理判断，不是逐笔 T+0 确认。")),
        "normal": "有日常份额申赎但缺乏放量/广度共振，按常规申赎处理，不计入明确动作。",
        "neutral": "未见方向性份额流动，也未见腾挪/做T代理证据。",
    }
    if state == "turnover":
        components = {"V": round(v, 1), "F": round(t_score, 1),
                      "P": round(a_score, 1), "C": round(q_score, 1)}
    elif state == "neutral":
        components = {"V": round(v, 1), "F": 0.0, "P": 0.0, "C": 0.0}
    else:
        components = {"V": round(v, 1), "F": round(f_score, 1),
                      "P": round(b_score, 1), "C": round(c, 1)}

    return {
        "score": score,
        "state": state,
        "flow_direction": flow_direction,
        "verdict": verdict,
        "tone": state,
        "desc": descs[state],
        "components": components,
        "entry_score": round(100.0 * (0.30 * v / 100.0 + 0.40 * _pw(f_in, th["F"]) / 100.0
                                      + 0.20 * (0.70 * _clamp(breadth)
                                                + 0.30 * _clamp(persistence / 5.0))
                                      + 0.10 * c_in / 100.0), 1),
        "exit_score": round(100.0 * (0.30 * v / 100.0 + 0.40 * _pw(f_out, th["F"]) / 100.0
                                     + 0.20 * (0.70 * _clamp(outflow_breadth)
                                               + 0.30 * _clamp(outflow_persistence / 5.0))
                                     + 0.10 * c_out / 100.0), 1),
        "turnover_score": round(turnover_score, 1),
        "base": round(100.0 * (0.30 * v / 100.0 + 0.40 * f_score / 100.0
                               + 0.20 * b_score / 100.0 + 0.10 * c / 100.0), 1),
        "bonus": 0.0,
        "caps": caps,
        "rule_version": rule["version"],
    }


def score_signal_v4(*, vol_ratio: float | None, f_ratio: float | None,
                    p20_ratio: float | None, persistence: int,
                    breadth: float, weighted_pct: float | None,
                    outflow_persistence: int = 0,
                    outflow_breadth: float = 0.0,
                    amplitude_pct: float | None = None,
                    active_ratio: float | None = None) -> dict:
    """signal_v4：两层模型（七态门控 + 连续强度 0–100）。

    - 状态（七态）只由门槛/门控裁决，不再把分数硬切成七段；
    - 强度分统一由 V/F/P/C 加权（30/40/20/10）连续合成，跨状态可比；
    - 放量是“明确/疑似”的硬门控；高份额但无放量 → share_only（份额异动 · 待量能确认）；
    - 20 日背景并入 P（广度/持续/背景 55/25/20，且要求与当日方向一致）；
    - 腾挪仅限 |F| ≤ 8%（低流量 ≤3% 或成分方向混杂），不再抢占疑似/明确；
    - C 统一为“下跌/逆势确认”：负涨跌幅度 × 份额强度（上涨日 C=0）。
    """
    rule = SIGNAL_V4
    th = rule["thresholds"]
    w = rule["weights"]
    v_raw = float(vol_ratio or 0.0)
    v = _pw(v_raw, th["V"])
    f_raw = float(f_ratio or 0.0)
    f_in = max(0.0, f_raw)
    f_out = max(0.0, -f_raw)
    f_abs = max(f_in, f_out)
    p20 = float(p20_ratio or 0.0)
    b = float(breadth or 0.0)
    bo = float(outflow_breadth or 0.0)
    p = int(persistence or 0)
    po = int(outflow_persistence or 0)
    amp = float(amplitude_pct) if amplitude_pct is not None else None
    active = abs(float(active_ratio)) if active_ratio is not None else None
    wpct = float(weighted_pct) if weighted_pct is not None else None

    # 方向：当日流量符号；|F| 落在死区内时参考 20 日背景，避免被噪声带偏
    if abs(f_raw) >= float(rule["normal"]["f_deadband"]):
        side = "entry" if f_raw >= 0 else "exit"
    else:
        side = "entry" if p20 >= 0 else "exit"
    side_b = b if side == "entry" else bo
    side_p = p if side == "entry" else po
    side_f = f_in if side == "entry" else f_out

    def _dir_score(f_side: float, breadth_side: float, persist_side: int,
                   p20_side: float) -> tuple[float, float, float, float]:
        f_score = _pw(f_side, th["F"])
        bg = _clamp(p20_side / float(rule["bg_scale"]))
        b_score = 100.0 * (0.55 * _clamp(breadth_side)
                           + 0.25 * _clamp(float(persist_side) / 5.0)
                           + 0.20 * bg)
        c_score = 100.0 * _clamp(-(wpct if wpct is not None else 0.0) / 2.0) \
            * _clamp(f_side / 0.05)
        score = (w["V"] * v + w["F"] * f_score + w["P"] * b_score
                 + w["C"] * c_score)
        return score, f_score, b_score, c_score

    entry_score, e_f, e_b, e_c = _dir_score(f_in, b, p, p20)
    exit_score, x_f, x_b, x_c = _dir_score(f_out, bo, po, -p20)

    # 明确动作：放量硬门控 + 份额强度 + 广度/持续
    s = rule["strong"]
    strong = (
        (v_raw >= float(s["main"]["vol_ratio"])
         and f_abs >= float(s["main"]["f_ratio"])
         and side_b >= float(s["main"]["breadth"]))
        or (v_raw >= float(s["vol_extreme"]["vol_ratio"])
            and f_abs >= float(s["vol_extreme"]["f_ratio"])
            and side_b >= float(s["vol_extreme"]["breadth"]))
        or (v_raw >= float(s["flow_high"]["vol_ratio"])
            and f_abs >= float(s["flow_high"]["f_ratio"])
            and side_b >= float(s["flow_high"]["breadth"])
            and side_p >= int(s["flow_high"]["persistence"]))
    )

    # 疑似动作：放量 + 份额 + 广度/持续（或高份额）
    ww = rule["watch"]
    watch_vol = (
        v_raw >= float(ww["vol_ratio"])
        and f_abs >= float(ww["f_ratio"])
        and (side_b >= float(ww["breadth"]) or side_p >= int(ww["persistence"])
             or f_abs >= float(ww["high_f"]))
    )
    # 高份额但无放量：不冒充“疑似进场”，单列份额异动待量能确认
    so = rule["share_only"]
    share_only = (
        v_raw < float(so["vol_max"])
        and f_abs >= float(so["f_ratio"])
        and side_b >= float(so["breadth"])
    )

    # 腾挪/做T：仅限 |F| ≤ 8%（低流量 ≤3% 或成分方向混杂），与疑似/明确互斥
    tr = rule["turnover"]
    mixed_breadth = min(b, bo) >= float(tr["mixed_breadth"])
    t_score = 100.0 * _clamp((float(tr["mixed_f_max"]) - f_abs)
                             / float(tr["mixed_f_max"]))
    a_score = _pw(amp or 0.0, th["AMP"])
    q_score = 50.0 if active is None else 100.0 * _clamp((0.05 - active) / 0.05)
    low_flow = (
        f_abs <= float(tr["f_max"])
        and ((amp is not None and amp >= float(tr["amplitude"]))
             or (active is not None and active <= float(tr["active_ratio"])
                 and (amp is None or amp >= 0.8)))
    )
    mixed = (
        mixed_breadth and f_abs <= float(tr["mixed_f_max"])
        and amp is not None and amp >= float(tr["amplitude"])
    )
    turnover_ready = v_raw >= float(tr["vol_ratio"]) and (low_flow or mixed)
    turnover_low_conf = turnover_ready and not (
        amp is not None and amp >= float(tr["amplitude"]))
    tw = rule["turnover_weights"]
    turnover_score = (tw["V"] * v + tw["T"] * t_score
                      + tw["A"] * a_score + tw["Q"] * q_score)

    flags: list[str] = []
    if strong:
        state = "entry_strong" if side == "entry" else "exit_strong"
        score = entry_score if side == "entry" else exit_score
        base = score
    elif turnover_ready:
        state = "turnover"
        score = turnover_score
        base = turnover_score
        if turnover_low_conf:
            flags.append("turnover_low_conf")
    elif watch_vol or share_only:
        state = "entry_watch" if side == "entry" else "exit_watch"
        score = entry_score if side == "entry" else exit_score
        base = score
        if share_only and not watch_vol:
            flags.append("share_only")
    elif (f_abs < float(rule["neutral"]["f_ratio"])
          and v_raw < float(rule["neutral"]["vol_ratio"])):
        state = "neutral"
        score = min(20.0, 0.5 * v)
        base = score
    else:
        state = "normal"
        score = entry_score if side == "entry" else exit_score
        base = score
    score = round(min(100.0, max(0.0, score)), 1)

    if state == "turnover":
        components = {"V": round(v, 1), "F": round(t_score, 1),
                      "P": round(a_score, 1), "C": round(q_score, 1)}
    elif state == "neutral":
        components = {"V": round(v, 1), "F": 0.0, "P": 0.0, "C": 0.0}
    else:
        f_sc, b_sc, c_sc = ((e_f, e_b, e_c) if side == "entry"
                            else (x_f, x_b, x_c))
        components = {"V": round(v, 1), "F": round(f_sc, 1),
                      "P": round(b_sc, 1), "C": round(c_sc, 1)}

    labels = {
        "entry_strong": "明确进场", "exit_strong": "明确离场",
        "entry_watch": "疑似进场", "exit_watch": "疑似离场",
        "turnover": "疑似腾挪/做T",
        "normal": "常规净申购" if side == "entry" else "常规净赎回",
        "neutral": "无动作",
    }
    if state in ("entry_watch", "exit_watch") and "share_only" in flags:
        verdict = "份额异动 · 待量能确认"
    else:
        suffix = {
            "entry_strong": "确认", "exit_strong": "确认",
            "entry_watch": "待确认", "exit_watch": "待确认",
            "turnover": ("低置信代理" if "turnover_low_conf" in flags
                         else "代理判断"),
            "normal": "常规", "neutral": "平静",
        }[state]
        verdict = f"{labels[state]} · {suffix}"

    descs = {
        "entry_strong": "放量、大比例净申购与成分广度共振，判定为明确进场。",
        "exit_strong": "放量、大比例净赎回与成分广度共振，判定为明确离场。",
        "entry_watch": "有净申购与放量，但未达到明确进场门槛，疑似进场待确认。",
        "exit_watch": "有净赎回与放量，但未达到明确离场门槛，疑似离场待确认。",
        "turnover": ("放量、振幅较大且份额净变化小或成分申赎方向混杂，疑似场内腾挪/做T；"
                     + ("振幅证据不足，属低置信代理判断。" if "turnover_low_conf" in flags
                        else "这是日频代理判断，不是逐笔 T+0 确认。")),
        "normal": "有日常份额申赎但缺乏放量/广度共振，按常规申赎处理，不计入明确动作。",
        "neutral": "未见方向性份额流动，也未见放量/腾挪代理证据。",
    }
    desc = descs[state]
    if state in ("entry_watch", "exit_watch") and "share_only" in flags:
        desc = ("份额出现明显净" + ("申购" if side == "entry" else "赎回")
                + "，但成交未放量；单列份额异动，待量能确认后再升级为疑似。")

    return {
        "score": score,
        "state": state,
        "flow_direction": ("flat" if state == "neutral"
                           else ("in" if side == "entry" else "out")),
        "verdict": verdict,
        "tone": state,
        "desc": desc,
        "components": components,
        "entry_score": round(entry_score, 1),
        "exit_score": round(exit_score, 1),
        "turnover_score": round(turnover_score, 1),
        "base": round(float(base), 1),
        "bonus": 0.0,
        "caps": list(flags),
        "flags": list(flags),
        "rule_version": rule["version"],
    }


def _empty_overview(reason: str = "暂无数据") -> dict:
    return {
        "ok": False,
        "reason": reason,
        "target_date": "",
        "requested_date": "",
        "is_history": False,
        "signal": {
            "score": None, "verdict": "数据不足", "tone": "idle", "state": "neutral",
            "desc": reason, "components": {}, "base": None, "bonus": 0.0,
            "caps": [], "rule_version": DEFAULT_RULE_VERSION,
        },
        "summary": {
            "total_amount_yi": None, "avg20_amount_yi": None, "volume_ratio": None,
            "active_net_buy_yi": None, "weighted_pct": None,
            "net_subscription_yi": None, "net_subscription_ratio": None,
            "net_subscription_20d_yi": None, "net_subscription_20d_ratio": None,
            "persistence": 0, "breadth_flow": None,
            "core_valid": 0, "core_total": 0, "core_listed": 0,
            "core_pool_total": 0, "coverage": 0.0,
        },
        "rank_volume": [], "rank_flow": [], "items": [], "missing": [],
        "notes": [reason], "rule_version": DEFAULT_RULE_VERSION,
    }


def _listed_codes_for_date(d: str, core_codes, daily_maps: dict) -> list[str]:
    """当日已上市（有日线）的核心成分；用于历史回看按当时成分计算覆盖。"""
    return [code for code in core_codes if d in daily_maps.get(code, {})]


def _coverage_for_date(d: str, core_codes, daily_maps: dict, share_maps: dict,
                       min_listed_ratio: float = 0.5,
                       cache: dict | None = None) -> float:
    """当日已上市核心成分中，同时具备当日+前一份额的覆盖率。

    方案 B：分母 = 当日已上市核心成分（当日有日线）；至少上市
    max(1, ceil(核心池总数 × 50%)) 只才视为有效交易日，避免样本过少失真。
    """
    if not core_codes:
        return 0.0
    listed = _listed_codes_for_date(d, core_codes, daily_maps)
    need_listed = max(1, int(math.ceil(len(core_codes) * float(min_listed_ratio))))
    if len(listed) < need_listed:
        return 0.0
    valid = 0
    for code in listed:
        sm = share_maps.get(code, {})
        if d not in sm:
            continue
        if _min_rows_date(sm, cache) < d:
            valid += 1
    return valid / len(listed)


def available_overview_dates(pool, daily_map: dict, share_map: dict,
                             min_core_coverage: float = 0.9,
                             cache: dict | None = None) -> list[str]:
    """返回核心池覆盖率达到阈值的可回看交易日（升序）。"""
    entries = [e for e in (pool or []) if isinstance(e, dict) and e.get("enabled", True)]
    if not entries:
        return []
    daily_maps = {str(e.get("symbol")): _frame_rows(daily_map.get(e.get("symbol")), cache)
                  for e in entries}
    share_maps = {str(e.get("symbol")): _frame_rows(share_map.get(e.get("symbol")), cache)
                  for e in entries}
    core_entries = [e for e in entries if e.get("group") == "core"] or entries
    core_codes = [str(e.get("symbol")) for e in core_entries]
    all_dates = sorted({d for dm in daily_maps.values() for d in dm})
    return [d for d in all_dates
            if _coverage_for_date(d, core_codes, daily_maps, share_maps,
                                  cache=cache) >= min_core_coverage]


def resolve_history_date(requested, available_dates) -> str | None:
    """只向前回退：取 <= requested 的最近可用交易日；没有则返回 None。"""
    req = _date(requested)
    if not req:
        return None
    candidates = [str(d) for d in (available_dates or []) if str(d) <= req]
    return max(candidates) if candidates else None


# 资金结构（M2 ③）：20 日净申购/成交额 → 资金态度分档阈值（用户 2026-12-16 确认样例口径）
STRUCTURE_ATTITUDE_THRESHOLDS = {
    "strong_in": 0.02,     # >= +2% 持续净申购
    "weak_out": -0.01,     # -1% ~ +2% 基本平衡
    "strong_out": -0.05,   # <= -5% 大幅净赎回；-5%~-1% 小幅净赎回
}


def _core_entries_for_m2(pool):
    entries = [e for e in (pool or []) if isinstance(e, dict) and e.get("enabled", True)]
    core = [e for e in entries if e.get("group") == "core"]
    return entries, (core or entries)


def _target_available_date(available_dates, end_date) -> str:
    dates = sorted({_date(d) for d in (available_dates or []) if _date(d)})
    if not dates:
        return ""
    if not end_date:
        return dates[-1]
    end = _date(end_date)
    if end in dates:
        return end
    prev = [d for d in dates if d <= end]
    return prev[-1] if prev else ""


def _net_sub_for_code(d: str, sm: dict, dm: dict, sdates_sorted: list[str]) -> float | None:
    """单只标的在 d 日的份额净申购（亿元）：(Δ份额 × 净值)/1e8，缺净值用收盘价。"""
    srow = sm.get(d)
    if not srow:
        return None
    shares = _num(srow.get("shares"))
    if shares is None:
        return None
    pos = bisect_left(sdates_sorted, d)
    if pos <= 0:
        return None
    prev_row = sm.get(sdates_sorted[pos - 1]) or {}
    prev_shares = _num(prev_row.get("shares"))
    if prev_shares is None:
        return None
    nav = _num(srow.get("nav"))
    if nav is None or nav <= 0:
        drow = dm.get(d) or {}
        nav = _num(drow.get("close"))
    if nav is None or nav <= 0:
        return None
    return (shares - prev_shares) * nav / 1e8


def _attitude_for_ratio(ratio: float | None) -> tuple[str, str]:
    th = STRUCTURE_ATTITUDE_THRESHOLDS
    if ratio is None:
        return "—", "neutral"
    if ratio >= float(th["strong_in"]):
        return "持续净申购", "positive"
    if ratio <= float(th["strong_out"]):
        return "大幅净赎回", "negative"
    if ratio <= float(th["weak_out"]):
        return "小幅净赎回", "negative"
    return "基本平衡", "neutral"


def compute_structure_series(pool, daily_map: dict, share_map: dict,
                             end_date: str | None = None, days: int = 20,
                             available_dates=None, cache: dict | None = None) -> dict:
    """③ 资金结构 · 20 日全景纯计算（按截至 end_date 的可用交易日，不泄漏未来）。"""
    entries, core_entries = _core_entries_for_m2(pool)
    avail = available_dates
    if avail is None:
        avail = available_overview_dates(pool, daily_map, share_map, cache=cache)
    avail = sorted({_date(d) for d in (avail or []) if _date(d)})
    target = _target_available_date(avail, end_date)
    empty_summary = {
        "days": 0, "amount_yi": None, "avg_daily_yi": None,
        "net_yi": None, "ratio": None, "attitude": "—", "attitude_tone": "neutral",
    }
    if not target or not core_entries:
        return {
            "ok": False, "target_date": target, "days": 0, "daily": [],
            "summary": empty_summary,
            "notes": ["暂无足够的份额历史数据，无法生成 20 日资金全景"],
        }
    sel = [d for d in avail if d <= target]
    if days and int(days) > 0:
        sel = sel[-int(days):]
    daily_rows_map = {
        str(e.get("symbol")): _frame_rows(daily_map.get(str(e.get("symbol"))), cache)
        for e in core_entries
    }
    share_rows_map = {
        str(e.get("symbol")): _frame_rows(share_map.get(str(e.get("symbol"))), cache)
        for e in core_entries
    }
    share_dates_sorted = {
        code: sorted(sm.keys()) for code, sm in share_rows_map.items()
    }
    daily_rows: list[dict] = []
    for d in sel:
        amount_sum = 0.0
        has_amt = False
        net_sum = 0.0
        has_net = False
        for e in core_entries:
            code = str(e.get("symbol"))
            dm = daily_rows_map.get(code) or {}
            if d not in dm:
                continue
            drow = dm.get(d) or {}
            a = _num(drow.get("amount"))
            if a is not None:
                amount_sum += a / 1e8
                has_amt = True
            sm = share_rows_map.get(code) or {}
            nv = _net_sub_for_code(d, sm, dm, share_dates_sorted.get(code, []))
            if nv is not None:
                net_sum += nv
                has_net = True
        amount_yi = amount_sum if has_amt else None
        net_yi = net_sum if has_net else None
        if amount_yi is None and net_yi is None:
            continue
        ratio = (net_yi / amount_yi) if (
            net_yi is not None and amount_yi is not None and amount_yi > 0
        ) else None
        daily_rows.append({
            "date": d, "amount_yi": amount_yi, "net_yi": net_yi, "ratio": ratio,
        })
    amount_vals = [r["amount_yi"] for r in daily_rows if r["amount_yi"] is not None]
    net_vals = [r["net_yi"] for r in daily_rows if r["net_yi"] is not None]
    total_amt = sum(amount_vals) if amount_vals else None
    total_net = sum(net_vals) if net_vals else None
    ratio = (total_net / total_amt) if (
        total_net is not None and total_amt is not None and total_amt > 0
    ) else None
    attitude, tone = _attitude_for_ratio(ratio)
    summary = {
        "days": len(daily_rows),
        "amount_yi": total_amt,
        "avg_daily_yi": (total_amt / len(daily_rows)) if (total_amt is not None and daily_rows) else None,
        "net_yi": total_net,
        "ratio": ratio,
        "attitude": attitude,
        "attitude_tone": tone,
    }
    notes = [
        "20 日全景主口径为份额净申购 =（期末份额−期初份额）×净值；缺净值用收盘价兜底。",
        "主动净买入 =（外盘−内盘）×100 份 × 现价，仅最新交易日可得，不进入 20 日历史表。",
    ]
    return {
        "ok": bool(daily_rows),
        "target_date": target,
        "days": len(daily_rows),
        "daily": daily_rows,
        "summary": summary,
        "notes": notes,
    }


def compute_trend_series(pool, daily_map: dict, share_map: dict,
                         end_date: str | None = None, days: int = 260,
                         available_dates=None, cache: dict | None = None) -> dict:
    """② 资金走势纯计算：返回截至 end_date 的逐只份额/净申购序列（用于归一化分组折线）。"""
    entries, core_entries = _core_entries_for_m2(pool)
    avail = available_dates
    if avail is None:
        avail = available_overview_dates(pool, daily_map, share_map, cache=cache)
    avail = sorted({_date(d) for d in (avail or []) if _date(d)})
    target = _target_available_date(avail, end_date)
    if not target or not entries:
        return {
            "ok": False, "target_date": target, "dates": [], "pool": [],
            "core": {"shares": [], "net": [], "amount": []},
            "notes": ["暂无足够的份额历史数据，无法生成资金走势"],
        }
    sel = [d for d in avail if d <= target]
    if days and int(days) > 0:
        sel = sel[-int(days):]
    dates = sel
    daily_rows_map = {
        str(e.get("symbol")): _frame_rows(daily_map.get(str(e.get("symbol"))), cache)
        for e in entries
    }
    share_rows_map = {
        str(e.get("symbol")): _frame_rows(share_map.get(str(e.get("symbol"))), cache)
        for e in entries
    }
    share_dates_sorted = {
        code: sorted(sm.keys()) for code, sm in share_rows_map.items()
    }
    pool_series: list[dict] = []
    for e in entries:
        code = str(e.get("symbol"))
        dm = daily_rows_map.get(code) or {}
        sm = share_rows_map.get(code) or {}
        sdates = share_dates_sorted.get(code, [])
        shares_arr: list[float | None] = []
        net_arr: list[float | None] = []
        for d in dates:
            srow = sm.get(d)
            sv = _num(srow.get("shares")) if srow else None
            shares_arr.append(sv / 1e8 if sv is not None else None)
            net_arr.append(_net_sub_for_code(d, sm, dm, sdates))
        pool_series.append({
            "code": code,
            "name": str(e.get("name") or code),
            "index": str(e.get("index") or "—"),
            "group": str(e.get("group") or "user"),
            "shares": shares_arr,
            "net": net_arr,
        })
    by_code = {p["code"]: p for p in pool_series}
    core_shares: list[float | None] = []
    core_net: list[float | None] = []
    core_amount: list[float | None] = []
    for i, d in enumerate(dates):
        sh_sum = 0.0
        has_sh = False
        net_sum = 0.0
        has_net = False
        amt_sum = 0.0
        has_amt = False
        for e in core_entries:
            code = str(e.get("symbol"))
            dm = daily_rows_map.get(code) or {}
            if d not in dm:
                continue
            drow = dm.get(d) or {}
            p = by_code.get(code) or {}
            arr_sh = p.get("shares") or []
            if i < len(arr_sh) and arr_sh[i] is not None:
                sh_sum += float(arr_sh[i])
                has_sh = True
            arr_net = p.get("net") or []
            if i < len(arr_net) and arr_net[i] is not None:
                net_sum += float(arr_net[i])
                has_net = True
            a = _num(drow.get("amount"))
            if a is not None:
                amt_sum += a / 1e8
                has_amt = True
        core_shares.append(sh_sum if has_sh else None)
        core_net.append(net_sum if has_net else None)
        core_amount.append(amt_sum if has_amt else None)
    return {
        "ok": bool(dates),
        "target_date": target,
        "dates": dates,
        "pool": pool_series,
        "core": {"shares": core_shares, "net": core_net, "amount": core_amount},
        "notes": ["份额走势按分组内 ETF 份额合计后归一化（基期=100）；分组构成可在「编辑分组」中调整。"],
    }


def build_trend_groups(trend: dict | None, groups, range_days: int | None = 120) -> dict:
    """把逐只份额序列按用户可编辑分组聚合、归一化（基期=100），并计算摘要卡。"""
    trend = trend or {}
    dates_all = list(trend.get("dates") or [])
    n_all = len(dates_all)
    if not n_all:
        return {
            "dates": [], "series": [],
            "core": {"days": 0, "net_yi": None, "amount_yi": None,
                     "shares_start": None, "shares_end": None, "share_change_pct": None},
        }
    try:
        rng = int(range_days) if range_days else 0
    except (TypeError, ValueError):
        rng = 0
    start = 0 if (rng <= 0 or rng >= n_all) else n_all - rng
    dates = dates_all[start:]
    by_code = {p.get("code"): p for p in (trend.get("pool") or []) if isinstance(p, dict)}
    series: list[dict] = []
    for g in (groups or []):
        if not isinstance(g, dict):
            continue
        codes = [str(c) for c in (g.get("codes") or []) if str(c) in by_code]
        raw: list[float | None] = []
        for i in range(start, n_all):
            total = 0.0
            has = False
            for c in codes:
                arr = by_code[c].get("shares") or []
                if i < len(arr) and arr[i] is not None:
                    try:
                        total += float(arr[i])
                        has = True
                    except (TypeError, ValueError):
                        pass
            raw.append(total if has else None)
        base = next((v for v in raw if v is not None), None)
        values = [(v / base * 100.0 if (v is not None and base) else None) for v in raw]
        last = next((v for v in reversed(values) if v is not None), None)
        series.append({
            "key": str(g.get("key") or ""),
            "name": str(g.get("name") or g.get("key") or ""),
            "color_token": str(g.get("color_token") or "chart_1"),
            "dash": str(g.get("dash") or "solid"),
            "codes": list(g.get("codes") or []),
            "available_codes": codes,
            "values": values,
            "latest": last,
            "change_pct": (last - 100.0) if last is not None else None,
        })
    core = trend.get("core") or {}
    cs = list(core.get("shares") or [])[start:]
    cn = list(core.get("net") or [])[start:]
    ca = list(core.get("amount") or [])[start:]
    net_vals = [float(v) for v in cn if v is not None]
    amt_vals = [float(v) for v in ca if v is not None]
    sh_vals = [float(v) for v in cs if v is not None]
    if len(sh_vals) >= 2 and sh_vals[0]:
        share_change = (sh_vals[-1] / sh_vals[0] - 1.0) * 100.0
    elif len(sh_vals) == 1:
        share_change = 0.0
    else:
        share_change = None
    return {
        "dates": dates,
        "series": series,
        "core": {
            "days": len(dates),
            "net_yi": sum(net_vals) if net_vals else None,
            "amount_yi": sum(amt_vals) if amt_vals else None,
            "shares_start": sh_vals[0] if sh_vals else None,
            "shares_end": sh_vals[-1] if sh_vals else None,
            "share_change_pct": share_change,
        },
    }


def compute_overview(pool, daily_map: dict, share_map: dict,
                     quotes: dict | None = None,
                     rule_version: str = DEFAULT_RULE_VERSION,
                     min_core_coverage: float = 0.9,
                     as_of_date: str | None = None,
                     cache: dict | None = None) -> dict:
    """从缓存/抓取的数据计算 ① 概览。

    pool: [{symbol,name,index,group,enabled}]
    daily_map: {symbol: DataFrame(date, close, amount, pct?)}（成交额单位：元）
    share_map: {symbol: DataFrame(date, shares, nav?, nav_source?, shares_source?)}（份额：份）
    quotes: {symbol: {trade_date, price, active_net_buy_yi, ...}}（可选）
    """
    entries = [e for e in (pool or []) if isinstance(e, dict) and e.get("enabled", True)]
    if not entries:
        return _empty_overview("ETF 池为空或全部停用")
    daily_maps = {str(e.get("symbol")): _frame_rows(daily_map.get(e.get("symbol")), cache)
                  for e in entries}
    share_maps = {str(e.get("symbol")): _frame_rows(share_map.get(e.get("symbol")), cache)
                  for e in entries}
    quotes = quotes if isinstance(quotes, dict) else {}
    if "quotes" in quotes and isinstance(quotes.get("quotes"), dict):
        quotes = quotes["quotes"]

    core_entries = [e for e in entries if e.get("group") == "core"] or entries
    core_codes = [str(e.get("symbol")) for e in core_entries]
    core_pool_total = len(core_codes)

    # 1) 选目标日：当日已上市核心成分至少 min_core_coverage 同时有日线 + 份额 + 前一份额
    all_dates = sorted({d for dm in daily_maps.values() for d in dm})
    if not all_dates:
        return _empty_overview("尚无日线/成交额数据，请先刷新数据")
    available_dates = [d for d in all_dates
                       if _coverage_for_date(d, core_codes, daily_maps, share_maps,
                                             cache=cache) >= min_core_coverage]
    requested = _date(as_of_date) if as_of_date else ""
    is_history = bool(requested)
    best_date = ""
    best_cov = -1.0
    target_date = ""
    if is_history:
        resolved = resolve_history_date(requested, available_dates)
        if resolved is None:
            ov = _empty_overview(f"{requested} 及之前暂无足够历史数据")
            ov["requested_date"] = requested
            ov["is_history"] = True
            return ov
        target_date = resolved
    else:
        for d in reversed(all_dates):
            cov = _coverage_for_date(d, core_codes, daily_maps, share_maps, cache=cache)
            if cov > best_cov:
                best_cov = cov
                best_date = d
            if cov >= min_core_coverage:
                target_date = d
                break
        if not target_date:
            target_date = best_date
        if not target_date:
            return _empty_overview("尚无份额数据，请先刷新数据")

    listed_core_codes = _listed_codes_for_date(target_date, core_codes, daily_maps)
    core_total = len(listed_core_codes) if listed_core_codes else core_pool_total

    # 2) 逐只明细（按目标日；缺份额/净值的显示 — 不补 0；当时未上市的成分不列入）
    items: list[dict] = []
    missing: list[dict] = []
    for e in entries:
        code = str(e.get("symbol"))
        dm = daily_maps.get(code, {})
        sm = share_maps.get(code, {})
        if dm and target_date < min(dm):
            continue
        if code in core_codes and target_date not in dm:
            continue
        drow = dm.get(target_date)
        srow = sm.get(target_date)
        share_dates = sorted(sm)
        if is_history:
            # 历史回看：绝不把 target_date 之后的份额日期当作“最新”
            latest_share_date = max((x for x in share_dates if x <= target_date), default="")
        else:
            latest_share_date = share_dates[-1] if share_dates else ""
        share_date = target_date if srow else latest_share_date
        # 日线/成交额
        amount_yi = None
        close = None
        pct = None
        amplitude_pct = None
        if drow:
            close = _num(drow.get("close"))
            amt = _num(drow.get("amount"))
            amount_yi = amt / 1e8 if amt is not None else None
            pct = _num(drow.get("pct"))
            prev_close = None
            prev_dates = [x for x in sorted(dm) if x < target_date]
            if prev_dates:
                prev_close = _num(dm[prev_dates[-1]].get("close"))
            if pct is None and close is not None and prev_close and prev_close > 0:
                pct = (close / prev_close - 1.0) * 100.0
            high = _num(drow.get("high"))
            low = _num(drow.get("low"))
            denom = prev_close if (prev_close and prev_close > 0) else close
            if (high is not None and low is not None and high >= low
                    and denom is not None and denom > 0):
                amplitude_pct = (high - low) / denom * 100.0
        # 20 日均额（前 20 个交易日，不含当日）
        avg20 = None
        prev_dates = [x for x in sorted(dm) if x < target_date][-20:]
        amts = []
        for pd in prev_dates:
            a = _num(dm[pd].get("amount"))
            if a is not None:
                amts.append(a / 1e8)
        if len(amts) >= 5:
            avg20 = sum(amts) / len(amts)
        vol_ratio = (amount_yi / avg20) if (amount_yi is not None and avg20 and avg20 > 0) else None
        # 份额 / 净值 / 净申购
        shares = _num(srow.get("shares")) if srow else None
        nav = _num(srow.get("nav")) if srow else None
        nav_source = str(srow.get("nav_source") or "") if srow else ""
        shares_source = str(srow.get("shares_source") or "") if srow else ""
        net_sub = None
        nav_used = None
        if shares is not None and srow:
            prev_share_dates = [x for x in share_dates if x < target_date]
            if prev_share_dates:
                prev_shares = _num(sm[prev_share_dates[-1]].get("shares"))
                if prev_shares is not None:
                    nav_used = nav if (nav is not None and nav > 0) else close
                    if nav_used is not None and nav_used > 0:
                        net_sub = (shares - prev_shares) * nav_used / 1e8
                        if nav is None:
                            nav_source = "close_fallback"
                        elif not nav_source:
                            nav_source = "nav"
        shares_yi = shares / 1e8 if shares is not None else None
        mktcap_yi = (shares * close / 1e8) if (shares is not None and close is not None) else None
        # 主动净买入：仅当行情快照日期 == 目标日（避免混日期）
        q = quotes.get(code) if isinstance(quotes.get(code), dict) else None
        active_net = None
        if q and _date(q.get("trade_date")) == target_date:
            active_net = _num(q.get("active_net_buy_yi"))
        item_missing = []
        if drow is None:
            item_missing.append("日线")
        if srow is None:
            item_missing.append("份额")
        if amount_yi is None:
            item_missing.append("成交额")
        if shares is not None and net_sub is None:
            item_missing.append("净申购")
        if item_missing:
            missing.append({"symbol": code, "name": e.get("name") or code,
                            "fields": item_missing})
        items.append({
            "symbol": code,
            "name": str(e.get("name") or code),
            "index": str(e.get("index") or "—"),
            "group": str(e.get("group") or "user"),
            "data_date": share_date or target_date,
            "share_date": share_date,
            "latest_share_date": latest_share_date,
            "stale": bool(srow is None and latest_share_date and latest_share_date != target_date),
            "close": close,
            "pct": pct,
            "amplitude_pct": amplitude_pct,
            "amount_yi": amount_yi,
            "avg20_amount_yi": avg20,
            "volume_ratio": vol_ratio,
            "active_net_buy_yi": active_net,
            "shares_yi": shares_yi,
            "net_subscription_yi": net_sub,
            "net_subscription_ratio": (net_sub / amount_yi) if (
                net_sub is not None and amount_yi and amount_yi > 0) else None,
            "nav": nav if nav is not None else nav_used,
            "nav_source": nav_source,
            "shares_source": shares_source,
            "mktcap_yi": mktcap_yi,
            "missing": item_missing,
        })

    # 3) 池级聚合（核心池）
    by_code = {it["symbol"]: it for it in items}
    core_items = [by_code[c] for c in core_codes if c in by_code]
    valid_flow = [it for it in core_items if it["net_subscription_yi"] is not None]
    valid_amt = [it for it in core_items if it["amount_yi"] is not None]
    coverage = len(valid_flow) / core_total if core_total else 0.0
    total_amount_yi = sum(it["amount_yi"] for it in valid_amt) if valid_amt else None
    avg20_parts = [it for it in core_items if it["avg20_amount_yi"] is not None]
    avg20_amount_yi = sum(it["avg20_amount_yi"] for it in avg20_parts) if avg20_parts else None
    matched_cur = sum(it["amount_yi"] for it in avg20_parts if it["amount_yi"] is not None)
    volume_ratio = (matched_cur / avg20_amount_yi) if (
        avg20_amount_yi and avg20_amount_yi > 0 and avg20_parts) else None
    net_subscription_yi = sum(it["net_subscription_yi"] for it in valid_flow) if valid_flow else None
    net_subscription_ratio = (
        net_subscription_yi / total_amount_yi
        if (net_subscription_yi is not None and total_amount_yi and total_amount_yi > 0)
        else None
    )
    # 加权涨跌（规模权重；缺规模用可用项均值兜底）
    w_items = [it for it in core_items if it["pct"] is not None and it["mktcap_yi"] is not None]
    if w_items and sum(it["mktcap_yi"] for it in w_items) > 0:
        weighted_pct = sum(it["pct"] * it["mktcap_yi"] for it in w_items) / \
            sum(it["mktcap_yi"] for it in w_items)
    else:
        pcts = [it["pct"] for it in core_items if it["pct"] is not None]
        weighted_pct = (sum(pcts) / len(pcts)) if pcts else None
    # 主动净买入（可选，仅目标日）
    active_vals = [it["active_net_buy_yi"] for it in core_items
                   if it["active_net_buy_yi"] is not None]
    active_net_buy_yi = sum(active_vals) if active_vals else None

    # 4) 20 日净申购强度 + 近 5 日持续性 + 广度
    pool_flows: list[tuple[str, float]] = []
    pool_amts: list[tuple[str, float]] = []
    recent_dates = [d for d in all_dates if d <= target_date][-20:]
    for d in recent_dates:
        day_flow = 0.0
        day_amt = 0.0
        flow_n = 0
        for e in core_entries:
            code = str(e.get("symbol"))
            dm = daily_maps.get(code, {})
            sm = share_maps.get(code, {})
            drow = dm.get(d)
            srow = sm.get(d)
            if drow:
                a = _num(drow.get("amount"))
                if a is not None:
                    day_amt += a / 1e8
            if srow and drow:
                shares = _num(srow.get("shares"))
                prev_dates = [x for x in sm if x < d]
                if shares is not None and prev_dates:
                    prev_shares = _num(sm[prev_dates[-1]].get("shares"))
                    nav = _num(srow.get("nav"))
                    if nav is None or nav <= 0:
                        nav = _num(drow.get("close"))
                    if prev_shares is not None and nav is not None and nav > 0:
                        day_flow += (shares - prev_shares) * nav / 1e8
                        flow_n += 1
        need_n = max(1, int(math.ceil(0.5 * core_total))) if core_total else 1
        if flow_n >= need_n and day_amt > 0:
            pool_flows.append((d, day_flow))
            pool_amts.append((d, day_amt))
    if len(pool_flows) >= 5 and sum(a for _, a in pool_amts) > 0:
        net_sub20_yi = sum(f for _, f in pool_flows)
        net_sub20_ratio = net_sub20_yi / sum(a for _, a in pool_amts)
    else:
        net_sub20_yi = None
        net_sub20_ratio = None
    recent5 = pool_flows[-5:]
    persistence = sum(1 for _, f in recent5 if f > 0)
    outflow_persistence = sum(1 for _, f in recent5 if f < 0)
    breadth_flow = (sum(1 for it in valid_flow if it["net_subscription_yi"] > 0) / len(valid_flow)
                    if valid_flow else None)
    breadth_outflow = (sum(1 for it in valid_flow if it["net_subscription_yi"] < 0) / len(valid_flow)
                       if valid_flow else None)
    amp_items = [it for it in core_items if it.get("amplitude_pct") is not None]
    if amp_items:
        amp_weighted = [it for it in amp_items if it.get("amount_yi") is not None]
        denom = sum(it["amount_yi"] for it in amp_weighted)
        avg_amplitude_pct = (sum(it["amplitude_pct"] * it["amount_yi"]
                                 for it in amp_weighted) / denom
                             if denom > 0
                             else sum(it["amplitude_pct"] for it in amp_items) / len(amp_items))
    else:
        avg_amplitude_pct = None
    active_ratio = (abs(active_net_buy_yi) / total_amount_yi
                    if (active_net_buy_yi is not None and total_amount_yi
                        and total_amount_yi > 0) else None)

    # 5) 评分
    rule_version_used = str(rule_version or DEFAULT_RULE_VERSION)
    if rule_version_used not in SIGNAL_RULES:
        rule_version_used = DEFAULT_RULE_VERSION
    signal_ok = (coverage >= 0.5 and total_amount_yi is not None
                 and net_subscription_yi is not None)
    if signal_ok:
        if rule_version_used == "signal_v1":
            sig = score_signal_v1(
                vol_ratio=volume_ratio,
                f_ratio=net_subscription_ratio,
                p20_ratio=net_sub20_ratio,
                persistence=persistence,
                breadth=breadth_flow or 0.0,
                weighted_pct=weighted_pct,
            )
        elif rule_version_used == "signal_v2":
            sig = score_signal_v2(
                vol_ratio=volume_ratio,
                f_ratio=net_subscription_ratio,
                p20_ratio=net_sub20_ratio,
                persistence=persistence,
                breadth=breadth_flow or 0.0,
                weighted_pct=weighted_pct,
                outflow_persistence=outflow_persistence,
                outflow_breadth=breadth_outflow or 0.0,
                amplitude_pct=avg_amplitude_pct,
                active_ratio=active_ratio,
            )
        elif rule_version_used == "signal_v3":
            sig = score_signal_v3(
                vol_ratio=volume_ratio,
                f_ratio=net_subscription_ratio,
                p20_ratio=net_sub20_ratio,
                persistence=persistence,
                breadth=breadth_flow or 0.0,
                weighted_pct=weighted_pct,
                outflow_persistence=outflow_persistence,
                outflow_breadth=breadth_outflow or 0.0,
                amplitude_pct=avg_amplitude_pct,
                active_ratio=active_ratio,
            )
        else:
            sig = score_signal_v4(
                vol_ratio=volume_ratio,
                f_ratio=net_subscription_ratio,
                p20_ratio=net_sub20_ratio,
                persistence=persistence,
                breadth=breadth_flow or 0.0,
                weighted_pct=weighted_pct,
                outflow_persistence=outflow_persistence,
                outflow_breadth=breadth_outflow or 0.0,
                amplitude_pct=avg_amplitude_pct,
                active_ratio=active_ratio,
            )
        state = str(sig.get("state") or "neutral")
        score_txt = (
            f"放量 {volume_ratio:.2f}×" if volume_ratio is not None else "放量 —"
        ) + f"，当日份额净申购 {net_subscription_yi:+.1f} 亿"
        if net_subscription_ratio is not None:
            score_txt += f"（占成交额 {net_subscription_ratio * 100:+.1f}%）"
        if net_sub20_ratio is not None:
            score_txt += f"，20日 {net_sub20_ratio * 100:+.1f}%"
        if state.startswith("exit"):
            score_txt += f"，近5日 {outflow_persistence}/5 天净赎回"
        else:
            score_txt += f"，近5日 {persistence}/5 天净申购"
        if state == "turnover" and avg_amplitude_pct is not None:
            score_txt += f"，加权振幅 {avg_amplitude_pct:.2f}%"
        if weighted_pct is not None:
            score_txt += f"，加权涨跌 {weighted_pct:+.2f}%"
        sig["desc"] = f"{sig['desc']}（{score_txt}）"
    else:
        sig = {
            "score": None, "verdict": "数据不足", "tone": "idle", "state": "neutral",
            "desc": f"核心池仅 {len(valid_flow)}/{core_total} 只同时具备份额与净值，暂不评分。",
            "components": {}, "base": None, "bonus": 0.0, "caps": [],
            "rule_version": rule_version_used,
        }

    # 6) 双榜（核心池；资金流向用主口径份额净申购）
    rank_volume = [
        {"symbol": it["symbol"], "name": it["name"],
         "value": round(it["volume_ratio"], 2)}
        for it in sorted(
            [it for it in core_items if it["volume_ratio"] is not None],
            key=lambda x: x["volume_ratio"], reverse=True)[:10]
    ]
    rank_flow = [
        {"symbol": it["symbol"], "name": it["name"],
         "value": round(it["net_subscription_yi"], 2)}
        for it in sorted(
            [it for it in core_items if it["net_subscription_yi"] is not None],
            key=lambda x: abs(x["net_subscription_yi"]), reverse=True)[:10]
    ]

    # 7) 备注（交易所时滞 / 净值回退 / 主动净买入缺失）
    notes: list[str] = []
    share_latest = [it["latest_share_date"] for it in items if it.get("latest_share_date")]
    max_share_date = max(share_latest) if share_latest else ""
    if max_share_date and max_share_date > target_date:
        notes.append(
            f"部分交易所份额尚未更新到 {max_share_date}；为保持口径一致，概览使用共同可得日 {target_date}。")
    if is_history:
        notes.append(
            f"历史回看：仅使用截至 {target_date} 的数据计算（不使用未来数据）；"
            "主动净买入仅最新交易日可得，历史日显示 —。")
        if core_total < core_pool_total:
            notes.append(
                f"历史回看：当日核心池已上市 {core_total}/{core_pool_total} 只，"
                "覆盖与评分按当时已上市成分计算。")
        if requested and requested != target_date:
            notes.append(
                f"所选日期 {requested} 无足够数据，已向前回退到最近有数据日 {target_date}。")
    fallback_n = sum(1 for it in core_items if it["nav_source"] == "close_fallback")
    if fallback_n:
        notes.append(f"{fallback_n} 只核心成分缺净值，已用收盘价计算净申购并标注 close_fallback。")
    if active_net_buy_yi is None:
        notes.append("主动净买入（外盘−内盘）仅最新交易日可得，本日无匹配快照，显示 —。")
    if missing:
        notes.append(f"{len(missing)} 只成分在目标日存在缺失字段（不补 0）。")

    return {
        "ok": bool(signal_ok),
        "reason": "" if signal_ok else "数据不足",
        "target_date": target_date,
        "requested_date": requested,
        "is_history": is_history,
        "signal": sig,
        "summary": {
            "total_amount_yi": total_amount_yi,
            "avg20_amount_yi": avg20_amount_yi,
            "volume_ratio": volume_ratio,
            "active_net_buy_yi": active_net_buy_yi,
            "weighted_pct": weighted_pct,
            "net_subscription_yi": net_subscription_yi,
            "net_subscription_ratio": net_subscription_ratio,
            "net_subscription_20d_yi": net_sub20_yi,
            "net_subscription_20d_ratio": net_sub20_ratio,
            "persistence": persistence,
            "outflow_persistence": outflow_persistence,
            "breadth_flow": breadth_flow,
            "breadth_outflow": breadth_outflow,
            "avg_amplitude_pct": avg_amplitude_pct,
            "active_ratio": active_ratio,
            "core_valid": len(valid_flow),
            "core_total": core_total,
            "core_listed": core_total,
            "core_pool_total": core_pool_total,
            "coverage": coverage,
            "max_share_date": max_share_date,
            "active_net_buy_count": len(active_vals),
        },
        "rank_volume": rank_volume,
        "rank_flow": rank_flow,
        "items": items,
        "missing": missing,
        "notes": notes,
        "rule_version": rule_version_used,
    }
