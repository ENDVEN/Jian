"""离线数据包 · 本地备份资产（自算历史 + 指数详情缓存）导出/导入单测（★2.60）。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest

import pandas as pd

from config import settings
from data import pack_adapters as ad
from data import data_pack as dp
from data.pack_registry import (asset_for, default_asset_keys,
                                packable_assets, resolve_asset_keys)

LOCAL_KEYS = (
    "stock_valuation_self", "index_valuation_self",
    "portfolio_valuation_self", "index_detail_constituents",
    "index_detail_funds",
)


def _write_parquet(root: str, rel: str, name: str, df: pd.DataFrame) -> str:
    folder = os.path.join(root, *rel.split("/"))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{name}.parquet")
    df.to_parquet(path, index=False)
    return path


def _write_json(path: str, payload) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)


class LocalBackupPackTest(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self.tmp = tempfile.TemporaryDirectory(prefix="jian_pack_local_")
        settings.USER_DATA_DIR = self.tmp.name
        self.roots = ad.PackRoots.for_user(self.tmp.name)
        lake = self.roots.lake_root
        # 三个自算派生分区（真实运行时会由自算维护写入）
        _write_parquet(lake, "fundamentals/self_valuation", "600519",
                       pd.DataFrame({"date": ["2026-12-17"], "pe": [20.0],
                                     "pb": [8.0], "roe": [0.28], "xilv": [2.1]}))
        _write_parquet(lake, "index/valuation_self", "000811.CSI",
                       pd.DataFrame({"date": ["2026-12-17"], "pe": [11.2],
                                     "pb": [2.4], "roe": [0.21], "xilv": [2.3]}))
        self.primary_rel = "000811.CSI.primary.json"
        _write_json(os.path.join(lake, "index", "valuation_self",
                                 self.primary_rel),
                    {"primary_source": "self_calc", "switch_date": "2026-12-17"})
        # 无自算历史的孤立主源状态（如仅审计/确认过的 000300）+ 维护回执
        # ⇒ 作为随附文件（extras）也要备份，不能因缺配对 parquet 丢失
        self.orphan_rel = "000300.SH.primary.json"
        _write_json(os.path.join(lake, "index", "valuation_self", self.orphan_rel),
                    {"primary_source": "external", "last_audit_at": "2026-12-17"})
        _write_json(os.path.join(lake, "index", "valuation_self",
                                 "maintenance.meta.json"),
                    {"last_attempt_ok": True})
        _write_parquet(lake, "fundamentals/portfolio_self_valuation", "pf1",
                       pd.DataFrame({"date": ["2026-12-17"],
                                     "portfolio_id": ["pf1"], "pe": [10.0]}))
        # 指数详情缓存（user 目录 json_dir）
        self.cons_path = os.path.join(self.tmp.name, "index_detail",
                                      "constituents", "000811.CSI.json")
        self.funds_path = os.path.join(self.tmp.name, "index_detail",
                                       "funds", "000811.CSI.json")
        _write_json(self.cons_path, {"code": "000811.CSI", "stocks": [
            {"code": "601899.SH", "name": "紫金矿业", "weight_pct": 18.19}]})
        _write_json(self.funds_path, {"code": "000811.CSI", "groups": {
            "hot": [{"fund_code": "516650"}]}})
        self.out = os.path.join(self.tmp.name, "local-backup.jianpack")

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        self.tmp.cleanup()

    def test_registry_categories_defaults_and_path_guard(self):
        packable = packable_assets()
        for key in LOCAL_KEYS:
            self.assertIn(key, packable, key)
            self.assertEqual(asset_for(key).category, "local_backup")
            self.assertEqual(asset_for(key).publishable, "review")
        # 不进入默认全量包（需显式勾选备份），但显式选择合法
        default_keys = set(default_asset_keys())
        for key in LOCAL_KEYS:
            self.assertNotIn(key, default_keys)
        self.assertEqual(resolve_asset_keys(list(LOCAL_KEYS)), list(LOCAL_KEYS))
        # json_dir 目标路径防穿越
        with self.assertRaises(ValueError):
            ad.local_target_path(asset_for("index_detail_constituents"),
                                 "../evil.json", self.roots)

    def test_build_verify_import_roundtrip_and_merge_semantics(self):
        manifest = dp.build_pack(
            self.out, asset_keys=list(LOCAL_KEYS), roots=self.roots,
            generated_at="2026-12-21T10:00:00+08:00")
        self.assertEqual(set(manifest["assets"]), set(LOCAL_KEYS))
        idx_files = {f["path"]: f["kind"]
                     for f in manifest["assets"]["index_valuation_self"]["files"]}
        self.assertEqual(idx_files.get("000811.CSI.parquet"), "data")
        self.assertEqual(idx_files.get(self.primary_rel), "sidecar")
        # 孤立主源状态/维护回执作为随附数据文件一并入包（不因缺配对 parquet 丢失）
        self.assertEqual(idx_files.get(self.orphan_rel), "data")
        self.assertEqual(idx_files.get("maintenance.meta.json"), "data")
        cons_files = [f["path"] for f in
                      manifest["assets"]["index_detail_constituents"]["files"]]
        self.assertEqual(cons_files, ["000811.CSI.json"])
        rep = dp.verify_pack(self.out, app_version=None)
        self.assertTrue(rep.ok, rep.errors)
        self.assertTrue(all(a["compatible"] for a in rep.assets.values()))

        # 导入到全新目录：全部新增且内容一致
        fresh_dir = os.path.join(self.tmp.name, "fresh_user")
        fresh = ad.PackRoots.for_user(fresh_dir)
        os.makedirs(fresh_dir, exist_ok=True)
        plan = dp.import_pack(self.out, roots=fresh, mode="merge")
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["new_files"], 8)  # 3 parquet + 成对/孤立 json 3 + 详情 json 2
        self.assertEqual(plan["kept_local"], 0)
        target_idx = os.path.join(fresh.lake_root, "index", "valuation_self")
        self.assertTrue(os.path.isfile(os.path.join(target_idx, "000811.CSI.parquet")))
        self.assertTrue(os.path.isfile(os.path.join(target_idx, self.primary_rel)))
        self.assertTrue(os.path.isfile(os.path.join(target_idx, self.orphan_rel)))
        self.assertTrue(os.path.isfile(os.path.join(target_idx, "maintenance.meta.json")))
        with open(os.path.join(target_idx, self.primary_rel), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["primary_source"], "self_calc")
        target_cons = os.path.join(fresh_dir, "index_detail", "constituents",
                                   "000811.CSI.json")
        with open(target_cons, encoding="utf-8") as fh:
            self.assertIn("601899.SH", fh.read())
        # 再导一次幂等：全部 same
        rep2 = dp.import_pack(self.out, roots=fresh, mode="merge")
        self.assertEqual(rep2["skipped_same"], 8)
        self.assertEqual(rep2["written_files"], 0)

        # 合并模式：本地已有不同内容的 json（keep_local）默认保留本地；覆盖模式才替换
        with open(target_cons, "w", encoding="utf-8") as fh:
            json.dump({"code": "000811.CSI", "stocks": [{"code": "LOCAL",
                                                          "name": "本地自改"}]}, fh)
        rep3 = dp.import_pack(self.out, roots=fresh, mode="merge")
        self.assertGreaterEqual(rep3["kept_local"], 1)
        with open(target_cons, encoding="utf-8") as fh:
            self.assertIn("LOCAL", fh.read())
        rep4 = dp.import_pack(self.out, roots=fresh, mode="overwrite")
        self.assertTrue(rep4["ok"])
        with open(target_cons, encoding="utf-8") as fh:
            self.assertIn("601899.SH", fh.read())


if __name__ == "__main__":
    unittest.main()
