"""指数估值快照取数（★2.43 / INDEX-VALUATION P0）。

【定位】只负责“从外部源取回 6 类指数当前估值快照并规范化”，不落盘、不依赖 Qt。
当前 Provider 使用 `ReferenceIndexValuationProvider`（参考站公开接口，2026-12-17 实测）：
  · GET {base}/index-valuation?category=jx|gm|hy|cl|zt|jw
  · 一次请求返回该分类全部指数当前 PE/PB/股息率/ROE/分位/更新日/荐PB 等；
  · 6 次请求即可覆盖首期 190 只指数，不需要每只拉 10 年历史（详情页后续再按需拉历史）。
用户 2026-12-17 已明确：数据合法性/来源由后续统一处理；Provider 隔离在本模块，
以后换官方/自算/离线包只改这里，不动 UI/计算。
"""
from __future__ import annotations

import logging
import time

import pandas as pd
import requests

from core.index_valuation import as_float
from core.index_valuation_quality import sanitize_metric_value
from data import index_registry

logger = logging.getLogger(__name__)

__all__ = [
    "API_BASE", "SOURCE_NAME", "SNAPSHOT_COLUMNS", "IndexValuationFetchError",
    "ReferenceIndexValuationProvider", "ProviderChain",
    "normalize_snapshot_rows", "snapshot_frame", "rows_from_frame",
    "snapshot_data_date", "api_covered_codes", "merge_partial_snapshot_rows",
]

API_BASE = "https://ai2.jiucaishuo.com/api"
SOURCE_NAME = "参考站公开接口"

SNAPSHOT_COLUMNS = [
    "code", "name", "kind", "category_keys", "recommand",
    "pe", "pe_pct", "pb", "pb_pct", "xilv", "xilv_pct", "roe", "ytd",
    "insufficient", "start_date", "stale", "update_time",
    "not_applicable", "desc", "source", "fetched_at",
]
_METRIC_FIELDS = ("pe", "pe_pct", "pb", "pb_pct", "xilv", "xilv_pct", "roe")


class IndexValuationFetchError(RuntimeError):
    """取数失败（网络/回包异常/数据不完整）；调用方应保留旧缓存并提示用户。"""


class ReferenceIndexValuationProvider:
    """参考站公开接口 Provider：一次取 6 个分类的当前快照。"""

    source_name = SOURCE_NAME

    def __init__(self, base_url: str = API_BASE, timeout: float = 20.0,
                 session: requests.Session | None = None):
        self.base_url = str(base_url or API_BASE).rstrip("/")
        self.timeout = float(timeout)
        self._session = session

    def _get(self, path: str, params: dict | None = None):
        sess = self._session or requests
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Jian/2.43",
            "Referer": "https://h5-ai.jiucaishuo.com/indicators?tab=index",
        }
        try:
            resp = sess.get(self.base_url + path, params=params or None,
                            timeout=self.timeout, headers=headers)
        except Exception as exc:  # noqa: BLE001 —— 统一包装成可展示的中文错误
            raise IndexValuationFetchError(
                f"请求失败（{type(exc).__name__}）：{str(exc)[:120]}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise IndexValuationFetchError(
                f"接口返回 HTTP {getattr(resp, 'status_code', '?')}")
        try:
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            raise IndexValuationFetchError("接口返回不是合法 JSON") from exc

    def fetch_categories(self) -> list[dict]:
        """返回 [{key, rows}]；任何分类失败即抛错（避免把残缺快照写成完整）。"""
        blocks = []
        for key in index_registry.INDEX_CATEGORY_KEYS:
            payload = self._get("/index-valuation", {"category": key})
            rows = payload.get("rows") if isinstance(payload, dict) else None
            if not isinstance(rows, list) or not rows:
                label = index_registry.CATEGORY_LABELS.get(key, key)
                raise IndexValuationFetchError(f"分类「{label}」返回为空或不完整")
            blocks.append({"key": key, "rows": rows})
        return blocks

    def fetch_history(self, code: str, metric: str = "pe",
                      years: int = 10) -> list[dict]:
        """参考站历史接口：返回 series（date/value/close），供阶段 A 历史回填。"""
        payload = self._get("/index-valuation/history", {
            "code": str(code or "").strip(),
            "metric": str(metric or "pe").strip().lower(),
            "years2": int(years),
        })
        series = payload.get("series") if isinstance(payload, dict) else None
        if not isinstance(series, list) or not series:
            raise IndexValuationFetchError(
                f"历史接口返回为空（{code}/{metric}）")
        return series

    def fetch_constituents(self, code: str) -> dict:
        """参考站成分股接口：返回 gp.list（成分股/权重/行情）与 hy.sw_category（申万分布）。"""
        code = str(code or "").strip()
        if not code:
            raise IndexValuationFetchError("缺少指数代码（无法获取成分股）")
        payload = self._get("/index-valuation/constituents", {"code": code})
        if not isinstance(payload, dict) or not payload:
            raise IndexValuationFetchError(f"成分股接口返回为空（{code}）")
        return payload

    def fetch_funds(self, code: str) -> dict:
        """参考站关联基金接口：返回 hot/all/etf/cw_fund 四组（含 main_code 合并标识）。"""
        code = str(code or "").strip()
        if not code:
            raise IndexValuationFetchError("缺少指数代码（无法获取关联基金）")
        payload = self._get("/index-valuation/funds", {"code": code})
        if not isinstance(payload, dict) or not payload:
            raise IndexValuationFetchError(f"关联基金接口返回为空（{code}）")
        return payload


