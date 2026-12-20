"""指数估值服务门面（★2.43 / 2.44 阶段 A）：取数、快照+历史、状态与分类行。

【唯一出口】UI 不直接读 parquet / 不直接调外部接口；统一走本模块：
  · `load_snapshot()`：读本地快照 + 元数据（不存在 ⇒ ok=False，不报错）
  · `refresh()`：Provider 链抓 6 类快照 → 规范化 190 只指数 → 原子写快照 + 元数据
                + 按数据日期幂等追加 `index_valuation_history`；失败只更新元数据（保留旧快照）
  · `auto_refresh_due()`：是否该后台自动更新（打开即用 + 每日收盘定稿后一次 + 失败有限重试）
  · `backfill_history()`：用历史接口分批回填本地 10 年历史（阶段 A 底稿）
  · `list_category(key)`：静态分类过滤；`zx`/`zuhe` 仍按用户拍板只展示列表 + 今年收益。
"""
from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
from datetime import date, datetime, timedelta

from core.index_valuation import as_float, compute_ytd_return, main_metric, weighted_ytd
from core.index_valuation_detail import (
    align_row_with_context, build_percentile_context, percentile_rank,
)
from core.stock_valuation import SELF_CALC_SOURCE
from data import index_registry
from data.asset_codes import normalize_code
from data.index_valuation_backup import DanjuanIndexValuationProvider
from data.index_valuation_feed import (
    IndexValuationFetchError, ProviderChain, ReferenceIndexValuationProvider,
    SOURCE_NAME, api_covered_codes, merge_partial_snapshot_rows,
    normalize_snapshot_rows, rows_from_frame, snapshot_data_date, snapshot_frame,
)
from data.index_valuation_history import (
    HISTORY_METRICS, ZONE_INDEX_VALUATION_HISTORY, append_snapshot_history,
    backfill_history, history_summary, load_history,
)
from data.market_db import get_lake
from data.portfolio_store import PortfolioStore
from data.portfolio_valuation_self import (
    PortfolioValuationSelfService, ZONE_PORTFOLIO_VALUATION_SELF,
    portfolio_file_id,
)
from data.stock_valuation_service import (
    StockValuationService, ZONE_STOCK_VALUATION_SELF,
)
from data.watchlist_store import WatchlistStore

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_INDEX_VALUATION", "SNAPSHOT_NAME", "META_NAME", "INDEX_SETTLE_HOUR",
    "IndexValuationService", "registry_totals", "expected_settled_weekday",
    "is_snapshot_stale", "compute_snapshot_status",
]

ZONE_INDEX_VALUATION = "index_valuation"
SNAPSHOT_NAME = "snapshot"
META_NAME = "snapshot.meta.json"
# 参考站估值通常收盘后一段时间才定稿；17:00 之前把「应有数据日」算作上一工作日，
# 避免收盘前/刚收盘就把昨日数据误报成“陈旧”或做无意义刷新。
INDEX_SETTLE_HOUR = 17
AUTO_MAX_ATTEMPTS_PER_DAY = 2
AUTO_RETRY_MINUTES = 15


def registry_totals() -> dict:
    """静态注册表统计：唯一指数数、分类项总数、各分类数量（供页头/测试用）。"""
    counts = index_registry.category_counts()
    total_unique = len(index_registry.INDEX_ROWS)
    slots = sum(counts.get(k, 0) for k in index_registry.INDEX_CATEGORY_KEYS)
    return {"unique": total_unique, "slots": slots, "counts": counts}


def _lru_get(cache: dict, key):
    """读取并刷新键位置（命中即移到末端）；缺失返回 None。"""
    if key not in cache:
        return None
    val = cache.pop(key)
    cache[key] = val
    return val


def _lru_put(cache: dict, key, value, limit: int = 512) -> None:
    """写入缓存并仅在超过上限时淘汰最久未使用的单个键（不再整表清空）。"""
    if key in cache:
        cache.pop(key)
    cache[key] = value
    while len(cache) > max(1, int(limit)):
        cache.pop(next(iter(cache)))


# ---------------- 纯状态/时间判据（无 IO，便于测试注入 now） ----------------

def expected_settled_weekday(now: datetime | None = None) -> date:
    """最近一个“理论上已完成收盘定稿”的 A 股工作日（忽略法定节假日，仅作陈旧判据）。

    规则：当天 17:00 前 → 往前推一天；周末继续往前推到周五。
    """
    now = now or datetime.now()
    d = now.date()
    if now.time() < now.replace(hour=INDEX_SETTLE_HOUR, minute=0, second=0,
                                microsecond=0).time():
        d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d = d - timedelta(days=1)
    return d


def is_snapshot_stale(updated_at: str, now: datetime | None = None) -> bool:
    """数据日是否早于「应有数据日」。解析失败按不陈旧处理（不误报）。"""
    s = str(updated_at or "").strip()[:10]
    if len(s) != 10:
        return False
    try:
        d = date.fromisoformat(s)
    except ValueError:
        return False
    return d < expected_settled_weekday(now)


