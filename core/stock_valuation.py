"""本地个股估值自算纯计算（★2.47 / INDEX-VALUATION 阶段 B）。

【边界】不依赖 Qt / 网络 / 磁盘；只做公式与口径判定。
【已确认口径（2026-12-18 用户拍板）】
  · PE(TTM) = 不复权收盘价 ÷ EPS_TTM；
    EPS_TTM：报告期为年报（12-31）直接取当年报 EPS；其余报告期 =
    上年年报 EPS + 本期累计 EPS − 去年同期累计 EPS（任一缺失 ⇒ 不计算，绝不猜）。
  · PB(LF) = 不复权收盘价 ÷ 最新已知报告期每股净资产 `net_assets_ps`。
  · ROE 取最新已知报告期 `roe`（报告期累计口径，输入百分数换算为小数，
    与行模型 `fmt_roe` 的 0.125 ⇒ 12.50% 约定一致，展示时标注报告期）。
  · 亏损（EPS_TTM ≤ 0）与净资产为负/缺失 ⇒ 对应 PE/PB 记 None（「—」），
    组合聚合时剔除并重新归一权重；不填 0、不拿负值冒充可比估值。
  · 股息率（近 12 月）= 过去 12 个月内除权除息日（ex_date）的每股现金分红合计 ÷ 不复权收盘 ×100；
    分红底稿缺失 ⇒ None（「—」）；底稿确认无分红 ⇒ 0.0；不用外部快照冒充。
  · 历史时点口径：只使用 `report_date <= 日期` 且（有公告日时）`announce_date <= 日期`
    的财报，避免“当时还不知道的未来财报”污染历史。
"""
from __future__ import annotations

import math
from datetime import date

import pandas as pd

from core.index_valuation import as_float

__all__ = [
    "SELF_CALC_SOURCE", "SELF_CALC_LABEL", "SELF_CALC_NOTE",
    "STOCK_MATCH_TOLERANCE", "STOCK_MISMATCH_TOLERANCE",
    "MIN_SELF_HISTORY_POINTS", "report_date_str", "select_asof_report",
    "ttm_eps", "trailing_12m_dividend_ps", "calc_stock_valuation",
    "aggregate_portfolio_valuation", "compare_to_reference", "summarize_audit",
]

SELF_CALC_SOURCE = "self_calc"
SELF_CALC_LABEL = "自算"
SELF_CALC_NOTE = ("本地自算：PE(TTM)=不复权收盘÷EPS_TTM（上年报+本期累计−去年同期）；"
                  "PB=不复权收盘÷最新报告期每股净资产；ROE=最新报告期ROE；"
                  "股息率=近12月每股现金分红÷不复权收盘（需本地分红底稿）；"
                  "亏损/净资产为负显示「—」")
# 初始对账门槛（待 P0 试点校准；写入审计报告，不静默放宽）
STOCK_MATCH_TOLERANCE = 0.05      # 相对误差 ≤5% ⇒ 视为一致
STOCK_MISMATCH_TOLERANCE = 0.15   # 相对误差 ≥15% ⇒ 视为偏差
MIN_SELF_HISTORY_POINTS = 20      # 自算分位至少积累 20 个交易日才展示


def report_date_str(value) -> str:
    """报告期/公告日统一成 YYYY-MM-DD；非法/缺失 ⇒ 空串。"""
    if value is None:
        return ""
    try:
        ts = pd.Timestamp(value)
    except Exception:  # noqa: BLE001
        return ""
    if pd.isna(ts):
        return ""
    return ts.strftime("%Y-%m-%d")


def _report_rows(reports) -> list[dict]:
    if reports is None:
        return []
    if isinstance(reports, pd.DataFrame):
        raw = reports.to_dict("records")
    elif isinstance(reports, (list, tuple)):
        raw = [dict(x) for x in reports if isinstance(x, dict)]
    else:
        return []
    out = []
    for r in raw:
        rd = report_date_str(r.get("report_date"))
        if not rd:
            continue
        rec = dict(r)
        rec["report_date"] = rd
        rec["announce_date"] = report_date_str(r.get("announce_date"))
        out.append(rec)
    out.sort(key=lambda x: x["report_date"])
    return out


