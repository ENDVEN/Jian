"""宽基 ETF 份额专题 · 本地配置与来源回执（★2.30 / ETF-FLOW-TOPIC P1）。

文件都在 `settings.USER_DATA_DIR` 下（不写进用户私有配置/库）：
  · `etf_flow_pool.json`     可编辑 ETF 池（默认 20 核心 + 4 扩展观察）
  · `etf_flow_sources.json`  最近一次刷新各数据源回执
  · `etf_flow_quotes.json`   最新交易日腾讯行情快照（外盘/内盘推算，可选）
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
    "ROUND_OVERRIDES_FILE",
    "load_pool", "save_pool", "reset_default_pool",
    "load_source_receipts", "save_source_receipts",
    "load_quotes", "save_quotes",
    "load_trend_groups", "save_trend_groups", "reset_default_trend_groups",
    "load_round_overrides", "save_round_overrides", "clear_round_overrides",
]

POOL_FILE = "etf_flow_pool.json"
SOURCES_FILE = "etf_flow_sources.json"
QUOTES_FILE = "etf_flow_quotes.json"
TREND_GROUPS_FILE = "etf_flow_trend_groups.json"
ROUND_OVERRIDES_FILE = "etf_flow_round_overrides.json"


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
