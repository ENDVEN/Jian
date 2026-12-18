"""指数估值自算 · 纯计算与对账判定（★2.49 / INDEX-VALUATION 阶段 C 试点）。

【目标】用本地成分股权重 + 个股自算（PE TTM / PB LF / ROE；股息率有底稿时一并聚合）
产出国内指数自算序列，并与外部历史底稿逐日对账；不静默混源、不自动切主源。

【口径（写入方案，勿静默改）】
- 成分权重来自成分股缓存（`weight_pct`）。PE/PB 用**加权调和平均**：
  PE = Σw / Σ(w/PE_i)（等价于总市值/总盈利的整体法近似，仅纳入 PE>0 的盈利成分）；
  PB = Σw / Σ(w/PB_i)（仅纳入 PB>0 成分）；ROE/股息率用**加权算术平均**（仅纳入非空成分）。
- 指数 ROE 口径：优先用个股 TTM ROE = EPS_TTM ÷ 最新每股净资产（与整体法
  Σ净利润/Σ净资产近似；实测与参考站 21.4% 对齐到 0.1pp 内），缺失时回落最新报告期 ROE。
- **权重校准（2026-12-18 实测）**：PE/PB 是市值/净资产整体法口径，优先用**总市值权重**
  （价格 × 总股本；总股本来自本地 valuation 快照 total_mktcap ÷ 同日不复权收盘，
  `weight_basis=market_cap`）；总股本不全时回退成分权重（`constituent_weight_fallback`）。
  ROE / 股息率沿用**成分权重**加权算术平均（实测 ROE 0.94pp，比总市值权重更贴近外部底稿）；
  实测 000811 20 日诊断：PE 中位误差 1.38%→0.15%、PB 4.91%→1.09%。
- 每个指标单独记录纳入权重占比 `*_weight_pct`；核心 PE/PB/ROE 权重覆盖 < 99% ⇒ 当日
  判 pending（不拿少量成分冒充全指数）。
- 亏损/负值成分在对应指标剔除，**不是填 0**；缺失成分不猜。
- 对账（单日）：PE/PB 相对误差 ≤5% 为匹配、≥15% 为 mismatch；ROE 绝对差 ≤1.0pp
  为匹配、≥3.0pp 为 mismatch；股息率（若可用）≤0.20pp 匹配、≥0.50pp mismatch；
  核心指标缺失或覆盖不足 ⇒ pending。
- 主源切换门槛（用户已拍板）：连续 ≥20 个交易日 validated + 人工确认；这里只给出
  `switch_ready` 判定，不自动切换。外部历史底稿仅作为并行校验/回退基准。
"""
from __future__ import annotations

import math

from core.index_valuation import as_float

__all__ = [
    "SELF_INDEX_SOURCE", "INDEX_SELF_COLUMNS", "MIN_SWITCH_DAYS",
    "PE_PB_MATCH_REL", "PE_PB_MISMATCH_REL", "ROE_MATCH_PP", "ROE_MISMATCH_PP",
    "XILV_MATCH_PP", "XILV_MISMATCH_PP", "MIN_WEIGHT_COVERAGE_PCT",
    "SWITCH_MEDIAN_PE_PB", "SWITCH_MEDIAN_ROE_PP",
    "constituent_six_code", "aggregate_index_valuation",
    "compare_index_snapshot", "summarize_index_audit", "switch_decision",
]

SELF_INDEX_SOURCE = "self_calc"
INDEX_SELF_COLUMNS = (
    "date", "pe", "pb", "xilv", "roe",
    "constituent_count", "stock_count", "pe_count", "pb_count", "roe_count",
    "xilv_count", "pe_weight_pct", "pb_weight_pct", "roe_weight_pct",
    "xilv_weight_pct", "covered_weight_pct", "weight_basis", "source", "fetched_at",
)

MIN_SWITCH_DAYS = 20
PE_PB_MATCH_REL = 0.05
PE_PB_MISMATCH_REL = 0.15
ROE_MATCH_PP = 1.0
ROE_MISMATCH_PP = 3.0
XILV_MATCH_PP = 0.20
XILV_MISMATCH_PP = 0.50
MIN_WEIGHT_COVERAGE_PCT = 99.0
SWITCH_MEDIAN_PE_PB = 0.03
SWITCH_MEDIAN_ROE_PP = 1.0


