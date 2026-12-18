"""指数估值历史/快照 · 异常值清洗（★2.52 / INDEX-VALUATION S3 收尾）。

【背景（2026-12-18 实测）】参考站历史接口个别日期会上游数据错误：
  · HSTECH.HI 2023-05-02/03 的 ROE = -287920.19% / -293146.46%（÷100 后 -2879 / -2931），
    同两天 PB/股息率整行缺失；其余 4 只指数也有同类负千倍 ROE；PB/股息率还有 0.0 占位、
  9999999.9999 哨兵值。这些值一旦落盘会污染 ROE 分位并把图表纵轴拉爆、整条曲线不可读。
【处理策略（不造数、不猜）】
  1. **入口拒收 + 读取兜底**：统一走本模块 `sanitize_metric_value` / `sanitize_history_frame`，
     超出指数级合理域的哨兵/异常值置为 NaN（保留该行日期/收盘价；曲线断开而不是篡改数值）。
  2. **不插值/不填充/不截断**：异常值不是真实观测，不伪造邻值；缺就是缺，UI 显示「—」/断线。
  3. **占位 0 清理**：PB ≤ 0 视为无效；若 PE/PB/ROE 全为空且股息率=0，则股息率也是整行占位 0
     （如未发布指数/不适用指数），一并置空；正常「无分红 = 0.0」只在其他指标有效时保留。
  4. **边界宽松**：允许真实负值（亏损指数 PE/ROE 可为负）——只拦截极端数量级：
     · ROE（小数）：[-1.0, 2.0] 即 -100%~200%（超过视为上游除零/哨兵）
     · PE：[-1000, 1000] 且不为 0（指数级 PE 超过千倍/负千倍无估值意义）
     · PB：(0, 1000]（PB≤0 不可能）
     · 股息率：[0, 100]%（超过 100% 不可能）
  规则集中在此，后续如需校准只改一处。
"""
from __future__ import annotations

import math

import pandas as pd

from core.index_valuation import as_float

__all__ = [
    "METRIC_VALID_BOUNDS", "sanitize_metric_value", "sanitize_history_frame",
    "metric_value_is_valid",
]

# 指数级合理区间（含端点语义见说明：pb 下界开区间，pe 额外禁止 0）
METRIC_VALID_BOUNDS = {
    "pe": (-1000.0, 1000.0),
    "pb": (0.0, 1000.0),
    "xilv": (0.0, 100.0),
    "roe": (-1.0, 2.0),
}


def metric_value_is_valid(metric: str, value) -> bool:
    key = str(metric or "").strip().lower()
    v = as_float(value)
    if v is None or not math.isfinite(v):
        return False
    if key not in METRIC_VALID_BOUNDS:
        return True
    lo, hi = METRIC_VALID_BOUNDS[key]
    if key == "pb":
        return lo < v <= hi
    if key == "pe":
        return v != 0 and lo <= v <= hi
    return lo <= v <= hi


def sanitize_metric_value(metric: str, value):
    """异常值 → None；合法值原样返回 float（不截断、不取绝对值、不补 0）。"""
    v = as_float(value)
    if v is None:
        return None
    if not metric_value_is_valid(metric, v):
        return None
    return float(v)


def sanitize_history_frame(history, *, return_report: bool = False):
    """清洗历史表里的 PE/PB/股息率/ROE 极端异常值；返回清洗后的 DataFrame。

    · 行数与日期/收盘价保留（保障价格/业绩/阶段涨幅仍可用）；
    · 仅把无效指标置为 NaN（缺就是缺，不插值）；
    · `return_report=True` 返回 `(df, report)`，report 含计数与样例（用于日志/修缓存脚本）。
    """
    report = {
        "dropped": {"pe": 0, "pb": 0, "xilv": 0, "roe": 0},
        "placeholder_xilv": 0,
        "total": 0,
        "samples": [],
    }
    if history is None or not isinstance(history, pd.DataFrame):
        out = history.copy() if isinstance(history, pd.DataFrame) else pd.DataFrame()
        return (out, report) if return_report else out
    out = history.copy()
    metric_cols = [m for m in ("pe", "pb", "xilv", "roe") if m in out.columns]
    has_date = "date" in out.columns
    for metric in metric_cols:
        if not pd.api.types.is_numeric_dtype(out[metric]):
            out[metric] = pd.to_numeric(out[metric], errors="coerce")
        old = pd.to_numeric(out[metric], errors="coerce")
        cleaned = []
        dropped_rows = []
        for idx, raw in old.items():
            if pd.isna(raw):
                cleaned.append(None)
                continue
            v = float(raw)
            if metric_value_is_valid(metric, v):
                cleaned.append(v)
            else:
                cleaned.append(None)
                report["dropped"][metric] += 1
                report["total"] += 1
                if len(dropped_rows) < 8:
                    day = str(out.at[idx, "date"])[:10] if has_date else ""
                    dropped_rows.append({"date": day, "metric": metric,
                                         "raw": v, "reason": "out_of_domain"})
        out[metric] = pd.Series(cleaned, index=out.index, dtype="float64")
        if dropped_rows:
            report["samples"].extend(dropped_rows)
    # 整行占位 0：PE/PB/ROE 都为空且股息率=0 ⇒ 股息率也是占位 0（不是“无分红”）
    if all(c in out.columns for c in ("pe", "pb", "roe", "xilv")):
        mask = (out["xilv"] == 0) & out["pe"].isna() & out["pb"].isna() & out["roe"].isna()
        n = int(mask.sum())
        if n:
            out.loc[mask, "xilv"] = None
            report["placeholder_xilv"] += n
            report["total"] += n
            if len(report["samples"]) < 20:
                for idx in out.index[mask][: max(0, 8 - len(report["samples"]))]:
                    report["samples"].append({
                        "date": str(out.at[idx, "date"])[:10] if has_date else "",
                        "metric": "xilv", "raw": 0.0,
                        "reason": "placeholder_zero_row",
                    })
    if has_date and any(c in out.columns for c in ("pe", "pb", "xilv", "roe")):
        # 若该行指标全空但收盘价有效，仍保留（行情/业绩/阶段涨幅要用）
        pass
    return (out, report) if return_report else out