def _known_asof(rec: dict, as_of: str) -> bool:
    if not as_of:
        return True
    rd = rec.get("report_date") or ""
    if rd and rd > as_of:
        return False
    ad = rec.get("announce_date") or ""
    if ad and ad > as_of:
        return False
    return True


def select_asof_report(reports, as_of_date=None) -> dict | None:
    """按历史时点选最新已知报告期（只用当时已披露的财报）。"""
    as_of = report_date_str(as_of_date)
    rows = [r for r in _report_rows(reports) if _known_asof(r, as_of)]
    if not rows:
        return None
    return max(rows, key=lambda r: r["report_date"])


def ttm_eps(reports, target_report_date) -> float | None:
    """按已确认公式算 TTM EPS；缺任何一期则不计算（返回 None）。"""
    target = report_date_str(target_report_date)
    if len(target) != 10:
        return None
    rows = _report_rows(reports)
    eps_map: dict[str, float] = {}
    for r in rows:
        val = as_float(r.get("eps"))
        if val is not None:
            eps_map[r["report_date"]] = val
    if target not in eps_map:
        return None
    if target.endswith("-12-31"):
        return eps_map[target]
    year = int(target[:4])
    mmdd = target[5:]
    annual_key = f"{year - 1}-12-31"
    same_prev_key = f"{year - 1}-{mmdd}"
    if annual_key not in eps_map or same_prev_key not in eps_map:
        return None
    return eps_map[annual_key] + eps_map[target] - eps_map[same_prev_key]


def trailing_12m_dividend_ps(events, as_of_date=None) -> float | None:
    """近 12 个月每股现金分红合计（按除权除息日 ex_date 落窗，含端点）。

    输入事件可为 DataFrame/list[dict]（列/键 `ex_date`、`cash_div`）。
    · as_of_date 缺失 ⇒ 用事件最新 ex_date 作为基准日；
    · 非法日期事件跳过；空事件 ⇒ 0.0（调用方需区分“底稿确认无分红”与“底稿缺失”）；
    · 同一天重复事件按最后一条去重（源数据应按 ex_date 唯一）；非现金分红不计入。
    """
    if events is None:
        return 0.0
    if isinstance(events, pd.DataFrame):
        raw = events.to_dict("records")
    elif isinstance(events, (list, tuple)):
        raw = [dict(x) for x in events if isinstance(x, dict)]
    else:
        return 0.0
    by_date: dict[str, float] = {}
    for rec in raw:
        day = report_date_str(rec.get("ex_date") or rec.get("date"))
        if len(day) != 10:
            continue
        cash = as_float(rec.get("cash_div"))
        if cash is None or cash < 0:
            continue
        by_date[day] = float(cash)
    if not by_date:
        return 0.0
    as_of = report_date_str(as_of_date)
    if len(as_of) != 10:
        as_of = max(by_date)
    try:
        end_ts = pd.Timestamp(as_of)
        start_ts = end_ts - pd.DateOffset(years=1)
    except Exception:  # noqa: BLE001
        return None
    total = 0.0
    for day, cash in by_date.items():
        try:
            ts = pd.Timestamp(day)
        except Exception:  # noqa: BLE001
            continue
        if start_ts < ts <= end_ts:
            total += cash
    return float(total)


