"""指数估值本地历史（★2.44 / INDEX-VALUATION 阶段 A）。

【为什么要有它】
项目前的 2.43 只落一份「最新快照」（覆盖写），外部接口一旦长期不可用，页面能看最后一次
快照但无法继续更新、历史分位也没有本地底稿。阶段 A 增加 `index_valuation_history`：
每只指数按日追加一行 `date, pe, pb, xilv, roe, close, source, fetched_at`：
  · 每次刷新成功 → 用快照行写入当日历史（幂等：同一天重复刷新只覆盖当天）；
  · 首次/补历史 → 可调参考站历史接口（`/index-valuation/history`）分批回填 10 年；
  · 外部源故障时历史与分位仍在本地，后续可接自算/备源续写（不伪造缺失日期）。

【口径】roe 与主表/快照一致用**小数**（0.214），参考站历史接口返回的是百分数（21.4），
回填时 ÷100；pe/pb/xilv 为百分数（xilv 已是 %），原样落盘。不混源：逐行带 source/fetched_at。
"""
from __future__ import annotations

import logging
import time

import pandas as pd

from core.index_valuation import as_float
from core.index_valuation_quality import (
    sanitize_history_frame, sanitize_metric_value,
)
from data import index_registry

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_INDEX_VALUATION_HISTORY", "HISTORY_COLUMNS", "HISTORY_METRICS",
    "load_history", "append_snapshot_history", "normalize_history_series",
    "backfill_history", "history_summary", "sanitize_history_cache",
]

_WARNED_SANITIZED: set[str] = set()

ZONE_INDEX_VALUATION_HISTORY = "index_valuation_history"
HISTORY_COLUMNS = ["date", "pe", "pb", "xilv", "roe", "close", "source", "fetched_at"]
HISTORY_METRICS = ("pe", "pb", "xilv", "roe")


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _day_str(value) -> str:
    """只认 YYYY-MM-DD；其它返回空串（不猜日期）。"""
    s = str(value or "").strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            pd.Timestamp(s)
            return s
        except Exception:  # noqa: BLE001
            return ""
    return ""


def _clean_frame_base(df) -> pd.DataFrame:
    """统一列/日期/数值/排序（不做异常值清洗）；坏表返回空表。"""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    out = pd.DataFrame(df).copy()
    for col in HISTORY_COLUMNS:
        if col not in out.columns:
            out[col] = None
    raw_dates = out["date"].astype(str).str.strip().str.slice(0, 10)
    fmt_ok = raw_dates.str.match(r"^\d{4}-\d{2}-\d{2}$", na=False)
    parsed_ok = pd.to_datetime(raw_dates, format="%Y-%m-%d",
                               errors="coerce").notna()
    out["date"] = raw_dates.where(fmt_ok & parsed_ok, "")
    out = out[out["date"] != ""]
    if len(out) == 0:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    for col in ("pe", "pb", "xilv", "roe", "close"):
        if not pd.api.types.is_numeric_dtype(out[col]):
            out[col] = pd.to_numeric(out[col], errors="coerce")
    if not out["date"].is_monotonic_increasing:
        out = out.sort_values("date")
    if out["date"].duplicated().any():
        out = out.drop_duplicates("date", keep="last")
    return out[HISTORY_COLUMNS].reset_index(drop=True)


def _clean_frame(df, *, return_report: bool = False):
    """结构规整 + 指标极端值清洗（入口/读取统一兜底，不造数只置空）。"""
    base = _clean_frame_base(df)
    if len(base) == 0:
        report = {"dropped": {"pe": 0, "pb": 0, "xilv": 0, "roe": 0},
                  "placeholder_xilv": 0, "total": 0, "samples": []}
        return (base, report) if return_report else base
    cleaned, report = sanitize_history_frame(base, return_report=True)
    out = cleaned[HISTORY_COLUMNS].reset_index(drop=True)
    return (out, report) if return_report else out