class ProviderChain:
    """多源 Provider 链（阶段 A 框架）：按优先级依次尝试，全部失败才抛错。

    当前内置链只有参考站主源（其余公开源字段不全/历史太短，待后续按 §4.5 接入校验或
    备源）；但服务层/测试已按多源链工作：任一 Provider 失败自动切下一个，并在快照/元数据
    里记录**实际成功的 source**，绝不混源。
    """

    source_name = "多源链"

    def __init__(self, providers):
        self.providers = [p for p in (providers or []) if p is not None]
        self.last_source_name = ""
        self.last_errors: list[str] = []
        self.last_partial_coverage = False

    def fetch_categories(self) -> list[dict]:
        errors = []
        for provider in self.providers:
            name = str(getattr(provider, "source_name", "") or type(provider).__name__)
            try:
                blocks = provider.fetch_categories()
                if not blocks:
                    raise IndexValuationFetchError("返回为空")
                self.last_source_name = name
                self.last_errors = errors
                self.last_partial_coverage = bool(
                    getattr(provider, "partial_coverage", False))
                return blocks
            except Exception as exc:  # noqa: BLE001 —— 主源失败切下一个
                msg = f"{name}: {str(exc)[:160]}"
                errors.append(msg)
                logger.warning("指数估值 Provider 失败，尝试下一个：%s", msg)
        self.last_source_name = ""
        self.last_errors = errors
        self.last_partial_coverage = False
        reason = "；".join(errors) if errors else "未配置任何数据源 Provider"
        raise IndexValuationFetchError(f"所有数据源均失败（{reason}）")

    def fetch_history(self, code: str, metric: str = "pe",
                      years: int = 10) -> list[dict]:
        errors = []
        for provider in self.providers:
            fn = getattr(provider, "fetch_history", None)
            if not callable(fn):
                continue
            name = str(getattr(provider, "source_name", "") or type(provider).__name__)
            try:
                return fn(code, metric, years)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {str(exc)[:120]}")
        detail = "；".join(errors) if errors else "Provider 未实现 fetch_history"
        raise IndexValuationFetchError(f"历史回填失败（{code}/{metric}）：{detail}")

    def fetch_constituents(self, code: str) -> dict:
        errors = []
        for provider in self.providers:
            fn = getattr(provider, "fetch_constituents", None)
            if not callable(fn):
                continue
            name = str(getattr(provider, "source_name", "") or type(provider).__name__)
            try:
                return fn(code)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {str(exc)[:120]}")
        detail = "；".join(errors) if errors else "Provider 未实现 fetch_constituents"
        raise IndexValuationFetchError(f"成分股获取失败（{code}）：{detail}")

    def fetch_funds(self, code: str) -> dict:
        errors = []
        for provider in self.providers:
            fn = getattr(provider, "fetch_funds", None)
            if not callable(fn):
                continue
            name = str(getattr(provider, "source_name", "") or type(provider).__name__)
            try:
                return fn(code)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {str(exc)[:120]}")
        detail = "；".join(errors) if errors else "Provider 未实现 fetch_funds"
        raise IndexValuationFetchError(f"关联基金获取失败（{code}）：{detail}")


