"""同花顺可选 API 客户端单测（★2.51 S3；全部离线打桩）。"""
from __future__ import annotations

import unittest

from data.hithink_feed import (
    HithinkApiError, HithinkProvider, MAX_VALUATION_CODES, SOURCE_KEY,
    normalize_adjustment_items, normalize_valuation_snapshot, to_thscode,
)


class _FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, responder):
        self._responder = responder
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params or {},
                           "headers": headers or {}, "timeout": timeout})
        return self._responder(url, params or {}, headers or {})


def _ms(day: str) -> int:
    import pandas as pd
    return int(pd.Timestamp(f"{day} 00:00:00", tz="Asia/Shanghai").timestamp() * 1000)


class TestHithinkFeed(unittest.TestCase):
    def test_to_thscode(self):
        self.assertEqual(to_thscode("600519"), "600519.SH")
        self.assertEqual(to_thscode("sh600519"), "600519.SH")
        self.assertEqual(to_thscode("000001"), "000001.SZ")
        self.assertEqual(to_thscode("300750"), "300750.SZ")
        self.assertEqual(to_thscode("430047"), "430047.BJ")
        self.assertEqual(to_thscode("920000"), "920000.BJ")
        self.assertEqual(to_thscode("600519.SH"), "600519.SH")
        self.assertEqual(to_thscode("600519.SZ"), "600519.SZ")
        self.assertEqual(to_thscode("510300"), "")      # 基金不猜交易所
        self.assertEqual(to_thscode("bad"), "")

    def test_normalize_valuation_snapshot(self):
        payload = {
            "code": 0, "message": "success",
            "data": {"timestamp": _ms("2026-12-18"), "total": 2, "item": [
                {"thscode": "600519.SH", "ticker": "600519", "name": "贵州茅台",
                 "pe_ttm": 23.07, "pe_mrq": 22.05, "pb_mrq": 6.99,
                 "ps_ttm": 10.86, "pcf_ttm": 17.65},
                {"thscode": "000001.SZ", "ticker": "000001", "name": "平安银行",
                 "pe_ttm": None, "pe_mrq": -5.0, "pb_mrq": 0.5,
                 "ps_ttm": None, "pcf_ttm": None},
            ]},
        }
        out = normalize_valuation_snapshot(payload)
        self.assertEqual(set(out), {"600519", "000001"})
        r = out["600519"]
        self.assertAlmostEqual(r["pe"], 23.07)
        self.assertAlmostEqual(r["pb"], 6.99)
        self.assertEqual(r["pe_ttm"], 23.07)
        self.assertEqual(r["pb_mrq"], 6.99)
        self.assertEqual(r["source"], SOURCE_KEY)
        self.assertEqual(r["timestamp"], "2026-12-18")
        r2 = out["000001"]
        self.assertIsNone(r2["pe"])
        self.assertAlmostEqual(r2["pe_mrq"], -5.0)      # 负值原样保留，不当作 0
        self.assertEqual(normalize_valuation_snapshot({}), {})

    def test_valuation_snapshot_http_and_chunking(self):
        def responder(url, params, headers):
            self.assertIn("/api/a-share/valuations/snapshot", url)
            self.assertEqual(headers.get("X-api-key"), "test-key")
            toks = params["thscodes"].split(",")
            items = []
            for th in toks:
                base = th.split(".")[0]
                items.append({"thscode": th, "ticker": base, "name": base,
                              "pe_ttm": 10.0, "pe_mrq": 9.0, "pb_mrq": 1.0,
                              "ps_ttm": 1.0, "pcf_ttm": 1.0})
            return _FakeResp({"code": 0, "message": "success",
                              "data": {"timestamp": _ms("2026-12-18"),
                                       "total": len(items), "item": items}})

        sess = _FakeSession(responder)
        client = HithinkProvider(api_key="test-key", session=sess, min_interval=0)
        # 101 只 → 自动分两批（每批 ≤100）
        codes = [f"{600000 + i:06d}" for i in range(MAX_VALUATION_CODES + 1)]
        out = client.fetch_valuation_snapshot(codes + [codes[0]])  # 重复去重
        self.assertEqual(len(out), MAX_VALUATION_CODES + 1)
        self.assertEqual(len(sess.calls), 2)
        self.assertEqual(len(sess.calls[0]["params"]["thscodes"].split(",")), 100)
        self.assertEqual(len(sess.calls[1]["params"]["thscodes"].split(",")), 1)
        self.assertEqual(client.source_key, SOURCE_KEY)

    def test_adjustment_factors_and_errors(self):
        items = [
            {"ticker": "601899", "ex_date_ms": _ms("2026-08-21"),
             "dividend_per_share": 0.42, "per_share_bonus": 0},
            {"ticker": "601899", "ex_date_ms": _ms("2026-06-26"),
             "dividend_per_share": 0.38, "per_share_bonus": 0},
        ]

        def responder(url, params, headers):
            self.assertIn("/api/a-share/corporate-actions/adjustment-factors", url)
            self.assertEqual(params["thscode"], "601899.SH")
            self.assertEqual(params["from"], "2015-01-01")
            self.assertEqual(params["to"], "2026-12-18")
            return _FakeResp({"code": 0, "message": "success",
                              "data": {"thscode": "601899.SH", "ticker": "601899",
                                       "item": items}})

        sess = _FakeSession(responder)
        client = HithinkProvider(api_key="test-key", session=sess, min_interval=0)
        got = client.fetch_adjustment_factors("601899", from_date="2015-01-01",
                                              to_date="2026-12-18")
        self.assertEqual(len(got), 2)
        df = normalize_adjustment_items(got, "601899")
        self.assertEqual(df["ex_date"].tolist(), ["2026-06-26", "2026-08-21"])
        self.assertAlmostEqual(df["cash_div"].iloc[-1], 0.42)

        # 缺少 Key（可选增强跳过，不联网）
        sess2 = _FakeSession(lambda *a: _FakeResp({"code": 0}))
        no_key = HithinkProvider(api_key="", session=sess2, min_interval=0)
        self.assertFalse(no_key.available())
        with self.assertRaises(HithinkApiError) as ctx:
            no_key.fetch_adjustment_factors("601899")
        self.assertIn("未配置", str(ctx.exception))
        self.assertEqual(len(sess2.calls), 0)

        # 业务错误码
        err_sess = _FakeSession(lambda *a: _FakeResp(
            {"code": 3001, "message": "标的不存在", "data": None}))
        err_client = HithinkProvider(api_key="test-key", session=err_sess,
                                     min_interval=0)
        with self.assertRaises(HithinkApiError) as ctx2:
            err_client.fetch_valuation_snapshot(["600519"])
        self.assertEqual(ctx2.exception.code, 3001)
        self.assertIn("标的不存在", str(ctx2.exception))
        self.assertNotIn("test-key", str(ctx2.exception))

        # 429 限流
        rl_sess = _FakeSession(lambda *a: _FakeResp(
            {"code": 4001, "message": "rate_limited"}, status_code=429))
        rl_client = HithinkProvider(api_key="test-key", session=rl_sess,
                                    min_interval=0)
        with self.assertRaises(HithinkApiError) as ctx3:
            rl_client.fetch_valuation_snapshot(["600519"])
        self.assertEqual(ctx3.exception.code, 4001)
        self.assertEqual(ctx3.exception.status, 429)
        self.assertIn("429", str(ctx3.exception))


if __name__ == "__main__":
    unittest.main()
