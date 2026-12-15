"""组合成分覆盖时间轴 —— **纯计算**（零 Qt、零 IO）。

区间详情 · 组合成分页的数据口径：
- 每只当前成分一行：本机日线覆盖起止 / 交易日数 / 缺口（相对参考交易日历）；
- 当前研究区间的样本内 / 样本外缺失天数与缺失区间；
- 调仓记录：新记录带 `at_iso`（完整时间戳）⇒ 可上时间轴；旧记录只有 `at`（月-日）⇒
  明确标为 legacy，**不猜年份、不强行上轴**。
"""
from __future__ import annotations

from datetime import datetime


def _date_str(value) -> str:
    return str(value or "").strip()[:10]


def coverage_summary(dates_present, calendar) -> dict:
    """某只成分的本机日线覆盖摘要（相对参考交易日历 `calendar`）。

    :param dates_present: 该成分本机日线日期（任意顺序 / 可重复）
    :param calendar: 参考交易日历（升序 'YYYY-MM-DD'；通常 = 上证指数日线日期）
    :return: ``{start, end, n_days, gaps}``；无数据 ⇒ start/end 空、n_days=0、gaps=()
    """
    present = {_date_str(d) for d in (dates_present or []) if _date_str(d)}
    if not present:
        return {"start": "", "end": "", "n_days": 0, "gaps": ()}
    start, end = min(present), max(present)
    cal = [_date_str(d) for d in (calendar or []) if _date_str(d)]
    if not cal:
        return {"start": start, "end": end, "n_days": len(present), "gaps": ()}
    # 只统计落在成分自身覆盖区间内的参考日历缺口（不把"尚未上市/已退市"算成缺口）
    gaps: list[tuple[str, str]] = []
    gap_start = gap_last = ""
    for day in cal:
        if day < start:
            continue
        if day > end:
            break
        if day in present:
            if gap_start:
                gaps.append((gap_start, gap_last))
                gap_start = gap_last = ""
        else:
            if not gap_start:
                gap_start = day
            gap_last = day
    if gap_start:
        gaps.append((gap_start, gap_last))
    return {"start": start, "end": end, "n_days": len(present), "gaps": tuple(gaps)}


def missing_ranges(dates_present, calendar, start: str, end: str) -> list[tuple[str, str]]:
    """区间 ``[start, end]`` 内相对参考日历的缺失区间（按连续缺失合并）。"""
    a, b = _date_str(start), _date_str(end)
    if not a or not b or a > b:
        return []
    present = {_date_str(d) for d in (dates_present or []) if _date_str(d)}
    out: list[tuple[str, str]] = []
    gap_start = gap_last = ""
    for raw in calendar or []:
        day = _date_str(raw)
        if not day or day < a or day > b:
            continue
        if day in present:
            if gap_start:
                out.append((gap_start, gap_last))
                gap_start = gap_last = ""
        else:
            if not gap_start:
                gap_start = day
            gap_last = day
    if gap_start:
        out.append((gap_start, gap_last))
    return out


def missing_days(dates_present, calendar, start: str, end: str) -> int:
    """区间 ``[start, end]`` 内缺失的参考交易日数（不补 0，只数缺多少）。"""
    a, b = _date_str(start), _date_str(end)
    if not a or not b or a > b:
        return 0
    present = {_date_str(d) for d in (dates_present or []) if _date_str(d)}
    return sum(1 for raw in (calendar or [])
               if a <= _date_str(raw) <= b and _date_str(raw) not in present)


def build_coverage_rows(members, dates_map: dict, calendar) -> list[dict]:
    """组合当前成分 → 覆盖行（按权重降序；空代码跳过）。

    `dates_map` = ``{symbol: 本机日线日期列表}``；缺项按"无数据"处理。
    行字段：``symbol, name, weight, start, end, n_days, gaps``。
    """
    rows = []
    for m in members or []:
        if not isinstance(m, dict):
            continue
        sym = str(m.get("symbol") or "").strip()
        if not sym:
            continue
        try:
            weight = float(m.get("weight") or 0.0)
        except (TypeError, ValueError):
            weight = 0.0
        summary = coverage_summary((dates_map or {}).get(sym) or (), calendar)
        rows.append({
            "symbol": sym,
            "name": str(m.get("name") or "").strip() or sym,
            "weight": weight,
            **summary,
        })
    rows.sort(key=lambda r: (-float(r["weight"]), str(r["symbol"])))
    return rows


def normalize_changes(changes) -> list[dict]:
    """调仓记录 → 带 `date` / `dated` / `legacy` 的只读视图（保持原顺序：旧 → 新）。"""
    out = []
    for c in changes or []:
        if not isinstance(c, dict):
            continue
        at_iso = str(c.get("at_iso") or "").strip()
        date = ""
        if len(at_iso) >= 10:
            try:
                datetime.strptime(at_iso[:10], "%Y-%m-%d")
                date = at_iso[:10]
            except ValueError:
                date = ""
        item = dict(c)
        item.update({
            "at_iso": at_iso,
            "date": date,
            "dated": bool(date),
            "legacy": not bool(date),
        })
        out.append(item)
    return out


def dated_change_events(changes) -> list[dict]:
    """可上时间轴的调仓事件（只有带完整日期的新记录；旧记录不猜年份）。"""
    return [c for c in normalize_changes(changes) if c.get("dated")]


__all__ = [
    "coverage_summary", "missing_ranges", "missing_days",
    "build_coverage_rows", "normalize_changes", "dated_change_events",
]
