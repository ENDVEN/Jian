# data/data_pack.py
"""离线数据包核心管线入口（DATA-PACK DP1 · 纯逻辑，零 Qt、零网络）。

实现已按职责拆件：
  · `data/pack_registry.py`  可打包数据资产登记表（白名单/发布策略/来源）
  · `data/pack_adapters.py`  存储适配器（parquet/json 枚举、footer、路径映射）
  · `data/pack_common.py`    公共类型/常量/小工具
  · `data/pack_build.py`     build_pack（构建 `.jianpack`）
  · `data/pack_verify.py`    verify_pack（结构/manifest/哈希/列合约/篡改校验）
  · `data/pack_plan.py`      plan_import（new / update / same / keep_local）
  · `data/pack_import.py`    import_pack（合并/覆盖所选分区/备份回滚）
本文件保留统一门面 + 已安装校验 + 空数据湖判据（原有 import 路径不变）。
"""
from __future__ import annotations

import logging
import os

from data import pack_adapters as ad
from data.pack_build import asset_bytes_sum, build_pack
from data.pack_common import (
    ImportPlan, PackCancelled, PackError, PlanItem, VerifyReport, _sha256_file,
)
from data.pack_import import import_pack, inspect_pack
from data.pack_plan import plan_import
from data.pack_registry import (
    ASSETS, PACK_FORMAT, PACK_SCHEMA, PACK_SUFFIX, PackRegistryError,
    asset_for, resolve_asset_keys,
)
from data.pack_state import (
    installed_status, load_installed_manifest, mark_empty_prompt_dismissed,
)
from data.pack_verify import verify_pack

logger = logging.getLogger(__name__)

__all__ = [
    "PackError", "PackCancelled", "VerifyReport", "PlanItem", "ImportPlan",
    "build_pack", "verify_pack", "plan_import", "import_pack", "inspect_pack",
    "verify_installed", "installed_status", "lake_is_empty",
    "mark_empty_prompt_dismissed", "asset_bytes_sum",
]


def verify_installed(roots: ad.PackRoots = None, progress_cb=None,
                     should_stop=None) -> dict:
    """校验已安装数据是否与安装清单一致（缺失/被改动分开报）。"""
    roots = roots or ad.PackRoots.default()
    status = installed_status(roots)
    packs_out = {}
    all_ok = True
    for pid, pinfo in (status.get("packs") or {}).items():
        manifest = load_installed_manifest(roots, str(pinfo.get("manifest_path") or ""))
        if not manifest:
            packs_out[pid] = {"ok": False, "checked": 0, "missing": [],
                              "changed": [], "error": "安装清单副本缺失或损坏"}
            all_ok = False
            continue
        checked = 0
        missing = []
        changed = []
        try:
            for key, ma in (manifest.get("assets") or {}).items():
                try:
                    reg = asset_for(key)
                except PackRegistryError:
                    continue
                for f in ma.get("files") or []:
                    if should_stop and should_stop():
                        return {"ok": False, "aborted": True, "packs": packs_out}
                    try:
                        target = ad.local_target_path(reg, f["path"], roots)
                    except Exception:
                        continue
                    checked += 1
                    if not os.path.isfile(target):
                        if len(missing) < 50:
                            missing.append(f"{key}/{f['path']}")
                        continue
                    try:
                        if _sha256_file(target) != f.get("sha256"):
                            if len(changed) < 50:
                                changed.append(f"{key}/{f['path']}")
                    except OSError:
                        if len(changed) < 50:
                            changed.append(f"{key}/{f['path']}")
                    if progress_cb:
                        try:
                            progress_cb(checked, checked, f"{key} · {f['path']}")
                        except Exception:  # noqa: BLE001
                            pass
        except Exception as e:  # noqa: BLE001
            packs_out[pid] = {"ok": False, "checked": checked, "missing": missing,
                              "changed": changed, "error": f"{type(e).__name__}: {e}"}
            all_ok = False
            continue
        ok = not missing and not changed
        all_ok = all_ok and ok
        packs_out[pid] = {"ok": ok, "checked": checked, "missing": missing,
                          "changed": changed}
    return {"ok": all_ok, "packs": packs_out}


def lake_is_empty(roots: ad.PackRoots = None) -> bool:
    """数据湖里是否没有任何可打包的 parquet 数据（首次启动引导判据）。"""
    roots = roots or ad.PackRoots.default()
    if not os.path.isdir(roots.lake_root):
        return True
    for reg in ASSETS.values():
        if reg.source_root != "lake" or not str(reg.storage).startswith("parquet"):
            continue
        if ad.list_data_files(reg, roots):
            return False
    return True
