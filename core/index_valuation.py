"""指数估值纯计算（★2.43 / INDEX-VALUATION）。

【边界】不依赖 Qt / 网络 / 磁盘；只接收行 dict（来自注册表 + 快照/自选/组合）
和本地日线 DataFrame，返回可测试的排序/分档/着色/格式化结果。

【口径（用户 2026-12-17 拍板）】
· 窗口默认近 10 年；不足 10 年用全部历史并标 `*`（由数据层给出 insufficient/start_date）。
· 5 档阈值：极低 ≤10%、较低 10–30%、中性 30–70%、较高 70–90%、极高 >90%。
· 估值等级/状态说明统一按「主指标」：荐PB→PB分位，荐股息→股息率分位，否则 PE分位。
· 分位着色动态跟随**当前排序列**：PE/PE分位→PE分位；PB/PB分位→PB分位；
  股息率/股息率分位→股息率分位（方向反向：越高越便宜 ⇒ 越高越绿/越低越红）；
  ROE/今年收益→不清分位着色（None）。
· 共识：越便宜越绿、越贵越红；PE/PB 高分位=贵，股息率/风险溢价高分位=便宜。
· 涨跌色沿用软件现有 token：positive=涨（绿）、negative=跌（红）。
"""
from __future__ import annotations

import math

import pandas as pd

__all__ = [
    "BAND_LABELS", "CATEGORY_DEFAULT_SORT", "color_anchor_for_sort",
    "default_sort_dir", "default_sort_for_category", "expensive_pct",
    "fmt_dividend", "fmt_num", "fmt_pct", "fmt_roe", "fmt_ytd", "filter_rows",
    "is_lazy_kind", "is_not_applicable", "main_metric", "metric_cell_band",
    "metric_expensive_pct", "sort_rows", "sort_value", "valuation_band",
    "compute_ytd_return", "weighted_ytd",
]

# 5 档标准标签（顺序固定）
BAND_LABELS = {
    "extlow": "极低",
    "low": "较低",
    "mid": "中性",
    "high": "较高",
    "exthigh": "极高",
    "na": "估值不适用",
    "portfolio": "自建组合",
    "watch": "自选",
}

_LAZY_KINDS = ("portfolio", "watch")
_RAW_METRIC_KEYS = ("pe", "pb", "xilv", "roe")
_ALL_METRIC_KEYS = ("pe", "pe_pct", "pb", "pb_pct", "xilv", "xilv_pct", "roe", "ytd")

# 各分类的默认排序（用户拍板：指数仍按 PE 分位升序；自选/组合按今年收益降序）
CATEGORY_DEFAULT_SORT = {
    "jx": ("pe_pct", True), "gm": ("pe_pct", True), "hy": ("pe_pct", True),
    "cl": ("pe_pct", True), "zt": ("pe_pct", True), "jw": ("pe_pct", True),
    "zx": ("ytd", False), "zuhe": ("ytd", False),
}