def calc_stock_valuation(price, reports, as_of_date=None, *,
                         loss_as_na: bool = True,
                         dividend_12m_ps=None) -> dict:
    """算单只股票某日自算估值；缺失/亏损/负净资产一律 None 并给出原因。"""
    as_of = report_date_str(as_of_date)
    px = as_float(price)
    reasons: list[str] = []
    report = select_asof_report(reports, as_of or None)
    out = {
        "date": as_of, "price": px, "pe": None, "pb": None, "roe": None,
        "xilv": None, "eps_ttm": None, "net_assets_ps": None,
        "report_date": "", "announce_date": "",
        "source": SELF_CALC_SOURCE, "reason": "",
    }
    if px is None or px <= 0:
        reasons.append("缺少有效不复权收盘价")
    if report is None:
        reasons.append("缺少可用财报")
        out["reason"] = "；".join(reasons)
        return out
    rd = report["report_date"]
    ad = report.get("announce_date") or ""
    out["report_date"] = rd
    out["announce_date"] = ad
    eps = ttm_eps(reports, rd)
    bps = as_float(report.get("net_assets_ps"))
    roe_pct = as_float(report.get("roe"))
    roe = (roe_pct / 100.0) if roe_pct is not None else None
    out["eps_ttm"] = eps
    out["net_assets_ps"] = bps
    out["roe"] = roe
    if px is not None and px > 0:
        if eps is None:
            reasons.append("缺少上年同期/年报 EPS，无法计算 TTM")
        elif eps <= 0:
            if not loss_as_na:
                out["pe"] = px / eps
            reasons.append("亏损（EPS_TTM ≤ 0），PE 不适用")
        else:
            out["pe"] = px / eps
        if bps is None or bps <= 0:
            reasons.append("每股净资产缺失或为负，PB 不适用")
        else:
            out["pb"] = px / bps
        div_ps = as_float(dividend_12m_ps)
        if div_ps is not None and div_ps >= 0:
            out["xilv"] = div_ps / px * 100.0
    out["reason"] = "；".join(reasons)
    return out


def aggregate_portfolio_valuation(components: list[dict], *,
                                  weights_key: str = "weight") -> dict:
    """组合自算估值聚合：PE/PB 加权调和平均，ROE/股息率加权算术平均。

    · 亏损/净资产为负/缺失的成员在对应指标里剔除，并用剩余有效权重重新归一；
    · 现金/无估值成员不参与任何估值指标；全组无有效成员 ⇒ 对应指标 None；
    · 返回带各指标有效权重与成员数，供 UI/审计标注「自算/组合」。
    """
    comps = []
    for c in components or []:
        if not isinstance(c, dict):
            continue
        w = as_float(c.get(weights_key))
        if w is None or w <= 0:
            continue
        comps.append((w, c))

    def harmonic(key: str) -> tuple[float | None, int, float]:
        pairs = []
        for w, c in comps:
            v = as_float(c.get(key))
            if v is not None and v > 0:
                pairs.append((w, v))
        if not pairs:
            return None, 0, 0.0
        total_w = sum(w for w, _ in pairs)
        if total_w <= 0:
            return None, 0, 0.0
        inv = sum(w / v for w, v in pairs) / total_w
        return (1.0 / inv if inv > 0 else None), len(pairs), total_w

    def arithmetic(key: str, *, non_negative: bool = False) -> tuple[float | None, int, float]:
        pairs = []
        for w, c in comps:
            v = as_float(c.get(key))
            if v is None:
                continue
            if non_negative and v < 0:
                continue
            pairs.append((w, v))
        if not pairs:
            return None, 0, 0.0
        total_w = sum(w for w, _ in pairs)
        if total_w <= 0:
            return None, 0, 0.0
        return sum(w * v for w, v in pairs) / total_w, len(pairs), total_w

    pe, n_pe, w_pe = harmonic("pe")
    pb, n_pb, w_pb = harmonic("pb")
    roe, n_roe, w_roe = arithmetic("roe")
    xilv, n_xilv, w_xilv = arithmetic("xilv", non_negative=True)
    return {
        "pe": pe, "pb": pb, "roe": roe, "xilv": xilv,
        "components": len(comps),
        "pe_count": n_pe, "pb_count": n_pb,
        "roe_count": n_roe, "xilv_count": n_xilv,
        "pe_weight": w_pe, "pb_weight": w_pb,
        "roe_weight": w_roe, "xilv_weight": w_xilv,
        "source": SELF_CALC_SOURCE,
    }


def _rel_err(calc, ref) -> float | None:
    a, b = as_float(calc), as_float(ref)
    if a is None or b is None or a <= 0 or b <= 0 or abs(b) < 1e-12:
        return None
    err = abs(a - b) / abs(b)
    return err if math.isfinite(err) else None