def _as_text(v) -> str:
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except Exception:  # noqa: BLE001
        pass
    return str(v).strip()


def _as_bool(v, default: bool = False) -> bool:
    try:
        if pd.isna(v):
            return default
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y")
    return bool(v)


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def normalize_snapshot_rows(api_blocks, registry_rows=None, *,
                            source: str = SOURCE_NAME,
                            fetched_at: str | None = None) -> list[dict]:
    """把 API 各分类行与静态注册表合并为统一行模型（190 只指数，顺序按注册表）。

    · 分类归属/荐PB/荐股息以注册表为准（照抄参考站归属后固定）；
    · 不适用行（债券/混合等）的 PE/PB/股息率/分位/ROE 一律置 None（不把 0 当数据）；
    · 缺失快照的指数保留行但数值为 None（UI 显示 `—`），不删除、不猜。
    """
    api_by_code: dict[str, dict] = {}
    for block in (api_blocks or []):
        for raw in (block or {}).get("rows") or []:
            if not isinstance(raw, dict):
                continue
            code = _as_text(raw.get("code"))
            if code and code not in api_by_code:
                api_by_code[code] = raw

    regs = list(registry_rows if registry_rows is not None else index_registry.all_indices())
    stamp = fetched_at or _now_str()
    out: list[dict] = []
    for reg in regs:
        code = _as_text(reg.get("code"))
        if not code:
            continue
        raw = api_by_code.get(code) or {}
        desc_raw = _as_text(raw.get("desc"))
        not_applicable = _as_bool(raw.get("not_applicable")) or (desc_raw == "估值不适用")
        recommand = _as_text(reg.get("recommand")) or _as_text(raw.get("recommand")).lower()

        def _metric(key: str):
            if not raw or not_applicable:
                return None
            if key in ("pe", "pb", "xilv", "roe"):
                return sanitize_metric_value(key, raw.get(key))
            return as_float(raw.get(key))

        row = {
            "code": code,
            "name": _as_text(reg.get("name")) or _as_text(raw.get("name")) or code,
            "kind": "index",
            "category_keys": tuple(reg.get("category_keys") or ()),
            "recommand": recommand,
            "pe": _metric("pe"),
            "pe_pct": _metric("pe_pct"),
            "pb": _metric("pb"),
            "pb_pct": _metric("pb_pct"),
            "xilv": _metric("xilv"),
            "xilv_pct": _metric("xilv_pct"),
            "roe": _metric("roe"),
            "ytd": as_float(raw.get("ytd")) if raw else None,
            "insufficient": _as_bool(raw.get("insufficient")),
            "start_date": _as_text(raw.get("start_date")),
            "stale": _as_bool(raw.get("stale")),
            "update_time": _as_text(raw.get("update_time")),
            "not_applicable": bool(not_applicable),
            "desc": "估值不适用" if not_applicable else desc_raw,
            "source": source,
            "fetched_at": stamp,
        }
        # 与历史表一致的占位 0 规则：核心指标全空且股息率=0 ⇒ 股息率也是占位，不冒充“无分红”
        if (row["xilv"] == 0 and row["pe"] is None and row["pb"] is None
                and row["roe"] is None):
            row["xilv"] = None
        out.append(row)
    return out


def snapshot_frame(rows: list[dict]) -> pd.DataFrame:
    """统一行 → 落盘 DataFrame（category_keys 存逗号字符串）。"""
    records = []
    for row in (rows or []):
        rec = {k: row.get(k) for k in SNAPSHOT_COLUMNS}
        cats = rec.get("category_keys")
        rec["category_keys"] = ",".join(cats) if isinstance(cats, (list, tuple)) else _as_text(cats)
        for key in SNAPSHOT_COLUMNS:
            if key not in rec:
                rec[key] = None
        records.append(rec)
    return pd.DataFrame(records, columns=SNAPSHOT_COLUMNS)


