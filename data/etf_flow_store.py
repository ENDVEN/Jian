"""宽基 ETF 份额专题 · 本地配置与来源回执（★2.30 / ETF-FLOW-TOPIC P1）。

文件都在 `settings.USER_DATA_DIR` 下（不写进用户私有配置/库）：
  · `etf_flow_pool.json`     可编辑 ETF 池（默认 20 核心 + 4 扩展观察）
  · `etf_flow_sources.json`  最近一次刷新各数据源回执
  · `etf_flow_quotes.json`   最新交易日腾讯行情快照（外盘/内盘推算，可选）
  · `etf_flow_quotes_history.json` 按交易日归档的腾讯行情快照（明线本地历史）
  · `etf_flow_moneyflow.json` 东财历史资金流（超大单+大单；历史明线代理，非外盘−内盘）
原子写：`<file>.tmp` + `os.replace`。
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from config import settings
from data.etf_flow_contracts import (default_pool, default_trend_groups,
                                     normalize_pool, normalize_trend_groups)

__all__ = [
    "POOL_FILE", "SOURCES_FILE", "QUOTES_FILE", "TREND_GROUPS_FILE",
    "ROUND_OVERRIDES_FILE", "QUOTE_HISTORY_FILE", "MONEYFLOW_FILE",
    "load_pool", "save_pool", "reset_default_pool",
    "load_source_receipts", "save_source_receipts",
    "load_quotes", "save_quotes",
    "load_quote_history", "append_quotes_history",
    "load_moneyflow_history", "merge_moneyflow_history",
    "load_trend_groups", "save_trend_groups", "reset_default_trend_groups",
    "load_round_overrides", "save_round_overrides", "clear_round_overrides",
]

POOL_FILE = "etf_flow_pool.json"
SOURCES_FILE = "etf_flow_sources.json"
QUOTES_FILE = "etf_flow_quotes.json"
TREND_GROUPS_FILE = "etf_flow_trend_groups.json"
ROUND_OVERRIDES_FILE = "etf_flow_round_overrides.json"
QUOTE_HISTORY_FILE = "etf_flow_quotes_history.json"
MONEYFLOW_FILE = "etf_flow_moneyflow.json"

_QUOTE_HISTORY_KEYS = (
    "price", "pct", "amount", "amount_yi", "active_net_buy_yi", "outer", "inner",
    "prev_close", "open", "volume", "high", "low", "amplitude_pct", "ts",
    "trade_date", "name",
)


def _path(name: str) -> str:
    return os.path.join(settings.USER_DATA_DIR, name)


def _read_json(name: str, default):
    p = _path(name)
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001 —— 缺失/损坏都回落
        return default


def _write_json(name: str, data) -> bool:
    p = _path(name)
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return True
    except Exception:  # noqa: BLE001
        return False


def load_pool() -> list[dict]:
    p = _path(POOL_FILE)
    if not os.path.exists(p):
        return default_pool()
    raw = _read_json(POOL_FILE, None)
    if raw is None:
        return default_pool()
    if isinstance(raw, dict):
        raw = raw.get("entries")
    entries = normalize_pool(raw if isinstance(raw, list) else [])
    return entries if entries else default_pool()


def save_pool(entries) -> bool:
    clean = normalize_pool(entries)
    return _write_json(POOL_FILE, {"version": 1, "entries": clean})


def reset_default_pool() -> list[dict]:
    entries = default_pool()
    save_pool(entries)
    return entries


def load_source_receipts() -> dict:
    raw = _read_json(SOURCES_FILE, {})
    return raw if isinstance(raw, dict) else {}


def save_source_receipts(receipts: dict) -> bool:
    data = dict(receipts or {})
    data.setdefault("updated_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return _write_json(SOURCES_FILE, data)


def load_quotes() -> dict:
    raw = _read_json(QUOTES_FILE, {})
    return raw if isinstance(raw, dict) else {}


def save_quotes(quotes: dict) -> bool:
    data = dict(quotes or {})
    data.setdefault("updated_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return _write_json(QUOTES_FILE, data)


def load_quote_history() -> dict[str, dict[str, dict]]:
    """读本地行情快照历史：`{date: {code: quote}}`；缺失/损坏回落空 dict。"""
    raw = _read_json(QUOTE_HISTORY_FILE, {})
    if not isinstance(raw, dict):
        return {}
    dates = raw.get("dates") if isinstance(raw.get("dates"), dict) else raw
    out: dict[str, dict[str, dict]] = {}
    for d, codes in dates.items():
        ds = str(d or "")[:10]
        if len(ds) != 10 or not isinstance(codes, dict):
            continue
        clean = {str(c): dict(q) for c, q in codes.items() if isinstance(q, dict)}
        if clean:
            out[ds] = clean
    return out


def append_quotes_history(quotes: dict, updated_at: str | None = None) -> bool:
    """把最新腾讯行情快照按 trade_date 合并进本地历史（保留旧日期，不覆盖其他日期）。"""
    if not isinstance(quotes, dict):
        return False
    if "quotes" in quotes and isinstance(quotes.get("quotes"), dict):
        quotes = quotes["quotes"]
    hist = load_quote_history()
    changed = False
    for code, q in quotes.items():
        if not isinstance(q, dict):
            continue
        ds = str(q.get("trade_date") or "")[:10]
        if len(ds) != 10 or ds[4] != "-":
            continue
        rec = {"trade_date": ds, "name": str(q.get("name") or "")}
        for key in _QUOTE_HISTORY_KEYS:
            if key == "trade_date" or key == "name":
                continue
            if q.get(key) is not None:
                rec[key] = q.get(key)
        hist.setdefault(ds, {})[str(code)] = rec
        changed = True
    if not changed:
        return False
    payload = {
        "version": 1,
        "updated_at": updated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dates": {d: hist[d] for d in sorted(hist)},
    }
    return _write_json(QUOTE_HISTORY_FILE, payload)


def load_moneyflow_history() -> dict[str, dict[str, dict]]:
    """读本地东财历史资金流：`{code: {date: rec}}`；缺失/损坏回落空 dict。"""
    raw = _read_json(MONEYFLOW_FILE, {})
    if not isinstance(raw, dict):
        return {}
    codes = raw.get("codes") if isinstance(raw.get("codes"), dict) else raw
    out: dict[str, dict[str, dict]] = {}
    for code, rows in codes.items():
        if not isinstance(rows, dict):
            continue
        clean = {str(d)[:10]: dict(v) for d, v in rows.items() if isinstance(v, dict)}
        if clean:
            out[str(code)] = clean
    return out


def merge_moneyflow_history(new_data: dict, fetched_at: str | None = None) -> tuple[bool, int]:
    """合并东财历史资金流（按代码/日期，保留旧日期）；返回 (是否写入, 合并条数)。"""
    if not isinstance(new_data, dict) or not new_data:
        return False, 0
    hist = load_moneyflow_history()
    merged = 0
    for code, rows in new_data.items():
        if not isinstance(rows, dict):
            continue
        bucket = hist.setdefault(str(code), {})
        for d, rec in rows.items():
            ds = str(d or "")[:10]
            if len(ds) != 10 or ds[4] != "-" or not isinstance(rec, dict):
                continue
            item = dict(rec)
            item["date"] = ds
            bucket[ds] = item
            merged += 1
    if not merged:
        return False, 0
    payload = {
        "version": 1,
        "source": "eastmoney_fflow",
        "updated_at": fetched_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "codes": {c: {d: hist[c][d] for d in sorted(hist[c])} for c in sorted(hist)},
    }
    return _write_json(MONEYFLOW_FILE, payload), merged


def load_trend_groups() -> list[dict]:
    """资金走势分组配置；文件缺失回落默认，损坏回落默认，允许保存空列表。"""
    p = _path(TREND_GROUPS_FILE)
    if not os.path.exists(p):
        return default_trend_groups()
    raw = _read_json(TREND_GROUPS_FILE, None)
    if raw is None:
        return default_trend_groups()
    if isinstance(raw, dict):
        raw = raw.get("groups")
    return normalize_trend_groups(raw if isinstance(raw, list) else [])


def save_trend_groups(groups) -> bool:
    clean = normalize_trend_groups(groups)
    return _write_json(TREND_GROUPS_FILE, {"version": 1, "groups": clean})


def reset_default_trend_groups() -> list[dict]:
    groups = default_trend_groups()
    save_trend_groups(groups)
    return groups


def load_round_overrides() -> dict:
    """读成本跟踪·轮次手动边界覆盖（独立 JSON；缺失/损坏回落空 dict）。

    结构：`{version, rule_version, pool_sig, updated_at, overrides:[{round_index,start,end}]}`。
    只影响成本跟踪页的轮次边界，不改 ETF 池/原始份额数据。
    """
    raw = _read_json(ROUND_OVERRIDES_FILE, {})
    return raw if isinstance(raw, dict) else {}


def save_round_overrides(data: dict) -> bool:
    payload = dict(data or {})
    payload.setdefault("version", 1)
    payload.setdefault("updated_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if not isinstance(payload.get("overrides"), list):
        payload["overrides"] = []
    return _write_json(ROUND_OVERRIDES_FILE, payload)


def clear_round_overrides() -> bool:
    """恢复自动分段：删除覆盖文件（不存在也视为成功）。"""
    p = _path(ROUND_OVERRIDES_FILE)
    try:
        if os.path.exists(p):
            os.remove(p)
        return True
    except OSError:
        return False