def load_history(lake, code: str) -> pd.DataFrame:
    """读某只指数的本地历史（缺失/坏文件 ⇒ 空表；指标极端值读取时清洗）。"""
    code = str(code or "").strip()
    if not code:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    try:
        out, report = _clean_frame(
            lake.load_data(ZONE_INDEX_VALUATION_HISTORY, code), return_report=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取指数历史失败 [%s]: %s", code, exc)
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    if report.get("total") and code not in _WARNED_SANITIZED:
        _WARNED_SANITIZED.add(code)
        logger.warning("指数历史 %s 过滤异常值：%s（样例 %s）", code,
                       report.get("dropped"), (report.get("samples") or [])[:2])
    return out


def _same_val(a, b) -> bool:
    x, y = as_float(a), as_float(b)
    if x is None and y is None:
        return True
    if x is None or y is None:
        return False
    return abs(x - y) < 1e-10


def append_snapshot_history(lake, rows, fetched_at: str | None = None) -> dict:
    """把一次快照的指数行按「数据日期」幂等写入本地历史。

    返回 `{codes, rows_added, rows_updated, skipped, latest_date}`；
    单只写失败只记日志、不阻断其它指数（返回 errors 计数）。
    """
    stamp = str(fetched_at or _now_str())
    stamp_day = _day_str(stamp)
    by_code: dict[str, dict] = {}
    for row in (rows or []):
        if not isinstance(row, dict) or str(row.get("kind") or "index") != "index":
            continue
        code = str(row.get("code") or "").strip()
        if not code or row.get("not_applicable"):
            continue
        day = _day_str(row.get("update_time")) or stamp_day
        if not day:
            continue
        vals = {k: sanitize_metric_value(k, row.get(k))
                for k in HISTORY_METRICS}
        # 与历史表一致的“整行占位 0”规则：三个核心指标全空且股息率=0 ⇒ 不落占位 0
        if (vals.get("xilv") == 0 and vals.get("pe") is None
                and vals.get("pb") is None and vals.get("roe") is None):
            vals["xilv"] = None
        if all(v is None for v in vals.values()):
            continue
        by_code[code] = {
            "date": day, **vals, "close": as_float(row.get("close")),
            "source": str(row.get("source") or "快照"),
            "fetched_at": stamp,
        }

    added = updated = skipped = errors = 0
    latest = ""
    for code, rec in by_code.items():
        try:
            old = load_history(lake, code)
            existing = old[old["date"] == rec["date"]]
            if len(existing):
                prev = existing.iloc[-1]
                # 快照行不带 close：同日期已有历史底稿 close 时不得把它抹成空
                if rec.get("close") is None:
                    prev_close = as_float(prev.get("close"))
                    if prev_close is not None:
                        rec["close"] = prev_close
                same = all(_same_val(prev.get(k), rec.get(k))
                           for k in (*HISTORY_METRICS, "close"))
                if same:
                    skipped += 1
                    if rec["date"] > (latest or ""):
                        latest = rec["date"]
                    continue
                updated += 1
            else:
                added += 1
            merged = old[old["date"] != rec["date"]]
            if len(merged):
                merged = _clean_frame(pd.concat([merged, pd.DataFrame([rec])],
                                                ignore_index=True))
            else:
                merged = _clean_frame(pd.DataFrame([rec]))
            if not lake.save_data(ZONE_INDEX_VALUATION_HISTORY, code, merged):
                errors += 1
                continue
            if rec["date"] > (latest or ""):
                latest = rec["date"]
        except Exception as exc:  # noqa: BLE001 —— 单只失败不影响整批
            errors += 1
            logger.warning("写入指数历史失败 [%s]: %s", code, exc)
    return {"codes": len(by_code), "rows_added": added, "rows_updated": updated,
            "skipped": skipped, "errors": errors, "latest_date": latest}


def normalize_history_series(metric: str, series, *, source: str,
                             fetched_at: str | None = None) -> pd.DataFrame:
    """参考站历史接口 series（date/value/close）→ 统一历史 DataFrame（单指标列）。"""
    metric = str(metric or "").strip().lower()
    if metric not in HISTORY_METRICS:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    stamp = str(fetched_at or _now_str())
    records = []
    for item in (series or []):
        if not isinstance(item, dict):
            continue
        day = _day_str(item.get("date"))
        val = as_float(item.get("value"))
        if not day:
            continue
        if metric == "roe" and val is not None:
            val = val / 100.0       # 历史接口 ROE 为百分数（21.4）→ 快照口径小数（0.214）
        rec = {"date": day, "pe": None, "pb": None, "xilv": None, "roe": None,
               "close": as_float(item.get("close")), "source": str(source or ""),
               "fetched_at": stamp}
        rec[metric] = val
        records.append(rec)
    if not records:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    return _clean_frame(pd.DataFrame(records))


def _merge_metric_frames(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """把同一指数的 pe/pb/xilv/roe 四张单指标表按日期对齐成一行多列。"""
    valid = [f for f in frames if f is not None and len(f)]
    if not valid:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    base = pd.DataFrame(columns=["date", "pe", "pb", "xilv", "roe", "close",
                                 "source", "fetched_at"])
    for f in valid:
        x = f.copy()
        for col in ("pe", "pb", "xilv", "roe"):
            if col not in x.columns:
                x[col] = None
        cols = ["date", "pe", "pb", "xilv", "roe", "close", "source", "fetched_at"]
        x = x[[c for c in cols if c in x.columns]]
        missing = [c for c in cols if c not in x.columns]
        for c in missing:
            x[c] = None
        base = base.merge(x[cols], on="date", how="outer", suffixes=("", "_new"))
        for col in ("pe", "pb", "xilv", "roe", "close"):
            new_col = col + "_new"
            if new_col in base.columns:
                base[col] = base[col].where(base[col].notna(), base[new_col])
                base = base.drop(columns=[new_col])
        # 后一张表有 source/fetched_at 时优先保留非空
        if "source_new" in base.columns:
            base["source"] = base["source_new"].where(
                base["source_new"].notna() & (base["source_new"] != ""),
                base["source"])
            base = base.drop(columns=["source_new"])
        if "fetched_at_new" in base.columns:
            base["fetched_at"] = base["fetched_at_new"].where(
                base["fetched_at_new"].notna() & (base["fetched_at_new"] != ""),
                base["fetched_at"])
            base = base.drop(columns=["fetched_at_new"])
    return _clean_frame(base)


def backfill_history(lake, provider, codes=None, metrics=HISTORY_METRICS,
                     years: int = 10, progress=None) -> dict:
    """用参考站历史接口分批回填本地历史（与已有历史按日期合并，不覆盖其它源行）。

    `provider.fetch_history(code, metric, years)` 返回 series 或 {"series": [...]}；
    单只/单指标失败只记录、继续其它；业务码默认全部 190 只（调用方可传 codes 分批）。
    """
    fetch_history = getattr(provider, "fetch_history", None)
    if not callable(fetch_history):
        raise RuntimeError("当前 Provider 不支持历史回填（缺少 fetch_history）")
    source = str(getattr(provider, "source_name", "") or "参考站历史接口")
    stamp = _now_str()
    target_codes = [str(c) for c in (codes if codes is not None
                                     else [r["code"] for r in index_registry.all_indices()])
                    if str(c).strip()]
    ok_codes = 0
    rows_total = 0
    failures = []
    for i, code in enumerate(target_codes):
        frames = []
        for metric in metrics:
            try:
                raw = fetch_history(code, metric, years)
                series = raw.get("series") if isinstance(raw, dict) else raw
                frame = normalize_history_series(metric, series, source=source,
                                                 fetched_at=stamp)
                if len(frame):
                    frames.append(frame)
            except Exception as exc:  # noqa: BLE001 —— 单指标失败不阻断该指数其它指标
                failures.append({"code": code, "metric": metric, "error": str(exc)[:160]})
        if not frames:
            if callable(progress):
                progress(i + 1, len(target_codes), code)
            continue
        try:
            incoming = _merge_metric_frames(frames)
            existing = load_history(lake, code)
            if len(existing) and len(incoming):
                # 同日期优先保留本次回填（参考站历史接口是权威历史底稿）
                existing = existing[~existing["date"].isin(set(incoming["date"]))]
            if len(existing):
                merged = _clean_frame(pd.concat([existing, incoming], ignore_index=True))
            else:
                merged = _clean_frame(incoming)
            if lake.save_data(ZONE_INDEX_VALUATION_HISTORY, code, merged):
                ok_codes += 1
                rows_total += len(incoming)
        except Exception as exc:  # noqa: BLE001
            failures.append({"code": code, "metric": "merge", "error": str(exc)[:160]})
        if callable(progress):
            progress(i + 1, len(target_codes), code)
    return {"codes": len(target_codes), "ok_codes": ok_codes,
            "rows": rows_total, "failures": failures}


def history_summary(lake, sample_limit: int = 12) -> dict:
    """粗量本地历史存量（不读全量）：已落盘只数 + 抽样最新日期 + 总行数只数。"""
    zone = ZONE_INDEX_VALUATION_HISTORY
    try:
        codes = lake.list_zone(zone)
    except Exception:  # noqa: BLE001
        return {"codes": 0, "latest_date": "", "sampled": 0}
    latest = ""
    sampled = 0
    for code in codes[:max(0, int(sample_limit))]:
        df = load_history(lake, code)
        if len(df):
            sampled += 1
            d = str(df["date"].iloc[-1])
            if d > latest:
                latest = d
    return {"codes": len(codes), "latest_date": latest, "sampled": sampled}


def sanitize_history_cache(lake, codes=None) -> dict:
    """一次性把本地历史文件里的极端异常值物理清洗（原子写；无异常不改文件）。

    用于修复历史已落盘的坏值（读路径虽已兜底清洗，但物理清理后分位/导出/后续快照合并
    都基于干净底稿）。返回 `{codes, affected, saved, dropped, details}`。
    """
    zone = ZONE_INDEX_VALUATION_HISTORY
    if codes is None:
        try:
            target = list(lake.list_zone(zone))
        except Exception:  # noqa: BLE001
            target = []
    else:
        target = [str(c).strip() for c in codes if str(c).strip()]
    dropped = {"pe": 0, "pb": 0, "xilv": 0, "roe": 0, "placeholder_xilv": 0}
    done = saved = 0
    affected = 0
    details = []
    for code in target:
        try:
            raw = lake.load_data(zone, code)
        except Exception:  # noqa: BLE001
            raw = None
        if raw is None or len(raw) == 0:
            continue
        done += 1
        base = _clean_frame_base(raw)
        cleaned, report = sanitize_history_frame(base, return_report=True)
        if not report.get("total"):
            continue
        affected += 1
        for k, v in (report.get("dropped") or {}).items():
            dropped[k] = dropped.get(k, 0) + int(v)
        dropped["placeholder_xilv"] += int(report.get("placeholder_xilv") or 0)
        if lake.save_data(zone, code, cleaned[HISTORY_COLUMNS].reset_index(drop=True)):
            saved += 1
        details.append({
            "code": code,
            "dropped": report.get("dropped"),
            "placeholder_xilv": int(report.get("placeholder_xilv") or 0),
            "samples": (report.get("samples") or [])[:5],
        })
    return {"codes": done, "affected": affected, "saved": saved,
            "dropped": dropped, "details": details}
