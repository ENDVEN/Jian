"""分红送转底稿（常规巨潮 + 可选同花顺）纯计算 / 服务单测（★2.51 S3）。"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime

import pandas as pd

from config import settings
from core.dividend import (
    DIVIDEND_COLUMNS, normalize_cninfo_dividends, normalize_hithink_events,
)
from core.stock_valuation import trailing_12m_dividend_ps
from data.dividends import (
    CninfoDividendProvider, DividendService, HithinkDividendProvider,
    build_dividend_providers,
)
from data.lake_schema import DIVIDEND_EVENT, SCHEMA
from data.market_db import get_lake


def _ms(day: str) -> int:
    return int(pd.Timestamp(f"{day} 00:00:00", tz="Asia/Shanghai").timestamp() * 1000)


class TestDividendNormalizeAndTtm(unittest.TestCase):
    def test_cninfo_normalize_per_ten_shares_and_dedupe(self):
        raw = pd.DataFrame([
            {"除权日": "2025-09-30", "派息比例": 2.2, "送股比例": None,
             "转增比例": None, "分红类型": "中期分红"},
            {"除权日": "2026-06-26", "派息比例": 3.8, "送股比例": 1.0,
             "转增比例": 2.0, "分红类型": "年度分红"},
            {"除权日": "2026-06-26", "派息比例": 4.0, "送股比例": 0,
             "转增比例": 0, "分红类型": "更正"},
            {"除权日": "", "派息比例": 99.0},
            {"除权日": "2025-01-01", "派息比例": 0, "送股比例": 0, "转增比例": 0},
        ])
        df = normalize_cninfo_dividends(raw, "sh601899", fetched_at="2026-12-18 10:00:00")
        self.assertEqual(list(df.columns), DIVIDEND_COLUMNS)
        self.assertEqual(len(df), 2)
        self.assertEqual(df["symbol"].tolist(), ["601899", "601899"])
        self.assertEqual(df["ex_date"].tolist(), ["2025-09-30", "2026-06-26"])
        self.assertAlmostEqual(df["cash_div"].iloc[0], 0.22)
        self.assertAlmostEqual(df["cash_div"].iloc[1], 0.40)
        self.assertAlmostEqual(df["stock_div"].iloc[1], 0.0)
        self.assertEqual(df["source"].iloc[0], "cninfo_dividend")
        # 空表也保留完整列
        empty = normalize_cninfo_dividends(pd.DataFrame(), "601899")
        self.assertEqual(list(empty.columns), DIVIDEND_COLUMNS)
        self.assertEqual(len(empty), 0)

    def test_hithink_normalize_and_trailing_12m(self):
        items = [
            {"ex_date_ms": _ms("2026-06-26"), "dividend_per_share": 0.38,
             "per_share_bonus": 0},
            {"ex_date_ms": _ms("2025-09-30"), "dividend_per_share": 0.22,
             "per_share_bonus": 0},
            {"ex_date_ms": _ms("2026-08-21"), "dividend_per_share": 0.42,
             "per_share_bonus": 0.1},
            {"ex_date_ms": _ms("2024-06-01"), "dividend_per_share": 0.5,
             "per_share_bonus": 0},
            {"ex_date_ms": None, "dividend_per_share": 1.0},
            {"ex_date_ms": _ms("2025-01-01"), "dividend_per_share": 0,
             "per_share_bonus": 0},
        ]
        df = normalize_hithink_events(items, "601899", fetched_at="2026-12-18")
        self.assertEqual(df["ex_date"].tolist(),
                         ["2024-06-01", "2025-09-30", "2026-06-26", "2026-08-21"])
        self.assertAlmostEqual(df.loc[df["ex_date"] == "2026-08-21", "cash_div"].iloc[0], 0.42)
        self.assertAlmostEqual(df.loc[df["ex_date"] == "2026-08-21", "stock_div"].iloc[0], 0.1)
        self.assertEqual(df["source"].iloc[0], "hithink_api")

        # 近 12 月：2025-12-18 之后（不含）到 2026-12-18（含）→ 0.38+0.42=0.80
        self.assertAlmostEqual(trailing_12m_dividend_ps(df, "2026-12-18"), 0.80)
        # 边界：窗口为 (as_of-1年, as_of]；2026-08-01 时含 2025-09-30 + 2026-06-26
        self.assertAlmostEqual(trailing_12m_dividend_ps(df, "2026-08-01"), 0.60)
        # 刚好一年前的 2025-09-30 在 as_of=2026-09-30 时落到窗外
        self.assertAlmostEqual(trailing_12m_dividend_ps(df, "2026-09-30"), 0.80)
        # 空事件 / None ⇒ 0.0（是否“底稿缺失”由服务层区分）
        self.assertEqual(trailing_12m_dividend_ps([], "2026-12-18"), 0.0)
        self.assertEqual(trailing_12m_dividend_ps(None, "2026-12-18"), 0.0)
        # 非法行/负值不计入
        self.assertAlmostEqual(trailing_12m_dividend_ps([
            {"ex_date": "2026-06-26", "cash_div": 0.4},
            {"ex_date": "2026-06-27", "cash_div": -1.0},
            {"ex_date": "bad", "cash_div": 1.0},
        ], "2026-12-18"), 0.4)


class _FakeProvider:
    def __init__(self, source_key, source_name, fn, available=True):
        self.source_key = source_key
        self.source_name = source_name
        self._fn = fn
        self._available = available

    def available(self):
        return self._available

    def fetch_events(self, symbol):
        return self._fn(symbol)


class TestDividendService(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_div_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()
        self.now = datetime(2026, 12, 18, 10, 0, 0)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        self._tmp.cleanup()

    def _event_df(self, symbol="601899", cash=0.42, day="2026-08-21"):
        return pd.DataFrame([{
            "symbol": symbol, "ex_date": day, "cash_div": cash,
            "stock_div": 0.0, "transfer_div": 0.0,
            "source": "test", "fetched_at": "2026-12-18 10:00:00",
        }])

    def test_save_load_missing_vs_confirmed_zero(self):
        svc = DividendService(lake=self.lake, now_fn=lambda: self.now)
        self.assertIsNone(svc.dividend_12m_ps("601899", "2026-12-18"))
        self.assertFalse(svc.status("601899")["exists"])
        self.assertTrue(svc.save_events(
            "601899", self._event_df(day="2026-06-26", cash=0.38),
            source="cninfo_dividend", source_name="巨潮"))
        self.assertTrue(svc.save_events(
            "601899", self._event_df(day="2026-08-21", cash=0.42),
            source="cninfo_dividend", source_name="巨潮"))
        st = svc.status("601899")
        self.assertTrue(st["exists"])
        self.assertEqual(st["events"], 1)          # 后一次覆盖式保存（按来源整表替换）
        self.assertAlmostEqual(svc.dividend_12m_ps("601899", "2026-12-18"), 0.42)
        # 确认无分红：写 meta 但不写 parquet ⇒ 0.0（与“缺失 None”区分）
        self.assertTrue(svc.save_events("000001", pd.DataFrame(), source="cninfo_dividend"))
        self.assertFalse(self.lake.exists("dividend_event", "000001"))
        self.assertTrue(svc.status("000001")["exists"])
        self.assertEqual(svc.dividend_12m_ps("000001", "2026-12-18"), 0.0)
        self.assertIn("dividend_event", SCHEMA)
        self.assertEqual(SCHEMA["dividend_event"], DIVIDEND_EVENT)

    def test_refresh_chain_fallback_and_failure_keeps_old(self):
        calls = []

        def bad(sym):
            calls.append(("bad", sym))
            raise RuntimeError("同花顺限流")

        def good(sym):
            calls.append(("good", sym))
            return self._event_df(symbol=sym, day="2026-08-21", cash=0.42)

        providers = [
            _FakeProvider("hithink_api", "同花顺API", bad, available=True),
            _FakeProvider("cninfo_dividend", "巨潮资讯", good, available=True),
        ]
        svc = DividendService(lake=self.lake, now_fn=lambda: self.now,
                              providers=providers)
        res = svc.refresh_symbol("601899", force=True)
        self.assertTrue(res["ok"])
        self.assertFalse(res["skipped"])
        self.assertEqual(res["source"], "cninfo_dividend")
        self.assertEqual(len(calls), 2)
        self.assertAlmostEqual(svc.dividend_12m_ps("601899", "2026-12-18"), 0.42)
        # 新鲜期内跳过（不联网）
        res2 = svc.refresh_symbol("601899", force=False, max_age_hours=24)
        self.assertTrue(res2["skipped"])
        self.assertEqual(len(calls), 2)
        # 全部失败：保留旧底稿并返回错误
        fail_svc = DividendService(lake=self.lake, now_fn=lambda: self.now,
                                   providers=[_FakeProvider(
                                       "hithink_api", "同花顺API", bad)])
        res3 = fail_svc.refresh_symbol("601899", force=True)
        self.assertFalse(res3["ok"])
        self.assertIn("同花顺限流", res3["reason"])
        self.assertAlmostEqual(svc.dividend_12m_ps("601899", "2026-12-18"), 0.42)

    def test_batch_refresh_and_provider_selection(self):
        providers = [_FakeProvider("cninfo_dividend", "巨潮资讯",
                                   lambda s: self._event_df(symbol=s, day="2026-08-21"))]
        svc = DividendService(lake=self.lake, now_fn=lambda: self.now,
                              providers=providers)
        res = svc.refresh_symbols(["601899.SH", "sh601899", "510300", "bad"])
        self.assertEqual(res["targets"], 2)     # 601899.SH/sh601899 去重；bad 无效；510300 基金跳过
        self.assertEqual(res["counts"]["ok"], 1)
        self.assertEqual(res["counts"]["skipped"], 1)
        self.assertEqual(res["by_source"], {"cninfo_dividend": 1})

        # auto：有 Key 同花顺优先 + 巨潮兜底；无 Key 只走巨潮
        class _FakeClient:
            def __init__(self, ok=True):
                self._ok = ok

            def available(self):
                return self._ok

        auto_on = build_dividend_providers("auto", hithink_client=_FakeClient(True))
        self.assertIsInstance(auto_on[0], HithinkDividendProvider)
        self.assertIsInstance(auto_on[-1], CninfoDividendProvider)
        auto_off = build_dividend_providers("auto", hithink_client=_FakeClient(False))
        self.assertEqual(len(auto_off), 1)
        self.assertIsInstance(auto_off[0], CninfoDividendProvider)
        only_cn = build_dividend_providers("cninfo")
        self.assertEqual(len(only_cn), 1)


if __name__ == "__main__":
    unittest.main()
