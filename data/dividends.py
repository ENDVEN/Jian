"""A 股分红送转事件底稿（★2.51 / INDEX-VALUATION S3）。

【两步走数据源策略】
  · 常规路径（用户无需配置）：巨潮资讯 `stock_dividend_cninfo`（免登录、覆盖全历史）；
  · 可选增强（配置同花顺 API Key 后）：`corporate-actions/adjustment-factors`
    （单只一次返回全部事件；失败自动回退巨潮）。
  · 落本地分区 `dividend_event`（`fundamentals/dividends/<6位代码>.parquet` + 同名
    `<6位代码>.meta.json` 记录来源/拉取时间/事件数；空事件也写 meta 区分“确认无分红”
    与“未拉取”，不把缺失当 0）。同步 calculate 只读本地，绝不联网；联网刷新在
    `refresh_symbols` / scripts/backfill_stock_valuation.py 等显式入口。
【口径】事件按 `ex_date`（除权除息日）落窗；近 12 月股息率 =
  (as_of-1年, as_of] 内每股现金分红合计 ÷ 不复权收盘 ×100。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime

import pandas as pd

from core.dividend import (
    DIVIDEND_COLUMNS, SOURCE_CNINFO, SOURCE_HITHINK,
    normalize_cninfo_dividends, normalize_hithink_events,
)
from core.stock_valuation import trailing_12m_dividend_ps
from data import hithink_feed
from data.akshare_feed import AkShareFeed
from data.asset_codes import is_fund_code, normalize_code
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_DIVIDEND_EVENT", "DIVIDEND_COLUMNS", "SOURCE_CNINFO", "SOURCE_HITHINK",
    "DIVIDEND_TTL_HOURS", "CninfoDividendProvider", "HithinkDividendProvider",
    "build_dividend_providers", "DividendService",
]

ZONE_DIVIDEND_EVENT = "dividend_event"
DIVIDEND_TTL_HOURS = 24
META_SUFFIX = ".meta.json"


def _now_str(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def _symbol6(value) -> str:
    """`601899.SH` / `sh601899` / `601899` → 6 位代码；无效返回空串（与成分股口径一致）。"""
    text = str(value or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        base, suffix = text.split(".", 1)
        if suffix in ("SH", "SZ", "BJ") and len(base) == 6 and base.isdigit():
            return base
        return ""
    if text[:2] in ("SH", "SZ", "BJ") and len(text) == 8 and text[2:].isdigit():
        text = text[2:]
    return normalize_code(text) or ""


def _safe_key(symbol: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in "._-") else "_"
                   for ch in str(symbol or "").strip())


def _meta_path(lake, symbol: str) -> str:
    return os.path.join(lake.folder_of(ZONE_DIVIDEND_EVENT),
                        f"{_safe_key(symbol)}{META_SUFFIX}")


def _read_meta(lake, symbol: str) -> dict:
    path = _meta_path(lake, symbol)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_meta(lake, symbol: str, meta: dict) -> bool:
    path = _meta_path(lake, symbol)
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".div_meta_", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(meta, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return True
    except OSError as exc:
        logger.warning("写入分红事件元数据失败 [%s]: %s", symbol, exc)
        return False


def _clean_frame(df) -> pd.DataFrame:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
    out = df.copy()
    for col in DIVIDEND_COLUMNS:
        if col not in out.columns:
            out[col] = None
    out["ex_date"] = out["ex_date"].astype(str).str.slice(0, 10)
    out = out[out["ex_date"].str.match(r"^\d{4}-\d{2}-\d{2}$", na=False)]
    for col in ("cash_div", "stock_div", "transfer_div"):
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0)
    if len(out):
        out = out.drop_duplicates("ex_date", keep="last").sort_values("ex_date")
    return out[list(DIVIDEND_COLUMNS)].reset_index(drop=True)


class CninfoDividendProvider:
    """常规路径：巨潮资讯分红送配（免登录，用户无需任何配置）。"""

    source_name = "巨潮资讯（常规）"
    source_key = SOURCE_CNINFO

    def available(self) -> bool:
        return True

    def fetch_events(self, symbol: str) -> pd.DataFrame:
        raw = AkShareFeed.fetch_cninfo_dividends(str(symbol))
        return normalize_cninfo_dividends(raw, symbol)


class HithinkDividendProvider:
    """可选增强路径：同花顺除权除息事件（需用户配置 API Key）。"""

    source_name = "同花顺API（可选）"
    source_key = SOURCE_HITHINK

    def __init__(self, client=None, from_date: str | None = None):
        self.client = client or hithink_feed.HithinkProvider()
        self.from_date = str(from_date or hithink_feed.DEFAULT_DIVIDEND_FROM)[:10]

    def available(self) -> bool:
        fn = getattr(self.client, "available", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:  # noqa: BLE001
                return False
        return True

    def fetch_events(self, symbol: str) -> pd.DataFrame:
        to_date = datetime.now().strftime("%Y-%m-%d")
        items = self.client.fetch_adjustment_factors(
            symbol, from_date=self.from_date, to_date=to_date)
        return normalize_hithink_events(items, symbol)


def build_dividend_providers(prefer: str = "auto", *, hithink_client=None,
                             cninfo_provider=None, hithink_provider=None,
                             providers=None) -> list:
    """按用户配置构造 Provider 顺序：auto（有 Key 同花顺优先）→ 常规巨潮回退。"""
    if providers is not None:
        return [p for p in providers if p is not None]
    mode = str(prefer or "auto").strip().lower()
    cn = cninfo_provider or CninfoDividendProvider()
    if mode in ("cninfo", "regular", "巨潮"):
        return [cn]
    hp = hithink_provider or HithinkDividendProvider(client=hithink_client)
    if mode in ("hithink", "ths", "同花顺"):
        return [hp]
    # auto：配置了同花顺 Key ⇒ 优先同花顺，失败回退巨潮；未配置 ⇒ 只走巨潮
    if hp.available():
        return [hp, cn]
    return [cn]


class DividendService:
    """本地分红底稿读写 + 联网刷新编排（默认只读本地；刷新由显式入口调用）。"""

    def __init__(self, lake=None, now_fn=None, providers=None, prefer: str = "auto",
                 hithink_client=None, cninfo_provider=None, hithink_provider=None):
        self._lake = lake
        self._now_fn = now_fn
        self._providers = providers
        self._prefer = prefer
        self._hithink_client = hithink_client
        self._cninfo_provider = cninfo_provider
        self._hithink_provider = hithink_provider
        self._events_cache: dict[str, tuple[float, pd.DataFrame]] = {}

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _now(self) -> datetime:
        if callable(self._now_fn):
            try:
                return self._now_fn()
            except Exception:  # noqa: BLE001
                pass
        return datetime.now()

    def _provider_list(self) -> list:
        if self._providers is not None:
            return list(self._providers)
        return build_dividend_providers(
            self._prefer, hithink_client=self._hithink_client,
            cninfo_provider=self._cninfo_provider,
            hithink_provider=self._hithink_provider)

    # ---------------- 本地读 ----------------
    def status(self, symbol: str) -> dict:
        """底稿状态：是否已有（含确认 0 事件）、来源、拉取时间、事件数。"""
        sym = _symbol6(symbol)
        if not sym:
            return {"exists": False, "source": "", "fetched_at": "", "events": 0}
        lake = self._lake_obj()
        meta = _read_meta(lake, sym)
        parquet = False
        try:
            parquet = bool(lake.exists(ZONE_DIVIDEND_EVENT, sym))
        except Exception:  # noqa: BLE001
            parquet = False
        exists = bool(meta) or parquet
        events = int(meta.get("events") or 0) if meta else (0 if not parquet else -1)
        return {
            "exists": exists,
            "source": str(meta.get("source") or ""),
            "source_name": str(meta.get("source_name") or ""),
            "fetched_at": str(meta.get("fetched_at") or ""),
            "events": events,
            "first_date": str(meta.get("first_date") or ""),
            "last_date": str(meta.get("last_date") or ""),
        }

    def load_events(self, symbol: str) -> pd.DataFrame:
        sym = _symbol6(symbol)
        if not sym:
            return pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
        lake = self._lake_obj()
        try:
            mtime = float(lake.file_mtime(ZONE_DIVIDEND_EVENT, sym))
        except Exception:  # noqa: BLE001
            mtime = 0.0
        hit = self._events_cache.get(sym)
        if hit is not None and hit[0] == mtime and mtime > 0:
            return hit[1]
        try:
            df = lake.load_data(ZONE_DIVIDEND_EVENT, sym) if mtime > 0 else None
        except Exception:  # noqa: BLE001
            df = None
        frame = _clean_frame(df)
        if mtime > 0:
            self._events_cache[sym] = (mtime, frame)
        return frame

    def dividend_12m_ps(self, symbol: str, as_of_date=None) -> float | None:
        """近 12 月每股现金分红；**底稿不存在 ⇒ None**，确认无分红 ⇒ 0.0。"""
        st = self.status(symbol)
        if not st.get("exists"):
            return None
        events = self.load_events(symbol)
        val = trailing_12m_dividend_ps(events, as_of_date)
        return val

    def is_fresh(self, symbol: str, max_age_hours: float = DIVIDEND_TTL_HOURS) -> bool:
        st = self.status(symbol)
        if not st.get("exists"):
            return False
        fetched = str(st.get("fetched_at") or "")
        if not fetched:
            return False
        try:
            dt = datetime.strptime(fetched[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return False
        age_hours = (self._now() - dt).total_seconds() / 3600.0
        return age_hours <= float(max_age_hours)

    # ---------------- 本地写（原子） ----------------
    def save_events(self, symbol: str, frame, *, source: str,
                    source_name: str = "", fetched_at: str | None = None) -> bool:
        sym = _symbol6(symbol)
        if not sym:
            return False
        stamp = str(fetched_at or _now_str(self._now()))
        df = _clean_frame(frame)
        lake = self._lake_obj()
        if len(df):
            df = df.copy()
            df["symbol"] = sym
            df["source"] = str(source or df["source"].iloc[0] or "")
            df["fetched_at"] = stamp
            ok = bool(lake.save_data(ZONE_DIVIDEND_EVENT, sym, df))
        else:
            try:
                if lake.exists(ZONE_DIVIDEND_EVENT, sym):
                    lake.delete_data(ZONE_DIVIDEND_EVENT, sym)
            except Exception:  # noqa: BLE001
                pass
            ok = True
        if not ok:
            return False
        meta = {
            "version": 1, "symbol": sym, "source": str(source or ""),
            "source_name": str(source_name or ""), "fetched_at": stamp,
            "events": int(len(df)),
            "first_date": str(df["ex_date"].iloc[0]) if len(df) else "",
            "last_date": str(df["ex_date"].iloc[-1]) if len(df) else "",
        }
        _write_meta(lake, sym, meta)
        self._events_cache.pop(sym, None)
        return True

    # ---------------- 联网刷新（显式调用） ----------------
    def refresh_symbol(self, symbol: str, *, force: bool = False,
                       max_age_hours: float = DIVIDEND_TTL_HOURS) -> dict:
        sym = _symbol6(symbol)
        if not sym:
            return {"symbol": str(symbol or ""), "ok": False,
                    "skipped": True, "reason": "无效 A 股代码"}
        if is_fund_code(sym):
            return {"symbol": sym, "ok": False, "skipped": True,
                    "reason": "场内基金不适用个股分红底稿"}
        if not force and self.is_fresh(sym, max_age_hours):
            st = self.status(sym)
            return {"symbol": sym, "ok": True, "skipped": True,
                    "reason": "底稿仍在有效期内", "source": st.get("source") or "",
                    "source_name": st.get("source_name") or "",
                    "events": int(st.get("events") or 0)}
        errors = []
        for provider in self._provider_list():
            name = str(getattr(provider, "source_name", "")
                       or type(provider).__name__)
            key = str(getattr(provider, "source_key", "") or name)
            avail = getattr(provider, "available", None)
            if callable(avail):
                try:
                    if not avail():
                        errors.append(f"{name}: 未配置/不可用")
                        continue
                except Exception:  # noqa: BLE001
                    errors.append(f"{name}: 可用性判断失败")
                    continue
            try:
                df = provider.fetch_events(sym)
                if df is None or not isinstance(df, pd.DataFrame):
                    df = pd.DataFrame(columns=list(DIVIDEND_COLUMNS))
                if not self.save_events(sym, df, source=key, source_name=name):
                    raise RuntimeError("底稿落盘失败")
                return {"symbol": sym, "ok": True, "skipped": False,
                        "source": key, "source_name": name,
                        "events": int(len(df))}
            except Exception as exc:  # noqa: BLE001 —— 单源失败切下一个
                msg = f"{name}: {str(exc)[:140]}"
                errors.append(msg)
                logger.warning("分红底稿刷新失败（%s），尝试下一个来源：%s", sym, msg)
        return {"symbol": sym, "ok": False, "skipped": False,
                "reason": "；".join(errors) if errors else "未配置可用分红来源",
                "errors": errors}

    def refresh_symbols(self, symbols, *, force: bool = False,
                        max_age_hours: float = DIVIDEND_TTL_HOURS,
                        progress=None) -> dict:
        """批量刷新（去重保序；单只失败不阻断其它）。"""
        seen: list[str] = []
        for raw in symbols or []:
            sym = _symbol6(raw)
            if sym and sym not in seen:
                seen.append(sym)
        results = []
        counts = {"ok": 0, "failed": 0, "skipped": 0, "events": 0}
        by_source: dict[str, int] = {}
        for i, sym in enumerate(seen):
            res = self.refresh_symbol(sym, force=force, max_age_hours=max_age_hours)
            results.append(res)
            if res.get("skipped"):
                counts["skipped"] += 1
            elif res.get("ok"):
                counts["ok"] += 1
                src = str(res.get("source") or "")
                if src:
                    by_source[src] = by_source.get(src, 0) + 1
                counts["events"] += int(res.get("events") or 0)
            else:
                counts["failed"] += 1
            if callable(progress):
                try:
                    progress(i + 1, len(seen), sym, res)
                except Exception:  # noqa: BLE001
                    pass
        return {"targets": len(seen), "counts": counts,
                "by_source": by_source, "results": results}
