"""交易系统专题共享的 Parquet 读取缓存（★2.59 / 交易系统性能阶段 A）。

- 只给国家队跟踪（概览/成本/救市）等**只读本地数据湖**服务使用；
  不改变 `DataLakeManager.load_data` 默认行为（全市场扫描仍按原样读盘）。
- 键 = (文件绝对路径, mtime_ns, size)：文件被原子写替换/删除后自动失效，旧键在写入时清理。
- 命中返回 **DataFrame 副本**，调用方可自由修改；线程安全（后台 Worker 与 UI 线程共用）。
- 进程级 LRU（默认 160 条），避免多只 ETF 反复读取同一文件。
"""
from __future__ import annotations

import logging
import os
import threading
from collections import OrderedDict

import pandas as pd

logger = logging.getLogger(__name__)

__all__ = ["load_shared_data", "clear_shared_cache", "shared_cache_stats"]

_MAX_ENTRIES = 160
_LOCK = threading.RLock()
_CACHE: "OrderedDict[tuple, pd.DataFrame]" = OrderedDict()


def clear_shared_cache() -> None:
    """清空共享缓存（测试切换用户目录/失效时调用）。"""
    with _LOCK:
        _CACHE.clear()


def shared_cache_stats() -> dict:
    """当前缓存统计（条目数 / 最大容量），供测试与排障用。"""
    with _LOCK:
        return {"entries": len(_CACHE), "max_entries": _MAX_ENTRIES}


def _file_key(lake, zone: str, filename: str) -> tuple | None:
    try:
        filepath = lake._get_filepath(zone, filename)
    except Exception:  # noqa: BLE001 —— 未注册分区/空文件名都按缺失处理
        return None
    try:
        stat = os.stat(filepath)
    except OSError:
        return None
    return (filepath, int(stat.st_mtime_ns), int(stat.st_size))


def load_shared_data(lake, zone: str, filename: str) -> pd.DataFrame:
    """读取共享缓存的 parquet；文件不存在/坏文件返回空表；命中返回副本。"""
    key = _file_key(lake, zone, filename)
    if key is None:
        return pd.DataFrame()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit.copy()
    try:
        df = pd.read_parquet(key[0], engine="pyarrow")
    except Exception as exc:  # noqa: BLE001 —— 与 lake.load_data 一致：坏文件降级空表
        logger.error("共享缓存读取失败 [%s/%s]: %s", zone, filename, exc)
        return pd.DataFrame()
    with _LOCK:
        path = key[0]
        stale = [k for k in _CACHE if k[0] == path and k != key]
        for k in stale:
            _CACHE.pop(k, None)
        _CACHE[key] = df
        _CACHE.move_to_end(key)
        while len(_CACHE) > _MAX_ENTRIES:
            _CACHE.popitem(last=False)
    return df.copy()