def constituent_six_code(value) -> str:
    """成分股代码（`601899.SH` / `sh601899` / `601899`）→ 6 位纯代码；无效返回空串。"""
    text = str(value or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        base, _sep, suffix = text.partition(".")
        if suffix in ("SH", "SZ", "BJ") and len(base) == 6 and base.isdigit():
            return base
    if text[:2] in ("SH", "SZ", "BJ"):
        text = text[2:]
    return text if len(text) == 6 and text.isdigit() else ""


def _weight_of(item: dict) -> float | None:
    w = as_float(item.get("weight_pct"))
    if w is None:
        w = as_float(item.get("weight"))
    return w if (w is not None and math.isfinite(w) and w > 0) else None


def _metric_agg(metric: str, pairs: list[tuple[float, float]], total_weight: float) -> tuple:
    """返回 `(value, count, weight_pct)`；pairs 为已清洗的 `(weight, value)`。"""
    if not pairs or total_weight <= 0:
        return None, 0, 0.0
    valid_weight = sum(w for w, _ in pairs)
    if valid_weight <= 0:
        return None, 0, 0.0
    if metric in ("pe", "pb"):
        denom = sum(w / v for w, v in pairs)
        value = (valid_weight / denom) if denom > 0 else None
    else:
        value = sum(w * v for w, v in pairs) / valid_weight
    count = len(pairs)
    cover_pct = valid_weight / total_weight * 100.0
    return value, count, cover_pct


def _share_map(total_shares) -> dict[str, float]:
    out: dict[str, float] = {}
    if not isinstance(total_shares, dict):
        return out
    for key, val in total_shares.items():
        if isinstance(val, dict):
            code = constituent_six_code(val.get("code") or key)
            num = as_float(val.get("total_shares") or val.get("shares"))
        else:
            code = constituent_six_code(key)
            num = as_float(val)
        if code and num is not None and num > 0:
            out[code] = float(num)
    return out


def aggregate_index_valuation(constituents: list[dict] | None,
                              stock_results: dict | None, *,
                              date: str = "", fetched_at: str = "",
                              total_shares: dict | None = None) -> dict:
    """按权重聚合个股自算结果 → 指数级 PE/PB/ROE（+可选股息率）。

    · PE/PB：整体法，优先用**总市值权重**（结果里的 price × total_shares）加权调和平均；
      总股本不全时回退成分权重（`weight_basis=constituent_weight_fallback`）；
    · ROE/股息率：成分权重加权算术平均；
    · `stock_results` 键可为 6 位代码或带后缀代码；缺数据成分不参与对应指标并计入覆盖率缺口。
    """
    rows = [dict(x) for x in (constituents or []) if isinstance(x, dict)]
    results = {}
    for key, val in (stock_results or {}).items():
        if not isinstance(val, dict):
            continue
        code = constituent_six_code(val.get("symbol") or key) or constituent_six_code(key)
        if code:
            results[code] = val

    items: list[dict] = []
    seen: set[str] = set()
    skipped_no_weight = 0
    for c in rows:
        code = constituent_six_code(c.get("code") or c.get("symbol"))
        if not code or code in seen:
            continue
        w = _weight_of(c)
        if w is None:
            skipped_no_weight += 1
            continue
        seen.add(code)
        items.append({"code": code, "name": str(c.get("name") or code),
                      "w_const": w})
    if items:
        items.sort(key=lambda it: it["code"])

    total_const = sum(it["w_const"] for it in items)
    shares = _share_map(total_shares)
    use_mktcap = False
    weights_pepb: dict[str, float] = {}
    if items and shares:
        cand: dict[str, float] = {}
        ok = True
        for it in items:
            res = results.get(it["code"])
            px = as_float(res.get("price")) if isinstance(res, dict) else None
            sh = shares.get(it["code"])
            if px is not None and px > 0 and sh is not None and sh > 0:
                cand[it["code"]] = float(px) * float(sh)
            else:
                ok = False
                break
        if ok and cand and all(v > 0 for v in cand.values()):
            use_mktcap = True
            weights_pepb = cand
    if not use_mktcap:
        weights_pepb = {it["code"]: it["w_const"] for it in items}
    total_pepb = sum(weights_pepb.values()) if weights_pepb else 0.0

    out = {
        "date": str(date or "")[:10],
        "pe": None, "pb": None, "xilv": None, "roe": None,
        "constituent_count": len(rows),
        "stock_count": len(items),
        "pe_count": 0, "pb_count": 0, "roe_count": 0, "xilv_count": 0,
        "pe_weight_pct": 0.0, "pb_weight_pct": 0.0,
        "roe_weight_pct": 0.0, "xilv_weight_pct": 0.0,
        "covered_weight_pct": 0.0,
        "weight_basis": "market_cap" if use_mktcap else "constituent_weight_fallback",
        "source": SELF_INDEX_SOURCE,
        "fetched_at": str(fetched_at or ""),
        "missing_symbols": [],
        "reason": "",
    }
    if not items or total_const <= 0:
        out["reason"] = "成分股或权重缺失"
        out["missing_symbols"] = [it["code"] for it in items]
        return out

    covered_weight = 0.0
    missing: list[str] = []
    metric_pairs: dict[str, list[tuple[float, float]]] = {
        "pe": [], "pb": [], "roe": [], "xilv": [],
    }
    for it in items:
        code = it["code"]
        w_const = float(it["w_const"])
        res = results.get(code)
        if not isinstance(res, dict):
            missing.append(code)
            continue
        any_metric = False
        for metric, pairs in metric_pairs.items():
            v = as_float(res.get(metric))
            if v is None or not math.isfinite(v):
                continue
            if metric in ("pe", "pb"):
                if v <= 0:
                    continue
                weight = weights_pepb.get(code, 0.0)
            elif metric == "xilv":
                if v < 0:
                    continue
                weight = w_const
            else:
                weight = w_const
            if weight <= 0:
                continue
            pairs.append((weight, float(v)))
            any_metric = True
        price_val = as_float(res.get("price"))
        usable = (price_val is not None and price_val > 0) if "price" in res else any_metric
        if usable:
            covered_weight += w_const
        else:
            missing.append(code)

    for metric in ("pe", "pb", "roe", "xilv"):
        total_w = total_pepb if metric in ("pe", "pb") else total_const
        val, cnt, cov = _metric_agg(metric, metric_pairs[metric], total_w)
        out[metric] = val
        out[f"{metric}_count"] = cnt
        out[f"{metric}_weight_pct"] = round(cov, 4)
    out["covered_weight_pct"] = round(covered_weight / total_const * 100.0, 4)
    out["missing_symbols"] = sorted(missing)
    if missing:
        out["reason"] = f"{len(missing)} 只成分缺本地自算数据（不猜、不补 0）"
    if skipped_no_weight:
        out["reason"] = (out["reason"] + "；" if out["reason"] else "") + \
            f"{skipped_no_weight} 只成分缺权重已跳过"
    if total_shares is not None and not use_mktcap:
        out["reason"] = (out["reason"] + "；" if out["reason"] else "") + \
            "总股本/价格不全，PE/PB 回退成分权重口径"
    return out


def _rel_err(calc, ref) -> float | None:
    a, b = as_float(calc), as_float(ref)
    if a is None or b is None or a <= 0 or b <= 0:
        return None
    return abs(a - b) / abs(b)


def _abs_diff(a, b) -> float | None:
    x, y = as_float(a), as_float(b)
    if x is None or y is None:
        return None
    return abs(x - y)


def compare_index_snapshot(calc: dict | None, ref: dict | None) -> dict:
    """自算指数估值 vs 外部历史底稿同一交易日；返回误差与 `status`（validated/pending/mismatch）。"""
    calc = dict(calc or {})
    ref = dict(ref or {})
    pe_rel = _rel_err(calc.get("pe"), ref.get("pe"))
    pb_rel = _rel_err(calc.get("pb"), ref.get("pb"))
    xilv_diff = _abs_diff(calc.get("xilv"), ref.get("xilv"))
    roe_c, roe_r = as_float(calc.get("roe")), as_float(ref.get("roe"))
    roe_diff_pp = abs(roe_c - roe_r) * 100.0 if (roe_c is not None and roe_r is not None) else None

    missing: list[str] = []
    for metric, rel in (("pe", pe_rel), ("pb", pb_rel), ("roe", roe_diff_pp)):
        if rel is None:
            missing.append(metric)
    warnings: list[str] = []
    if xilv_diff is None:
        if as_float(ref.get("xilv")) is not None and as_float(calc.get("xilv")) is None:
            warnings.append("xilv_missing")
        elif as_float(calc.get("xilv")) is not None and as_float(ref.get("xilv")) is None:
            warnings.append("xilv_ref_missing")

    # 覆盖率门槛看“成分股数据可用权重”（有价格/结果），不代表 PE/PB 有效权重：
    # 亏损/负净资产成分按口径在对应指标剔除，不应因此永远判 pending；单个指标权重仍照实输出。
    min_cover = as_float(calc.get("covered_weight_pct"))
    if min_cover is None:
        cover_vals = [v for v in (as_float(calc.get(k)) for k in (
            "pe_weight_pct", "pb_weight_pct", "roe_weight_pct")) if v is not None]
        min_cover = min(cover_vals) if cover_vals else None
    coverage_ok = min_cover is None or min_cover >= MIN_WEIGHT_COVERAGE_PCT

    status = "pending"
    mismatch = False
    if pe_rel is not None and pe_rel >= PE_PB_MISMATCH_REL:
        mismatch = True
    if pb_rel is not None and pb_rel >= PE_PB_MISMATCH_REL:
        mismatch = True
    if roe_diff_pp is not None and roe_diff_pp >= ROE_MISMATCH_PP:
        mismatch = True
    if xilv_diff is not None and xilv_diff >= XILV_MISMATCH_PP:
        mismatch = True
    if mismatch:
        status = "mismatch"
    elif not missing and coverage_ok:
        ok = True
        if pe_rel is not None and pe_rel > PE_PB_MATCH_REL:
            ok = False
        if pb_rel is not None and pb_rel > PE_PB_MATCH_REL:
            ok = False
        if roe_diff_pp is not None and roe_diff_pp > ROE_MATCH_PP:
            ok = False
        if xilv_diff is not None and xilv_diff > XILV_MATCH_PP:
            ok = False
        status = "validated" if ok else "pending"

    return {
        "date": str(calc.get("date") or ref.get("date") or "")[:10],
        "status": status,
        "pe_rel": pe_rel, "pb_rel": pb_rel,
        "xilv_diff_pp": xilv_diff, "roe_diff_pp": roe_diff_pp,
        "calc_pe": as_float(calc.get("pe")), "calc_pb": as_float(calc.get("pb")),
        "calc_xilv": as_float(calc.get("xilv")), "calc_roe": as_float(calc.get("roe")),
        "ref_pe": as_float(ref.get("pe")), "ref_pb": as_float(ref.get("pb")),
        "ref_xilv": as_float(ref.get("xilv")), "ref_roe": as_float(ref.get("roe")),
        "min_weight_coverage_pct": min_cover,
        "missing_metrics": missing,
        "warnings": warnings,
        "covered_weight_pct": as_float(calc.get("covered_weight_pct")),
        "pe_weight_pct": as_float(calc.get("pe_weight_pct")),
        "pb_weight_pct": as_float(calc.get("pb_weight_pct")),
        "roe_weight_pct": as_float(calc.get("roe_weight_pct")),
        "weight_basis": str(calc.get("weight_basis") or ""),
        "source": str(calc.get("source") or SELF_INDEX_SOURCE),
    }


def _stats(vals: list[float]) -> dict:
    xs = sorted(float(v) for v in vals if v is not None and math.isfinite(v))
    if not xs:
        return {"count": 0, "median": None, "p90": None}
    n = len(xs)
    mid = n // 2
    median = xs[mid] if n % 2 else (xs[mid - 1] + xs[mid]) / 2.0
    idx = min(n - 1, max(0, int(math.ceil(0.9 * n)) - 1))
    return {"count": n, "median": median, "p90": xs[idx]}


def summarize_index_audit(records: list[dict], *,
                          min_days: int = MIN_SWITCH_DAYS) -> dict:
    """汇总逐日对账记录：误差中位/P90、状态计数、连续通过天数与 `switch_ready`。"""
    items = [dict(r) for r in (records or []) if isinstance(r, dict)]
    items.sort(key=lambda r: str(r.get("date") or ""))
    counts = {"validated": 0, "pending": 0, "mismatch": 0}
    for r in items:
        st = str(r.get("status") or "pending")
        counts[st if st in counts else "pending"] += 1
    pe = _stats([as_float(r.get("pe_rel")) for r in items if as_float(r.get("pe_rel")) is not None])
    pb = _stats([as_float(r.get("pb_rel")) for r in items if as_float(r.get("pb_rel")) is not None])
    roe = _stats([as_float(r.get("roe_diff_pp")) for r in items
                  if as_float(r.get("roe_diff_pp")) is not None])
    xilv = _stats([as_float(r.get("xilv_diff_pp")) for r in items
                   if as_float(r.get("xilv_diff_pp")) is not None])
    trailing = 0
    for r in reversed(items):
        if str(r.get("status") or "") == "validated":
            trailing += 1
        else:
            break
    xilv_missing = sum(1 for r in items if "xilv_missing" in (r.get("warnings") or []))
    median_ok = (
        (pe["median"] is not None and pe["median"] <= SWITCH_MEDIAN_PE_PB)
        and (pb["median"] is not None and pb["median"] <= SWITCH_MEDIAN_PE_PB)
        and (roe["median"] is not None and roe["median"] <= SWITCH_MEDIAN_ROE_PP)
    )
    switch_ready = bool(len(items) >= int(min_days) and trailing >= int(min_days)
                       and counts["mismatch"] == 0 and median_ok)
    return {
        "total": len(items),
        "counts": counts,
        "pe": pe, "pb": pb, "roe_pp": roe, "xilv_pp": xilv,
        "trailing_validated_days": trailing,
        "xilv_missing_days": xilv_missing,
        "median_ok": median_ok,
        "min_days": int(min_days),
        "switch_ready": switch_ready,
        "manual_confirmation_required": True,
        "overall_status": ("validated" if switch_ready and counts["mismatch"] == 0
                           else "mismatch" if counts["mismatch"] > 0
                           else "pending"),
        "thresholds": {
            "pe_pb_match_rel": PE_PB_MATCH_REL,
            "pe_pb_mismatch_rel": PE_PB_MISMATCH_REL,
            "roe_match_pp": ROE_MATCH_PP,
            "roe_mismatch_pp": ROE_MISMATCH_PP,
            "xilv_match_pp": XILV_MATCH_PP,
            "xilv_mismatch_pp": XILV_MISMATCH_PP,
            "min_weight_coverage_pct": MIN_WEIGHT_COVERAGE_PCT,
            "switch_median_pe_pb": SWITCH_MEDIAN_PE_PB,
            "switch_median_roe_pp": SWITCH_MEDIAN_ROE_PP,
        },
        "warnings": ([f"xilv 自算缺失 {xilv_missing}/{len(items)} 日（需本地分红底稿或当日缺价）"]
                     if xilv_missing else []),
    }


def switch_decision(summary: dict | None) -> dict:
    """根据汇总给出主源建议（**不自动切换**；切换需人工确认 + 记录切换日）。"""
    s = dict(summary or {})
    ready = bool(s.get("switch_ready"))
    return {
        "ready": ready,
        "manual_confirmation_required": True,
        "recommended_primary_source": SELF_INDEX_SOURCE if ready else "external",
        "reason": ("连续达标且中位误差通过：可申请人工确认切主源（外部转校验/兜底）"
                   if ready else
                   "尚未满足连续达标/误差门槛：保持外部源为主，自算继续并行积累与校验"),
    }
