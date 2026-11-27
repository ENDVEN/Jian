# data/etf_action_audit.py
"""P5 ETF 除权事件只读审计。

边界：
- 事件源 = Sina ETF 累计分红（`fetch_etf_dividends`）；
- 原始价 = Sina ETF 日线（`fetch_etf_daily`）；
- 复权算法 = 现有 `compute_etf_qfq`，不另造一套；
- 只对比，不写 `corporate_action`、不改 `etf_daily`。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from data.etf_adjust import _normalize_dividends

__all__ = ["EtfEvent", "audit_etf_actions", "build_etf_events"]


@dataclass
class EtfEvent:
    ex_date: str
    cash_div: float
    prev_close: float
    factor: float


@dataclass
class EtfActionAudit:
    symbol: str
    raw_rows: int = 0
    local_rows: int = 0
    event_count: int = 0
    boundary: str = ""
    events: list[EtfEvent] = field(default_factory=list)
    common_rows: int = 0
    max_abs_diff: float = 0.0
    max_rel_diff: float = 0.0
    local_last: float = 0.0
    rebuilt_last: float = 0.0
    local_last_date: str = ""
    rebuilt_last_date: str = ""
    common_last_date: str = ""
    status: str = ""
    reason: str = ""

    def to_dict(self) -> dict:
        out = asdict(self)
        return out


def build_etf_events(raw: pd.DataFrame, dividends) -> tuple[list[EtfEvent], pd.DataFrame, str]:
    """按 compute_etf_qfq 的规则重建事件与 qfq；返回 (events, rebuilt, boundary)。"""
    if raw is None or raw.empty or "date" not in raw.columns or "close" not in raw.columns:
        return [], pd.DataFrame(), "缺原始日线"
    data = raw.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce").dt.normalize()
    data = data.dropna(subset=["date"]).sort_values("date").drop_duplicates(
        "date", keep="last").reset_index(drop=True)
    if data.empty:
        return [], pd.DataFrame(), "原始日线为空"
    divs = _normalize_dividends(dividends)
    if divs.empty:
        return [], data, "无分红事件"
    vals = divs["cumdiv"].to_numpy(dtype=float)
    if np.any(np.diff(vals) < -1e-9):
        return [], data, "累计分红不单调"
    if not np.isfinite(vals[0]) or vals[0] <= 0:
        return [], data, "累计分红起点不完整"
    close = pd.to_numeric(data["close"], errors="coerce")
    dates = data["date"].to_numpy(dtype="datetime64[ns]")
    factors = np.ones(len(data), dtype=float)
    events: list[EtfEvent] = []
    boundary = None
    prev_cum = 0.0
    for row in divs.itertuples(index=False):
        event_date = pd.Timestamp(row.date).normalize()
        cum = float(row.cumdiv)
        delta = cum - prev_cum
        prev_cum = cum
        if delta <= 1e-12:
            continue
        pos = int(np.searchsorted(dates, np.datetime64(event_date), side="left"))
        if pos <= 0 or pos >= len(data):
            continue
        prev_close = float(close.iloc[pos - 1])
        if not np.isfinite(prev_close) or prev_close <= 0:
            return [], data, f"除息日前收盘缺失：{event_date.date()}"
        factor = 1.0 - delta / prev_close
        if not np.isfinite(factor) or factor <= 0:
            return [], data, f"分红比例异常：{event_date.date()}"
        factors[:pos] *= factor
        events.append(EtfEvent(str(event_date.date()), delta, prev_close, factor))
        if boundary is None and event_date > data["date"].iloc[0]:
            boundary = event_date
    if boundary is not None:
        bpos = int(np.searchsorted(dates, np.datetime64(boundary), side="left"))
        factors[:bpos] = 1.0
    rebuilt = data.copy()
    for col in ("open", "high", "low", "close"):
        if col in rebuilt.columns:
            rebuilt[col] = pd.to_numeric(rebuilt[col], errors="coerce") * factors
    return events, rebuilt, str(boundary.date()) if boundary is not None else ""


def _compare(local: pd.DataFrame, rebuilt: pd.DataFrame) -> tuple[int, float, float, str]:
    if local is None or local.empty or rebuilt is None or rebuilt.empty:
        return 0, 0.0, 0.0, ""
    l = local[["date", "close"]].copy().rename(columns={"close": "local"})
    r = rebuilt[["date", "close"]].copy().rename(columns={"close": "rebuilt"})
    l["date"] = pd.to_datetime(l["date"], errors="coerce").dt.normalize()
    r["date"] = pd.to_datetime(r["date"], errors="coerce").dt.normalize()
    m = l.merge(r, on="date", how="inner").dropna(subset=["local", "rebuilt"])
    if m.empty:
        return 0, 0.0, 0.0, ""
    diff = (m["local"] - m["rebuilt"]).abs()
    rel = diff / m["rebuilt"].abs().clip(lower=1e-12)
    return len(m), float(diff.max()), float(rel.max()), str(m["date"].max().date())


def audit_etf_actions(symbol: str, raw: pd.DataFrame, dividends: pd.DataFrame,
                      local_qfq: pd.DataFrame = None) -> EtfActionAudit:
    events, rebuilt, boundary = build_etf_events(raw, dividends)
    report = EtfActionAudit(
        symbol=str(symbol), raw_rows=0 if raw is None else len(raw),
        local_rows=0 if local_qfq is None else len(local_qfq),
        event_count=len(events), boundary=boundary, events=events)
    if rebuilt.empty:
        report.status, report.reason = "failed", boundary
        return report
    if local_qfq is None or local_qfq.empty:
        report.status, report.reason = "rebuilt_only", "本地 qfq 缺失"
        return report
    common, max_abs, max_rel, common_last = _compare(local_qfq, rebuilt)
    report.common_rows = common
    report.max_abs_diff = max_abs
    report.max_rel_diff = max_rel
    report.common_last_date = common_last
    local_last = pd.to_datetime(local_qfq["date"], errors="coerce").max()
    rebuilt_last = pd.to_datetime(rebuilt["date"], errors="coerce").max()
    report.local_last_date = "" if pd.isna(local_last) else str(local_last.date())
    report.rebuilt_last_date = "" if pd.isna(rebuilt_last) else str(rebuilt_last.date())
    report.local_last = float(pd.to_numeric(local_qfq["close"], errors="coerce").iloc[-1])
    report.rebuilt_last = float(pd.to_numeric(rebuilt["close"], errors="coerce").iloc[-1])
    report.status = "ok" if common and max_rel <= 1e-6 else "diff"
    if report.status == "diff":
        report.reason = "本地 qfq 与同源重建不一致"
    return report