def compare_to_reference(calc: dict | None, ref: dict | None, *,
                         pe_comparable: bool = True) -> dict:
    """单只股票自算 vs 外部基准（同一日期）；返回误差与 validation_status。

    `pe_comparable=False` 用于外部基准 PE 口径不同（如东财 `valuation` 快照是动态 PE，
    不是 TTM）：PE 误差照实输出供参考，但不参与 validated/mismatch 判定；
    已确认口径的 PB 仍参与判定。
    """
    calc = calc or {}
    ref = ref or {}
    pe_rel = _rel_err(calc.get("pe"), ref.get("pe"))
    pb_rel = _rel_err(calc.get("pb"), ref.get("pb"))
    judge = [pb_rel] if pb_rel is not None else []
    if pe_comparable and pe_rel is not None:
        judge.append(pe_rel)
    status = "pending"
    if judge:
        max_err = max(judge)
        if max_err <= STOCK_MATCH_TOLERANCE:
            status = "validated"
        elif max_err >= STOCK_MISMATCH_TOLERANCE:
            status = "mismatch"
    return {
        "status": status, "pe_rel": pe_rel, "pb_rel": pb_rel,
        "max_rel": max(judge) if judge else None,
        "pe_comparable": bool(pe_comparable),
        "calc_pe": as_float(calc.get("pe")), "calc_pb": as_float(calc.get("pb")),
        "ref_pe": as_float(ref.get("pe")), "ref_pb": as_float(ref.get("pb")),
        "calc_roe": as_float(calc.get("roe")),
        "calc_report_date": str(calc.get("report_date") or ""),
        "reason": str(calc.get("reason") or ""),
    }


def summarize_audit(records: list[dict]) -> dict:
    """对账汇总：中位/P90 相对误差、缺失率、各状态计数与总体状态。"""
    items = [dict(r) for r in (records or []) if isinstance(r, dict)]
    pe_errs, pb_errs, judge_errs = [], [], []
    counts = {"validated": 0, "pending": 0, "mismatch": 0}
    for r in items:
        st = str(r.get("status") or "pending")
        counts[st if st in counts else "pending"] += 1
        e = as_float(r.get("pe_rel"))
        if e is not None:
            pe_errs.append(e)
            if bool(r.get("pe_comparable", True)):
                judge_errs.append(e)
        e = as_float(r.get("pb_rel"))
        if e is not None:
            pb_errs.append(e)
            judge_errs.append(e)

    def _stats(vals: list[float]) -> dict:
        if not vals:
            return {"count": 0, "median": None, "p90": None}
        s = sorted(vals)
        n = len(s)
        med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0
        p90 = s[min(n - 1, int(round((n - 1) * 0.9)))]
        return {"count": n, "median": med, "p90": p90}

    total = len(items)
    all_med = _stats(judge_errs)["median"]
    overall = "pending"
    if total > 0 and all_med is not None:
        if counts["mismatch"] > 0 or all_med > STOCK_MISMATCH_TOLERANCE:
            overall = "mismatch"
        elif all_med <= STOCK_MATCH_TOLERANCE and counts["validated"] == total:
            overall = "validated"
    return {
        "total": total,
        "counts": counts,
        "pe": _stats(pe_errs),
        "pb": _stats(pb_errs),
        "all_median": all_med,
        "pe_judged_count": sum(1 for r in items
                               if bool(r.get("pe_comparable", True))),
        "pe_comparable_all": all(bool(r.get("pe_comparable", True)) for r in items),
        "ref_missing_pe": sum(1 for r in items if as_float(r.get("ref_pe")) is None),
        "ref_missing_pb": sum(1 for r in items if as_float(r.get("ref_pb")) is None),
        "overall_status": overall,
        "thresholds": {
            "match_tolerance": STOCK_MATCH_TOLERANCE,
            "mismatch_tolerance": STOCK_MISMATCH_TOLERANCE,
        },
    }
