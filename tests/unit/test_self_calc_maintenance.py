"""自算补数据维护服务单测（★2.52 / INDEX-VALUATION S3 收尾；全部离线打桩）。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime

import pandas as pd

from config import settings
from data.market_db import get_lake
from data.self_calc_maintenance import (
    SelfCalcMaintenanceService, backfill_dividends, quarter_ends,
)


class _FakeDetail:
    def __init__(self, status=None):
        self._status = status or {}
        self.fetched = []

    def constituents_status(self, code):
        return self._status.get(code, {"exists": False, "needs": True})

    def fetch_constituents(self, code):
        self.fetched.append(code)
        return {"ok": True, "stocks": [{"code": "600519.SH"}]}

    def load_constituents(self, code, refresh=False):
        return {"ok": True, "stocks": [{"code": "600519.SH"}]}


class _FakeStock:
    def __init__(self, last_dates=None, reports=None):
        self._last = last_dates or {}
        self._reports = reports or []
        self.recorded = []

    def report_quarters(self):
        return list(self._reports)

    def price_on(self, symbol, as_of_date=None):
        return self._last.get(str(symbol), ("", None))

    def latest_valuations(self, symbols, record=True):
        self.recorded.append((list(symbols), bool(record)))
        return {str(s): {"pe": 10.0, "pb": 1.0, "date": "2026-12-17"}
                for s in symbols}


class _FakeSync:
    def __init__(self, raw_ok=True):
        self.fin_calls = []
        self.raw_calls = []
        self.raw_ok = raw_ok

    def refresh_fin_report(self, q):
        self.fin_calls.append(q)
        return {"ok": True, "rows": 100, "message": "fake"}

    def refresh_one(self, symbol, zone="", min_date="", **kwargs):
        self.raw_calls.append((symbol, zone))
        if not self.raw_ok:
            raise RuntimeError("network down")
        return {"ok": True, "symbol": symbol, "zone": zone, "rows": 2}


class _FakeDividend:
    def __init__(self, fresh=None, raise_on=None):
        self.fresh = set(fresh or [])
        self.calls = []
        self.raise_on = raise_on

    def is_fresh(self, sym, max_age_hours=24):
        return str(sym) in self.fresh

    def refresh_symbols(self, symbols, *, force=False, max_age_hours=24,
                        progress=None):
        self.calls.append((list(symbols), bool(force)))
        results = []
        for i, s in enumerate(symbols):
            ok = s != self.raise_on
            results.append({"symbol": s, "ok": ok, "skipped": False,
                            "source": "cninfo_dividend", "events": 1 if ok else 0,
                            "reason": "" if ok else "fail"})
            if callable(progress):
                progress(i + 1, len(symbols), s, results[-1])
        return {"targets": len(symbols), "counts": {
            "ok": sum(1 for r in results if r["ok"]), "failed": 0,
            "skipped": 0, "events": len(results)}, "results": results}


class _FakeSelf:
    def __init__(self):
        self.calls = []

    def record_pilot_snapshots(self, codes=None, asof=None):
        self.calls.append((list(codes or []), asof))
        return {str(c): "added" for c in (codes or [])}


class TestSelfCalcMaintenance(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_maint_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()
        self.now = datetime(2026, 12, 18, 18, 0, 0)   # 周五收盘后
        self._orig_universe = None
        import data.self_calc_maintenance as mod
        self._mod = mod
        self._orig_universe = mod.universe_symbols
        mod.universe_symbols = lambda: ["600519", "000001"]
        self.detail = _FakeDetail(status={"TEST.CSI": {"exists": True, "needs": False}})
        self.stock = _FakeStock(last_dates={
            "600519": ("2026-12-17", 30.0),
            "000001": ("2026-12-16", 13.0),
        }, reports=["2025-09-30", "2025-12-31", "2026-03-31",
                    "2026-06-30", "2026-09-30"])
        self.sync = _FakeSync()
        self.div = _FakeDividend(fresh={"600519"})
        self.self_svc = _FakeSelf()

    def tearDown(self):
        self._mod.universe_symbols = self._orig_universe
        settings.USER_DATA_DIR = self._old_dir
        self._tmp.cleanup()

    def _svc(self, **kw):
        params = dict(lake=self.lake, now_fn=lambda: self.now,
                      detail_service=self.detail, stock_service=self.stock,
                      sync=self.sync, dividend_service=self.div,
                      self_service=self.self_svc)
        params.update(kw)
        return SelfCalcMaintenanceService(**params)

    def test_quarter_ends_and_auto_due(self):
        self.assertEqual(quarter_ends("2026-09-30", 5),
                         ["2025-09-30", "2025-12-31", "2026-03-31",
                          "2026-06-30", "2026-09-30"])
        svc = self._svc()
        self.assertTrue(svc.auto_due())       # 首次无 meta
        # 周末不自动跑（避免无谓请求）
        sat = datetime(2026, 12, 19, 10, 0, 0)
        self.assertFalse(self._svc(now_fn=lambda: sat).auto_due())
        # 跑过一轮成功 ⇒ 当日不重复
        summary = svc.run(codes=["TEST.CSI"], fetch_constituents=False,
                          fetch_reports=False, fetch_raw=False,
                          refresh_dividends=False, record_stock_history=False,
                          record_pilot=False)
        self.assertTrue(summary["ok"])
        self.assertFalse(svc.auto_due())
        # 失败当日最多重试 2 次，15 分钟内不重试
        meta = svc.load_meta()
        meta.update({"last_attempt_ok": False, "attempts_today": 1,
                     "attempt_date": "2026-12-18",
                     "last_attempt_at": "2026-12-18 17:58:00"})
        svc.save_meta(meta)
        self.assertFalse(svc.auto_due())
        later = datetime(2026, 12, 18, 18, 20, 0)
        self.assertTrue(self._svc(now_fn=lambda: later).auto_due())
        meta.update({"attempts_today": 2})
        svc.save_meta(meta)
        self.assertFalse(self._svc(now_fn=lambda: later).auto_due())

    def test_ensure_steps_respect_limits_cache_and_cancel(self):
        svc = self._svc()
        # 成分：已新鲜跳过；缺缓存才抓
        res = svc.ensure_constituents(codes=["TEST.CSI", "NEW.CSI"])
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["ok"], 1)
        self.assertEqual(self.detail.fetched, ["NEW.CSI"])
        # 财报：本地已有 5 季，2025-06-30 缺失；max_fetch=1 只补这一季
        self.lake.save_data("fin_report", "2025-06-30", pd.DataFrame(
            [{"symbol": "600519", "report_date": "2025-06-30"}]))
        # 上面造了 6 个季度都存在，再删掉一个模拟缺失
        self.lake.delete_data("fin_report", "2025-06-30")
        rep = svc.ensure_fin_reports(quarters=6, max_fetch=1)
        self.assertEqual(rep["missing_targets"], ["2025-06-30"])
        self.assertEqual(self.sync.fin_calls, ["2025-06-30"])
        self.assertEqual(rep["ok"], 1)
        # 分红：只刷非新鲜项（600519 新鲜跳过，000001 刷新）；max 限制
        div = svc.ensure_dividends(["600519", "000001", "600000"], max_refresh=1)
        self.assertEqual(self.div.calls, [(["000001"], False)])
        self.assertEqual(div["targets"], 1)
        # raw：600519 已到应有日（12-18 18:00 → 周五 12-18）→ 未到，000001 也缺；max=1
        raw = svc.ensure_raw_daily(["600519", "000001"], max_refresh=1)
        self.assertEqual(raw["expected_date"], "2026-12-18")
        self.assertEqual(raw["targets"], 1)
        self.assertEqual(self.sync.raw_calls[0][0], "600519")
        self.assertTrue(raw["results"][0]["ok"])
        # should_stop 在循环间生效：第二只不再请求
        self.sync.raw_calls.clear()
        calls = {"n": 0}

        def stop():
            calls["n"] += 1
            return calls["n"] > 1

        raw2 = svc.ensure_raw_daily(["600519", "000001"], max_refresh=0,
                                    should_stop=stop)
        self.assertEqual(len(self.sync.raw_calls), 1)

    def test_run_orchestration_and_metadata(self):
        # 模拟缺一季财报（其余本地已有），raw 600519 已最新、000001 落后
        self.stock._last = {"600519": ("2026-12-18", 30.0),
                            "000001": ("2026-12-16", 13.0)}
        svc = self._svc()
        summary = svc.run(codes=["TEST.CSI"], fetch_constituents=False,
                          fetch_reports=True, fetch_raw=True,
                          refresh_dividends=True, max_raw=2,
                          max_dividends=5, max_reports=1,
                          record_stock_history=True, record_pilot=True)
        self.assertTrue(summary["ok"])
        self.assertIn("steps", summary)
        self.assertEqual(summary["steps"]["dividends"]["targets"], 1)   # 只刷 000001
        self.assertEqual(self.div.calls[-1][0], ["000001"])
        self.assertEqual(sorted(self.stock.recorded[-1][0]), ["000001", "600519"])
        self.assertEqual(len(self.self_svc.calls), 1)
        meta = svc.load_meta()
        self.assertTrue(meta["last_attempt_ok"])
        self.assertEqual(meta["attempts_today"], 1)
        # 取消：不记录自算/试点
        self.stock.recorded.clear()
        self.self_svc.calls.clear()
        res2 = self._svc().run(codes=["TEST.CSI"], fetch_constituents=False,
                               fetch_reports=False, fetch_raw=True,
                               refresh_dividends=False,
                               should_stop=lambda: True)
        self.assertTrue(res2["cancelled"])
        self.assertFalse(res2["ok"])
        self.assertEqual(self.stock.recorded, [])
        self.assertEqual(self.self_svc.calls, [])

    def test_auto_targets_include_existing_self_history_codes(self):
        """★2.61 D3 自算扩面：自动维护纳入本地已有自算历史的指数；显式 codes 不扩面。"""
        from data.index_valuation_self import ZONE_INDEX_VALUATION_SELF
        self.lake.save_data(ZONE_INDEX_VALUATION_SELF, "930632.CSI", pd.DataFrame(
            [{"date": "2026-12-17", "pe": 14.0}]))
        svc = self._svc()
        groups = svc.target_groups()
        self.assertIn("930632.CSI", groups["pilot_codes"])
        self.assertIn("000811.CSI", groups["pilot_codes"])
        explicit = svc.target_groups(codes=["TEST.CSI"])
        self.assertEqual(explicit["pilot_codes"], ["TEST.CSI"])

    def test_all_network_steps_failing_still_records_local_history(self):
        """★2.61 D3：所有联网补数步骤异常时仍记录个股/试点本地自算历史与元数据。"""
        class _BadDetail(_FakeDetail):
            def fetch_constituents(self, code):
                raise RuntimeError("reference site down")

        class _BadSync(_FakeSync):
            def refresh_fin_report(self, q):
                raise RuntimeError("eastmoney down")

            def refresh_one(self, symbol, zone="", min_date="", **kwargs):
                raise RuntimeError("sina down")

        class _BadDividend(_FakeDividend):
            def refresh_symbols(self, symbols, **kwargs):
                raise RuntimeError("cninfo down")

        self.stock._reports = []
        self.stock._last = {"600519": ("", None), "000001": ("", None)}
        svc = self._svc(detail_service=_BadDetail(status={
            "TEST.CSI": {"exists": False, "needs": True}}),
            sync=_BadSync(), dividend_service=_BadDividend())
        summary = svc.run(codes=["TEST.CSI"], fetch_constituents=True,
                          fetch_reports=True, fetch_raw=True,
                          refresh_dividends=True, record_stock_history=True,
                          record_pilot=True)
        self.assertTrue(summary["ok"])
        for key in ("constituents", "fin_reports", "dividends", "raw_daily"):
            step = summary["steps"][key]
            failed = ("error" in step or bool(step.get("errors"))
                      or int(step.get("failed") or 0) > 0
                      or any(not r.get("ok") for r in (step.get("results") or [])))
            self.assertTrue(failed, f"{key} 应记录失败但被吞掉: {step}")
        self.assertEqual(len(self.stock.recorded), 1)
        self.assertEqual(sorted(self.stock.recorded[-1][0]), ["000001", "600519"])
        self.assertEqual(len(self.self_svc.calls), 1)
        self.assertEqual(self.self_svc.calls[-1][0], ["TEST.CSI"])
        self.assertTrue(svc.load_meta().get("last_attempt_ok"))

    def test_backfill_dividends_helper_with_fake_service(self):
        class _Svc:
            def refresh_symbols(self, symbols, force=False, max_age_hours=24,
                                progress=None):
                return {"targets": len(symbols), "received": list(symbols),
                        "force": force}
        out = backfill_dividends(["600519", "000001"], service=_Svc())
        self.assertEqual(out["targets"], 2)
        self.assertEqual(out["received"], ["600519", "000001"])


if __name__ == "__main__":
    unittest.main()
