"""本地个股估值自算服务（★2.47 / INDEX-VALUATION 阶段 B）。

【职责】
  · 只读本地数据（`fin_report` 季度财报 + `kline_daily_raw` 不复权日线 + `valuation` 外部快照仅用于对账）；
  · 产出个股 PE(TTM)/PB(LF)/ROE（口径见 `core.stock_valuation`），并幂等积累到
    `stock_valuation_self` 分区（从启用日起按日累计；同步调用绝不联网）；
  · 对账：与 `valuation/<日期>.parquet` 外部快照同日逐只比较，给出 `validated/pending/mismatch`
    与中位/P90 误差汇总（不静默改主源，不混源展示外部指数）。
  · 历史补齐/联网下载入口在 `scripts/backfill_stock_valuation.py`（本模块不联网）。
"""
from __future__ import annotations

import logging
from datetime import datetime

import pandas as pd

from core.index_valuation import as_float
from core.index_valuation_detail import percentile_rank
from core.stock_valuation import (
    MIN_SELF_HISTORY_POINTS, SELF_CALC_SOURCE, aggregate_portfolio_valuation,
    calc_stock_valuation, compare_to_reference, report_date_str,
    summarize_audit,
)
from data.asset_codes import is_fund_code, normalize_code
from data.hithink_feed import HithinkProvider
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_STOCK_VALUATION_SELF", "SELF_HISTORY_COLUMNS", "StockValuationService",
    "universe_symbols",
]

ZONE_STOCK_VALUATION_SELF = "stock_valuation_self"
SELF_HISTORY_COLUMNS = (
    "date", "pe", "pb", "roe", "xilv", "close", "eps_ttm", "net_assets_ps",
    "report_date", "announce_date", "source", "fetched_at",
)


def _clean_symbol(value) -> str:
    code = normalize_code(value)
    if not code or is_fund_code(code):
        return ""
    return code


def universe_symbols() -> list[str]:
    """默认自算标的池：现有自选股 + 全部组合成分（仅 A 股个股，排除 ETF/LOF）。"""
    out: set[str] = set()
    try:
        from data.watchlist_store import WatchlistStore
        for entry in WatchlistStore().entries_all():
            sym = _clean_symbol(entry.get("symbol"))
            if sym:
                out.add(sym)
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取自选股池失败：%s", exc)
    try:
        from data.portfolio_store import PortfolioStore
        for p in PortfolioStore().list():
            for m in (p.get("members") or []):
                if isinstance(m, dict):
                    sym = _clean_symbol(m.get("symbol"))
                    if sym:
                        out.add(sym)
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取组合池失败：%s", exc)
    return sorted(out)


