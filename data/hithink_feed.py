"""同花顺金融数据 API（扶摇）可选数据源客户端（★2.51 / INDEX-VALUATION S3）。

【定位】两步走数据源策略中的**可选增强路径**：
  · 常规路径（用户无需配置）：本地自算 + 巨潮分红（CNINFO）+ 新浪/东财行情/财报；
  · 可选增强（用户配置同花顺 API Key 后启用）：估值快照 PE(TTM)/PB(MRQ) 作同口径对账基准、
    除权除息事件作分红底稿首选源、必要时回退常规源。
  · 未配置 Key 时本模块不发起任何请求、不阻塞产品功能。

【凭据】只经 `data.hithink_credentials.resolve()` 读取；请求头 `X-api-key`；
  日志/异常/回执**永不回显 Key 值**（只报接口路径与业务码）。

【已实测端点（2026-12-18）】
  · GET /api/a-share/valuations/snapshot?thscodes=...（最多 100 个，逗号分隔）
    → data.item[]: thscode/ticker/name/pe_ttm/pe_mrq/pb_mrq/ps_ttm/pcf_ttm
  · GET /api/a-share/corporate-actions/adjustment-factors?thscode=...&from=&to=
    → data.item[]: ticker/ex_date_ms/dividend_per_share/per_share_bonus
    （单只查询、最新在前；`dividend_per_share` 为税前每股现金分红，元/股）
【边界】不猜交易所后缀；不把空值当 0；429/业务错误包装成中文 `HithinkApiError`；
  本模块只做 HTTP 与响应规范化（纯函数可单测），不落盘、不依赖 Qt。
"""
from __future__ import annotations

import logging
import time
from typing import Any

import requests

from core.dividend import ms_to_date_str, normalize_hithink_events
from core.index_valuation import as_float
from data import hithink_credentials
from data.asset_codes import normalize_code

logger = logging.getLogger(__name__)

__all__ = [
    "API_BASE", "SOURCE_NAME", "SOURCE_KEY", "MAX_VALUATION_CODES",
    "DEFAULT_DIVIDEND_FROM", "HithinkApiError", "HithinkProvider",
    "to_thscode", "normalize_valuation_snapshot", "normalize_adjustment_items",
]

API_BASE = "https://fuyao.aicubes.cn"
SOURCE_NAME = "同花顺API"
SOURCE_KEY = "hithink_api"
MAX_VALUATION_CODES = 100
DEFAULT_DIVIDEND_FROM = "2015-01-01"


class HithinkApiError(RuntimeError):
    """同花顺接口错误（缺少 Key/网络/HTTP/业务码）；调用方按可选增强失败处理。"""

    def __init__(self, message: str, *, code: Any = None, status: int | None = None):
        super().__init__(str(message))
        self.code = code
        self.status = status


