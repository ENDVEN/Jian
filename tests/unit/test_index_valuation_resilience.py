"""指数估值数据源多样化与断源演练单测（★2.60 / D2 备源 + D4 断源）。"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from unittest import mock

import pandas as pd

from config import settings
from data.index_valuation_backup import (
    DANJUAN_SOURCE_NAME, DanjuanFetchError, DanjuanIndexValuationProvider,
    danjuan_code_to_registry_code, normalize_danjuan_items,
)
from data.index_valuation_detail import IndexValuationDetailService
from data.index_valuation_feed import (
    IndexValuationFetchError, ProviderChain, api_covered_codes,
    merge_partial_snapshot_rows,
)
from data.index_valuation_history import load_history
from data.index_valuation_service import IndexValuationService
from data.market_db import get_lake


class _FailingProvider:
    source_name = "坏主源"

    def fetch_categories(self):
        raise IndexValuationFetchError("primary down")

    def fetch_history(self, code, metric="pe", years=10):
        raise IndexValuationFetchError("history down")

    def fetch_constituents(self, code):
        raise IndexValuationFetchError("constituents down")

    def fetch_funds(self, code):
        raise IndexValuationFetchError("funds down")


class _WorkingProvider:
    source_name = "好主源"

    def __init__(self, rows):
        self._rows = rows
        self.constituents_calls = 0
        self.funds_calls = 0

    def fetch_categories(self):
        return [{"key": "all", "rows": [dict(r) for r in self._rows]}]

    def fetch_history(self, code, metric="pe", years=10):
        raise IndexValuationFetchError("history not implemented")

    def fetch_constituents(self, code):
        self.constituents_calls += 1
        return {
            "gp": {"list": [{
                "code": "601899.SH", "name": "紫金矿业", "perect": "18.19%",
                "price": 10.0, "zdf": 1.2, "sw_category": "有色金属",
                "scale": "500亿"}]},
            "hy": {"sw_category": {"series": [
                {"name": "有色金属", "data1": "100%"}]}},
        }

    def fetch_funds(self, code):
        self.funds_calls += 1
        return {
            "hot": {"list": [{"fund_code": "516650", "fund_name": "有色ETF",
                              "zf": 1.2, "gm": "10亿", "main_code": "516650"}]},
            "all": {"list": [{"fund_code": "516650", "fund_name": "有色ETF",
                              "zf": 1.2, "gm": "10亿", "main_code": "516650"}]},
            "etf": {"list": [{"fund_code": "516650", "fund_name": "有色ETF",
                              "zf": 1.2, "gm": "10亿", "main_code": "516650"}]},
            "cw_fund": {"list": []},
            "sum": 1,
        }


def _raw_row(code, pe=12.0, pb=1.5, xilv=3.0, roe=0.10, date="2026-12-17"):
    return {
        "code": code, "name": code, "pe": pe, "pb": pb, "xilv": xilv,
        "roe": roe, "pe_pct": 50.0, "pb_pct": 40.0, "xilv_pct": 60.0,
        "ytd": 1.0, "insufficient": False, "start_date": "", "stale": False,
        "update_time": date, "not_applicable": False, "desc": "较低",
    }


def _danjuan_payload():
    ts = 1797523200000  # 2026-12 附近毫秒时间戳
    return {"data": {"items": [
        {"index_code": "SH000300", "name": "沪深300", "pe": 13.1809,
         "pb": 1.3683, "pe_percentile": 0.5948, "pb_percentile": 0.2968,
         "roe": 0.1038, "yeild": 0.0287, "ts": ts},
        {"index_code": "CSI930713", "name": "CS人工智", "pe": 36.63,
         "pb": 5.58, "pe_percentile": 0.1169, "pb_percentile": 0.8234,
         "roe": 0.1525, "yeild": 0.0072, "ts": ts},
        {"index_code": "SZ399393", "name": "全空占位", "pe": 0, "pb": 0,
         "pe_percentile": 0, "pb_percentile": 0, "roe": 0, "yeild": 0,
         "ts": ts},
        {"index_code": "UNKNOWN.X", "name": "未知", "pe": 10.0, "pb": 1.0,
         "roe": 0.1, "yeild": 0.01, "ts": ts},
    ]}}


class DanjuanProviderTest(unittest.TestCase):
    def test_code_mapping_and_normalize_fields(self):
        self.assertEqual(danjuan_code_to_registry_code("SH000300"), "000300.SH")
        self.assertEqual(danjuan_code_to_registry_code("SZ399006"), "399006.SZ")
        self.assertEqual(danjuan_code_to_registry_code("CSI930713"), "930713.CSI")
        self.assertEqual(danjuan_code_to_registry_code("CSIH30269"), "h30269.CSI")
        self.assertEqual(danjuan_code_to_registry_code("HKHSI"), "HSI.HI")
        self.assertEqual(danjuan_code_to_registry_code("HKHSTECH"), "HSTECH.HI")
        self.assertEqual(danjuan_code_to_registry_code("SP500"), "SPX.GI")
        self.assertEqual(danjuan_code_to_registry_code("NOPE"), "")
        rows = normalize_danjuan_items(_danjuan_payload()["data"]["items"],
                                       fetched_at="2026-12-18 18:00:00")
        by = {r["code"]: r for r in rows}
        self.assertEqual(set(by), {"000300.SH", "930713.CSI"})
        r = by["000300.SH"]
        self.assertAlmostEqual(r["pe"], 13.1809, places=4)
        self.assertAlmostEqual(r["pb"], 1.3683, places=4)
        self.assertAlmostEqual(r["xilv"], 2.87, places=4)
        self.assertAlmostEqual(r["roe"], 0.1038, places=6)
        self.assertAlmostEqual(r["pe_pct"], 59.48, places=2)
        self.assertAlmostEqual(r["pb_pct"], 29.68, places=2)
        self.assertIsNone(r["xilv_pct"])
        self.assertRegex(r["update_time"], r"^\d{4}-\d{2}-\d{2}$")
        # 全空占位/未知代码被跳过（不覆盖旧快照、不猜代码）
        self.assertNotIn("SZ399393", by)
        # 备源声明为部分覆盖
        self.assertTrue(getattr(DanjuanIndexValuationProvider, "partial_coverage", False))

    def test_provider_chain_falls_back_to_backup(self):
        backup = DanjuanIndexValuationProvider(fetcher=_danjuan_payload)
        chain = ProviderChain([_FailingProvider(), backup])
        blocks = chain.fetch_categories()
        self.assertEqual(len(blocks), 1)
        self.assertEqual(chain.last_source_name, DANJUAN_SOURCE_NAME)
        self.assertTrue(chain.last_partial_coverage)
        self.assertEqual(api_covered_codes(blocks), {"000300.SH", "930713.CSI"})
        # 主源可取时绝不走备源、也不标部分覆盖
        ok_chain = ProviderChain([_WorkingProvider([_raw_row("000300.SH")]), backup])
        ok_chain.fetch_categories()
        self.assertEqual(ok_chain.last_source_name, "好主源")
        self.assertFalse(ok_chain.last_partial_coverage)
        # 全部失败：抛错并保留各源错误信息
        bad = ProviderChain([_FailingProvider(),
                             DanjuanIndexValuationProvider(fetcher=lambda: {})])
        with self.assertRaises(IndexValuationFetchError) as ctx:
            bad.fetch_categories()
        self.assertIn("所有数据源均失败", str(ctx.exception))
        self.assertFalse(bad.last_partial_coverage)
        with self.assertRaises(DanjuanFetchError):
            DanjuanIndexValuationProvider(fetcher=lambda: {"data": {"items": []}}) \
                .fetch_categories()

    def test_merge_partial_rows_preserves_uncovered(self):
        new_rows = [
            {"code": "000300.SH", "source": DANJUAN_SOURCE_NAME, "pe": 13.2,
             "pb": 1.37, "xilv": 2.87, "roe": 0.10, "stale": False},
            {"code": "000811.CSI", "source": DANJUAN_SOURCE_NAME, "pe": None,
             "pb": None, "xilv": None, "roe": None, "stale": False},
            {"code": "999999.CSI", "source": DANJUAN_SOURCE_NAME, "pe": None,
             "pb": None, "xilv": None, "roe": None, "stale": False},
        ]
        prev_rows = [{"code": "000811.CSI", "source": "参考站公开接口",
                      "pe": 11.23, "pb": 2.4, "xilv": 2.31, "roe": 0.214,
                      "stale": False, "update_time": "2026-12-17"}]
        out = merge_partial_snapshot_rows(new_rows, prev_rows, {"000300.SH"})
        by = {r["code"]: r for r in out}
        self.assertEqual(by["000300.SH"]["source"], DANJUAN_SOURCE_NAME)
        self.assertAlmostEqual(by["000300.SH"]["pe"], 13.2)
        self.assertEqual(by["000811.CSI"]["source"], "参考站公开接口")
        self.assertAlmostEqual(by["000811.CSI"]["pe"], 11.23)
        self.assertTrue(by["000811.CSI"]["stale"])
        self.assertEqual(by["999999.CSI"]["pe"], None)


class IndexValuationResilienceTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_idx_resilience_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_partial_backup_refresh_merges_and_keeps_uncovered_old(self):
        now = datetime(2026, 12, 18, 18, 0, 0)
        primary = _WorkingProvider([
            _raw_row("000811.CSI", pe=11.23, pb=2.4, xilv=2.31, roe=0.214),
            _raw_row("000300.SH", pe=13.24, pb=1.36, xilv=3.0, roe=0.1029),
            _raw_row("930713.CSI", pe=36.63, pb=5.58, xilv=0.72, roe=0.1525),
        ])
        svc = IndexValuationService(lake=self.lake, now_fn=lambda: now,
                                    providers=[primary])
        snap0 = svc.refresh()
        self.assertTrue(snap0.get("ok"))
        hist_000811_before = load_history(self.lake, "000811.CSI").copy()
        hist_000300_before_len = len(load_history(self.lake, "000300.SH"))

        backup = DanjuanIndexValuationProvider(fetcher=_danjuan_payload)
        svc2 = IndexValuationService(
            lake=self.lake, now_fn=lambda: now,
            providers=[_FailingProvider(), backup])
        snap = svc2.refresh()
        self.assertTrue(snap.get("ok"), snap.get("reason"))
        self.assertEqual(snap.get("status"), "ok")
        rows = {r["code"]: r for r in snap.get("rows") or []}
        # 覆盖到的指数：备源新值 + 备源来源
        self.assertEqual(rows["000300.SH"]["source"], DANJUAN_SOURCE_NAME)
        self.assertAlmostEqual(rows["000300.SH"]["pe"], 13.1809, places=4)
        self.assertAlmostEqual(rows["930713.CSI"]["pe_pct"], 11.69, places=2)
        self.assertFalse(rows["000300.SH"]["stale"])
        # 未覆盖的 000811：保留旧值/旧来源并标陈旧
        self.assertEqual(rows["000811.CSI"]["source"], "好主源")
        self.assertAlmostEqual(rows["000811.CSI"]["pe"], 11.23)
        self.assertAlmostEqual(rows["000811.CSI"]["pb"], 2.4)
        self.assertTrue(rows["000811.CSI"]["stale"])
        meta = snap.get("meta") or {}
        self.assertTrue(meta.get("partial_backup"))
        self.assertEqual(meta.get("source"), DANJUAN_SOURCE_NAME)
        self.assertGreaterEqual(int(meta.get("covered_codes") or 0), 2)
        # 历史只追加备源覆盖的指数；未覆盖的 000811 历史原样
        hist_000811_after = load_history(self.lake, "000811.CSI")
        self.assertEqual(len(hist_000811_after), len(hist_000811_before))
        self.assertEqual(str(hist_000811_after["date"].iloc[-1]),
                         str(hist_000811_before["date"].iloc[-1]))
        hist_000300_after = load_history(self.lake, "000300.SH")
        self.assertGreaterEqual(len(hist_000300_after), hist_000300_before_len)
        self.assertIn(DANJUAN_SOURCE_NAME, set(hist_000300_after["source"]))

        # 主源恢复后：全量刷新回到主源，陈旧标记清除
        svc3 = IndexValuationService(
            lake=self.lake, now_fn=lambda: now,
            providers=[_WorkingProvider([
                _raw_row("000811.CSI", pe=11.5, pb=2.45, xilv=2.3, roe=0.22,
                         date="2026-12-18"),
                _raw_row("000300.SH", pe=13.3, pb=1.37, xilv=3.0, roe=0.103,
                         date="2026-12-18"),
            ])])
        snap3 = svc3.refresh()
        self.assertTrue(snap3.get("ok"))
        rows3 = {r["code"]: r for r in snap3.get("rows") or []}
        self.assertEqual(rows3["000811.CSI"]["source"], "好主源")
        self.assertAlmostEqual(rows3["000811.CSI"]["pe"], 11.5)
        self.assertFalse(rows3["000811.CSI"]["stale"])
        self.assertFalse(bool((snap3.get("meta") or {}).get("partial_backup")))

    def test_self_calc_pilot_records_even_when_all_sources_down(self):
        """★2.61 D3：外部刷新成功/失败都触发本地自算试点记录（断源仍持续积累）。"""
        now = datetime(2026, 12, 18, 18, 0, 0)
        with mock.patch(
                "data.index_valuation_self.IndexValuationSelfService"
                ".record_pilot_snapshots",
                return_value={"000811.CSI": "added"}) as fn:
            ok_svc = IndexValuationService(
                lake=self.lake, now_fn=lambda: now,
                providers=[_WorkingProvider([_raw_row("000811.CSI")])])
            self.assertTrue(ok_svc.refresh().get("ok"))
            self.assertEqual(fn.call_count, 1)
            down = IndexValuationService(
                lake=self.lake, now_fn=lambda: now,
                providers=[_FailingProvider()])
            with self.assertRaises(IndexValuationFetchError):
                down.refresh()
            self.assertEqual(fn.call_count, 2)
            snap = down.load_snapshot(now=now)
            self.assertTrue(snap.get("ok"))
            self.assertEqual(snap.get("status"), "failed")
            self.assertFalse(snap.get("last_attempt_ok"))

    def test_outage_drill_all_sources_down_keeps_local_snapshot(self):
        now = datetime(2026, 12, 18, 18, 0, 0)
        primary = _WorkingProvider([
            _raw_row("000811.CSI", pe=11.23, pb=2.4, xilv=2.31, roe=0.214),
            _raw_row("000300.SH", pe=13.24, pb=1.36, xilv=3.0, roe=0.1029),
        ])
        svc = IndexValuationService(lake=self.lake, now_fn=lambda: now,
                                    providers=[primary])
        ok_snap = svc.refresh()
        self.assertTrue(ok_snap.get("ok"))
        hist_before = load_history(self.lake, "000811.CSI").copy()

        down = IndexValuationService(
            lake=self.lake, now_fn=lambda: now,
            providers=[_FailingProvider()])
        with self.assertRaises(IndexValuationFetchError):
            down.refresh()
        after = down.load_snapshot(now=now)
        self.assertTrue(after.get("ok"), "源断开后本地快照必须仍可用")
        self.assertEqual(after.get("status"), "failed")
        self.assertFalse(after.get("last_attempt_ok"))
        self.assertIn("primary down", str(after.get("last_error") or ""))
        rows = {r["code"]: r for r in after.get("rows") or []}
        self.assertAlmostEqual(rows["000811.CSI"]["pe"], 11.23)
        self.assertAlmostEqual(rows["000300.SH"]["pb"], 1.36)
        self.assertEqual(rows["000811.CSI"]["source"], "好主源")
        hist_after = load_history(self.lake, "000811.CSI")
        self.assertEqual(len(hist_after), len(hist_before))
        self.assertEqual(hist_after["pe"].tolist(), hist_before["pe"].tolist())

    def test_detail_outage_keeps_constituents_and_funds_cache(self):
        now = datetime(2026, 12, 18, 10, 0, 0)
        working = _WorkingProvider([])
        svc = IndexValuationDetailService(lake=self.lake, provider=working,
                                          now_fn=lambda: now)
        self.assertTrue(svc.fetch_constituents("000811.CSI").get("ok"))
        self.assertTrue(svc.fetch_funds("000811.CSI").get("ok"))
        self.assertEqual(working.constituents_calls, 1)
        self.assertEqual(working.funds_calls, 1)

        def _bad_bond():
            raise RuntimeError("bond down")

        down = IndexValuationDetailService(
            lake=self.lake, provider=_FailingProvider(),
            bond_fetcher=_bad_bond, now_fn=lambda: now)
        # 断源刷新失败：保留旧缓存并可回退返回（不再返回空态）
        c = down.load_constituents("000811.CSI", refresh=True)
        self.assertTrue(c.get("ok"))
        self.assertEqual([s["code"] for s in c.get("stocks") or []], ["601899.SH"])
        f = down.load_funds("000811.CSI", refresh=True)
        self.assertTrue(f.get("ok"))
        self.assertEqual(f["groups"]["hot"][0]["fund_code"], "516650")
        # 无缓存的新代码断源：安全空态，不报错
        self.assertFalse(down.load_constituents("000300.SH", refresh=True).get("ok"))
        self.assertFalse(down.load_funds("000300.SH", refresh=True).get("ok"))
        # refresh_detail 单项失败只记录错误，不改写旧缓存
        res = down.refresh_detail("000811.CSI")
        self.assertTrue(res.get("errors"))
        cached = down.load_constituents("000811.CSI")
        self.assertTrue(cached.get("ok"))


if __name__ == "__main__":
    unittest.main()
