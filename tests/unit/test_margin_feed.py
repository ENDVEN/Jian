"""救市监测 P0（两融账户统计数据源验证 / 纯指标 / 缓存）单测；离线合成数据。"""
from __future__ import annotations

import os
import tempfile
import unittest

import pandas as pd

from config import settings
from core.rescue_metrics import (RESCUE_RULES_VERSION, classify_rescue_state,
                                 detect_pressure_episodes, enrich_rescue_events,
                                 summarize_margin_series)
from data.contracts import DATASETS
from data.lake_schema import MARGIN_DAILY, SCHEMA, schema_for, split_columns
from data.margin_feed import (MARGIN_COLUMNS, MARGIN_SOURCE, MARGIN_SYMBOL,
                              MARGIN_ZONE, fetch_margin_account, load_margin_cache,
                              merge_margin_frames, normalize_margin_frame,
                              parse_margin_account_rows, refresh_margin_cache)
from data.market_db import get_lake
from data.pack_registry import asset_for
from data.rescue_monitor_service import (CURATED_RESCUE_EVENTS,
                                         invalidate_rescue_cache,
                                         load_rescue_page_data,
                                         refresh_rescue_data)


def _raw_rows():
    return [
        {"STATISTICS_DATE": "2026-11-19 00:00:00", "FIN_BALANCE": 21000.5,
         "LOAN_BALANCE": 300.1, "FIN_BUY_AMT": 1200.2, "LOAN_SELL_AMT": 8.0,
         "SECURITY_ORG_NUM": 96, "OPERATEDEPT_NUM": 11600,
         "PERSONAL_INVESTOR_NUM": 800.0, "ORG_INVESTOR_NUM": 50000,
         "INVESTOR_NUM": 300000, "MARGINLIAB_INVESTOR_NUM": 1900000,
         "TOTAL_GUARANTEE": 60000.0, "AVG_GUARANTEE_RATIO": 243.2},
        {"STATISTICS_DATE": "2026-11-20 00:00:00", "FIN_BALANCE": 21508.48,
         "LOAN_BALANCE": 295.0, "FIN_BUY_AMT": 1300.0, "LOAN_SELL_AMT": 7.0,
         "SECURITY_ORG_NUM": 96, "OPERATEDEPT_NUM": 11601,
         "PERSONAL_INVESTOR_NUM": 801.0, "ORG_INVESTOR_NUM": 50010,
         "INVESTOR_NUM": 310000, "MARGINLIAB_INVESTOR_NUM": 1910000,
         "TOTAL_GUARANTEE": 62541.5, "AVG_GUARANTEE_RATIO": 241.2481},
        {"STATISTICS_DATE": "2026-11-23 00:00:00", "FIN_BALANCE": 21419.23,
         "LOAN_BALANCE": 290.0, "FIN_BUY_AMT": 1100.0, "LOAN_SELL_AMT": 6.0,
         "SECURITY_ORG_NUM": 96, "OPERATEDEPT_NUM": 11602,
         "PERSONAL_INVESTOR_NUM": 802.0, "ORG_INVESTOR_NUM": 50020,
         "INVESTOR_NUM": 320000, "MARGINLIAB_INVESTOR_NUM": 1920000,
         "TOTAL_GUARANTEE": 63660.05, "AVG_GUARANTEE_RATIO": 247.0481},
    ]


class MarginFeedTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_margin_feed_")
        settings.USER_DATA_DIR = self._tmp.name
        invalidate_rescue_cache()
        self.lake = get_lake()

    def tearDown(self):
        invalidate_rescue_cache()
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_zone_schema_and_contract(self):
        self.assertIn(MARGIN_ZONE, self.lake.zones)
        self.assertTrue(self.lake.zones[MARGIN_ZONE].endswith(os.path.join("macro", "margin")))
        self.assertIn(MARGIN_ZONE, SCHEMA)
        self.assertIs(SCHEMA[MARGIN_ZONE], MARGIN_DAILY)
        self.assertIs(schema_for(MARGIN_ZONE), MARGIN_DAILY)
        parts = split_columns(
            parse_margin_account_rows(_raw_rows()), MARGIN_ZONE)
        self.assertEqual(parts["missing_required"], [])
        self.assertEqual(parts["extra"], [])
        self.assertIn(MARGIN_ZONE, DATASETS)
        asset = asset_for("margin_daily")
        self.assertEqual(asset.zone, MARGIN_ZONE)
        self.assertEqual(asset.dataset, "margin_daily")
        self.assertEqual(asset.publishable, "allowed")
        self.assertTrue(asset.default_include)

    def test_fetch_stop_before_incremental_scans_only_needed_pages(self):
        class _Resp:
            def __init__(self, payload):
                self._payload = payload
            def raise_for_status(self):
                return None
            def json(self):
                return self._payload

        class _Sess:
            def __init__(self):
                self.calls = []
                self.closed = False
            def close(self):
                self.closed = True
            def get(self, url, params=None, timeout=None):
                page = int((params or {}).get("pageNumber") or 1)
                self.calls.append(page)
                rows_by_page = {
                    1: [{"STATISTICS_DATE": "2026-12-17", "AVG_GUARANTEE_RATIO": 254.3},
                        {"STATISTICS_DATE": "2026-12-16", "AVG_GUARANTEE_RATIO": 254.1}],
                    2: [{"STATISTICS_DATE": "2026-12-15", "AVG_GUARANTEE_RATIO": 254.0},
                        {"STATISTICS_DATE": "2026-12-14", "AVG_GUARANTEE_RATIO": 254.03}],
                    3: [{"STATISTICS_DATE": "2026-12-11", "AVG_GUARANTEE_RATIO": 252.8}],
                }
                return _Resp({"result": {"pages": 3, "data": rows_by_page[page]}})

        sess = _Sess()
        df = fetch_margin_account(session=sess, workers=1)
        self.assertEqual(sess.calls, [1, 2, 3])
        self.assertEqual(len(df), 5)
        self.assertFalse(sess.closed)
        # 增量：旧最新 2026-12-17，第 1 页已覆盖 12-16<=12-17，只需 1 次请求
        sess2 = _Sess()
        inc = fetch_margin_account(session=sess2, workers=1,
                                   stop_before="2026-12-17")
        self.assertEqual(sess2.calls, [1])
        self.assertEqual(len(inc), 2)
        self.assertEqual(inc["date"].max(), "2026-12-17")
        # 旧最新 2026-12-15：第 1 页最旧 12-16 > 12-15，需要翻到第 2 页（最旧 12-14 <= 12-15）
        sess3 = _Sess()
        inc2 = fetch_margin_account(session=sess3, workers=1,
                                    stop_before="2026-12-15")
        self.assertEqual(sess3.calls, [1, 2])
        self.assertEqual(len(inc2), 4)
        self.assertEqual(inc2["date"].min(), "2026-12-14")

    def test_pressure_episodes_detection_and_as_of(self):
        dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-01", periods=25)]
        vals = [250.0] * 25
        # 一段 3 天 <=240，隔 3 天（<=10 合并间隔）再来 2 天，合并为同段；再一段 1 天被过滤
        for i in (3, 4, 5):
            vals[i] = 238.0 if i != 4 else 235.0
        vals[8] = 239.0
        vals[9] = 240.0  # 与上一段间隔 2 个索引（8-5=3），仍在合并间隔内
        vals[20] = 232.0  # 单日，min_days=2 应过滤
        df = pd.DataFrame({"date": dates, "avg_guarantee_ratio": vals})
        eps = detect_pressure_episodes(df)
        self.assertEqual(len(eps), 1)
        ep = eps[0]
        self.assertEqual(ep["start"], dates[3])
        self.assertEqual(ep["end"], dates[9])
        self.assertEqual(ep["days"], 5)
        self.assertAlmostEqual(ep["min_ratio"], 235.0)
        self.assertEqual(ep["min_date"], dates[4])
        self.assertFalse(ep["active"])
        # as_of 截断：末尾若进入压力区且延续到最后，标记 active
        df2 = pd.DataFrame({"date": dates[:15],
                            "avg_guarantee_ratio": [250.0] * 12 + [238.0, 237.0, 236.0]})
        eps2 = detect_pressure_episodes(df2)
        self.assertEqual(len(eps2), 1)
        self.assertTrue(eps2[0]["active"])
        self.assertEqual(eps2[0]["end"], dates[14])
        self.assertEqual(detect_pressure_episodes(df2, as_of=dates[11]), [])

    def test_parse_rows_and_missing_preserved(self):
        rows = _raw_rows()
        rows.append({"STATISTICS_DATE": "2015-05-04 00:00:00", "FIN_BALANCE": 100.0,
                     "AVG_GUARANTEE_RATIO": None})
        rows.append({"STATISTICS_DATE": "bad-date", "AVG_GUARANTEE_RATIO": 200.0})
        df = parse_margin_account_rows(rows, fetched_at="2026-12-19 10:00:00")
        self.assertEqual(list(df.columns), MARGIN_COLUMNS)
        self.assertEqual(len(df), 4)
        self.assertEqual(list(df["date"]), ["2015-05-04", "2026-11-19",
                                            "2026-11-20", "2026-11-23"])
        # 缺失保持 NaN，绝不填 0
        missing = df.loc[df["date"] == "2015-05-04"].iloc[0]
        self.assertTrue(pd.isna(missing["avg_guarantee_ratio"]))
        self.assertAlmostEqual(float(missing["fin_balance"]), 100.0)
        self.assertTrue((df["source"] == MARGIN_SOURCE).all())
        self.assertTrue((df["fetched_at"] == "2026-12-19 10:00:00").all())
        # 中文列兼容
        cn = parse_margin_account_rows([{"日期": "2026-11-24",
                                         "平均维持担保比例": "250.5",
                                         "融资余额": "22000"}])
        self.assertAlmostEqual(float(cn.iloc[0]["avg_guarantee_ratio"]), 250.5)
        self.assertAlmostEqual(float(cn.iloc[0]["fin_balance"]), 22000.0)

    def test_merge_preserves_history_and_fills_missing(self):
        old = parse_margin_account_rows(_raw_rows(), fetched_at="2026-12-18 10:00:00")
        new = parse_margin_account_rows([
            {"STATISTICS_DATE": "2026-11-23", "AVG_GUARANTEE_RATIO": None,
             "FIN_BALANCE": 21419.23},
            {"STATISTICS_DATE": "2026-11-24", "AVG_GUARANTEE_RATIO": 250.5,
             "FIN_BALANCE": 22000.0},
        ], fetched_at="2026-12-19 10:00:00")
        merged = merge_margin_frames(old, new)
        self.assertEqual(list(merged["date"]), ["2026-11-19", "2026-11-20",
                                                "2026-11-23", "2026-11-24"])
        nov23 = merged.loc[merged["date"] == "2026-11-23"].iloc[0]
        # 新行为 None（缺比例）时保留旧值，不被空值覆盖
        self.assertAlmostEqual(float(nov23["avg_guarantee_ratio"]), 247.0481)
        self.assertEqual(nov23["fetched_at"], "2026-12-18 10:00:00")
        nov24 = merged.loc[merged["date"] == "2026-11-24"].iloc[0]
        self.assertAlmostEqual(float(nov24["avg_guarantee_ratio"]), 250.5)
        self.assertEqual(nov24["fetched_at"], "2026-12-19 10:00:00")

    def test_refresh_cache_merge_failure_keeps_old(self):
        def fetcher_first():
            return parse_margin_account_rows(_raw_rows())

        res = refresh_rescue_data(lake=self.lake, fetcher=fetcher_first,
                                  fetched_at="2026-12-19 10:30:00")
        self.assertTrue(res.get("ok"), res)
        self.assertEqual(res["rows"], 3)
        self.assertEqual(res["latest_date"], "2026-11-23")
        self.assertAlmostEqual(res["latest_ratio"], 247.0481)
        cached = load_margin_cache(self.lake)
        self.assertEqual(len(cached), 3)

        # 再次刷新新增一天；抓取失败不丢缓存
        def fetcher_more():
            return parse_margin_account_rows([
                {"STATISTICS_DATE": "2026-12-17", "AVG_GUARANTEE_RATIO": 254.355,
                 "FIN_BALANCE": 22039.68}])

        res2 = refresh_rescue_data(lake=self.lake, fetcher=fetcher_more,
                                   fetched_at="2026-12-20 10:30:00")
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["rows"], 4)
        self.assertEqual(res2["added"], 1)
        self.assertEqual(load_margin_cache(self.lake)["date"].max(), "2026-12-17")

        def fetcher_fail():
            raise RuntimeError("network down")

        res3 = refresh_rescue_data(lake=self.lake, fetcher=fetcher_fail)
        self.assertFalse(res3["ok"])
        self.assertIn("抓取失败", res3["reason"])
        self.assertEqual(len(load_margin_cache(self.lake)), 4)

    def test_summary_state_thresholds_and_events(self):
        # 状态分类边界
        self.assertEqual(classify_rescue_state(230.0)["key"], "rescue_deep")
        self.assertEqual(classify_rescue_state(230.1)["key"], "trigger_zone")
        self.assertEqual(classify_rescue_state(240.0)["key"], "trigger_zone")
        self.assertEqual(classify_rescue_state(247.05)["key"], "watch")
        self.assertEqual(classify_rescue_state(260.0)["key"], "watch")
        self.assertEqual(classify_rescue_state(260.1)["key"], "safe")
        self.assertEqual(classify_rescue_state(None)["key"], "unknown")

        dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-01", periods=30)]
        ratios = [270.0 - i * 1.0 for i in range(10)] + [260.0 - (i % 3) * 0.5
                                                         for i in range(20)]
        ratios[-1] = 247.05
        df = pd.DataFrame({"date": dates, "avg_guarantee_ratio": ratios,
                           "fin_balance": 20000.0})
        sumry = summarize_margin_series(df)
        self.assertTrue(sumry["ok"])
        self.assertEqual(sumry["rule_version"], RESCUE_RULES_VERSION)
        self.assertEqual(sumry["date"], dates[-1])
        self.assertAlmostEqual(sumry["ratio"], 247.05, places=2)
        self.assertEqual(sumry["state"]["key"], "watch")
        self.assertAlmostEqual(sumry["distance_to_trigger"], 7.05, places=2)
        self.assertAlmostEqual(sumry["distance_to_deep"], 17.05, places=2)
        self.assertEqual(sumry["state"]["label"], "观察区")
        self.assertEqual(classify_rescue_state(235.0)["label"], "压力敏感区")
        self.assertEqual(classify_rescue_state(225.0)["label"], "高压力区")
        self.assertEqual(classify_rescue_state(270.0)["label"], "缓冲区")
        self.assertEqual(sumry["days_total"], 30)
        self.assertAlmostEqual(sumry["change_5d"], 247.05 - ratios[-6], places=4)
        self.assertAlmostEqual(sumry["change_20d"], 247.05 - ratios[-21], places=4)
        self.assertIsNotNone(sumry["percentile"])
        events = enrich_rescue_events(df, CURATED_RESCUE_EVENTS)
        by_date = {e["date"]: e for e in events}
        self.assertIn("2026-11-20", by_date)
        # 事件日不在序列中时按 <= 事件日最近交易日取（不取未来）
        self.assertEqual(by_date["2026-11-23"]["ratio_date"], dates[-1])
        self.assertAlmostEqual(by_date["2026-11-23"]["ratio"], 247.05, places=2)
        self.assertEqual(by_date["2026-11-23"]["state"]["key"], "watch")

    def test_load_page_data_cache_and_empty(self):
        empty = load_rescue_page_data(lake=self.lake)
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["series"], [])
        self.assertIn("东方财富", empty["source"]["provider"])

        refresh_rescue_data(lake=self.lake, fetcher=lambda: parse_margin_account_rows(_raw_rows()),
                            fetched_at="2026-12-19 10:30:00")
        got = load_rescue_page_data(lake=self.lake)
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["data_date"], "2026-11-23")
        self.assertEqual(got["summary"]["state"]["key"], "watch")
        self.assertEqual(len(got["series"]), 3)
        self.assertIn("episodes", got)
        self.assertTrue(got["events"])
        ref = got["events"][-1]
        self.assertEqual(ref["date"], "2026-11-23")
        self.assertAlmostEqual(ref["ratio"], 247.0481, places=4)
        self.assertEqual(got["source"]["rows"], 3)
        # 缓存命中返回同一对象；refresh 后失效
        self.assertIs(load_rescue_page_data(lake=self.lake), got)
        refresh_rescue_data(lake=self.lake, fetcher=lambda: parse_margin_account_rows(_raw_rows()),
                            fetched_at="2026-12-20 10:30:00")
        got2 = load_rescue_page_data(lake=self.lake)
        self.assertIsNot(got2, got)


if __name__ == "__main__":
    unittest.main()
