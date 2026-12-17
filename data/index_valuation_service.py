"""指数估值服务门面（★2.43 / INDEX-VALUATION）：取数、缓存、分类行与自选/组合。

【唯一出口】UI 不直接读 parquet / 不直接调外部接口；统一走本模块：
  · `load_snapshot()`：读本地快照（不存在 ⇒ ok=False，不报错）
  · `refresh()`：调 Provider 抓 6 类快照 → 规范化为 190 只指数 → 原子写 `index_valuation/snapshot`
  · `list_category(key)`：静态分类过滤；`zx` 读 WatchlistStore、`zuhe` 读 PortfolioStore，
    这两类按用户 2026-12-17 拍板**只展示列表与今年收益**，估值字段留空（None），
    估值接口与本地个股 PE/PB 自算作为后续独立任务。
"""
from __future__ import annotations

import logging
import os

from core.index_valuation import as_float, compute_ytd_return, weighted_ytd
from data import index_registry
from data.index_valuation_feed import (
    ReferenceIndexValuationProvider, normalize_snapshot_rows, rows_from_frame,
    snapshot_data_date, snapshot_frame, SOURCE_NAME,
)
from data.market_db import get_lake
from data.portfolio_store import PortfolioStore
from data.watchlist_store import WatchlistStore

logger = logging.getLogger(__name__)

__all__ = ["ZONE_INDEX_VALUATION", "SNAPSHOT_NAME", "IndexValuationService",
           "registry_totals"]

ZONE_INDEX_VALUATION = "index_valuation"
SNAPSHOT_NAME = "snapshot"


def registry_totals() -> dict:
    """静态注册表统计：唯一指数数、分类项总数、各分类数量（供页头/测试用）。"""
    counts = index_registry.category_counts()
    total_unique = len(index_registry.INDEX_ROWS)
    slots = sum(counts.get(k, 0) for k in index_registry.INDEX_CATEGORY_KEYS)
    return {"unique": total_unique, "slots": slots, "counts": counts}


