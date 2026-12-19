"""救市监测 P1 单测：动态宽基池联动 / 区段窗口指标 / 本地注记存储与冲突安全（离线合成）。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest

import pandas as pd

from config import settings
from data.etf_flow_store import load_pool, save_pool
from data.market_db import get_lake
from data.rescue_monitor_service import (enrich_episode_windows,
                                         invalidate_rescue_cache,
                                         load_rescue_page_data,
                                         pool_flow_series, rescue_pool_signature)
from data.rescue_notes_store import (NOTES_FILE, add_note, delete_note,
                                     load_notes, load_notes_safe,
                                     notes_path, save_notes, seed_example_notes,
                                     update_note)


class RescueNotesStoreTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_rescue_notes_")
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_add_update_delete_and_duplicate_dates(self):
        self.assertEqual(load_notes(), [])
        self.assertIsNone(add_note("2026-02-30", "非法日期"))
        self.assertIsNone(add_note("2026-10-30", "   "))
        self.assertIsNone(add_note("bad", "X"))
        n1 = add_note("2026-10-30", "汇金公告买入", note="备注A", source="公开公告")
        n2 = add_note("2026-10-30", "同日另一条", source="个人记录")
        self.assertIsNotNone(n1)
        self.assertIsNotNone(n2)
        self.assertNotEqual(n1["id"], n2["id"])
        notes = load_notes()
        self.assertEqual(len(notes), 2)
        self.assertTrue(all(n["date"] == "2026-10-30" for n in notes))
        self.assertLess(notes[0]["id"], notes[1]["id"])  # 同日按 id 稳定排序

        upd = update_note(n1["id"], title="更新标题", note="更新备注")
        self.assertIsNotNone(upd)
        self.assertEqual(upd["title"], "更新标题")
        self.assertEqual(upd["created_at"], n1["created_at"])
        self.assertIsNone(update_note("missing-id", title="x"))
        self.assertIsNone(update_note(n1["id"], date="0000-00-00"))
        self.assertIsNone(update_note(n1["id"], title=""))

        self.assertTrue(delete_note(n2["id"]))
        self.assertFalse(delete_note(n2["id"]))
        left = load_notes()
        self.assertEqual([n["id"] for n in left], [n1["id"]])
        self.assertEqual(left[0]["title"], "更新标题")

    def test_corrupt_file_safe_and_backup_on_save(self):
        with open(notes_path(), "w", encoding="utf-8") as fh:
            fh.write("{not-json")
        safe = load_notes_safe()
        self.assertFalse(safe["ok"])
        self.assertTrue(safe["corrupt"])
        self.assertEqual(safe["notes"], [])
        self.assertEqual(load_notes(), [])
        n = add_note("2026-11-20", "损坏后新增")
        self.assertIsNotNone(n)
        self.assertTrue(os.path.exists(notes_path() + ".corrupt.bak"))
        self.assertEqual([x["title"] for x in load_notes()], ["损坏后新增"])
        # 写回损坏文件不应阻塞保存，且保留备份
        with open(notes_path(), "w", encoding="utf-8") as fh:
            fh.write("[] broken")
        self.assertTrue(save_notes([n]))
        self.assertTrue(os.path.exists(notes_path() + ".corrupt.bak"))
        self.assertEqual(len(load_notes()), 1)

    def test_duplicate_ids_dedup_without_losing_entries(self):
        payload = {"version": 1, "notes": [
            {"id": "dup", "date": "2026-01-02", "title": "A"},
            {"id": "dup", "date": "2026-01-03", "title": "B"},
            {"date": "2026-01-04", "title": "C"},
        ]}
        with open(notes_path(), "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        notes = load_notes()
        self.assertEqual(len(notes), 3)
        self.assertEqual(len({n["id"] for n in notes}), 3)
        self.assertEqual([n["title"] for n in notes], ["A", "B", "C"])

    def test_seed_examples_does_not_overwrite_user_notes(self):
        examples = [{"date": "2023-10-23", "label": "示例A", "source": "公告"}]
        seeded = seed_example_notes(examples)
        self.assertEqual(len(seeded), 1)
        n = add_note("2026-05-05", "用户自己的")
        again = seed_example_notes(examples)
        self.assertEqual(len(again), 2)
        self.assertTrue(any(x["title"] == "用户自己的" for x in again))
        self.assertIsNotNone(n)


class EpisodeWindowsPureTest(unittest.TestCase):
    def test_episode_windows_require_complete_20_days(self):
        dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-01", periods=50)]
        start, mid, end = dates[20], dates[21], dates[22]
        net = {d: 1.0 for d in dates}
        amt = {d: (20.0 if d < start else (60.0 if d > end else 20.0)) for d in dates}
        eps = [{"start": start, "end": end, "days": 2, "min_ratio": 235.0,
                "min_date": mid, "active": False}]
        out = enrich_episode_windows(eps, net, amt)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["net_20d_yi"], 20.0)
        self.assertAlmostEqual(out[0]["amount_x"], 3.0)
        # 进行中区段不计算未来窗口
        active = dict(eps[0], active=True)
        self.assertIsNone(enrich_episode_windows([active], net, amt)[0]["net_20d_yi"])
        # 窗口不足 20 日 → None
        late = {"start": dates[-4], "end": dates[-3], "days": 2,
                "min_ratio": 235.0, "min_date": dates[-4], "active": False}
        res = enrich_episode_windows([late], net, amt)[0]
        self.assertIsNone(res["net_20d_yi"])
        self.assertIsNone(res["amount_x"])
        # 空数据安全
        self.assertEqual(enrich_episode_windows([], {}, {}), [])


class RescueServiceDynamicPoolTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_rescue_pool_")
        settings.USER_DATA_DIR = self._tmp.name
        invalidate_rescue_cache()
        self.lake = get_lake()
        self.dates = [d.strftime("%Y-%m-%d") for d in
                      pd.bdate_range("2026-08-03", periods=65)]
        # 压力区段：索引 24~25 两天 <=240%，其余 260%
        ratios = [260.0] * len(self.dates)
        ratios[24], ratios[25] = 238.0, 236.0
        self.ep_start, self.ep_end = self.dates[24], self.dates[25]
        mdf = pd.DataFrame({
            "date": self.dates,
            "avg_guarantee_ratio": ratios,
            "fin_balance": [20000.0] * len(self.dates),
        })
        self.assertTrue(self.lake.save_data("margin_daily", "A_SHARE", mdf))
        self._seed_etf("510300", "沪深300ETF", "沪深300", step_yi=1.0,
                       amount_before=10.0, amount_after=10.0)
        self._seed_etf("159915", "创业板ETF", "创业板指", step_yi=2.0,
                       amount_before=10.0, amount_after=50.0)
        self._seed_etf("510500", "中证500ETF", "中证500", step_yi=5.0,
                       amount_before=50.0, amount_after=50.0)
        save_pool(self._pool_ab())

    def tearDown(self):
        invalidate_rescue_cache()
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    @staticmethod
    def _pool_ab():
        return [
            {"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "159915", "name": "创业板ETF", "index": "创业板指",
             "group": "core", "enabled": True},
        ]

    def _seed_etf(self, code, name, index, step_yi, amount_before, amount_after):
        n = len(self.dates)
        shares = [100e8 + i * step_yi * 1e8 for i in range(n)]  # nav=1 → 每日净流入 step_yi 亿
        sh = pd.DataFrame({"date": self.dates, "shares": shares,
                           "nav": [1.0] * n})
        self.assertTrue(self.lake.save_data("etf_share_daily", code, sh))
        amt = [amount_before if d <= self.ep_end else amount_after
               for d in self.dates]
        dl = pd.DataFrame({"date": self.dates, "close": [1.0] * n,
                           "amount": [a * 1e8 for a in amt],
                           "volume": [1e8] * n})
        self.assertTrue(self.lake.save_data("etf_daily", code, dl))

    def _load(self):
        return load_rescue_page_data(lake=self.lake)

    def test_dynamic_pool_recomputes_windows_and_invalidates_cache(self):
        got = self._load()
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["pool"]["count"], 2)
        self.assertEqual(got["source"]["pool_count"], 2)
        self.assertEqual(len(got["table_episodes"]), 1)
        ep = got["table_episodes"][0]
        self.assertEqual((ep["start"], ep["end"]), (self.ep_start, self.ep_end))
        # 20 个交易日后净流入 = 20 * (1 + 2) = 60 亿
        self.assertAlmostEqual(ep["net_20d_yi"], 60.0)
        # 前 20 日均额 = 10+10=20；后 20 日均额 = 10+50=60 → 3.0×
        self.assertAlmostEqual(ep["amount_x"], 3.0)

        # 池变更：停用 159915（保留在配置中 enabled=False），签名变化 → 自动重算
        pool2 = self._pool_ab()
        pool2[1]["enabled"] = False
        self.assertNotEqual(rescue_pool_signature(pool2), got["pool"]["signature"])
        save_pool(pool2)
        got2 = self._load()
        self.assertIsNot(got2, got)
        self.assertEqual(got2["pool"]["count"], 1)
        ep2 = got2["table_episodes"][0]
        self.assertAlmostEqual(ep2["net_20d_yi"], 20.0)
        self.assertAlmostEqual(ep2["amount_x"], 1.0)

        # 池加入 510500：净流入 20*(1+5)=120 亿；成交额 (10+50)/(10+50)=1.0×
        save_pool([self._pool_ab()[0], {
            "symbol": "510500", "name": "中证500ETF", "index": "中证500",
            "group": "core", "enabled": True}])
        got3 = self._load()
        self.assertEqual(got3["pool"]["count"], 2)
        ep3 = got3["table_episodes"][0]
        self.assertAlmostEqual(ep3["net_20d_yi"], 120.0)
        self.assertAlmostEqual(ep3["amount_x"], 1.0)

    def test_pool_change_without_pool_file_entries_and_empty_pool_safe(self):
        # 池配置为空/外部传入空池：安全降级，不崩溃，主表回落自动区段且量化列为 —
        got = load_rescue_page_data(lake=self.lake, pool=[])
        self.assertTrue(got["ok"])
        self.assertEqual(got["pool"]["count"], 0)
        self.assertEqual(len(got["table_episodes"]), 1)
        self.assertIsNone(got["table_episodes"][0]["net_20d_yi"])
        self.assertIsNone(got["table_episodes"][0]["amount_x"])
        flows = pool_flow_series(pool=[], lake=self.lake)
        self.assertEqual(flows["count"], 0)
        self.assertEqual(flows["net_by_date"], {})
        self.assertEqual(flows["amount_by_date"], {})

    def test_pool_member_without_local_data_skipped_not_fabricated(self):
        pool_bad = self._pool_ab() + [{
            "symbol": "999999", "name": "缺数据ETF", "index": "缺数据",
            "group": "core", "enabled": True}]
        got = load_rescue_page_data(lake=self.lake, pool=pool_bad)
        self.assertEqual(got["pool"]["count"], 3)  # 池口径 3 只
        self.assertEqual(sorted(got["pool"]["with_data"]), ["159915", "510300"])
        ep = got["table_episodes"][0]
        # 缺数据成员不参与、不填 0：仍为 A+B 的 60 亿 / 3.0×
        self.assertAlmostEqual(ep["net_20d_yi"], 60.0)
        self.assertAlmostEqual(ep["amount_x"], 3.0)

    def test_notes_independent_from_auto_episodes_and_safe_when_corrupt(self):
        base = self._load()
        self.assertEqual(base["notes"], [])
        self.assertEqual(len(base["table_episodes"]), 1)
        ep_before = json.dumps(base["table_episodes"], ensure_ascii=False, sort_keys=True)

        # 注记与区段同日 + 多条同日
        n1 = add_note(self.ep_start, "同日事件注记", source="公开公告")
        n2 = add_note(self.ep_start, "同日第二条")
        self.assertIsNotNone(n1)
        self.assertIsNotNone(n2)
        got = self._load()
        self.assertEqual(len(got["notes"]), 2)
        self.assertEqual([n["id"] for n in got["notes"]],
                         sorted([n1["id"], n2["id"]]))
        # 自动区段完全不受注记影响
        self.assertEqual(
            json.dumps(got["table_episodes"], ensure_ascii=False, sort_keys=True),
            ep_before)
        # 删除注记也不影响自动区段
        delete_note(n1["id"])
        got2 = self._load()
        self.assertEqual(len(got2["notes"]), 1)
        self.assertEqual(
            json.dumps(got2["table_episodes"], ensure_ascii=False, sort_keys=True),
            ep_before)
        # 注记文件损坏：页面仍可打开，自动区段仍正确，notes 空 + error 提示
        with open(notes_path(), "w", encoding="utf-8") as fh:
            fh.write("{{{broken")
        got3 = self._load()
        self.assertTrue(got3["ok"])
        self.assertEqual(got3["notes"], [])
        self.assertTrue(got3["notes_error"])
        self.assertEqual(
            json.dumps(got3["table_episodes"], ensure_ascii=False, sort_keys=True),
            ep_before)


if __name__ == "__main__":
    unittest.main()
