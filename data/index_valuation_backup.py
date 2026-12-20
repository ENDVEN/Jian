"""指数估值备源 Provider（蛋卷指数估值公开接口，★2.60 / 数据源多样化 D2）。

【定位】独立于参考站主源的**部分覆盖备源**：只在主源全部失败时由 `ProviderChain`
回退使用，绝不在主源正常时混用。覆盖蛋卷公开列表中的约 60 只宽基/行业/主题指数，
映射到本软件注册表代码后输出与主源同构的行模型字段：
  · pe / pb（<=0 视为缺失 → None，不填 0）；
  · roe（小数口径；0 视为缺失）；
  · yeild（小数，如 0.0287）→ xilv 百分数（2.87）；
  · pe_percentile / pb_percentile（0~1）→ ×100；
  · update_time 取 `ts` 毫秒时间戳（Asia/Shanghai 日期）；无股息率分位（xilv_pct=None）；
  · 行 source 统一标记「蛋卷基金估值（备源）」；`partial_coverage=True` 告诉服务层：
    未覆盖的指数保留上次成功快照（由服务层 merge，不在这里处理）。
【纪律】不联网写盘、不依赖 Qt；任何网络/回包异常抛错由上层保留旧缓存；
本模块只作为备源，不作为主源，不承诺与主源口径完全一致（来源标签已区分）。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

logger = logging.getLogger(__name__)

__all__ = [
    "DANJUAN_API_URL", "DANJUAN_SOURCE_NAME", "DanjuanFetchError",
    "DanjuanIndexValuationProvider", "danjuan_code_to_registry_code",
    "normalize_danjuan_items",
]

DANJUAN_API_URL = "https://danjuanfunds.com/djapi/index_eva/dj"
DANJUAN_SOURCE_NAME = "蛋卷基金估值（备源）"
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
_CN_TZ = timezone(timedelta(hours=8))


class DanjuanFetchError(RuntimeError):
    """蛋卷备源取数失败（网络/回包异常/为空）；上层应保留旧快照。"""


def _registry_code_map() -> dict[str, str]:
    """本软件注册表代码的大小写无关索引（返回注册表原始写法）。"""
    from data import index_registry  # noqa: PLC0415

    out: dict[str, str] = {}
    for code, _name, _cats, _rec in index_registry.INDEX_ROWS:
        raw = str(code or "").strip()
        if raw:
            out.setdefault(raw.upper(), raw)
    return out


def danjuan_code_to_registry_code(code: str,
                                  registry_codes: dict[str, str] | None = None) -> str:
    """蛋卷 `index_code`（如 SH000300 / CSI930713 / HKHSI）→ 本软件注册表代码。

    匹配不到返回空串（由调用方忽略该条，不猜测）。
    """
    raw = str(code or "").strip().upper()
    if not raw:
        return ""
    if raw.startswith("SH") and raw[2:].isdigit():
        cand = raw[2:] + ".SH"
    elif raw.startswith("SZ") and raw[2:].isdigit():
        cand = raw[2:] + ".SZ"
    elif raw.startswith("CSI") and len(raw) > 3:
        cand = raw[3:] + ".CSI"
    elif raw == "HKHSI":
        cand = "HSI.HI"
    elif raw == "HKHSTECH":
        cand = "HSTECH.HI"
    elif raw == "HKHSCEI":
        cand = "HSCEI.HI"
    elif raw == "NDX":
        cand = "NDX.GI"
    elif raw == "SP500":
        cand = "SPX.GI"
    elif raw == "GDAXI":
        cand = "GDAXI.GI"
    elif raw == "SPHCMSHP":
        cand = "SPHCMSHP.SPI"
    elif raw == "FCHI":
        cand = "FCHI.GI"
    elif raw == "FTSE":
        cand = "FTSE.GI"
    elif raw == "N225":
        cand = "N225.GI"
    elif raw == "KS11":
        cand = "KS11.GI"
    else:
        return ""
    cmap = registry_codes if registry_codes is not None else _registry_code_map()
    return cmap.get(cand, "")


def _num_or_none(v) -> float | None:
    try:
        if v is None:
            return None
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    return x


def _ts_to_date(ts) -> str:
    x = _num_or_none(ts)
    if x is None or x <= 0:
        return ""
    try:
        sec = x / 1000.0 if x > 1e11 else x
        return datetime.fromtimestamp(sec, tz=_CN_TZ).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""


def normalize_danjuan_items(items, *, fetched_at: str = "") -> list[dict]:
    """蛋卷原始 items → 主源同构行列表（只保留能映射到注册表且至少一项有效的指数）。"""
    cmap = _registry_code_map()
    out: list[dict] = []
    seen: set[str] = set()
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        code = danjuan_code_to_registry_code(raw.get("index_code"), cmap)
        if not code or code in seen:
            continue
        pe = _num_or_none(raw.get("pe"))
        pb = _num_or_none(raw.get("pb"))
        roe = _num_or_none(raw.get("roe"))
        yeild = _num_or_none(raw.get("yeild"))
        pe = pe if (pe is not None and pe > 0) else None
        pb = pb if (pb is not None and pb > 0) else None
        roe = roe if (roe is not None and roe != 0) else None
        xilv = (round(yeild * 100.0, 4) if (yeild is not None and yeild > 0)
                else None)
        if pe is None and pb is None and roe is None and xilv is None:
            continue  # 全空占位不覆盖旧快照
        pe_pct = _num_or_none(raw.get("pe_percentile"))
        pb_pct = _num_or_none(raw.get("pb_percentile"))
        pe_pct = round(pe_pct * 100.0, 2) if (pe is not None and pe_pct is not None
                                             and pe_pct >= 0) else None
        pb_pct = round(pb_pct * 100.0, 2) if (pb is not None and pb_pct is not None
                                             and pb_pct >= 0) else None
        seen.add(code)
        out.append({
            "code": code,
            "name": str(raw.get("name") or ""),
            "pe": round(pe, 4) if pe is not None else None,
            "pe_pct": pe_pct,
            "pb": round(pb, 4) if pb is not None else None,
            "pb_pct": pb_pct,
            "xilv": xilv,
            "xilv_pct": None,
            "roe": round(roe, 6) if roe is not None else None,
            "ytd": None,
            "insufficient": False,
            "start_date": "",
            "stale": False,
            "update_time": _ts_to_date(raw.get("ts") or raw.get("updated_at")),
            "not_applicable": False,
            "desc": "",
            "recommand": "",
            "fetched_at": str(fetched_at or ""),
        })
    return out


class DanjuanIndexValuationProvider:
    """蛋卷指数估值备源 Provider（部分覆盖；主源全部失败时由 ProviderChain 回退）。"""

    source_name = DANJUAN_SOURCE_NAME
    partial_coverage = True

    def __init__(self, api_url: str = DANJUAN_API_URL, timeout: float = 15.0,
                 session=None, fetcher=None):
        self.api_url = str(api_url or DANJUAN_API_URL)
        self.timeout = float(timeout)
        self._session = session
        self._fetcher = fetcher

    def _fetch_payload(self) -> dict:
        if callable(self._fetcher):
            return self._fetcher()
        try:
            sess = self._session or __import__("requests")
            resp = sess.get(self.api_url, timeout=self.timeout,
                            headers={"User-Agent": _UA})
        except Exception as exc:  # noqa: BLE001
            raise DanjuanFetchError(
                f"蛋卷备源请求失败（{type(exc).__name__}）：{str(exc)[:120]}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise DanjuanFetchError(
                f"蛋卷备源接口返回 HTTP {getattr(resp, 'status_code', '?')}")
        try:
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise DanjuanFetchError("蛋卷备源接口返回不是合法 JSON") from exc
        return payload if isinstance(payload, dict) else {}

    def fetch_categories(self) -> list[dict]:
        """返回一个 `backup` 块（覆盖到的注册表指数行）；失败/为空抛错。"""
        payload = self._fetch_payload()
        data = payload.get("data") if isinstance(payload, dict) else None
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise DanjuanFetchError("蛋卷备源接口返回为空或不完整")
        rows = normalize_danjuan_items(items,
                                       fetched_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        if not rows:
            raise DanjuanFetchError("蛋卷备源未匹配到任何注册表指数")
        return [{"key": "backup", "rows": rows}]
