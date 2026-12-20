"""指数/个股估值自算 · 补数据与后台维护（★2.52 / INDEX-VALUATION S3 收尾）。

【为什么独立】
  · 自算页面读取必须“只读本地、同步不联网”；但财报/raw 日线/分红底稿/成分股会过期或缺失，
    需要**显式**的联网补齐入口（脚本/后台 worker）；
  · 本模块把补数步骤统一收口，限定目标池（自选 + 组合 A 股 + 试点指数成分股），
    避免全市场盲抓；每步单独容错、支持 `should_stop` 取消、单日自动执行有次数上限。

【步骤（可单独调用）
  1) 成分股：试点指数缓存缺失/过期才拉（参考站接口，24h TTL）；
  2) 财报：最近 6 季缺哪季补哪季（东财全市场单次请求，季度级低频）；
  3) 分红底稿：只刷非新鲜项（常规巨潮；配置同花顺 Key 优先同花顺，失败回退巨潮）；
  4) 不复权日线：本地末日落后于应有定稿交易日才补（增量，不重拉全历史）；
  5) 本地自算历史：个股逐日幂等记录 + 试点指数记录/对账/主源状态更新（不切主源）。
【纪律】不修改用户偏好；不自动切主源；失败保留旧缓存；状态元数据原子写。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from datetime import date, datetime, timedelta

from data.dividends import DIVIDEND_TTL_HOURS, DividendService
from data.fundamentals import latest_report_date
from data.index_valuation_detail import IndexValuationDetailService
from data.index_valuation_self import (IndexValuationSelfService, pilot_codes,
                                       self_history_codes)
from data.market_db import get_lake
from data.stock_valuation_service import StockValuationService, universe_symbols

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_SELF_MAINT_META", "META_NAME", "AUTO_MAX_ATTEMPTS_PER_DAY",
    "AUTO_RETRY_MINUTES", "quarter_ends", "backfill_fin_reports",
    "backfill_raw_daily", "backfill_dividends", "SelfCalcMaintenanceService",
]

META_NAME = "maintenance.meta.json"
AUTO_MAX_ATTEMPTS_PER_DAY = 2
AUTO_RETRY_MINUTES = 15
_QUARTERS = ((3, 31), (6, 30), (9, 30), (12, 31))
ZONE_SELF_MAINT_META = "index_valuation_self"


def _quarter_end_for(d: date) -> date:
    for m, day in _QUARTERS:
        if (d.month, d.day) <= (m, day):
            return date(d.year, m, day)
    return date(d.year, 12, 31)


def quarter_ends(end_date, count: int = 6) -> list[str]:
    """从 end_date 所在报告期往前取 count 个季度末（升序 YYYY-MM-DD）。"""
    try:
        ts = datetime.strptime(str(end_date)[:10], "%Y-%m-%d").date()
    except Exception:  # noqa: BLE001
        ts = date.today()
    cur = _quarter_end_for(ts)
    out = []
    for _ in range(max(1, int(count))):
        out.append(cur.strftime("%Y-%m-%d"))
        y, m, _d = cur.year, cur.month, cur.day
        if m == 3:
            cur = date(y - 1, 12, 31)
        elif m == 6:
            cur = date(y, 3, 31)
        elif m == 9:
            cur = date(y, 6, 30)
        else:
            cur = date(y, 9, 30)
    return sorted(set(out))


def backfill_fin_reports(quarters: list[str], *, lake=None, sync=None,
                         skip_existing: bool = True,
                         should_stop=None) -> list[dict]:
    lake = lake or get_lake()
    if sync is None:
        from data.sync_service import MarketSyncService
        sync = MarketSyncService()
    results = []
    for q in quarters:
        if callable(should_stop) and should_stop():
            break
        if skip_existing and lake.exists("fin_report", q):
            results.append({"quarter": q, "ok": True, "skipped": True,
                            "message": "本地已有财报，跳过"})
            continue
        try:
            res = sync.refresh_fin_report(q)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "reason": "exception", "message": str(exc)}
        out = dict(res or {})
        out["quarter"] = q
        results.append(out)
    return results


def backfill_raw_daily(symbols: list[str], *, lake=None, sync=None,
                       min_date: str = "20100101",
                       should_stop=None) -> list[dict]:
    lake = lake or get_lake()
    if sync is None:
        from data.sync_service import MarketSyncService
        sync = MarketSyncService()
    from data.sync_service import ZONE_KLINE_RAW
    results = []
    for sym in symbols:
        if callable(should_stop) and should_stop():
            break
        try:
            res = sync.refresh_one(str(sym), zone=ZONE_KLINE_RAW,
                                   min_date=min_date)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "symbol": sym, "reason": "exception",
                   "message": str(exc)}
        out = dict(res or {})
        out["symbol"] = str(sym)
        results.append(out)
    return results


def backfill_dividends(symbols: list[str], *, lake=None, prefer: str = "auto",
                       force: bool = False,
                       max_age_hours: float = DIVIDEND_TTL_HOURS,
                       service=None, providers=None,
                       hithink_client=None) -> dict:
    """刷新目标池分红底稿（常规巨潮 / 可选同花顺优先；单只失败不阻断）。"""
    svc = service or DividendService(
        lake=lake or get_lake(), prefer=prefer, providers=providers,
        hithink_client=hithink_client)
    return svc.refresh_symbols(symbols, force=force,
                               max_age_hours=max_age_hours)


class SelfCalcMaintenanceService:
    """自算数据补齐/日常维护编排（同步执行；UI 侧由 worker 调 `run`）。"""

    def __init__(self, lake=None, now_fn=None, *, sync=None,
                 dividend_service=None, detail_service=None,
                 stock_service=None, self_service=None,
                 dividend_prefer: str = "auto"):
        self._lake = lake
        self._now_fn = now_fn
        self._sync = sync
        self._dividend = dividend_service
        self._detail = detail_service
        self._stock = stock_service
        self._self = self_service
        self._dividend_prefer = str(dividend_prefer or "auto")

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _now(self) -> datetime:
        if callable(self._now_fn):
            try:
                return self._now_fn()
            except Exception:  # noqa: BLE001
                pass
        return datetime.now()

    def _now_str(self) -> str:
        return self._now().strftime("%Y-%m-%d %H:%M:%S")

    def _sync_obj(self):
        if self._sync is None:
            from data.sync_service import MarketSyncService
            self._sync = MarketSyncService()
        return self._sync

    def _dividend_obj(self) -> DividendService:
        if self._dividend is None:
            self._dividend = DividendService(
                lake=self._lake_obj(), now_fn=self._now_fn,
                prefer=self._dividend_prefer)
        return self._dividend

    def _detail_obj(self) -> IndexValuationDetailService:
        if self._detail is None:
            self._detail = IndexValuationDetailService(
                lake=self._lake_obj(), now_fn=self._now_fn)
        return self._detail

    def _stock_obj(self) -> StockValuationService:
        if self._stock is None:
            self._stock = StockValuationService(
                lake=self._lake_obj(), now_fn=self._now_fn)
        return self._stock

    def _self_obj(self) -> IndexValuationSelfService:
        if self._self is None:
            self._self = IndexValuationSelfService(
                lake=self._lake_obj(), now_fn=self._now_fn,
                stock_service=self._stock_obj())
        return self._self

    # ---------------- 元数据（自动调度节奏/失败冷却） ----------------
    def _meta_path(self) -> str:
        lake = self._lake_obj()
        return os.path.join(lake.folder_of(ZONE_SELF_MAINT_META), META_NAME)

    def load_meta(self) -> dict:
        try:
            with open(self._meta_path(), encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_meta(self, meta: dict) -> bool:
        path = self._meta_path()
        folder = os.path.dirname(path)
        try:
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".maint_meta_", suffix=".tmp",
                                       dir=folder)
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
            logger.warning("写入自算维护元数据失败：%s", exc)
            return False

    def auto_due(self, now: datetime | None = None) -> bool:
        """后台自动维护是否到期：工作日每日一次；失败最多重试 2 次且间隔 ≥15 分钟。"""
        now = now or self._now()
        if now.weekday() >= 5:
            return False
        meta = self.load_meta()
        today = now.date().isoformat()
        last_date = str(meta.get("attempt_date")
                        or meta.get("last_attempt_at") or "")[:10]
        if last_date == today:
            if bool(meta.get("last_attempt_ok")):
                return False
            attempts = int(meta.get("attempts_today") or 0)
            if attempts >= AUTO_MAX_ATTEMPTS_PER_DAY:
                return False
            try:
                prev = datetime.strptime(
                    str(meta.get("last_attempt_at") or "")[:19],
                    "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return True
            if now - prev < timedelta(minutes=AUTO_RETRY_MINUTES):
                return False
            return True
        return True

    # ---------------- 目标池 / 各步骤 ----------------
    def target_groups(self, codes=None) -> dict:
        """返回 `{"pilot_codes":[...], "pilot_symbols":[...], "stock_symbols":[...]}`。

        ★2.61 D3：自动维护（codes=None）时，试点列表 + 本地已有自算历史的指数一起持续维护；
        显式传入 codes（脚本/诊断）时严格按传入集合，不自动扩面。
        """
        lake = self._lake_obj()
        p_codes = pilot_codes(codes)
        if codes is None:
            for extra in self_history_codes(lake):
                if extra and extra not in p_codes:
                    p_codes.append(extra)
        detail = self._detail_obj()
        pilot_symbols: list[str] = []
        for code in p_codes:
            try:
                payload = detail.load_constituents(code, refresh=False)
            except Exception:  # noqa: BLE001
                payload = {}
            for c in (payload or {}).get("stocks") or []:
                sym = str(c.get("code") or c.get("symbol") or "").strip()
                if sym and sym not in pilot_symbols:
                    pilot_symbols.append(sym)
        from core.index_valuation_self import constituent_six_code
        p_six = []
        for sym in pilot_symbols:
            six = constituent_six_code(sym)
            if six and six not in p_six:
                p_six.append(six)
        try:
            base = [str(s) for s in (universe_symbols() or []) if str(s).strip()]
        except Exception:  # noqa: BLE001
            base = []
        pooled: list[str] = []
        for s in list(base) + p_six:
            if s and s not in pooled:
                pooled.append(s)
        return {"pilot_codes": p_codes, "pilot_symbols": p_six,
                "stock_symbols": pooled, "watch_portfolio_symbols": sorted(
                    set(base))}

    def ensure_constituents(self, codes=None, *, force: bool = False,
                            should_stop=None, progress=None) -> dict:
        detail = self._detail_obj()
        out = {"ok": 0, "skipped": 0, "failed": 0, "errors": [], "results": []}
        for code in pilot_codes(codes):
            if callable(should_stop) and should_stop():
                break
            code = str(code or "").strip()
            if not code:
                continue
            try:
                st = detail.constituents_status(code)
                if not force and not st.get("needs"):
                    out["skipped"] += 1
                    out["results"].append({"code": code, "ok": True,
                                           "skipped": True})
                    continue
                data = detail.fetch_constituents(code)
                ok = bool((data or {}).get("ok"))
                if ok:
                    out["ok"] += 1
                else:
                    out["failed"] += 1
                out["results"].append({"code": code, "ok": ok, "skipped": False,
                                       "stocks": len((data or {}).get("stocks") or [])})
            except Exception as exc:  # noqa: BLE001
                out["failed"] += 1
                out["errors"].append(f"{code}: {str(exc)[:140]}")
                out["results"].append({"code": code, "ok": False,
                                       "error": str(exc)[:140]})
            if callable(progress):
                progress("constituents", {"code": code})
        return out

    def ensure_fin_reports(self, *, quarters: int = 6, max_fetch: int = 0,
                           force: bool = False, should_stop=None,
                           progress=None) -> dict:
        lake = self._lake_obj()
        local_q = self._stock_obj().report_quarters()
        latest_local = max(local_q) if local_q else ""
        try:
            default_q = latest_report_date().strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            default_q = latest_local or self._now().strftime("%Y-%m-%d")
        end_date = max(latest_local, default_q) if latest_local else default_q
        qs = quarter_ends(end_date, count=quarters)
        missing = [q for q in qs if force or not lake.exists("fin_report", q)]
        if max_fetch and int(max_fetch) > 0:
            missing = missing[:int(max_fetch)]
        if not missing:
            return {"ok": 0, "failed": 0, "skipped": len(qs),
                    "missing_targets": [], "results": []}
        results = backfill_fin_reports(missing, lake=lake, sync=self._sync_obj(),
                                       skip_existing=False,
                                       should_stop=should_stop)
        ok_n = sum(1 for r in results if r.get("ok"))
        failed_n = sum(1 for r in results if not r.get("ok"))
        return {"ok": ok_n, "failed": failed_n,
                "skipped": len(qs) - len(missing),
                "missing_targets": missing, "results": results}

    def ensure_dividends(self, symbols, *, force: bool = False,
                         max_refresh: int = 0, should_stop=None,
                         progress=None) -> dict:
        div = self._dividend_obj()
        candidates = []
        for raw in symbols or []:
            sym = str(raw or "").strip()
            if not sym or sym in candidates:
                continue
            if force or not div.is_fresh(sym, DIVIDEND_TTL_HOURS):
                candidates.append(sym)
        if max_refresh and int(max_refresh) > 0:
            candidates = candidates[:int(max_refresh)]
        if not candidates:
            return {"targets": 0, "counts": {"ok": 0, "failed": 0,
                                             "skipped": 0, "events": 0},
                    "by_source": {}, "results": []}

        def _prog(i, n, sym, res):
            if callable(progress):
                progress("dividends", {"done": i, "total": n, "symbol": sym,
                                       "ok": bool(res.get("ok"))})

        res = div.refresh_symbols(candidates, force=force, progress=_prog)
        return res

    def ensure_raw_daily(self, symbols, *, force: bool = False,
                         max_refresh: int = 0, should_stop=None,
                         progress=None) -> dict:
        from data.index_valuation_service import expected_settled_weekday
        expected = expected_settled_weekday(self._now()).strftime("%Y-%m-%d")
        stock = self._stock_obj()
        candidates = []
        for raw in symbols or []:
            sym = str(raw or "").strip()
            if not sym or sym in candidates:
                continue
            try:
                pdate, _px = stock.price_on(sym, None)
            except Exception:  # noqa: BLE001
                pdate = ""
            if force or not pdate or pdate < expected:
                candidates.append(sym)
        if max_refresh and int(max_refresh) > 0:
            candidates = candidates[:int(max_refresh)]
        if not candidates:
            return {"expected_date": expected, "targets": 0, "ok": 0,
                    "failed": 0, "skipped": 0, "results": []}
        results = []
        for sym in candidates:
            if callable(should_stop) and should_stop():
                break
            part = backfill_raw_daily([sym], lake=self._lake_obj(),
                                      sync=self._sync_obj())
            if not part:
                break
            results.extend(part)
            if callable(progress):
                progress("raw_daily", {"symbol": sym, "ok": bool(part[0].get("ok"))})
        ok_n = sum(1 for r in results if r.get("ok") and not r.get("skipped"))
        skip_n = sum(1 for r in results if r.get("skipped"))
        return {"expected_date": expected, "targets": len(candidates),
                "ok": ok_n, "failed": len(results) - ok_n - skip_n,
                "skipped": skip_n, "results": results}

    def run(self, codes=None, *, fetch_constituents: bool = True,
            fetch_reports: bool = True, fetch_raw: bool = True,
            refresh_dividends: bool = True, force: bool = False,
            max_raw: int = 0, max_dividends: int = 0, max_reports: int = 0,
            quarters: int = 6, record_stock_history: bool = True,
            record_pilot: bool = True, update_meta: bool = True,
            should_stop=None, progress=None) -> dict:
        """执行一轮维护（顺序：成分→财报→分红→raw→记录自算→保存元数据）。"""
        t0 = time.time()
        now = self._now()
        summary: dict = {"started_at": now.strftime("%Y-%m-%d %H:%M:%S"),
                         "steps": {}, "cancelled": False}
        groups = self.target_groups(codes)
        if fetch_constituents:
            try:
                summary["steps"]["constituents"] = self.ensure_constituents(
                    codes, force=force, should_stop=should_stop, progress=progress)
            except Exception as exc:  # noqa: BLE001 —— 单步异常不阻断后续与本地自算记录
                summary["steps"]["constituents"] = {"error": str(exc)[:160]}
            # 成分刷新后重新取目标池（试点成分股可能新增）
            groups = self.target_groups(codes)
        symbols = groups["stock_symbols"]
        if fetch_reports:
            try:
                summary["steps"]["fin_reports"] = self.ensure_fin_reports(
                    quarters=quarters, max_fetch=max_reports, force=False,
                    should_stop=should_stop, progress=progress)
            except Exception as exc:  # noqa: BLE001
                summary["steps"]["fin_reports"] = {"error": str(exc)[:160]}
        if refresh_dividends:
            try:
                summary["steps"]["dividends"] = self.ensure_dividends(
                    symbols, force=force, max_refresh=max_dividends,
                    should_stop=should_stop, progress=progress)
            except Exception as exc:  # noqa: BLE001
                summary["steps"]["dividends"] = {"error": str(exc)[:160]}
        if fetch_raw:
            try:
                summary["steps"]["raw_daily"] = self.ensure_raw_daily(
                    symbols, force=force, max_refresh=max_raw,
                    should_stop=should_stop, progress=progress)
            except Exception as exc:  # noqa: BLE001
                summary["steps"]["raw_daily"] = {"error": str(exc)[:160]}
        cancelled = callable(should_stop) and bool(should_stop())
        summary["cancelled"] = cancelled
        if record_stock_history and not cancelled:
            # 只为自选/组合池（小池）逐日记录个股自算历史；指数成分股不逐个写历史文件
            # （指数自算每次从本地财报/raw/分红实时聚合即可，避免 300+ 文件/日膨胀）。
            hist_syms = list(groups.get("watch_portfolio_symbols") or [])
            try:
                vals = (self._stock_obj().latest_valuations(hist_syms, record=True)
                        if hist_syms else {})
                summary["steps"]["stock_history"] = {
                    "targets": len(hist_syms), "computed": len(vals),
                    "with_value": sum(1 for r in vals.values()
                                      if any(r.get(k) is not None
                                             for k in ("pe", "pb", "roe", "xilv"))),
                }
            except Exception as exc:  # noqa: BLE001
                summary["steps"]["stock_history"] = {"error": str(exc)[:160]}
        if record_pilot and not cancelled:
            try:
                summary["steps"]["pilot"] = self._self_obj().record_pilot_snapshots(
                    codes=groups["pilot_codes"])
            except Exception as exc:  # noqa: BLE001
                summary["steps"]["pilot"] = {"error": str(exc)[:160]}
        summary["targets"] = len(symbols)
        summary["pilot_codes"] = groups["pilot_codes"]
        summary["elapsed_s"] = round(time.time() - t0, 2)
        summary["ok"] = not cancelled
        # 元数据记节奏（自动调度用）；手动分批 prepare 不占用当日自动维护额度
        if update_meta:
            meta = self.load_meta()
            today = now.date().isoformat()
            attempts = (int(meta.get("attempts_today") or 0) + 1
                        if str(meta.get("attempt_date") or "") == today else 1)
            meta.update({
                "schema": 1,
                "last_attempt_at": summary["started_at"],
                "attempt_date": today,
                "attempts_today": attempts,
                "last_attempt_ok": bool(summary["ok"]),
                "last_elapsed_s": summary["elapsed_s"],
                "last_targets": len(symbols),
                "last_error": "",
            })
            self.save_meta(meta)
        return summary