def rows_from_frame(df: pd.DataFrame | None) -> list[dict]:
    """落盘 DataFrame → 统一行（空表/坏表返回 []，坏行跳过自己）。"""
    if df is None or len(df) == 0:
        return []
    out = []
    for rec in df.to_dict("records"):
        code = _as_text(rec.get("code"))
        if not code:
            continue
        cats = [c.strip() for c in _as_text(rec.get("category_keys")).split(",") if c.strip()]
        row = {
            "code": code,
            "name": _as_text(rec.get("name")) or code,
            "kind": _as_text(rec.get("kind")) or "index",
            "category_keys": tuple(cats),
            "recommand": _as_text(rec.get("recommand")).lower(),
            "pe": sanitize_metric_value("pe", rec.get("pe")),
            "pe_pct": as_float(rec.get("pe_pct")),
            "pb": sanitize_metric_value("pb", rec.get("pb")),
            "pb_pct": as_float(rec.get("pb_pct")),
            "xilv": sanitize_metric_value("xilv", rec.get("xilv")),
            "xilv_pct": as_float(rec.get("xilv_pct")),
            "roe": sanitize_metric_value("roe", rec.get("roe")),
            "ytd": as_float(rec.get("ytd")),
            "insufficient": _as_bool(rec.get("insufficient")),
            "start_date": _as_text(rec.get("start_date")),
            "stale": _as_bool(rec.get("stale")),
            "update_time": _as_text(rec.get("update_time")),
            "not_applicable": _as_bool(rec.get("not_applicable")),
            "desc": _as_text(rec.get("desc")),
            "source": _as_text(rec.get("source")),
            "fetched_at": _as_text(rec.get("fetched_at")),
        }
        if (row["xilv"] == 0 and row["pe"] is None and row["pb"] is None
                and row["roe"] is None):
            row["xilv"] = None
        out.append(row)
    return out


def api_covered_codes(api_blocks) -> set[str]:
    """本次 API 回包实际覆盖到的指数代码集合。"""
    out: set[str] = set()
    for block in (api_blocks or []):
        for raw in (block or {}).get("rows") or []:
            if not isinstance(raw, dict):
                continue
            code = _as_text(raw.get("code"))
            if code:
                out.add(code)
    return out


_METRIC_KEYS = ("pe", "pb", "xilv", "roe")


def merge_partial_snapshot_rows(new_rows: list[dict], prev_rows: list[dict],
                                covered_codes) -> list[dict]:
    """部分覆盖备源合并：覆盖到的指数用新行；未覆盖/新行全空的保留上次成功快照。

    · 保留的旧行标 `stale=True`（数据日期不随本次更新推进，UI 会显示「更新于」旧日期）；
    · 不跨行/跨字段混源：覆盖行全部字段来自备源并带备源 source 标签，未覆盖行完全保留旧值；
    · 若无历史旧行（首次运行且主源失败）则保留新行（指标为空，诚实显示「—」）。
    """
    covered = {str(c) for c in (covered_codes or set())}
    prev_by: dict[str, dict] = {}
    for rec in (prev_rows or []):
        if not isinstance(rec, dict):
            continue
        code = _as_text(rec.get("code"))
        if code:
            prev_by[code] = rec
    out: list[dict] = []
    for row in (new_rows or []):
        row = dict(row)
        code = _as_text(row.get("code"))
        if code in covered and any(row.get(k) is not None for k in _METRIC_KEYS):
            out.append(row)
            continue
        prev = prev_by.get(code)
        if prev is None:
            out.append(row)
            continue
        old = dict(prev)
        old["stale"] = True
        out.append(old)
    return out


def snapshot_data_date(rows: list[dict]) -> str:
    """头部「数据截至」：取快照中最新的 update_time（无则用 fetched_at 日期）。"""
    dates = []
    for row in (rows or []):
        t = _as_text(row.get("update_time"))
        if len(t) >= 10:
            dates.append(t[:10])
    if dates:
        return max(dates)
    stamps = [_as_text(r.get("fetched_at"))[:10] for r in (rows or [])
              if len(_as_text(r.get("fetched_at"))) >= 10]
    return max(stamps) if stamps else ""
