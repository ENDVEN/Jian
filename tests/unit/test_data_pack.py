import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from config import settings
from data import data_pack as dp
from data import pack_adapters as ad
from data.pack_registry import PackRegistryError, asset_for, resolve_asset_keys

APP_VERSION = str(settings.APP_VERSION)


def _bars(days, start_close=10.0):
    return pd.DataFrame({
        "date": pd.to_datetime(days),
        "open": [start_close] * len(days),
        "high": [start_close + 1] * len(days),
        "low": [start_close - 1] * len(days),
        "close": [start_close + 0.5] * len(days),
        "volume": [1000.0] * len(days),
        "symbol": ["000001"] * len(days),
        "amount": [10000.0] * len(days),
    })


def _write_parquet(roots, rel_dir, name, df):
    folder = os.path.join(roots.lake_root, *rel_dir.split("/"))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    df.to_parquet(path, index=False)
    return path


def _make_lake(roots):
    os.makedirs(roots.lake_root, exist_ok=True)
    _write_parquet(roots, "kline/daily", "000001.parquet",
                   _bars(["2024-01-02", "2024-01-03", "2024-01-04"]))
    _write_parquet(roots, "kline/daily", "600000.parquet",
                   _bars(["2024-01-02", "2024-01-03"], 8.0))
    # 残留临时文件不得入包
    folder = os.path.join(roots.lake_root, "kline", "daily")
    with open(os.path.join(folder, ".000009_abc.tmp"), "w", encoding="utf-8") as f:
        f.write("tmp")
    etf = pd.DataFrame({
        "date": pd.to_datetime(["2024-01-02", "2024-01-03"]),
        "open": [4.0] * 2, "high": [4.1] * 2, "low": [3.9] * 2,
        "close": [4.05] * 2, "volume": [1000.0] * 2, "symbol": ["510300"] * 2,
        "amount": [4050.0] * 2,
    })
    _write_parquet(roots, "etf/daily", "510300.parquet", etf)
    with open(os.path.join(roots.lake_root, "etf", "daily", "510300.meta.json"),
              "w", encoding="utf-8") as f:
        json.dump({"adjust": "qfq", "div_last": "2024-01-02"}, f)
    with open(os.path.join(roots.user_data_dir, "trade_calendar.json"),
              "w", encoding="utf-8") as f:
        json.dump({"dates": ["2024-01-02", "2024-01-03"]}, f)
    # 用户私有文件（永远不能入包）
    with open(os.path.join(roots.user_data_dir, "portfolios.json"),
              "w", encoding="utf-8") as f:
        json.dump({"private": True}, f)


class TestDataPackCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jian_pack_test_")
        self.roots = ad.PackRoots.for_user(self.tmp.name)
        _make_lake(self.roots)
        self.out = os.path.join(self.tmp.name, "test.jianpack")

    def tearDown(self):
        self.tmp.cleanup()

    def _build(self, keys=None, **kw):
        return dp.build_pack(self.out, asset_keys=keys, roots=self.roots,
                             pack_type="test", pack_version="t1",
                             generated_at="2026-12-17T00:00:00+08:00",
                             overwrite=True, **kw)

    def test_registry_and_build_verify(self):
        self.assertTrue(asset_for("kline_daily").publishable == "allowed")
        self.assertNotIn("kline_min", resolve_asset_keys(None))
        with self.assertRaises(PackRegistryError):
            resolve_asset_keys(["not_exist"])
        with self.assertRaises(PackRegistryError):
            resolve_asset_keys(["preferences"])
        manifest = self._build(["kline_daily", "etf_daily", "trade_calendar"])
        self.assertEqual(set(manifest["assets"]), {"kline_daily", "etf_daily", "trade_calendar"})
        self.assertFalse(manifest["private_data"])
        self.assertEqual(manifest["data_cutoff"], "2024-01-04")
        # sidecar 与临时文件规则
        etf_files = [f["path"] for f in manifest["assets"]["etf_daily"]["files"]]
        self.assertIn("510300.meta.json", etf_files)
        kline_files = [f["path"] for f in manifest["assets"]["kline_daily"]["files"]]
        self.assertNotIn(".000009_abc.tmp", kline_files)
        with zipfile.ZipFile(self.out) as zf:
            names = set(zf.namelist())
        self.assertNotIn("aux/portfolios.json", names)
        self.assertTrue({"manifest.json", "SOURCES.md", "LICENSE.txt"} <= names)
        rep = dp.verify_pack(self.out, app_version=APP_VERSION)
        self.assertTrue(rep.ok, rep.errors)
        self.assertEqual(set(rep.assets), {"kline_daily", "etf_daily", "trade_calendar"})
        self.assertTrue(all(a["compatible"] for a in rep.assets.values()))
        # 来源说明为空不允许打包
        with self.assertRaises(dp.PackError):
            self._build(["trade_calendar"], source_notes={"trade_calendar": " "})

    def test_index_valuation_assets_pack_with_meta_sidecar(self):
        snap = pd.DataFrame([{
            "code": "000811.CSI", "name": "细分有色", "kind": "index",
            "update_time": "2026-12-17", "pe": 11.28, "pe_pct": 0.49,
            "source": "参考站公开接口", "fetched_at": "2026-12-17 18:00:00",
        }])
        _write_parquet(self.roots, "index/valuation", "snapshot.parquet", snap)
        meta_dir = os.path.join(self.roots.lake_root, "index", "valuation")
        with open(os.path.join(meta_dir, "snapshot.meta.json"), "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "last_attempt_ok": True,
                       "source": "参考站公开接口"}, f, ensure_ascii=False)
        hist = pd.DataFrame({
            "date": ["2026-12-16", "2026-12-17"], "pe": [11.0, 11.28],
            "pb": [2.3, 2.39], "xilv": [2.4, 2.3], "roe": [0.21, 0.214],
            "close": [8100.0, 8155.6], "source": ["参考站公开接口"] * 2,
            "fetched_at": ["2026-12-17 18:00:00"] * 2,
        })
        _write_parquet(self.roots, "index/valuation_history", "000811.CSI.parquet", hist)
        manifest = self._build(["index_valuation", "index_valuation_history"])
        self.assertEqual(set(manifest["assets"]),
                         {"index_valuation", "index_valuation_history"})
        snap_files = [f["path"] for f in manifest["assets"]["index_valuation"]["files"]]
        self.assertIn("snapshot.parquet", snap_files)
        self.assertIn("snapshot.meta.json", snap_files)
        hist_files = [f["path"] for f in manifest["assets"]["index_valuation_history"]["files"]]
        self.assertIn("000811.CSI.parquet", hist_files)
        rep = dp.verify_pack(self.out, app_version=APP_VERSION)
        self.assertTrue(rep.ok, rep.errors)
        self.assertEqual(set(rep.assets),
                         {"index_valuation", "index_valuation_history"})

    def test_verify_rejects_tamper_extra_file_and_private_path(self):
        self._build(["kline_daily"])
        tampered = os.path.join(self.tmp.name, "tampered.jianpack")
        with zipfile.ZipFile(self.out) as zin, zipfile.ZipFile(tampered, "w") as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename == "lake/kline/daily/000001.parquet":
                    data = data + b"\x00"
                zout.writestr(info.filename, data)
        rep = dp.verify_pack(tampered, app_version=APP_VERSION)
        self.assertFalse(rep.ok)
        self.assertTrue(any("清单不符" in e or "哈希" in e for e in rep.errors))
        extra = os.path.join(self.tmp.name, "extra.jianpack")
        with zipfile.ZipFile(self.out) as zin, zipfile.ZipFile(extra, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
            zout.writestr("portfolios.json", b'{"private": true}')
        rep2 = dp.verify_pack(extra, app_version=APP_VERSION)
        self.assertFalse(rep2.ok)
        self.assertTrue(any("未登记文件" in e for e in rep2.errors))

    def test_import_merge_new_update_keep_local_and_idempotent(self):
        self._build(["kline_daily", "etf_daily", "trade_calendar"])
        target = os.path.join(self.tmp.name, "other_user")
        roots2 = ad.PackRoots.for_user(target)
        os.makedirs(roots2.user_data_dir, exist_ok=True)
        # 默认合并：空目录全部新增
        plan = dp.plan_import(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        self.assertEqual(plan.counts()["new"], 5)       # 2 kline + parquet+meta + calendar
        rep = dp.import_pack(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["new_files"], 5)
        self.assertEqual(rep["updated_files"], 0)
        self.assertTrue(os.path.isfile(os.path.join(
            roots2.lake_root, "kline", "daily", "000001.parquet")))
        self.assertTrue(os.path.isfile(os.path.join(
            roots2.lake_root, "etf", "daily", "510300.meta.json")))
        self.assertTrue(os.path.isfile(os.path.join(
            roots2.user_data_dir, "trade_calendar.json")))
        st = dp.installed_status(roots2)
        self.assertEqual(st["active_pack_id"], "jian-market")
        self.assertEqual(st["latest"]["pack_version"], "t1")
        # 幂等：第二次导入全部 same
        rep2 = dp.import_pack(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        self.assertEqual(rep2["new_files"], 0)
        self.assertEqual(rep2["updated_files"], 0)
        self.assertEqual(rep2["skipped_same"], 5)
        # 本地更新（末日更新）⇒ 默认合并保留本地
        local_path = os.path.join(roots2.lake_root, "kline", "daily", "000001.parquet")
        newer = _bars(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-08"])
        newer.to_parquet(local_path, index=False)
        plan2 = dp.plan_import(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        item = [i for i in plan2.items if i.asset_key == "kline_daily"
                and i.path == "000001.parquet"][0]
        self.assertEqual(item.status, "keep_local")
        # 本地较旧（缺 01-04）⇒ 旧则更新 + 备份旧文件
        older = _bars(["2024-01-02", "2024-01-03"])
        older.to_parquet(local_path, index=False)
        rep3 = dp.import_pack(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        self.assertEqual(rep3["updated_files"], 1)
        self.assertTrue(rep3["backup_dir"])
        got = pd.read_parquet(local_path)
        self.assertEqual(len(got), 3)
        self.assertTrue(os.path.isfile(os.path.join(
            roots2.user_data_dir, rep3["backup_dir"], "kline_daily", "000001.parquet")))
        # json 本地不同 ⇒ 默认保留本地
        cal = os.path.join(roots2.user_data_dir, "trade_calendar.json")
        with open(cal, "w", encoding="utf-8") as f:
            json.dump({"mine": True}, f)
        plan3 = dp.plan_import(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        citem = [i for i in plan3.items if i.asset_key == "trade_calendar"][0]
        self.assertEqual(citem.status, "keep_local")

    def test_overwrite_backs_up_removes_extras_and_replaces(self):
        self._build(["kline_daily"])
        target = os.path.join(self.tmp.name, "ow_user")
        roots2 = ad.PackRoots.for_user(target)
        os.makedirs(roots2.user_data_dir, exist_ok=True)
        dp.import_pack(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        folder = os.path.join(roots2.lake_root, "kline", "daily")
        # 本地多一个包内没有的文件 + 把 000001 改坏
        pd.DataFrame({"x": [1]}).to_parquet(os.path.join(folder, "999999.parquet"), index=False)
        with open(os.path.join(folder, "000001.parquet"), "wb") as f:
            f.write(b"broken")
        plan = dp.plan_import(self.out, roots=roots2, mode="overwrite", app_version=APP_VERSION)
        self.assertEqual(plan.assets["kline_daily"]["clear_files"], 3)
        self.assertEqual([e["path"] for e in plan.assets["kline_daily"]["removed_extra"]],
                         ["999999.parquet"])
        rep = dp.import_pack(self.out, roots=roots2, mode="overwrite", app_version=APP_VERSION)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["removed_files"], 1)
        self.assertFalse(os.path.exists(os.path.join(folder, "999999.parquet")))
        self.assertEqual(len(pd.read_parquet(os.path.join(folder, "000001.parquet"))), 3)
        bk = os.path.join(roots2.user_data_dir, rep["backup_dir"], "kline_daily")
        self.assertTrue(os.path.isfile(os.path.join(bk, "999999.parquet")))
        self.assertTrue(os.path.isfile(os.path.join(bk, "000001.parquet")))

    def test_import_cancel_rolls_back(self):
        self._build(["kline_daily"])
        target = os.path.join(self.tmp.name, "cancel_user")
        roots2 = ad.PackRoots.for_user(target)
        os.makedirs(roots2.user_data_dir, exist_ok=True)
        folder = os.path.join(roots2.lake_root, "kline", "daily")
        os.makedirs(folder, exist_ok=True)
        old_1 = _bars(["2024-01-02"])
        old_1.to_parquet(os.path.join(folder, "000001.parquet"), index=False)
        old_2 = _bars(["2024-01-02"], 8.0)
        old_2.to_parquet(os.path.join(folder, "600000.parquet"), index=False)
        before_1 = Path(folder, "000001.parquet").read_bytes()
        before_2 = Path(folder, "600000.parquet").read_bytes()
        calls = {"n": 0}

        def stop():
            calls["n"] += 1
            return calls["n"] > 1          # 写完第一只后请求取消

        with self.assertRaises(dp.PackCancelled):
            dp.import_pack(self.out, roots=roots2, mode="merge", app_version=APP_VERSION,
                           should_stop=stop)
        self.assertEqual(Path(folder, "000001.parquet").read_bytes(), before_1)
        self.assertEqual(Path(folder, "600000.parquet").read_bytes(), before_2)

    def test_verify_installed_and_lake_empty_state(self):
        self.assertTrue(dp.lake_is_empty(ad.PackRoots.for_user(
            os.path.join(self.tmp.name, "fresh"))))
        self.assertFalse(dp.lake_is_empty(self.roots))
        self._build(["kline_daily", "trade_calendar"])
        target = os.path.join(self.tmp.name, "vi_user")
        roots2 = ad.PackRoots.for_user(target)
        os.makedirs(roots2.user_data_dir, exist_ok=True)
        dp.import_pack(self.out, roots=roots2, mode="merge", app_version=APP_VERSION)
        rep = dp.verify_installed(roots2)
        self.assertTrue(rep["ok"])
        p = os.path.join(roots2.lake_root, "kline", "daily", "000001.parquet")
        with open(p, "wb") as f:
            f.write(b"changed")
        os.remove(os.path.join(roots2.lake_root, "kline", "daily", "600000.parquet"))
        rep2 = dp.verify_installed(roots2)
        self.assertFalse(rep2["ok"])
        info = rep2["packs"]["jian-market"]
        self.assertTrue(info["changed"] and info["missing"])
        dp.mark_empty_prompt_dismissed(self.roots, True)
        self.assertTrue(dp.installed_status(self.roots)["empty_prompt_dismissed"])

    def test_inspect_pack_and_version_gate(self):
        self._build(["kline_daily"])
        res = dp.inspect_pack(self.out, roots=self.roots, mode="merge", app_version=APP_VERSION)
        self.assertTrue(res["verify"]["ok"])
        self.assertEqual(res["plan"]["counts"]["same"], 2)
        rep_low = dp.verify_pack(self.out, app_version="1.0")
        self.assertFalse(rep_low.ok)
        self.assertTrue(any("更高版本" in e for e in rep_low.errors))

    def test_build_cancel_cleanup_and_keeps_old_output_absent(self):
        out2 = os.path.join(self.tmp.name, "cancel_build.jianpack")
        calls = {"n": 0}

        def stop():
            calls["n"] += 1
            return calls["n"] > 2

        with self.assertRaises(dp.PackCancelled):
            dp.build_pack(out2, asset_keys=["kline_daily"], roots=self.roots,
                          pack_type="test", overwrite=True, should_stop=stop)
        self.assertFalse(os.path.exists(out2))
        leftovers = [f for f in os.listdir(self.tmp.name)
                     if f.startswith(".pack_build_")]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
