"""区间详情重构 · 纯逻辑单测（预设上限/匹配 + 组合覆盖/缺失 + 调仓时间戳）。"""
import unittest

from core.index_regimes import (MAX_PRESETS_PER_KIND, IntervalPreset, match_preset,
                                presets_of_kind)
from core.portfolio_coverage import (build_coverage_rows, coverage_summary,
                                     dated_change_events, missing_days,
                                     missing_ranges, normalize_changes)
from core.sweep_plan import StudyInterval


def _preset(start, end, oos_s, oos_e, key="sideways>sideways"):
    return IntervalPreset(key, f"{start}~{end}", start, end, oos_s, oos_e)


class TestPresets(unittest.TestCase):
    def test_presets_of_kind_caps_at_ten_and_sorted_recent_first(self):
        rows = [_preset(f"20{i:02d}-01-01", f"20{i:02d}-06-30",
                        f"20{i:02d}-07-01", f"20{i:02d}-12-31")
                for i in range(1, 16)]
        got = presets_of_kind(rows, "sideways>sideways")
        self.assertEqual(len(got), MAX_PRESETS_PER_KIND)
        self.assertEqual(got[0].oos_end, "2015-12-31")
        self.assertEqual(got[-1].oos_end, "2006-12-31")

    def test_presets_of_kind_other_kind_and_custom_limit(self):
        rows = [_preset("2020-01-01", "2020-06-30", "2020-07-01", "2020-12-31",
                        key="up>down")]
        self.assertEqual(len(presets_of_kind(rows, "up>down")), 1)
        self.assertEqual(presets_of_kind(rows, "down>up"), [])
        self.assertEqual(len(presets_of_kind(rows, "up>down", limit=0)), 1)

    def test_match_preset_by_four_dates_not_key(self):
        a = _preset("2020-01-01", "2020-06-30", "2020-07-01", "2020-12-31")
        b = _preset("2021-01-01", "2021-06-30", "2021-07-01", "2021-12-31")
        iv = StudyInterval("2021-01-01", "2021-06-30", "2021-07-01", "2021-12-31")
        self.assertIs(match_preset([a, b], iv), b)
        self.assertIsNone(match_preset([a], iv))


class TestPortfolioCoverage(unittest.TestCase):
    def setUp(self):
        self.cal = ["2024-01-02", "2024-01-03", "2024-01-04",
                    "2024-01-05", "2024-01-08", "2024-01-09"]

    def test_coverage_summary_and_gaps(self):
        present = ["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-08"]
        got = coverage_summary(present, self.cal)
        self.assertEqual(got["start"], "2024-01-02")
        self.assertEqual(got["end"], "2024-01-08")
        self.assertEqual(got["n_days"], 4)
        self.assertEqual(got["gaps"], (("2024-01-04", "2024-01-04"),))

    def test_coverage_summary_empty_and_no_calendar(self):
        self.assertEqual(coverage_summary([], self.cal),
                         {"start": "", "end": "", "n_days": 0, "gaps": ()})
        got = coverage_summary(["2024-01-02", "2024-01-08"], [])
        self.assertEqual(got["n_days"], 2)
        self.assertEqual(got["gaps"], ())

    def test_missing_days_and_ranges(self):
        present = ["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-08"]
        self.assertEqual(missing_days(present, self.cal, "2024-01-02", "2024-01-08"), 1)
        self.assertEqual(missing_ranges(present, self.cal, "2024-01-02", "2024-01-08"),
                         [("2024-01-04", "2024-01-04")])
        self.assertEqual(missing_ranges(present, self.cal, "2024-01-02", "2024-01-09"),
                         [("2024-01-04", "2024-01-04"), ("2024-01-09", "2024-01-09")])
        self.assertEqual(missing_days(present, self.cal, "2024-01-09", "2024-01-02"), 0)
        self.assertEqual(missing_days([], self.cal, "2024-01-02", "2024-01-03"), 2)

    def test_build_rows_sorted_and_skips_empty(self):
        members = [
            {"symbol": "000001", "name": "平安银行", "weight": 9},
            {"symbol": "600519", "name": "", "weight": 28},
            {"symbol": "", "name": "无代码", "weight": 10},
        ]
        rows = build_coverage_rows(members, {
            "000001": ["2024-01-02", "2024-01-03"],
            "600519": ["2024-01-02", "2024-01-08"],
        }, self.cal)
        self.assertEqual([r["symbol"] for r in rows], ["600519", "000001"])
        self.assertEqual(rows[0]["name"], "600519")
        self.assertEqual(rows[1]["n_days"], 2)
        # 缺数据的成分也保留（诚实展示，不静默丢）
        rows2 = build_coverage_rows(
            [{"symbol": "300750", "name": "宁德时代", "weight": 20}], {}, self.cal)
        self.assertEqual(rows2[0]["start"], "")
        self.assertEqual(rows2[0]["n_days"], 0)


class TestChanges(unittest.TestCase):
    def test_normalize_changes_dated_vs_legacy(self):
        raw = [
            {"at": "03-18 09:32", "kind": "import",
             "at_iso": "2025-03-18 09:32:10"},
            {"at": "11-20 14:05", "kind": "edit"},
            {"at_iso": "bad-date", "kind": "edit"},
        ]
        rows = normalize_changes(raw)
        self.assertTrue(rows[0]["dated"])
        self.assertEqual(rows[0]["date"], "2025-03-18")
        self.assertFalse(rows[0]["legacy"])
        self.assertTrue(rows[1]["legacy"])
        self.assertEqual(rows[1]["date"], "")
        self.assertFalse(rows[2]["dated"])
        self.assertEqual(len(dated_change_events(raw)), 1)


if __name__ == "__main__":
    unittest.main()