def as_float(v) -> float | None:
    """宽松数值转换；None/空串/NaN/Inf 一律 None（不把坏值当 0）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if not s or s.lower() in ("nan", "none", "null", "--", "—"):
            return None
        try:
            v = float(s)
        except ValueError:
            return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return x


def is_lazy_kind(row: dict | None) -> bool:
    return str((row or {}).get("kind") or "index") in _LAZY_KINDS


def is_self_calc_row(row: dict | None) -> bool:
    row = row or {}
    return str(row.get("valuation_source") or "") == "self_calc"


def is_not_applicable(row: dict | None) -> bool:
    row = row or {}
    if row.get("not_applicable"):
        return True
    return is_lazy_kind(row) and not is_self_calc_row(row)


def main_metric(row: dict | None) -> str:
    """主指标：荐PB→pb、荐股息→xilv、否则 pe（角标照抄参考站归属）。"""
    rec = str((row or {}).get("recommand") or "").strip().lower()
    if rec == "pb":
        return "pb"
    if rec == "xilv":
        return "xilv"
    return "pe"


def _pct_field(metric: str) -> str:
    return {"pe": "pe_pct", "pb": "pb_pct", "xilv": "xilv_pct"}.get(metric, "pe_pct")


def expensive_pct(row: dict | None, metric: str | None = None) -> float | None:
    """按“贵→便宜方向”的等效分位（越高越贵）：PE/PB 原值；股息率 100-pct。"""
    row = row or {}
    if is_not_applicable(row):
        return None
    m = str(metric or main_metric(row)).strip().lower()
    if m not in ("pe", "pb", "xilv"):
        m = "pe"
    pct = as_float(row.get(_pct_field(m)))
    if pct is None:
        return None
    return (100.0 - pct) if m == "xilv" else pct


def metric_expensive_pct(row: dict | None, pct_key: str) -> float | None:
    """单个分位列的“贵→便宜”方向分位；用于动态着色具体百分位列。"""
    row = row or {}
    if is_not_applicable(row):
        return None
    pct = as_float(row.get(pct_key))
    if pct is None:
        return None
    return (100.0 - pct) if str(pct_key) == "xilv_pct" else pct


def band_from_expensive_pct(expensive: float | None) -> str:
    if expensive is None:
        return "na"
    if expensive <= 10.0:
        return "extlow"
    if expensive <= 30.0:
        return "low"
    if expensive <= 70.0:
        return "mid"
    if expensive <= 90.0:
        return "high"
    return "exthigh"


def valuation_band(row: dict | None) -> str:
    """行级估值档位（列表等级标签/行热力/详情头卡共用）。"""
    row = row or {}
    kind = str(row.get("kind") or "index")
    if kind == "portfolio":
        return "portfolio"
    if kind == "watch":
        return "watch"
    if row.get("not_applicable"):
        return "na"
    if is_lazy_kind(row):
        return "na"
    return band_from_expensive_pct(expensive_pct(row))


def color_anchor_for_sort(sort_key: str | None) -> str | None:
    """当前排序列 → 被着色的分位列；ROE/今年收益/指数/未知列 ⇒ None。"""
    key = str(sort_key or "").strip()
    if key in ("pe", "pe_pct"):
        return "pe_pct"
    if key in ("pb", "pb_pct"):
        return "pb_pct"
    if key in ("xilv", "xilv_pct"):
        return "xilv_pct"
    return None


def metric_cell_band(row: dict | None, pct_key: str, anchor: str | None) -> str | None:
    """某个分位单元格是否应着色及颜色档。

    仅当 `pct_key == anchor` 且数值有效时返回 band key；否则 None（普通文字）。
    """
    if not anchor or str(pct_key) != str(anchor):
        return None
    ep = metric_expensive_pct(row, pct_key)
    if ep is None:
        return None
    band = band_from_expensive_pct(ep)
    return band if band != "na" else None


def sort_value(row: dict | None, key: str) -> float | str | None:
    row = row or {}
    key = str(key or "")
    if key == "name":
        return str(row.get("name") or "")
    if key not in _ALL_METRIC_KEYS:
        return None
    if key in _RAW_METRIC_KEYS:
        if row.get("not_applicable"):
            return None
        v = as_float(row.get(key))
        # 参考站 API 对不适用行给 0 占位；正常指数不会有 0 倍 PE/PB/ROE
        if v is None or abs(v) < 1e-12:
            return None
        return v
    if key.endswith("_pct"):
        if row.get("not_applicable") or (is_lazy_kind(row) and not is_self_calc_row(row)):
            return None
        return as_float(row.get(key))
    # ytd：自选/组合/不适用的行都可能只有今年收益
    return as_float(row.get(key))


def default_sort_for_category(category_key: str | None) -> tuple[str, bool]:
    return CATEGORY_DEFAULT_SORT.get(str(category_key or ""), ("pe_pct", True))


def default_sort_dir(sort_key: str | None) -> bool:
    """点击某列时的默认排序方向（True=升序 ▲；False=降序 ▼）。

    便宜→贵方向默认升序：PE/PB；股息率/ROE/今年收益默认降序（高→低）。
    """
    key = str(sort_key or "")
    if key in ("pe", "pe_pct", "pb", "pb_pct", "name"):
        return True
    if key in ("xilv", "xilv_pct", "roe", "ytd"):
        return False
    return True


def sort_rows(rows: list[dict], sort_key: str = "pe_pct",
              ascending: bool = True) -> list[dict]:
    """稳定排序；空值始终排最后（不随升/降序翻转，避免无数据行抢顶部）。"""
    items = list(rows or [])
    key = str(sort_key or "pe_pct")
    valid = []
    missing = []
    for idx, item in enumerate(items):
        v = sort_value(item, key)
        if v is None:
            missing.append((idx, item))
        else:
            valid.append((idx, v, item))

    if valid and isinstance(valid[0][1], str):
        valid.sort(key=lambda e: e[1], reverse=not ascending)
    else:
        # Python 的稳定排序即使 reverse=True 也保持等值项的原始相对顺序
        valid.sort(key=lambda e: float(e[1]), reverse=not ascending)
    result = [item for _idx, _v, item in valid]
    result.extend(item for _idx, item in missing)
    return result


def filter_rows(rows: list[dict], query: str | None) -> list[dict]:
    q = str(query or "").strip().lower()
    if not q:
        return list(rows or [])
    out = []
    for row in (rows or []):
        hay = " ".join(str(row.get(k) or "") for k in ("name", "code", "symbol")).lower()
        if q in hay:
            out.append(row)
    return out


# ---------------- 格式化（UI 与测试共用，避免各自一套） ----------------

def fmt_num(v) -> str:
    x = as_float(v)
    return "—" if x is None else f"{x:.2f}"


def fmt_pct(v) -> str:
    x = as_float(v)
    return "—" if x is None else f"{x:.2f}%"


def fmt_dividend(v) -> str:
    """股息率字段单位为百分数（1.6 ⇒ 1.60%）。"""
    return fmt_pct(v)


def fmt_roe(v) -> str:
    """ROE 字段为小数（0.1425 ⇒ 14.25%）。"""
    x = as_float(v)
    return "—" if x is None else f"{x * 100:.2f}%"


def fmt_ytd(v) -> tuple[str, str]:
    """今年收益 → (文案, tone)；tone ∈ up/down/flat/na。

    沿用软件现有约定：正收益 up（绿）、负收益 down（红）。
    """
    x = as_float(v)
    if x is None:
        return "—", "na"
    if x > 0.005:
        return f"+{x:.2f}%", "up"
    if x < -0.005:
        return f"−{abs(x):.2f}%", "down"
    return "0.00%", "flat"


# ---------------- 自选/组合的今年收益（仅此一项，估值接口后续单独做） ----------------

def compute_ytd_return(df: pd.DataFrame | None) -> float | None:
    """由日线（date/close）计算今年以来收益（%）；不足去年末数据返回 None。

    口径：最新交易日收盘 / 上一年最后一个交易日收盘 − 1；不猜、不把缺数据当 0。
    """
    if df is None or len(df) == 0:
        return None
    cols = getattr(df, "columns", None)
    if cols is None or "date" not in cols or "close" not in cols:
        return None
    data = df[["date", "close"]].copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    data["close"] = pd.to_numeric(data["close"], errors="coerce")
    data = data.dropna(subset=["date", "close"])
    data = data[data["close"] > 0]
    if len(data) == 0:
        return None
    data = data.sort_values("date")
    last_date = data["date"].iloc[-1]
    last_close = float(data["close"].iloc[-1])
    cutoff = pd.Timestamp(year=last_date.year - 1, month=12, day=31)
    prev = data[data["date"] <= cutoff]
    if len(prev) == 0:
        return None
    base_close = float(prev["close"].iloc[-1])
    if base_close <= 0:
        return None
    return (last_close / base_close - 1.0) * 100.0


def weighted_ytd(members: list[tuple[float, float | None]]) -> float | None:
    """组合加权今年收益：(weight, ytd) 列表；任一有权重成分缺 YTD ⇒ None。"""
    rows = [(float(w), r) for w, r in (members or []) if w is not None and float(w) > 0]
    if not rows:
        return None
    if any(r is None for _w, r in rows):
        return None
    total_w = sum(w for w, _r in rows)
    if total_w <= 0:
        return None
    return sum(w * float(r) for w, r in rows) / total_w