class IndexValuationService:
    def __init__(self, lake=None, provider=None):
        self._lake = lake
        self._provider = provider or ReferenceIndexValuationProvider()
        self._ytd_cache: dict[tuple[str, str, float], float | None] = {}

    # ---------------- 存储 / 刷新 ----------------
    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _empty_snapshot(self) -> dict:
        return {
            "ok": False,
            "rows": [],
            "updated_at": "",
            "fetched_at": "",
            "source": "",
            "counts": dict(index_registry.category_counts()),
            "reason": "尚未更新指数估值数据",
        }

    def load_snapshot(self) -> dict:
        lake = self._lake_obj()
        try:
            df = lake.load_data(ZONE_INDEX_VALUATION, SNAPSHOT_NAME)
        except Exception as exc:  # noqa: BLE001 —— 缓存坏不崩页面，按未更新处理
            logger.warning("读取指数估值快照失败：%s", exc)
            return self._empty_snapshot()
        rows = rows_from_frame(df)
        if not rows:
            return self._empty_snapshot()
        counts = {k: 0 for k, _ in index_registry.CATEGORY_ORDER}
        for row in rows:
            for key in row.get("category_keys") or ():
                if key in counts:
                    counts[key] += 1
        fetched = [str(r.get("fetched_at") or "") for r in rows if r.get("fetched_at")]
        sources = [str(r.get("source") or "") for r in rows if r.get("source")]
        return {
            "ok": True,
            "rows": rows,
            "updated_at": snapshot_data_date(rows),
            "fetched_at": max(fetched) if fetched else "",
            "source": sources[0] if sources else SOURCE_NAME,
            "counts": counts,
            "reason": "",
        }

    def refresh(self) -> dict:
        """抓取并落盘快照；失败抛异常（旧缓存保留不动）。"""
        blocks = self._provider.fetch_categories()
        rows = normalize_snapshot_rows(blocks)
        if not rows:
            raise RuntimeError("指数估值数据为空（未写入缓存）")
        df = snapshot_frame(rows)
        lake = self._lake_obj()
        if not lake.save_data(ZONE_INDEX_VALUATION, SNAPSHOT_NAME, df):
            raise RuntimeError("指数估值快照落盘失败")
        self._ytd_cache.clear()
        return self.load_snapshot()

    # ---------------- 分类列表 ----------------
    def list_category(self, key: str, snapshot: dict | None = None) -> list[dict]:
        key = str(key or "")
        if key == "zx":
            return self._watch_rows()
        if key == "zuhe":
            return self._portfolio_rows()
        if key not in index_registry.INDEX_CATEGORY_KEYS:
            return []
        snap = snapshot if isinstance(snapshot, dict) else self.load_snapshot()
        if not snap.get("ok"):
            return []
        return [dict(row) for row in snap.get("rows") or []
                if key in (row.get("category_keys") or ())]

    def category_counts(self, snapshot: dict | None = None) -> dict[str, int]:
        """8 个分类的页签数量：指数用快照（未更新时用注册表静态数），自选/组合实时统计。"""
        snap = snapshot if isinstance(snapshot, dict) else None
        if snap and snap.get("ok"):
            counts = {k: int((snap.get("counts") or {}).get(k, 0))
                      for k, _ in index_registry.CATEGORY_ORDER}
        else:
            counts = {k: 0 for k, _ in index_registry.CATEGORY_ORDER}
            for k, v in index_registry.category_counts().items():
                counts[k] = int(v)
        try:
            counts["zx"] = len(WatchlistStore().entries_all())
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取自选股失败：%s", exc)
            counts["zx"] = 0
        try:
            counts["zuhe"] = len(PortfolioStore().list())
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取组合失败：%s", exc)
            counts["zuhe"] = 0
        # 固定按 CATEGORY_ORDER 顺序返回
        return {k: int(counts.get(k, 0)) for k, _ in index_registry.CATEGORY_ORDER}

    # ---------------- 自选 / 组合（仅列表 + 今年收益） ----------------
    def _symbol_ytd(self, symbol: str) -> float | None:
        sym = str(symbol or "").strip()
        if not sym:
            return None
        lake = self._lake_obj()
        try:
            zone = lake.daily_zone_for(sym)
            if not lake.exists(zone, sym):
                return None
            try:
                mtime = float(lake.file_mtime(zone, sym))
            except Exception:  # noqa: BLE001
                mtime = 0.0
            ck = (zone, sym, mtime)
            if ck in self._ytd_cache:
                return self._ytd_cache[ck]
            df = lake.load_data(zone, sym)
            val = compute_ytd_return(df)
            self._ytd_cache[ck] = val
            return val
        except Exception as exc:  # noqa: BLE001 —— 单个标的缺数据不影响整表
            logger.debug("计算 %s 今年收益失败：%s", sym, exc)
            return None

    def _watch_rows(self) -> list[dict]:
        try:
            entries = WatchlistStore().entries_all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取自选股失败：%s", exc)
            return []
        rows = []
        for entry in entries:
            sym = str(entry.get("symbol") or "").strip()
            if not sym:
                continue
            rows.append({
                "kind": "watch", "code": sym,
                "name": str(entry.get("name") or "").strip() or sym,
                "category_keys": ("zx",), "recommand": "",
                "pe": None, "pe_pct": None, "pb": None, "pb_pct": None,
                "xilv": None, "xilv_pct": None, "roe": None,
                "ytd": self._symbol_ytd(sym),
                "insufficient": False, "start_date": "", "stale": False,
                "update_time": "", "not_applicable": True, "desc": "自选",
                "source": "watchlist", "fetched_at": "",
            })
        return rows

    def _portfolio_rows(self) -> list[dict]:
        try:
            items = PortfolioStore().list()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取组合失败：%s", exc)
            return []
        rows = []
        for p in items:
            members = [m for m in (p.get("members") or []) if isinstance(m, dict)]
            pairs = []
            for m in members:
                w = as_float(m.get("weight")) or 0.0
                if w <= 0:
                    continue
                pairs.append((w, self._symbol_ytd(str(m.get("symbol") or ""))))
            cash = as_float(p.get("cash")) or 0.0
            if pairs and cash > 0:
                pairs.append((cash, 0.0))      # 现金权重贡献 0 收益，但计入总权重
            ytd = weighted_ytd(pairs) if pairs else None
            rows.append({
                "kind": "portfolio", "code": "自建组合",
                "name": str(p.get("name") or "未命名组合"),
                "category_keys": ("zuhe",), "recommand": "",
                "pe": None, "pe_pct": None, "pb": None, "pb_pct": None,
                "xilv": None, "xilv_pct": None, "roe": None,
                "ytd": ytd,
                "insufficient": False, "start_date": "", "stale": False,
                "update_time": "", "not_applicable": True, "desc": "组合",
                "members": len(members),
                "source": "portfolio", "fetched_at": "",
            })
        return rows