class StockValuationService:
    def __init__(self, lake=None, now_fn=None, *, dividend_service=None,
                 hithink_client=None):
        self._lake = lake
        self._now_fn = now_fn
        self._reports_cache: dict[str, list[dict]] | None = None
        self._reports_sig: tuple = ()
        self._raw_cache: dict[str, tuple[float, pd.DataFrame | None]] = {}
        self._dividend_service = dividend_service
        self._hithink_client = hithink_client

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _now_str(self) -> str:
        try:
            now = self._now_fn() if callable(self._now_fn) else datetime.now()
        except Exception:  # noqa: BLE001
            now = datetime.now()
        return now.strftime("%Y-%m-%d %H:%M:%S")

    def _dividend_svc(self):
        if self._dividend_service is None:
            from data.dividends import DividendService  # noqa: PLC0415
            self._dividend_service = DividendService(lake=self._lake,
                                                     now_fn=self._now_fn)
        return self._dividend_service

    def _hithink(self):
        if self._hithink_client is None:
            self._hithink_client = HithinkProvider()
        return self._hithink_client

    def _hithink_available(self) -> bool:
        try:
            fn = getattr(self._hithink(), "available", None)
            return bool(fn()) if callable(fn) else True
        except Exception:  # noqa: BLE001
            return False

    # ---------------- 本地财报 / 不复权价 ----------------
    def report_quarters(self) -> list[str]:
        lake = self._lake_obj()
        try:
            keys = lake.list_zone("fin_report")
        except Exception:  # noqa: BLE001
            return []
        out = []
        for k in keys:
            d = report_date_str(k)
            if len(d) == 10:
                out.append(d)
        return sorted(set(out))

    def _report_index(self) -> dict[str, list[dict]]:
        lake = self._lake_obj()
        quarters = self.report_quarters()
        sig_list = []
        for q in quarters:
            try:
                mtime = float(lake.file_mtime("fin_report", q))
            except Exception:  # noqa: BLE001
                mtime = 0.0
            sig_list.append((q, mtime))
        sig = tuple(sig_list)
        if self._reports_cache is not None and sig == self._reports_sig:
            return self._reports_cache
        by_symbol: dict[str, list[dict]] = {}
        for q in quarters:
            try:
                df = lake.load_data("fin_report", q)
            except Exception as exc:  # noqa: BLE001
                logger.debug("读取财报失败 [%s]: %s", q, exc)
                continue
            if df is None or df.empty:
                continue
            for rec in df.to_dict("records"):
                sym = _clean_symbol(rec.get("symbol"))
                if not sym:
                    continue
                row = dict(rec)
                row["symbol"] = sym
                row["report_date"] = report_date_str(rec.get("report_date") or q)
                row["announce_date"] = report_date_str(rec.get("announce_date"))
                by_symbol.setdefault(sym, []).append(row)
        for sym, rows in by_symbol.items():
            rows.sort(key=lambda r: r["report_date"])
        self._reports_cache = by_symbol
        self._reports_sig = sig
        return by_symbol

    def _load_raw_daily(self, symbol: str) -> pd.DataFrame | None:
        lake = self._lake_obj()
        sym = _clean_symbol(symbol)
        if not sym:
            return None
        try:
            if not lake.exists("kline_daily_raw", sym):
                return None
            mtime = float(lake.file_mtime("kline_daily_raw", sym))
        except Exception:  # noqa: BLE001
            return None
        hit = self._raw_cache.get(sym)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        try:
            df = lake.load_data("kline_daily_raw", sym)
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取不复权日线失败 [%s]: %s", sym, exc)
            df = None
        frame = None
        if df is not None and not df.empty and "date" in df.columns and "close" in df.columns:
            frame = df.copy()
            frame["date"] = frame["date"].astype(str).str.slice(0, 10)
            frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
            frame = frame.dropna(subset=["date", "close"]).sort_values("date")
            frame = frame.drop_duplicates("date", keep="last").reset_index(drop=True)
        self._raw_cache[sym] = (mtime, frame)
        return frame

    def price_on(self, symbol: str, as_of_date=None) -> tuple[str, float | None]:
        df = self._load_raw_daily(symbol)
        if df is None or df.empty:
            return "", None
        day = str(as_of_date or "").strip()[:10]
        if day:
            sub = df[df["date"] == day]
            if sub.empty:
                return "", None
            rec = sub.iloc[-1]
            px = as_float(rec.get("close"))
            return day, (px if px and px > 0 else None)
        rec = df.iloc[-1]
        px = as_float(rec.get("close"))
        return str(rec["date"]), (px if px and px > 0 else None)

    # ---------------- 自算历史（幂等追加） ----------------
    def load_history(self, symbol: str) -> pd.DataFrame:
        sym = _clean_symbol(symbol)
        if not sym:
            return pd.DataFrame(columns=list(SELF_HISTORY_COLUMNS))
        lake = self._lake_obj()
        try:
            df = lake.load_data(ZONE_STOCK_VALUATION_SELF, sym)
        except Exception:  # noqa: BLE001
            df = None
        if df is None or df.empty or "date" not in df.columns:
            return pd.DataFrame(columns=list(SELF_HISTORY_COLUMNS))
        out = df.copy()
        out["date"] = out["date"].astype(str).str.slice(0, 10)
        for col in SELF_HISTORY_COLUMNS:
            if col not in out.columns:
                out[col] = None
        out = out[list(SELF_HISTORY_COLUMNS)]
        out = out[out["date"].str.len() == 10]
        out = out.drop_duplicates("date", keep="last").sort_values("date")
        return out.reset_index(drop=True)

    def append_history(self, symbol: str, record: dict) -> str:
        sym = _clean_symbol(symbol)
        if not sym or not isinstance(record, dict):
            return ""
        day = report_date_str(record.get("date"))
        if len(day) != 10:
            return ""
        rec = {c: record.get(c) for c in SELF_HISTORY_COLUMNS}
        rec["date"] = day
        rec["source"] = SELF_CALC_SOURCE
        rec["fetched_at"] = str(rec.get("fetched_at") or self._now_str())
        lake = self._lake_obj()
        old = self.load_history(sym)
        result = "added"
        if len(old):
            same = old[old["date"] == day]
            if len(same):
                prev = same.iloc[-1]
                same_vals = True
                for col in ("pe", "pb", "roe", "xilv", "close", "eps_ttm",
                            "net_assets_ps", "report_date"):
                    a, b = prev.get(col), rec.get(col)
                    if col == "report_date":
                        if report_date_str(a) != report_date_str(b):
                            same_vals = False
                            break
                    else:
                        fa, fb = as_float(a), as_float(b)
                        if fa is None and fb is None:
                            continue
                        if fa is None or fb is None or abs(fa - fb) > 1e-9:
                            same_vals = False
                            break
                if same_vals:
                    return "skipped"
                result = "updated"
                old = old[old["date"] != day]
        new = pd.DataFrame([rec], columns=list(SELF_HISTORY_COLUMNS))
        if len(old):
            merged = pd.concat([old, new], ignore_index=True)
        else:
            merged = new.copy()
        merged = merged[list(SELF_HISTORY_COLUMNS)].sort_values("date").reset_index(drop=True)
        try:
            ok = lake.save_data(ZONE_STOCK_VALUATION_SELF, sym, merged)
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入个股自算历史失败 [%s]: %s", sym, exc)
            return ""
        return result if ok else ""

    # ---------------- 单只 / 批量自算 ----------------
    def calc_symbol(self, symbol: str, as_of_date=None, *, reports=None,
                    record: bool = False, loss_as_na: bool = True,
                    dividend_12m_ps=None) -> dict | None:
        sym = _clean_symbol(symbol)
        if not sym:
            return None
        rep = reports if reports is not None else self._report_index().get(sym, [])
        if as_of_date:
            as_of = str(as_of_date).strip()[:10]
            pdate, close = self.price_on(sym, as_of)
            calc_date = pdate or as_of
        else:
            pdate, close = self.price_on(sym, None)
            calc_date = pdate
        if dividend_12m_ps is None:
            try:
                dividend_12m_ps = self._dividend_svc().dividend_12m_ps(
                    sym, calc_date or None)
            except Exception as exc:  # noqa: BLE001 —— 分红底稿异常不阻断 PE/PB/ROE
                logger.debug("读取分红底稿失败 [%s]: %s", sym, exc)
                dividend_12m_ps = None
        res = calc_stock_valuation(close, rep, calc_date or None,
                                   loss_as_na=loss_as_na,
                                   dividend_12m_ps=dividend_12m_ps)
        res["symbol"] = sym
        res["price_date"] = pdate or ""
        if record and calc_date and any(res.get(k) is not None
                                        for k in ("pe", "pb", "roe", "xilv")):
            self.append_history(sym, {
                "date": calc_date, "pe": res.get("pe"), "pb": res.get("pb"),
                "roe": res.get("roe"), "xilv": res.get("xilv"),
                "close": res.get("price"), "eps_ttm": res.get("eps_ttm"),
                "net_assets_ps": res.get("net_assets_ps"),
                "report_date": res.get("report_date"),
                "announce_date": res.get("announce_date"),
                "source": SELF_CALC_SOURCE,
                "fetched_at": self._now_str(),
            })
        return res

    def _with_percentiles(self, res: dict, hist: pd.DataFrame) -> dict:
        out = dict(res)
        out["pe_pct"] = None
        out["pb_pct"] = None
        out["xilv_pct"] = None
        n = 0 if hist is None else len(hist)
        out["history_n"] = n
        if n < MIN_SELF_HISTORY_POINTS:
            return out
        for key, pct_key in (("pe", "pe_pct"), ("pb", "pb_pct"), ("xilv", "xilv_pct")):
            latest = as_float(out.get(key))
            if latest is None or latest <= 0:
                continue
            vals = pd.to_numeric(hist.get(key), errors="coerce").dropna()
            vals = vals[vals > 0].tolist()
            if len(vals) < MIN_SELF_HISTORY_POINTS:
                continue
            out[pct_key] = percentile_rank(latest, vals)
        return out

    def latest_valuations(self, symbols, *, record: bool = True, asof=None,
                          include_percentile: bool = True) -> dict[str, dict]:
        """批量算最新自算估值（同步、只读本地 + 可选记录当日自算历史）。"""
        report_index = self._report_index()
        out: dict[str, dict] = {}
        for raw in symbols or []:
            sym = _clean_symbol(raw)
            if not sym or sym in out:
                continue
            try:
                res = self.calc_symbol(sym, asof,
                                       reports=report_index.get(sym, []),
                                       record=record)
            except Exception as exc:  # noqa: BLE001
                logger.debug("个股自算失败 [%s]: %s", sym, exc)
                continue
            if res is None:
                continue
            if include_percentile:
                res = self._with_percentiles(res, self.load_history(sym))
            out[sym] = res
        return out

    # ---------------- 对账（外部 valuation 快照，同日逐只） ----------------
    def snapshot_dates(self) -> list[str]:
        lake = self._lake_obj()
        try:
            keys = lake.list_zone("valuation")
        except Exception:  # noqa: BLE001
            return []
        out = []
        for k in keys:
            d = report_date_str(k)
            if len(d) == 10:
                out.append(d)
        return sorted(set(out))

    def _load_valuation_snapshot(self, day: str) -> tuple[dict[str, dict], set[str]]:
        lake = self._lake_obj()
        try:
            df = lake.load_data("valuation", day)
        except Exception:  # noqa: BLE001
            df = None
        out: dict[str, dict] = {}
        sources: set[str] = set()
        if df is None or df.empty:
            return out, sources
        for rec in df.to_dict("records"):
            sym = _clean_symbol(rec.get("symbol"))
            if not sym:
                continue
            src = str(rec.get("source") or "").strip()
            if src:
                sources.add(src)
            out[sym] = {"pe": as_float(rec.get("pe")), "pb": as_float(rec.get("pb"))}
        return out, sources

    @staticmethod
    def _target_symbols(symbols) -> list[str]:
        raw_syms = list(symbols) if symbols is not None else universe_symbols()
        seen: list[str] = []
        for s in raw_syms:
            sym = _clean_symbol(s)
            if sym and sym not in seen:
                seen.append(sym)
        return seen

    def _audit_records(self, seen: list[str], day: str, ref_map: dict[str, dict],
                       *, pe_comparable: bool, pe_note: str) -> list[dict]:
        report_index = self._report_index()
        records = []
        for sym in seen:
            calc = self.calc_symbol(sym, day, reports=report_index.get(sym, []),
                                    record=False)
            ref = ref_map.get(sym) or {}
            cmp = compare_to_reference(calc or {}, ref, pe_comparable=pe_comparable)
            rec = {
                "symbol": sym,
                "calc_date": (calc or {}).get("date") or "",
                "calc_price": (calc or {}).get("price"),
                "calc_report_date": (calc or {}).get("report_date") or "",
                **cmp,
                "pe_note": pe_note,
            }
            records.append(rec)
        return records

    def _audit_local(self, seen: list[str], asof=None) -> dict:
        dates = self.snapshot_dates()
        if not dates:
            summary = summarize_audit([])
            return {"ok": False, "asof": "", "snapshot_source": "", "benchmark": "local",
                    "error": "本地暂无估值快照（valuation 分区为空）；先补 valuation_daily 或等待每日快照",
                    "records": [], "summary": summary}
        if asof is not None:
            day = str(asof).strip()[:10]
            if day not in dates:
                return {"ok": False, "asof": day, "snapshot_source": "",
                        "benchmark": "local",
                        "error": f"本地没有 {day} 的估值快照（现有：{dates[0]} ~ {dates[-1]}）",
                        "records": [], "summary": summarize_audit([])}
        else:
            day = dates[-1]
        ref_map, sources = self._load_valuation_snapshot(day)
        # 本地 valuation 快照来自东财 ulist（市盈率-动态，不是 TTM）；PE 仅参考不参与判定
        pe_comparable = not any("eastmoney_ulist" in s for s in sources)
        pe_note = ("" if pe_comparable else
                   "外部快照 PE 为东财动态市盈率（非 TTM），PE 误差仅作参考，"
                   "validation_status 按已确认口径的 PB(LF) 判定")
        records = self._audit_records(seen, day, ref_map,
                                      pe_comparable=pe_comparable, pe_note=pe_note)
        summary = summarize_audit(records)
        summary["benchmark_note"] = pe_note
        summary["snapshot_sources"] = sorted(sources)
        summary["benchmark"] = "local"
        return {
            "ok": True, "asof": day, "snapshot_source": f"valuation/{day}.parquet",
            "benchmark": "local", "pe_comparable": pe_comparable,
            "benchmark_note": pe_note,
            "target_count": len(seen), "records": records, "summary": summary,
        }

    def _audit_hithink(self, seen: list[str], asof=None) -> dict:
        """同花顺估值快照（PE TTM / PB MRQ）作同口径基准——可选增强路径。"""
        if not seen:
            return {"ok": False, "asof": "", "snapshot_source": "",
                    "benchmark": "hithink", "error": "没有可对账的标的",
                    "records": [], "summary": summarize_audit([])}
        day = str(asof).strip()[:10] if asof is not None else ""
        if len(day) != 10:
            latest = ""
            for sym in seen:
                try:
                    pdate, _px = self.price_on(sym, None)
                except Exception:  # noqa: BLE001
                    continue
                if pdate and pdate > latest:
                    latest = pdate
            day = latest or datetime.now().strftime("%Y-%m-%d")
        ref_map = self._hithink().fetch_valuation_snapshot(seen)
        pe_note = ("同花顺估值快照（PE TTM / PB MRQ）与本地自算同日对账；"
                   "PE/PB 均参与判定（可选增强数据源）")
        records = self._audit_records(seen, day, ref_map,
                                      pe_comparable=True, pe_note=pe_note)
        summary = summarize_audit(records)
        summary["benchmark_note"] = pe_note
        summary["snapshot_sources"] = ["hithink_api"]
        summary["benchmark"] = "hithink"
        return {
            "ok": True, "asof": day, "snapshot_source": "同花顺API 估值快照",
            "benchmark": "hithink", "pe_comparable": True,
            "benchmark_note": pe_note,
            "target_count": len(seen), "records": records, "summary": summary,
        }

    def audit(self, symbols=None, asof=None, benchmark: str = "local") -> dict:
        """自算 vs 外部基准对账；`symbols=None` 用自选+组合默认池。

        `benchmark`：`local`（默认；本地 valuation 快照，东财动态 PE 仅参考、按 PB 判定）/
        `hithink`（可选增强；同花顺估值快照 PE TTM/PB MRQ，PE/PB 共同判定）/
        `auto`（配置了同花顺 Key 则优先 hithink，失败自动回退 local）。
        """
        mode = str(benchmark or "local").strip().lower()
        seen = self._target_symbols(symbols)
        want_hithink = mode in ("hithink", "ths", "同花顺") or (
            mode == "auto" and self._hithink_available())
        if want_hithink:
            try:
                return self._audit_hithink(seen, asof=asof)
            except Exception as exc:  # noqa: BLE001 —— 可选增强失败不废常规路径
                msg = f"同花顺对账失败：{str(exc)[:160]}"
                if mode != "auto":
                    return {"ok": False, "asof": str(asof or "")[:10],
                            "snapshot_source": "", "benchmark": "hithink",
                            "error": msg, "records": [],
                            "summary": summarize_audit([])}
                logger.warning("%s；回退本地估值快照对账", msg)
                local = self._audit_local(seen, asof=asof)
                local["benchmark_fallback_error"] = msg
                return local
        return self._audit_local(seen, asof=asof)

    # ---------------- 组合聚合辅助（供 IndexValuationService 调用） ----------------
    @staticmethod
    def aggregate_components(values: dict[str, dict], members: list[dict]) -> dict:
        comps = []
        for m in members or []:
            if not isinstance(m, dict):
                continue
            sym = _clean_symbol(m.get("symbol"))
            if not sym:
                continue
            res = values.get(sym) or {}
            if not res and isinstance(m.get("symbol"), str):
                res = values.get(normalize_code(m.get("symbol")) or "") or {}
            comps.append({
                "weight": as_float(m.get("weight")) or 0.0,
                "pe": res.get("pe"), "pb": res.get("pb"),
                "roe": res.get("roe"), "xilv": res.get("xilv"),
                "date": res.get("date") or "",
            })
        return aggregate_portfolio_valuation(comps)
