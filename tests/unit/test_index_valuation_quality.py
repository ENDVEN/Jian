"""指数估值历史异常值清洗单测（★2.52；恒生科技 2023-05-02 ROE 哨兵问题）。"""
from __future__ import annotations

import tempfile
import unittest

import pandas as pd

from config import settings
from core.index_valuation_detail import info_payload, metric_chart_payload
from core.index_valuation_quality import (
    METRIC_VALID_BOUNDS, sanitize_history_frame, sanitize_metric_value,
)
from data.index_valuation_feed import normalize_snapshot_rows, rows_from_frame
from data.index_valuation_history import (
    HISTORY_COLUMNS, ZONE_INDEX_VALUATION_HISTORY, append_snapshot_history,
    load_history, normalize_history_series, sanitize_history_cache,
)
from data.market_db import get_lake


def _hist(rows):
    base = {"date": "", "pe": None, "pb": None, "xilv": None, "roe": None,
            "close": None, "source": "参考站历史接口",
            "fetched_at": "2026-12-18 10:00:00"}
    out = []
    for r in rows:
        rec = dict(base)
        rec.update(r)
        out.append(rec)
    return pd.DataFrame(out)[HISTORY_COLUMNS]


class TestIndexValuationQuality(unittest.TestCase):
    def test_scalar_bounds_keep_real_negatives_and_drop_sentinels(self):
        # ROE 小数：合理负值保留；上游 -287920.19% ÷100 = -2879.2019 必须拒绝
        self.assertIsNone(sanitize_metric_value("roe", -2879.2019))
        self.assertIsNone(sanitize_metric_value("roe", -2931.4646))
        self.assertIsNone(sanitize_metric_value("roe", 2.01))
        self.assertAlmostEqual(sanitize_metric_value("roe", -0.175), -0.175)
        self.assertAlmostEqual(sanitize_metric_value("roe", 0.214), 0.214)
        # PE/PB/股息率哨兵与占位 0；负 PE 在合理区间保留（亏损指数）
        self.assertIsNone(sanitize_metric_value("pe", 9999999.9999))
        self.assertIsNone(sanitize_metric_value("pe", -4917.9526))
        self.assertIsNone(sanitize_metric_value("pe", 0.0))
        self.assertAlmostEqual(sanitize_metric_value("pe", -45.24), -45.24)
        self.assertAlmostEqual(sanitize_metric_value("pe", 336.0), 336.0)
        self.assertIsNone(sanitize_metric_value("pb", 0.0))
        self.assertIsNone(sanitize_metric_value("pb", -1.0))
        self.assertIsNone(sanitize_metric_value("pb", 9999999.9999))
        self.assertAlmostEqual(sanitize_metric_value("pb", 2.41), 2.41)
        self.assertIsNone(sanitize_metric_value("xilv", -0.1))
        self.assertIsNone(sanitize_metric_value("xilv", 101.0))
        self.assertEqual(sanitize_metric_value("xilv", 0.0), 0.0)
        self.assertAlmostEqual(sanitize_metric_value("xilv", 1.6), 1.6)
        self.assertEqual(METRIC_VALID_BOUNDS["roe"], (-1.0, 2.0))

    def test_frame_sanitize_hstech_case_and_placeholder_zero(self):
        raw = _hist([
            {"date": "2023-04-28", "pe": 34.5484, "pb": 2.5124, "xilv": 0.5741,
             "roe": 0.0727, "close": 3901.52},
            {"date": "2023-05-02", "pe": 34.7315, "pb": None, "xilv": None,
             "roe": -2879.2019, "close": 3898.59},
            {"date": "2023-05-03", "pe": 34.1123, "pb": None, "xilv": None,
             "roe": -2931.4646, "close": 3835.06},
            {"date": "2023-05-04", "pe": 34.1886, "pb": 2.4862, "xilv": 0.5811,
             "roe": 0.0727, "close": 3856.0},
            # 整行占位：pe/pb/roe 全空且 xilv=0 → xilv 也是占位 0
            {"date": "2020-01-02", "pe": None, "pb": 0.0, "xilv": 0.0,
             "roe": None, "close": 1000.0},
            # 正常无分红：核心指标有效时 xilv=0.0 保留
            {"date": "2020-01-03", "pe": 20.0, "pb": 2.0, "xilv": 0.0,
             "roe": 0.1, "close": 1000.0},
        ])
        clean, report = sanitize_history_frame(raw, return_report=True)
        self.assertEqual(len(clean), len(raw))              # 行/日期/close 不删
        self.assertEqual(report["dropped"]["roe"], 2)
        self.assertEqual(report["dropped"]["pb"], 1)        # 0.0 占位
        self.assertEqual(report["placeholder_xilv"], 1)
        self.assertTrue(pd.isna(clean.loc[clean["date"] == "2023-05-02", "roe"].iloc[0]))
        self.assertTrue(pd.isna(clean.loc[clean["date"] == "2023-05-03", "roe"].iloc[0]))
        self.assertAlmostEqual(
            clean.loc[clean["date"] == "2023-05-04", "roe"].iloc[0], 0.0727)
        self.assertAlmostEqual(
            clean.loc[clean["date"] == "2023-05-04", "close"].iloc[0], 3856.0)
        self.assertTrue(pd.isna(clean.loc[clean["date"] == "2020-01-02", "xilv"].iloc[0]))
        self.assertEqual(clean.loc[clean["date"] == "2020-01-03", "xilv"].iloc[0], 0.0)
        # 纯计算入口（图表/信息表）直接吃脏历史也不会把纵轴/统计拉爆
        chart = metric_chart_payload(raw, "roe", "all")
        self.assertFalse(chart["empty"])
        vals = [r["value"] for r in chart["rows"]]
        self.assertGreater(min(vals), 0.0)
        self.assertLess(max(vals), 100.0)
        self.assertAlmostEqual(chart["avg"], (7.27 + 7.27 + 10.0) / 3.0, places=2)
        info = info_payload(raw)
        roe_row = next(r for r in info if r["key"] == "roe")
        self.assertAlmostEqual(float(roe_row["latest"]), 7.27, places=2)
        self.assertGreater(float(roe_row["avg"]), 0.0)

    def test_normalize_history_series_and_snapshot_guard(self):
        # 参考站原始 ROE 百分数 -287920.19 → ÷100 后应按域拦截（None），不落盘坏值
        df = normalize_history_series("roe", [
            {"date": "2023-04-28", "value": 7.27, "close": 3901.52},
            {"date": "2023-05-02", "value": -287920.19, "close": 3898.59},
            {"date": "2023-05-03", "value": -293146.46, "close": 3835.06},
            {"date": "2023-05-04", "value": 7.27, "close": 3856.0},
        ], source="测试", fetched_at="2026-12-18")
        row502 = df[df["date"] == "2023-05-02"].iloc[0]
        self.assertTrue(pd.isna(row502["roe"]))
        self.assertAlmostEqual(row502["close"], 3898.59)
        self.assertAlmostEqual(df[df["date"] == "2023-05-04"].iloc[0]["roe"], 0.0727)
        # 快照行：极端值置 None，正常负 ROE/负 PE 保留
        blocks = [{"key": "hy", "rows": [
            {"code": "000811.CSI", "pe": 9999999.9999, "pb": 0, "xilv": 0,
             "roe": -2879.2, "not_applicable": False, "update_time": "2026-12-18"},
            {"code": "000300.SH", "pe": -45.24, "pb": 2.4, "xilv": 1.2,
             "roe": -0.175, "not_applicable": False, "update_time": "2026-12-18"},
        ]}]
        regs = [
            {"code": "000811.CSI", "name": "细分有色", "category_keys": ("hy",),
             "recommand": "pb"},
            {"code": "000300.SH", "name": "沪深300", "category_keys": ("hy",),
             "recommand": ""},
        ]
        rows = normalize_snapshot_rows(blocks, regs, source="test",
                                       fetched_at="2026-12-18 10:00:00")
        r0 = next(r for r in rows if r["code"] == "000811.CSI")
        for k in ("pe", "pb", "xilv", "roe"):
            self.assertIsNone(r0[k], k)
        r1 = next(r for r in rows if r["code"] == "000300.SH")
        self.assertAlmostEqual(r1["pe"], -45.24)
        self.assertAlmostEqual(r1["roe"], -0.175)
        # rows_from_frame 读取旧快照同样拦截哨兵
        back = rows_from_frame(pd.DataFrame([{
            "code": "000811.CSI", "pe": 9999999.9999, "pb": 0, "xilv": 0,
            "roe": -2879.2, "category_keys": "hy", "name": "x",
        }]))
        self.assertIsNone(back[0]["pe"])
        self.assertIsNone(back[0]["roe"])

    def test_load_history_and_cache_repair(self):
        old_dir = settings.USER_DATA_DIR
        tmp = tempfile.TemporaryDirectory(prefix="jian_hist_quality_")
        settings.USER_DATA_DIR = tmp.name
        try:
            lake = get_lake()
            dirty = _hist([
                {"date": "2023-04-28", "pe": 34.5484, "pb": 2.5124,
                 "xilv": 0.5741, "roe": 0.0727, "close": 3901.52},
                {"date": "2023-05-02", "pe": 34.7315, "pb": None,
                 "xilv": None, "roe": -2879.2019, "close": 3898.59},
                {"date": "2023-05-04", "pe": 34.1886, "pb": 2.4862,
                 "xilv": 0.5811, "roe": 0.0727, "close": 3856.0},
            ])
            self.assertTrue(lake.save_data(ZONE_INDEX_VALUATION_HISTORY,
                                           "HSTECH.HI", dirty))
            # 读取兜底：即使磁盘文件仍有坏值，所有消费方拿到的是干净表
            clean = load_history(lake, "HSTECH.HI")
            self.assertEqual(len(clean), 3)
            bad = clean[clean["date"] == "2023-05-02"].iloc[0]
            self.assertTrue(pd.isna(bad["roe"]))
            self.assertAlmostEqual(bad["pe"], 34.7315)
            # 物理修复缓存：写回干净文件并报告受影响指数/样例
            rep = sanitize_history_cache(lake, codes=["HSTECH.HI"])
            self.assertEqual(rep["codes"], 1)
            self.assertEqual(rep["affected"], 1)
            self.assertEqual(rep["saved"], 1)
            self.assertEqual(rep["dropped"]["roe"], 1)
            raw_after = lake.load_data(ZONE_INDEX_VALUATION_HISTORY, "HSTECH.HI")
            self.assertTrue(pd.isna(
                raw_after[raw_after["date"] == "2023-05-02"]["roe"].iloc[0]))
            # 再次修复：幂等，不再改动
            rep2 = sanitize_history_cache(lake, codes=["HSTECH.HI"])
            self.assertEqual(rep2["affected"], 0)
            # 快照追加写入同样拦截异常值
            res = append_snapshot_history(lake, [{
                "kind": "index", "code": "000811.CSI", "pe": 11.2,
                "pb": 2.4, "xilv": 2.3, "roe": -2879.2, "close": None,
                "not_applicable": False, "update_time": "2026-12-18",
                "source": "测试源",
            }], fetched_at="2026-12-18 18:00:00")
            self.assertEqual(res["rows_added"], 1)
            h = load_history(lake, "000811.CSI")
            self.assertAlmostEqual(h["pe"].iloc[0], 11.2)
            self.assertTrue(pd.isna(h["roe"].iloc[0]))
        finally:
            settings.USER_DATA_DIR = old_dir
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