def compute_snapshot_status(updated_at: str, meta: dict | None,
                            now: datetime | None = None) -> str:
    """快照展示状态：missing / failed / stale / ok。

    failed 优先于 stale（最近一次更新失败但仍有旧缓存 ⇒ 状态条明说“沿用缓存”）。
    """
    meta = meta or {}
    if meta and meta.get("last_attempt_ok") is False:
        return "failed"
    if not updated_at:
        return "ok" if meta.get("last_success_at") else "missing"
    return "stale" if is_snapshot_stale(updated_at, now) else "ok"


def _parse_dt(value) -> datetime | None:
    s = str(value or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


# ---------------- meta 读写（与快照同目录 sidecar） ----------------

def _meta_path(lake) -> str:
    return os.path.join(lake.folder_of(ZONE_INDEX_VALUATION), META_NAME)


def load_meta(lake) -> dict:
    path = _meta_path(lake)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_meta(lake, meta: dict) -> bool:
    path = _meta_path(lake)
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".snapshot.meta_", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return True
    except OSError as exc:
        logger.warning("写入指数估值元数据失败：%s", exc)
        return False


class IndexValuationService:
    def __init__(self, lake=None, provider=None, providers=None, now_fn=None):
        self._lake = lake
        if providers is not None:
            self._provider = ProviderChain(providers)
        elif provider is not None:
            self._provider = provider
        else:
            # 主源参考站；主源全失败时自动回退蛋卷备源（部分覆盖，未覆盖指数保留旧快照）
            self._provider = ProviderChain([
                ReferenceIndexValuationProvider(),
                DanjuanIndexValuationProvider(),
            ])
        self._now_fn = now_fn
        self._ytd_cache: dict[tuple[str, str, float], float | None] = {}
        self._hist_cache: dict[str, tuple[float, object]] = {}
        self._ctx_cache: dict[str, tuple[float, dict]] = {}
        self._align_cache: dict[str, tuple[tuple, dict]] = {}
        self._rows_cache: dict[str, tuple[tuple, list[dict]]] = {}
        self._pilot_cache: dict = {"key": None, "value": []}
        self._maint_meta_cache: dict = {"key": None, "value": {}}
        self._stock_val: StockValuationService | None = None
        self._portfolio_val: PortfolioValuationSelfService | None = None

    def _now(self, now: datetime | None = None) -> datetime:
        if now is not None:
            return now
        if callable(self._now_fn):
            try:
                return self._now_fn()
            except Exception:  # noqa: BLE001
                pass
        return datetime.now()

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _source_name(self) -> str:
        return str(getattr(self._provider, "last_source_name", "")
                   or getattr(self._provider, "source_name", "") or SOURCE_NAME)

    # ---------------- 存储 / 刷新 ----------------
    def _empty_snapshot(self, meta: dict | None = None, now=None) -> dict:
        meta = meta or {}
        last_ok = bool(meta.get("last_attempt_ok", True)) if meta else True
        status = "missing"
        if meta.get("last_attempt_at") and not last_ok:
            status = "failed"
        return {
            "ok": False,
            "rows": [],
            "updated_at": "",
            "fetched_at": "",
            "source": str(meta.get("source") or ""),
            "counts": dict(index_registry.category_counts()),
            "reason": "尚未更新指数估值数据",
            "status": status,
            "is_stale": False,
            "last_attempt_at": str(meta.get("last_attempt_at") or ""),
            "last_attempt_ok": last_ok,
            "last_error": str(meta.get("last_error") or ""),
            "last_success_at": str(meta.get("last_success_at") or ""),
            "validation_status": str(meta.get("validation_status") or ""),
            "history_last_date": str(meta.get("history_last_date") or ""),
            "meta": meta,
        }

    def load_snapshot(self, now: datetime | None = None) -> dict:
        lake = self._lake_obj()
        now = self._now(now)
        meta = load_meta(lake)
        try:
            df = lake.load_data(ZONE_INDEX_VALUATION, SNAPSHOT_NAME)
        except Exception as exc:  # noqa: BLE001 —— 缓存坏不崩页面，按未更新处理
            logger.warning("读取指数估值快照失败：%s", exc)
            return self._empty_snapshot(meta, now)
        rows = rows_from_frame(df)
        if not rows:
            return self._empty_snapshot(meta, now)
        counts = {k: 0 for k, _ in index_registry.CATEGORY_ORDER}
        for row in rows:
            for key in row.get("category_keys") or ():
                if key in counts:
                    counts[key] += 1
        fetched = [str(r.get("fetched_at") or "") for r in rows if r.get("fetched_at")]
        sources = [str(r.get("source") or "") for r in rows if r.get("source")]
        updated_at = snapshot_data_date(rows)
        fetched_at = max(fetched) if fetched else ""
        last_success = str(meta.get("last_success_at") or fetched_at)
        last_attempt_at = str(meta.get("last_attempt_at") or fetched_at)
        last_attempt_ok = bool(meta.get("last_attempt_ok", True)) if meta else True
        last_error = str(meta.get("last_error") or "")
        stale = is_snapshot_stale(updated_at, now)
        status = ("failed" if (meta and meta.get("last_attempt_ok") is False)
                  else ("stale" if stale else "ok"))
        return {
            "ok": True,
            "rows": rows,
            "updated_at": updated_at,
            "fetched_at": fetched_at,
            "source": str(meta.get("source") or (sources[0] if sources else SOURCE_NAME)),
            "counts": counts,
            "reason": "",
            "status": status,
            "is_stale": stale,
            "last_attempt_at": last_attempt_at,
            "last_attempt_ok": last_attempt_ok,
            "last_error": last_error,
            "last_success_at": last_success,
            "validation_status": str(meta.get("validation_status") or "external_only"),
            "history_last_date": str(meta.get("history_last_date") or ""),
            "meta": meta,
        }

    def refresh(self, now: datetime | None = None) -> dict:
        """抓取并落盘快照/历史/元数据；失败只记失败元数据（旧缓存保持原样）并抛错。"""
        attempt_dt = self._now(now)
        attempt_str = attempt_dt.strftime("%Y-%m-%d %H:%M:%S")
        today = attempt_dt.date().isoformat()
        lake = self._lake_obj()
        prev = load_meta(lake)
        attempts = (int(prev.get("attempts_today") or 0) + 1
                    if str(prev.get("attempt_date") or "") == today else 1)
        try:
            blocks = self._provider.fetch_categories()
            source_name = self._source_name()
            partial = bool(getattr(self._provider, "last_partial_coverage", False))
            rows = normalize_snapshot_rows(blocks, source=source_name,
                                           fetched_at=attempt_str)
            covered: set[str] = set()
            if partial:
                # 备源只覆盖部分指数：未覆盖/全空的指数保留上次成功快照（旧行标 stale），不混源
                covered = api_covered_codes(blocks)
                prev_rows = rows_from_frame(lake.load_data(ZONE_INDEX_VALUATION,
                                                           SNAPSHOT_NAME))
                rows = merge_partial_snapshot_rows(rows, prev_rows, covered)
            if not rows:
                raise RuntimeError("指数估值数据为空（未写入缓存）")
            df = snapshot_frame(rows)
            if not lake.save_data(ZONE_INDEX_VALUATION, SNAPSHOT_NAME, df):
                raise RuntimeError("指数估值快照落盘失败")
            hist = {}
            try:
                hist_rows = ([r for r in rows
                              if str(r.get("code") or "").strip() in covered]
                             if partial else rows)
                hist = append_snapshot_history(lake, hist_rows, fetched_at=attempt_str)
            except Exception as exc:  # noqa: BLE001 —— 历史追加失败不否定本次快照
                logger.warning("追加指数估值历史失败（忽略）：%s", exc)
            meta = {
                "schema": 1,
                "source": source_name,
                "partial_backup": bool(partial),
                "covered_codes": len(covered) if partial else 0,
                "last_success_at": attempt_str,
                "as_of_date": snapshot_data_date(rows),
                "last_attempt_at": attempt_str,
                "last_attempt_ok": True,
                "last_error": "",
                "attempt_date": today,
                "attempts_today": attempts,
                "validation_status": "external_only",
                "history_last_date": str((hist or {}).get("latest_date")
                                         or prev.get("history_last_date") or ""),
                "history_codes": int((hist or {}).get("codes")
                                     or prev.get("history_codes") or 0),
            }
            save_meta(lake, meta)
            self._ytd_cache.clear()
            self._ctx_cache.clear()
            self._align_cache.clear()
            self._rows_cache.clear()
            # ★2.49 阶段 C 试点：刷新成功后顺手记录试点指数当日自算快照
            # （无成分缓存/无本地底稿时自动跳过；不阻断主刷新、不改变外部主源）
            self._record_self_calc_pilots(lake, "刷新成功")
            return self.load_snapshot(now=attempt_dt)
        except Exception as exc:
            meta = dict(prev) if prev else {}
            meta.update({
                "schema": 1,
                "source": str(meta.get("source") or self._source_name()),
                "last_attempt_at": attempt_str,
                "last_attempt_ok": False,
                "last_error": str(exc)[:300],
                "attempt_date": today,
                "attempts_today": attempts,
                "validation_status": str(meta.get("validation_status")
                                         or "external_only"),
            })
            meta.setdefault("last_success_at", "")
            meta.setdefault("as_of_date", "")
            save_meta(lake, meta)
            # ★2.61 D3：外部源断开导致刷新失败时，本地自算仍按本地底稿继续积累
            # （不依赖源站；失败/无缓存自动跳过，不改变外部主源状态机）
            self._record_self_calc_pilots(lake, "刷新失败后本地自算")
            raise

    def _record_self_calc_pilots(self, lake, phase: str) -> dict:
        """在当前线程用本地底稿记录自算试点快照（两路径共用；失败只告警不影响主流程）。"""
        try:
            from data.index_valuation_self import IndexValuationSelfService  # noqa: PLC0415
            res = IndexValuationSelfService(
                lake=lake, now_fn=self._now_fn).record_pilot_snapshots()
            if res:
                logger.info("自算试点记录（%s）：%s", phase, res)
            return res if isinstance(res, dict) else {}
        except Exception as exc:  # noqa: BLE001 —— 自算失败不影响指数估值主流程
            logger.warning("自算试点记录失败（%s，忽略）：%s", phase, exc)
            return {}

    # ---------------- 自动更新判据 ----------------
    def auto_refresh_due(self, snapshot: dict | None = None,
                         now: datetime | None = None) -> bool:
        """是否该在后台自动刷新（打开即用：先展示缓存；后台按收盘节奏静默补最新）。

        · 当日已成功更新 → 不重复；
        · 当日失败 → 最多重试 `AUTO_MAX_ATTEMPTS_PER_DAY` 次，两次至少间隔 15 分钟；
        · 无缓存 → 立即拉一次（周末也可，避免首次打开空白）；
        · 有缓存且已覆盖“应有数据日” → 不刷新；否则后台补一次。
        """
        now = self._now(now)
        snap = snapshot if isinstance(snapshot, dict) else self.load_snapshot(now=now)
        meta = snap.get("meta") or {}
        today = now.date().isoformat()
        last_attempt_date = str(meta.get("attempt_date")
                                or meta.get("last_attempt_at") or "")[:10]
        if meta:
            last_ok = bool(meta.get("last_attempt_ok", True))
            attempts = (int(meta.get("attempts_today") or 0)
                        if last_attempt_date == today else 0)
        else:
            last_ok, attempts = True, 0
        if last_attempt_date == today:
            if last_ok:
                return False
            if attempts >= AUTO_MAX_ATTEMPTS_PER_DAY:
                return False
            prev_dt = _parse_dt(meta.get("last_attempt_at"))
            if prev_dt is not None and now - prev_dt < timedelta(minutes=AUTO_RETRY_MINUTES):
                return False
            return True
        if not snap.get("ok"):
            return True
        if now.weekday() >= 5 and snap.get("ok"):
            return False
        updated = str(snap.get("updated_at") or "")
        return bool(updated and is_snapshot_stale(updated, now))

    def backfill_history(self, codes=None, metrics=HISTORY_METRICS, years: int = 10,
                         progress=None) -> dict:
        """用 Provider 历史接口回填 10 年本地历史（分批调用见 `codes`）。"""
        return backfill_history(self._lake_obj(), self._provider, codes=codes,
                                metrics=metrics, years=years, progress=progress)

    def history_summary(self) -> dict:
        return history_summary(self._lake_obj())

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
        rows = [dict(row) for row in snap.get("rows") or []
                if key in (row.get("category_keys") or ())]
        return self._apply_primary_sources(self._align_percentiles(rows))

    # ---------------- 主源状态（阶段 C：人工确认切换后读本地自算） ----------------
    def _read_primary_state(self, code: str) -> dict:
        try:
            from data.index_valuation_self import read_primary_state  # noqa: PLC0415
            return read_primary_state(self._lake_obj(), code)
        except Exception:  # noqa: BLE001
            return {}

    def _primary_states_map(self) -> dict | None:
        """一次列出已有主源状态 sidecar（避免对 190 行逐个尝试打开缺失文件）。

        返回 `{code: state}`；目录不可读时返回 None（调用方回退逐行读取）。
        不存在的 sidecar 与原逻辑等价：默认外部主源、不附加 primary_state。
        """
        try:
            from data.index_valuation_self import (  # noqa: PLC0415
                ZONE_INDEX_VALUATION_SELF, read_primary_state,
            )
        except Exception:  # noqa: BLE001
            return None
        lake = self._lake_obj()
        try:
            folder = lake.folder_of(ZONE_INDEX_VALUATION_SELF)
            names = os.listdir(folder)
        except Exception:  # noqa: BLE001
            return None
        out: dict = {}
        suffix = ".primary.json"
        for name in names:
            if not name.endswith(suffix):
                continue
            base = name[:-len(suffix)]
            if not base:
                continue
            st = read_primary_state(lake, base)
            if st:
                out[base] = st
        return out

    @staticmethod
    def _path_mtime(path: str) -> float:
        try:
            return float(os.path.getmtime(path))
        except OSError:
            return 0.0

    @staticmethod
    def _self_state_summary(st: dict) -> dict:
        return {
            "primary_source": str(st.get("primary_source") or "external"),
            "label": "",
            "switch_date": str(st.get("switch_date") or ""),
            "fallback": bool(st.get("fallback")),
            "fallback_reason": str(st.get("fallback_reason") or ""),
            "confirmed_at": str(st.get("confirmed_at") or ""),
            "last_audit_date": str(st.get("last_audit_date") or ""),
            "last_audit_at": str(st.get("last_audit_at") or ""),
            "validation_status": str(st.get("validation_status") or ""),
            "trailing_validated_days": int(st.get("trailing_validated_days") or 0),
        }

    def maintenance_meta(self) -> dict:
        """自算后台维护最近一次回执（按元数据文件 mtime 缓存，供页面 hover）。"""
        try:
            from data.self_calc_maintenance import (  # noqa: PLC0415
                META_NAME, ZONE_SELF_MAINT_META, SelfCalcMaintenanceService,
            )
            lake = self._lake_obj()
            path = os.path.join(lake.folder_of(ZONE_SELF_MAINT_META), META_NAME)
            key = (path, round(self._path_mtime(path), 6))
            if self._maint_meta_cache.get("key") == key:
                return dict(self._maint_meta_cache.get("value") or {})
            val = SelfCalcMaintenanceService(
                lake=lake, now_fn=self._now_fn).load_meta()
            val = dict(val or {})
            self._maint_meta_cache = {"key": key, "value": val}
            return dict(val)
        except Exception:  # noqa: BLE001
            return {}

    def pilot_primary_overview(self, codes=None) -> list[dict]:
        """试点/已切换指数的主源状态摘要（按 sidecar/自算历史 mtime 缓存；只读本地）。"""
        try:
            from data.index_valuation_self import (  # noqa: PLC0415
                ZONE_INDEX_VALUATION_SELF, pilot_codes, read_primary_state,
                primary_source_label, self_history_codes,
            )
        except Exception:  # noqa: BLE001
            return []
        lake = self._lake_obj()
        codes_list = [str(c or "").strip() for c in pilot_codes(codes)]
        if codes is None:
            # ★2.61 D3 自算扩面：默认概览同时展示本地已积累自算历史的指数
            for extra in self_history_codes(lake):
                if extra and extra not in codes_list:
                    codes_list.append(extra)
        codes_list = [c for c in codes_list if c]
        folder = lake.folder_of(ZONE_INDEX_VALUATION_SELF)
        key_parts = [tuple(codes_list)]
        for code in codes_list:
            safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in code)
            key_parts.append((
                code,
                round(self._path_mtime(os.path.join(folder, f"{safe}.primary.json")), 6),
                round(self._safe_mtime(lake, ZONE_INDEX_VALUATION_SELF, code), 6),
            ))
        cache_key = tuple(key_parts)
        if self._pilot_cache.get("key") == cache_key:
            return [dict(x) for x in (self._pilot_cache.get("value") or [])]
        out = []
        for code in codes_list:
            st = read_primary_state(lake, code)
            info = self._self_state_summary(st)
            info["code"] = code
            info["label"] = primary_source_label(st)
            try:
                df = lake.load_data(ZONE_INDEX_VALUATION_SELF, code)
                info["self_days"] = int(len(df)) if df is not None and not df.empty else 0
                info["self_last_date"] = (str(df["date"].max())[:10]
                                          if info["self_days"] and "date" in df.columns else "")
            except Exception:  # noqa: BLE001
                info["self_days"] = 0
                info["self_last_date"] = ""
            out.append(info)
        self._pilot_cache = {"key": cache_key, "value": [dict(x) for x in out]}
        return out

    def _apply_primary_sources(self, rows: list[dict]) -> list[dict]:
        """已人工确认切换为自算主源的指数：主表行改用本地自算最新值（外部继续校验/兜底）。

        · 自算最新日 >= 快照数据日 ⇒ 用自算值覆盖 PE/PB/股息率/ROE，分位按同一份本地历史
          对自算值重算；`source` 改为「本地自算 · 外部校验」；
        · 自算最新日滞后于外部快照（数据补齐失败）⇒ 沿用外部值并标注，等待自动回退/补齐；
        · 外部主源（含自动回退）⇒ 保持外部值；仅附带 `primary_source_label` 便于 hover 溯源。
        """
        lake = self._lake_obj()
        states = self._primary_states_map()
        out = []
        for row in rows or []:
            row = dict(row)
            code = str(row.get("code") or "").strip()
            if not code or str(row.get("kind") or "index") != "index":
                out.append(row)
                continue
            if states is not None:
                st = states.get(code)
                if not st:
                    out.append(row)
                    continue
            else:
                st = self._read_primary_state(code)
            if not st:
                out.append(row)
                continue
            if (str(st.get("primary_source") or "external") != "self_calc"
                    and not st.get("fallback") and not st.get("last_audit_at")):
                out.append(row)
                continue
            info = self._self_state_summary(st)
            try:
                from core.index_valuation_self import primary_source_label  # noqa: PLC0415
                info["label"] = primary_source_label(st)
            except Exception:  # noqa: BLE001
                info["label"] = str(st.get("primary_source") or "external")
            row["primary_state"] = info
            if info["primary_source"] == "self_calc":
                latest = {}
                try:
                    from data.index_valuation_self import ZONE_INDEX_VALUATION_SELF  # noqa: PLC0415
                    df = lake.load_data(ZONE_INDEX_VALUATION_SELF, code)
                    if df is not None and not df.empty and "date" in df.columns:
                        df = df.copy()
                        df["date"] = df["date"].astype(str).str.slice(0, 10)
                        df = df.sort_values("date")
                        latest = df.iloc[-1].to_dict()
                except Exception:  # noqa: BLE001
                    latest = {}
                self_date = str(latest.get("date") or "")[:10]
                snap_date = str(row.get("update_time") or "")[:10]
                self_vals = {k: as_float(latest.get(k)) for k in ("pe", "pb", "xilv", "roe")}
                if latest and self_date and (not snap_date or self_date >= snap_date) \
                        and any(v is not None for v in self_vals.values()):
                    row.update(self_vals)
                    row["not_applicable"] = False
                    row["stale"] = False
                    row["update_time"] = self_date
                    row["source"] = info["label"]
                    row["valuation_source"] = SELF_CALC_SOURCE
                    row["primary_source"] = "self_calc"
                    row["primary_source_label"] = info["label"]
                    row["primary_switch_date"] = info["switch_date"]
                    # 分位按本地历史（外部底稿）对自算值重算；样本不足则置空（不混用旧快照分位）
                    try:
                        mtime, hist = self._history_entry(code)
                        if hist is not None and len(hist):
                            ctx = self._percentile_context(code, mtime, hist)
                            series = (ctx or {}).get("series") or {}
                            new_src = {}
                            for metric in ("pe", "pb", "xilv"):
                                val = self_vals.get(metric)
                                vals = ((series.get(metric) or {}).get("vals") or [])
                                pct = (percentile_rank(val, vals)
                                       if (val is not None and len(vals) >= 20) else None)
                                row[f"{metric}_pct"] = pct
                                new_src[metric] = "history" if pct is not None else "missing"
                            row["pct_source"] = new_src
                            row["pct_source_main"] = new_src.get(
                                main_metric(row), "")
                            row["pct_recalc"] = {}
                    except Exception:  # noqa: BLE001
                        pass
                elif latest and self_date:
                    row["primary_source"] = "external"
                    row["primary_source_label"] = "外部源（自算主源数据滞后，沿用外部）"
                    row["primary_fallback"] = "self_lag"
                else:
                    row["primary_source"] = "external"
                    row["primary_source_label"] = "外部源（自算主源无最新值，沿用外部）"
                    row["primary_fallback"] = "self_missing"
            else:
                row["primary_source"] = "external"
                row["primary_source_label"] = info["label"]
                if info["fallback"]:
                    row["primary_fallback"] = "auto_fallback"
            out.append(row)
        return out

    # ---------------- 主列表分位对齐（★2.46 / 与详情头卡同 helper） ----------------
    def _history_entry(self, code: str):
        """返回 `(mtime, hist)`；同一 code 按历史文件 mtime 缓存。"""
        code = str(code or "").strip()
        if not code:
            return 0.0, None
        lake = self._lake_obj()
        try:
            mtime = float(lake.file_mtime(ZONE_INDEX_VALUATION_HISTORY, code))
        except Exception:  # noqa: BLE001
            mtime = 0.0
        hit = _lru_get(self._hist_cache, code)
        if hit is not None and hit[0] == mtime:
            return mtime, hit[1]
        if mtime > 0:
            try:
                hist = load_history(lake, code)
            except Exception:  # noqa: BLE001
                hist = None
        else:
            hist = None
        _lru_put(self._hist_cache, code, (mtime, hist))
        return mtime, hist

    def _history_for_alignment(self, code: str):
        return self._history_entry(code)[1]

    def _percentile_context(self, code: str, mtime: float, hist) -> dict:
        """按 code+mtime 缓存 10 年窗口的指标样本（多分类/多行复用）。"""
        hit = _lru_get(self._ctx_cache, code)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        ctx = build_percentile_context(hist, "10", already_clean=True)
        _lru_put(self._ctx_cache, code, (mtime, ctx))
        return ctx

    @staticmethod
    def _alignment_signature(row: dict, mtime: float) -> tuple:
        """对齐结果只依赖这些字段 + 历史文件 mtime；快照刷新/值变化自动失效。"""
        return (
            mtime,
            str(row.get("kind") or "index"),
            bool(row.get("not_applicable")),
            str(row.get("recommand") or ""),
            row.get("pe"), row.get("pe_pct"),
            row.get("pb"), row.get("pb_pct"),
            row.get("xilv"), row.get("xilv_pct"),
            str(row.get("update_time") or ""),
        )

    @staticmethod
    def _apply_cached_alignment(row: dict, fields: dict) -> dict:
        out = dict(row)
        out["pe_pct"] = fields.get("pe_pct")
        out["pb_pct"] = fields.get("pb_pct")
        out["xilv_pct"] = fields.get("xilv_pct")
        src = fields.get("pct_source")
        out["pct_source"] = dict(src) if isinstance(src, dict) else {}
        out["pct_source_main"] = str(fields.get("pct_source_main") or "")
        recalc = fields.get("pct_recalc")
        out["pct_recalc"] = dict(recalc) if isinstance(recalc, dict) else {}
        return out

    def _align_percentiles(self, rows: list[dict]) -> list[dict]:
        """本地历史重算 PE/PB/股息率分位；缺失/超差回退快照（pct_source 可追溯）。"""
        out = []
        for row in rows:
            if (str(row.get("kind") or "index") != "index"
                    or row.get("not_applicable")):
                row = dict(row)
                row.setdefault("pct_source", {})
                row.setdefault("pct_source_main", "")
                row.setdefault("pct_recalc", {})
                out.append(row)
                continue
            code = str(row.get("code") or "")
            mtime, hist = self._history_entry(code)
            if hist is None or len(hist) == 0:
                row = dict(row)
                row["pct_source"] = {"pe": "snapshot", "pb": "snapshot",
                                     "xilv": "snapshot"}
                row["pct_source_main"] = "snapshot"
                row["pct_recalc"] = {}
                out.append(row)
                continue
            sig = self._alignment_signature(row, mtime)
            cached = _lru_get(self._align_cache, code)
            if cached is not None and cached[0] == sig:
                out.append(self._apply_cached_alignment(row, cached[1]))
                continue
            ctx = self._percentile_context(code, mtime, hist)
            aligned = align_row_with_context(row, ctx)
            fields = {k: aligned.get(k) for k in (
                "pe_pct", "pb_pct", "xilv_pct", "pct_source",
                "pct_source_main", "pct_recalc")}
            _lru_put(self._align_cache, code, (
                sig, {k: dict(v) if isinstance(v, dict) else v
                      for k, v in fields.items()}))
            out.append(aligned)
        return out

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
                return _lru_get(self._ytd_cache, ck)
            df = lake.load_data(zone, sym)
            val = compute_ytd_return(df)
            _lru_put(self._ytd_cache, ck, val)
            return val
        except Exception as exc:  # noqa: BLE001 —— 单个标的缺数据不影响整表
            logger.debug("计算 %s 今年收益失败：%s", sym, exc)
            return None

    def _stock_valuation_service(self) -> StockValuationService:
        if self._stock_val is None:
            self._stock_val = StockValuationService(lake=self._lake_obj())
        return self._stock_val

    def _portfolio_valuation_service(self) -> PortfolioValuationSelfService:
        if self._portfolio_val is None:
            self._portfolio_val = PortfolioValuationSelfService(
                lake=self._lake_obj(), now_fn=self._now_fn)
        return self._portfolio_val

    @staticmethod
    def _apply_self_calc_row(row: dict, res: dict | None) -> dict:
        """把个股自算结果填入行模型；无任何有效指标时保持占位不变。"""
        if not isinstance(res, dict):
            return row
        if not any(res.get(k) is not None for k in ("pe", "pb", "roe", "xilv")):
            return row
        for key in ("pe", "pe_pct", "pb", "pb_pct", "xilv", "xilv_pct", "roe"):
            row[key] = res.get(key)
        row["not_applicable"] = False
        row["valuation_source"] = SELF_CALC_SOURCE
        row["source"] = SELF_CALC_SOURCE
        row["update_time"] = str(res.get("date") or res.get("price_date") or "")
        row["stale"] = False
        row["valuation_detail"] = {
            "price": res.get("price"), "report_date": res.get("report_date"),
            "history_n": int(res.get("history_n") or 0),
            "reason": str(res.get("reason") or ""),
        }
        return row

    @staticmethod
    def _safe_mtime(lake, zone: str, filename: str) -> float:
        try:
            return float(lake.file_mtime(zone, filename))
        except Exception:  # noqa: BLE001
            return 0.0

    def _valuation_data_signature(self, symbols: list[str]) -> tuple:
        """自算/今年收益依赖的数据文件签名（不复权日线、自算历史、财报、行情日线）。"""
        lake = self._lake_obj()
        sym_sig = []
        for sym in sorted({str(s).strip() for s in symbols if str(s).strip()}):
            try:
                zone = lake.daily_zone_for(sym)
                daily_mt = self._safe_mtime(lake, zone, sym)
            except Exception:  # noqa: BLE001
                daily_mt = 0.0
            sym_sig.append((
                sym,
                daily_mt,
                self._safe_mtime(lake, "kline_daily_raw", sym),
                self._safe_mtime(lake, ZONE_STOCK_VALUATION_SELF, sym),
                self._safe_mtime(lake, "dividend_event", sym),
            ))
        report_sig = []
        try:
            for q in lake.list_zone("fin_report"):
                report_sig.append((q, self._safe_mtime(lake, "fin_report", q)))
        except Exception:  # noqa: BLE001
            pass
        return tuple(sym_sig), tuple(report_sig)

    def _watch_rows(self) -> list[dict]:
        try:
            entries = WatchlistStore().entries_all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取自选股失败：%s", exc)
            return []
        symbols = [str(e.get("symbol") or "").strip() for e in entries]
        sig = (
            tuple((str(e.get("symbol") or ""), str(e.get("name") or ""))
                  for e in entries),
            self._valuation_data_signature(symbols),
        )
        hit = self._rows_cache.get("zx")
        if hit is not None and hit[0] == sig:
            return copy.deepcopy(hit[1])
        vals: dict[str, dict] = {}
        if symbols:
            try:
                vals = self._stock_valuation_service().latest_valuations(
                    symbols, record=True)
            except Exception as exc:  # noqa: BLE001
                logger.warning("自选股自算估值失败：%s", exc)
                vals = {}
        rows = []
        for entry in entries:
            sym = str(entry.get("symbol") or "").strip()
            if not sym:
                continue
            row = {
                "kind": "watch", "code": sym,
                "name": str(entry.get("name") or "").strip() or sym,
                "category_keys": ("zx",), "recommand": "",
                "pe": None, "pe_pct": None, "pb": None, "pb_pct": None,
                "xilv": None, "xilv_pct": None, "roe": None,
                "ytd": self._symbol_ytd(sym),
                "insufficient": False, "start_date": "", "stale": False,
                "update_time": "", "not_applicable": True, "desc": "自选",
                "source": "watchlist", "fetched_at": "",
            }
            key = normalize_code(sym) or sym
            rows.append(self._apply_self_calc_row(row, vals.get(key) or vals.get(sym)))
        self._rows_cache["zx"] = (sig, copy.deepcopy(rows))
        return rows

    def _portfolio_rows(self) -> list[dict]:
        try:
            items = PortfolioStore().list()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取组合失败：%s", exc)
            return []
        all_syms: list[str] = []
        for p in items:
            for m in (p.get("members") or []):
                if isinstance(m, dict):
                    all_syms.append(str(m.get("symbol") or "").strip())
        port_sig = tuple(
            (str(p.get("id") or ""), str(p.get("name") or ""), str(p.get("cash")),
             tuple((str(m.get("symbol") or ""), str(m.get("weight")),
                    str(m.get("name") or ""))
                   for m in (p.get("members") or []) if isinstance(m, dict)))
            for p in items)
        lake = self._lake_obj()
        hist_sig = tuple(
            (str(p.get("id") or ""),
             self._safe_mtime(lake, ZONE_PORTFOLIO_VALUATION_SELF,
                              portfolio_file_id(p.get("id") or "")))
            for p in items)
        sig = (port_sig, self._valuation_data_signature(all_syms), hist_sig)
        hit = self._rows_cache.get("zuhe")
        if hit is not None and hit[0] == sig:
            return copy.deepcopy(hit[1])
        vals: dict[str, dict] = {}
        if all_syms:
            try:
                vals = self._stock_valuation_service().latest_valuations(
                    all_syms, record=True)
            except Exception as exc:  # noqa: BLE001
                logger.warning("组合成分自算估值失败：%s", exc)
                vals = {}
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
            row = {
                "kind": "portfolio", "code": "自建组合",
                "portfolio_id": str(p.get("id") or ""),
                "name": str(p.get("name") or "未命名组合"),
                "category_keys": ("zuhe",), "recommand": "",
                "pe": None, "pe_pct": None, "pb": None, "pb_pct": None,
                "xilv": None, "xilv_pct": None, "roe": None,
                "ytd": ytd,
                "insufficient": False, "start_date": "", "stale": False,
                "update_time": "", "not_applicable": True, "desc": "组合",
                "members": len(members),
                "source": "portfolio", "fetched_at": "",
            }
            agg = self._stock_valuation_service().aggregate_components(vals, members)
            if any(agg.get(k) is not None for k in ("pe", "pb", "roe", "xilv")):
                for key in ("pe", "pb", "xilv", "roe"):
                    row[key] = agg.get(key)
                used_dates = []
                for m in members:
                    sym = str(m.get("symbol") or "").strip()
                    r = vals.get(normalize_code(sym) or sym) or {}
                    if r.get("date"):
                        used_dates.append(str(r["date"]))
                update_time = max(used_dates) if used_dates else ""
                row["not_applicable"] = False
                row["valuation_source"] = SELF_CALC_SOURCE
                row["source"] = SELF_CALC_SOURCE
                row["update_time"] = update_time
                row["stale"] = False
                # 组合级自算历史（按日幂等）+ 组合自身分位（≥20 个交易日才展示）
                pid = str(p.get("id") or "")
                psvc = self._portfolio_valuation_service()
                rec_status = psvc.record_snapshot(pid, update_time, agg)
                enriched = psvc.with_percentiles(pid, agg)
                for pct_key in ("pe_pct", "pb_pct", "xilv_pct"):
                    row[pct_key] = enriched.get(pct_key)
                row["valuation_detail"] = {
                    "components": int(agg.get("components") or 0),
                    "pe_count": int(agg.get("pe_count") or 0),
                    "pb_count": int(agg.get("pb_count") or 0),
                    "roe_count": int(agg.get("roe_count") or 0),
                    "xilv_count": int(agg.get("xilv_count") or 0),
                    "history_n": int(enriched.get("history_n") or 0),
                    "history_record": rec_status,
                    "reason": "组合自算：亏损/净资产为负成员在对应指标剔除并重新归一权重"
                              "（组合分位按组合自身自算历史重算，≥20 个交易日才展示）",
                }
            rows.append(row)
        self._rows_cache["zuhe"] = (sig, copy.deepcopy(rows))
        return rows