def to_thscode(symbol) -> str:
    """6 位 A 股代码 → 同花顺 `thscode`（`600519.SH` / `000001.SZ` / `430047.BJ`）。

    已是合法带后缀写法原样保留；无法确定交易所（基金/期货/异常代码）返回空串，不猜。
    """
    text = str(symbol or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        base, suffix = text.split(".", 1)
        if len(base) == 6 and base.isdigit() and suffix in ("SH", "SZ", "BJ"):
            return f"{base}.{suffix}"
        return ""
    code = normalize_code(text)
    if not code:
        return ""
    if code[:1] == "6":
        return f"{code}.SH"
    if code[:1] in ("0", "3"):
        return f"{code}.SZ"
    if code[:2] in ("43", "83", "87", "88", "92"):
        return f"{code}.BJ"
    return ""


def _six_from_record(rec: dict) -> str:
    ticker = str(rec.get("ticker") or "").strip()
    code = normalize_code(ticker)
    if code:
        return code
    th = str(rec.get("thscode") or rec.get("thscode") or "").strip()
    if "." in th:
        return normalize_code(th.split(".", 1)[0]) or ""
    return normalize_code(th) or ""


def normalize_valuation_snapshot(payload) -> dict[str, dict]:
    """估值快照响应信封/数据体 → `{6 位代码: 规范化估值记录}`（空值保留 None，不补 0）。"""
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    items = data.get("item") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {}
    stamp = ms_to_date_str((data or {}).get("timestamp")) if isinstance(data, dict) else ""
    out: dict[str, dict] = {}
    for raw in items:
        if not isinstance(raw, dict):
            continue
        code = _six_from_record(raw)
        if not code:
            continue
        out[code] = {
            "symbol": code,
            "thscode": str(raw.get("thscode") or ""),
            "name": str(raw.get("name") or "").strip(),
            "pe": as_float(raw.get("pe_ttm")),
            "pb": as_float(raw.get("pb_mrq")),
            "pe_ttm": as_float(raw.get("pe_ttm")),
            "pe_mrq": as_float(raw.get("pe_mrq")),
            "pb_mrq": as_float(raw.get("pb_mrq")),
            "ps_ttm": as_float(raw.get("ps_ttm")),
            "pcf_ttm": as_float(raw.get("pcf_ttm")),
            "timestamp": stamp,
            "source": SOURCE_KEY,
        }
    return out


def normalize_adjustment_items(items, symbol: str = "",
                               fetched_at: str | None = None):
    """除权除息事件列表 → 标准事件 DataFrame（每股口径；最新日期升序）。"""
    return normalize_hithink_events(items, symbol=symbol, fetched_at=fetched_at,
                                    source=SOURCE_KEY)


class HithinkProvider:
    """同花顺扶摇 API 只读客户端（可选增强；不落盘、不写偏好、日志不回显 Key）。"""

    source_name = SOURCE_NAME
    source_key = SOURCE_KEY

    def __init__(self, api_key: str | None = None, base_url: str = API_BASE,
                 timeout: float = 20.0, session: requests.Session | None = None,
                 min_interval: float = 0.1, resolve_key=None):
        self._api_key = None if api_key is None else str(api_key).strip()
        self._resolve_key_fn = resolve_key
        self.base_url = str(base_url or API_BASE).rstrip("/")
        self.timeout = float(timeout)
        self._session = session
        self.min_interval = max(0.0, float(min_interval))
        self._last_call = 0.0

    def _key(self) -> str:
        if self._api_key is not None:
            return hithink_credentials.parse_key_text(self._api_key)
        if callable(self._resolve_key_fn):
            try:
                return hithink_credentials.parse_key_text(self._resolve_key_fn())
            except Exception:  # noqa: BLE001
                return ""
        return hithink_credentials.resolve()

    def available(self) -> bool:
        """当前是否配置了可用 Key（只读本机/环境变量，不联网）。"""
        return bool(self._key())

    def _throttle(self) -> None:
        if self.min_interval <= 0:
            return
        now = time.monotonic()
        wait = self.min_interval - (now - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    @staticmethod
    def _resp_message(resp) -> str:
        try:
            payload = resp.json()
            if isinstance(payload, dict):
                msg = str(payload.get("message") or "").strip()
                if msg:
                    return msg[:160]
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _get(self, path: str, params: dict | None = None) -> dict:
        key = self._key()
        if not key:
            raise HithinkApiError("未配置同花顺 API Key（可选增强；不影响常规数据源）")
        self._throttle()
        sess = self._session or requests
        headers = {
            "X-api-key": key,
            "Accept": "application/json",
            "User-Agent": "Jian/2.51 (optional enhanced data source)",
        }
        try:
            resp = sess.get(self.base_url + path, params=params or None,
                            headers=headers, timeout=self.timeout)
        except Exception as exc:  # noqa: BLE001
            raise HithinkApiError(
                f"同花顺接口请求失败（{type(exc).__name__}）") from exc
        status = int(getattr(resp, "status_code", 0) or 0)
        if status == 429:
            detail = self._resp_message(resp)
            raise HithinkApiError(
                "同花顺接口限流（HTTP 429）" + (f"：{detail}" if detail else ""),
                code=4001, status=status)
        if status != 200:
            raise HithinkApiError(f"同花顺接口返回 HTTP {status}", status=status)
        try:
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise HithinkApiError("同花顺接口返回不是合法 JSON",
                                  status=status) from exc
        if not isinstance(payload, dict):
            raise HithinkApiError("同花顺接口返回结构异常", status=status)
        code = payload.get("code")
        if code not in (0, "0"):
            msg = str(payload.get("message") or "").strip()[:160]
            raise HithinkApiError(
                f"同花顺接口业务错误 code={code}" + (f"：{msg}" if msg else ""),
                code=code, status=status)
        return payload

    def fetch_valuation_snapshot(self, symbols) -> dict[str, dict]:
        """批量取 A 股最新估值快照（每批 ≤100 个原始 token，返回 `{6位代码: rec}`）。"""
        pairs: list[tuple[str, str]] = []
        seen: set[str] = set()
        for raw in (symbols or []):
            code = normalize_code(raw)
            if not code or code in seen:
                continue
            th = to_thscode(code)
            if not th:
                continue
            seen.add(code)
            pairs.append((code, th))
        if not pairs:
            return {}
        out: dict[str, dict] = {}
        for i in range(0, len(pairs), MAX_VALUATION_CODES):
            chunk = pairs[i:i + MAX_VALUATION_CODES]
            payload = self._get("/api/a-share/valuations/snapshot", {
                "thscodes": ",".join(th for _c, th in chunk),
            })
            part = normalize_valuation_snapshot(payload)
            out.update(part)
        if not out:
            raise HithinkApiError("同花顺估值快照返回为空")
        return out

    def fetch_adjustment_factors(self, symbol, from_date: str = DEFAULT_DIVIDEND_FROM,
                                 to_date: str | None = None) -> list[dict]:
        """单只 A 股除权除息事件（分红/送股）；返回原始 item 列表（设置 from/to 限窗）。"""
        th = to_thscode(symbol)
        if not th:
            raise HithinkApiError(f"不支持的 A 股代码（无法映射 thscode）：{symbol!r}")
        params: dict[str, Any] = {"thscode": th}
        if from_date:
            params["from"] = str(from_date)[:10]
        if to_date:
            params["to"] = str(to_date)[:10]
        payload = self._get("/api/a-share/corporate-actions/adjustment-factors", params)
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("item") is None:
            raise HithinkApiError(f"同花顺除权除息接口返回为空（{th}）")
        items = data.get("item")
        if not isinstance(items, list):
            raise HithinkApiError(f"同花顺除权除息接口结构异常（{th}）")
        return list(items)
