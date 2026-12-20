# data/pack_plan.py
"""离线数据包 · 导入计划（DATA-PACK DP1 拆件）。"""
from __future__ import annotations

import logging
import os

from data import pack_adapters as ad
from data.pack_common import (
    ImportPlan, PackError, PlanItem, VerifyReport, _sha256_file, _sidecar_base,
)
from data.pack_registry import asset_for
from data.pack_verify import verify_pack

logger = logging.getLogger(__name__)

__all__ = ["plan_import"]

def plan_import(pack_path: str, *, roots: ad.PackRoots = None, mode: str = "merge",
                asset_keys=None, app_version: str = None, manifest: dict = None,
                verify_report: VerifyReport = None) -> ImportPlan:
    """计算导入计划（不写盘）。默认合并：缺则补、旧则更新、不删用户自有文件。"""
    if mode not in ("merge", "overwrite"):
        raise PackError(f"mode 只能是 merge / overwrite: {mode!r}")
    roots = roots or ad.PackRoots.default()
    report = verify_report
    if report is None or manifest is None:
        report = verify_pack(pack_path, app_version=app_version)
        if not report.ok:
            raise PackError("数据包校验失败: " + "；".join(report.errors[:3]))
        manifest = report.manifest
    if not isinstance(report, VerifyReport):
        raise PackError("内部错误：verify_report 类型非法")
    pack_assets = manifest.get("assets") or {}
    report_assets = report.assets or {}
    if asset_keys is None:
        selected = [k for k in pack_assets if report_assets.get(k, {}).get("compatible")]
    else:
        if isinstance(asset_keys, str):
            asset_keys = [s.strip() for s in asset_keys.replace("，", ",").split(",") if s.strip()]
        selected = []
        skipped = []
        for raw in asset_keys:
            k = str(raw or "").strip()
            if not k:
                continue
            if k not in pack_assets:
                raise PackError(f"数据包不包含所选资产: {k}")
            if not report_assets.get(k, {}).get("compatible"):
                skipped.append({"key": k, "reason": report_assets.get(k, {}).get("reason") or "不兼容"})
                continue
            if k not in selected:
                selected.append(k)
        if not selected:
            raise PackError("所选资产均不被当前版本支持: " + "；".join(
                f"{s['key']}（{s['reason']}）" for s in skipped))
    plan = ImportPlan(
        pack_id=str(manifest.get("pack_id") or ""),
        pack_version=str(manifest.get("pack_version") or ""),
        pack_type=str(manifest.get("pack_type") or ""),
        generated_at=str(manifest.get("generated_at") or ""),
        data_cutoff=str(manifest.get("data_cutoff") or ""),
        mode=mode,
        skipped_assets=[],
    )
    # 不兼容资产也写进 skipped_assets 供回执显示
    for k, ra in report_assets.items():
        if not ra.get("compatible"):
            plan.skipped_assets.append({"key": k, "reason": ra.get("reason") or "不兼容"})
    for key in selected:
        reg = asset_for(key)
        ma = pack_assets.get(key) or {}
        files = ma.get("files") or []
        by_path = {f.get("path"): f for f in files}
        decisions: dict = {}
        # 先决定所有 data 文件
        for f in files:
            if f.get("kind") != "data":
                continue
            path = f["path"]
            target = ad.local_target_path(reg, path, roots)
            status, reason = _decide_data_file(reg, f, target, mode)
            decisions[path] = (status, reason, target)
        # 再决定 sidecar（跟随主 parquet 决策）
        for f in files:
            if f.get("kind") != "sidecar":
                continue
            path = f["path"]
            base = _sidecar_base(path, reg)
            if not base or base not in decisions:
                raise PackError(f"资产 {key} sidecar 缺少配对主文件: {path}")
            target = ad.local_target_path(reg, path, roots)
            d_status, _d_reason, _dt = decisions[base]
            status, reason = _decide_sidecar(reg, f, target, mode, d_status)
            decisions[path] = (status, reason, target)
        asset_summary = {
            "display_name": ma.get("display_name") or key,
            "file_count": len(files), "bytes": int(ma.get("bytes") or 0),
            "date_range": list(ma.get("date_range") or ["", ""]),
            "counts": {"new": 0, "update": 0, "same": 0, "keep_local": 0},
            "bytes_to_write": 0, "backup_bytes": 0,
            "removed_extra": [], "clear_files": 0,
        }
        for f in files:
            path = f["path"]
            status, reason, target = decisions[path]
            item = PlanItem(
                asset_key=key, path=path, pack_path=f["pack_path"],
                target_path=target, status=status,
                bytes=int(f.get("bytes") or 0), sha256=str(f.get("sha256") or ""),
                kind=str(f.get("kind") or "data"), reason=reason,
            )
            plan.items.append(item)
            asset_summary["counts"][status] = asset_summary["counts"].get(status, 0) + 1
            if status in ("new", "update"):
                asset_summary["bytes_to_write"] += item.bytes
            if status == "update" and os.path.isfile(target):
                try:
                    asset_summary["backup_bytes"] += os.path.getsize(target)
                except OSError:
                    pass
        if mode == "overwrite":
            pack_paths = {f["path"] for f in files}
            clearables = ad.list_clearable_files(reg, roots)
            extras = []
            for u in clearables:
                try:
                    b = os.path.getsize(u.abs_path)
                except OSError:
                    b = 0
                asset_summary["backup_bytes"] += b
                if u.path not in pack_paths:
                    extras.append({"path": u.path, "bytes": b})
            asset_summary["clear_files"] = len(clearables)
            asset_summary["removed_extra"] = extras
        plan.assets[key] = asset_summary
    return plan

def _decide_data_file(reg, f: dict, target: str, mode: str):
    if mode == "overwrite":
        if os.path.isfile(target):
            return "update", "覆盖模式：替换本地文件"
        return "new", "覆盖模式：本地缺失"
    if not os.path.isfile(target):
        return "new", "本地缺失"
    try:
        local_size = os.path.getsize(target)
        if local_size == int(f.get("bytes") or -1) and _sha256_file(target) == f.get("sha256"):
            return "same", "内容一致"
    except OSError:
        pass
    if (reg.storage in ("json_doc", "json_dir")
            or ad.matches_extra(reg, str(f.get("path") or ""))
            or reg.merge_policy == "keep_local"):
        return "keep_local", "本地已有不同版本（默认保留本地）"
    if reg.merge_policy == "by_date" or reg.storage == "parquet_date":
        return "keep_local", "同日文件本地已有不同内容（默认保留本地）"
    # by_coverage：按日期覆盖/历史长度比较
    try:
        local = ad.inspect_parquet(target, reg.date_col)
    except ValueError:
        return "update", "本地文件损坏/不可读，替换为包内文件"
    pack_max = str(f.get("date_max") or "")
    pack_min = str(f.get("date_min") or "")
    pack_rows = int(f.get("rows") or 0)
    loc_max = str(local.get("date_max") or "")
    loc_min = str(local.get("date_min") or "")
    loc_rows = int(local.get("rows") or 0)
    if loc_rows <= 0:
        return "update", "本地文件为空，替换为包内文件"
    if pack_max and ((not loc_max) or pack_max > loc_max):
        return "update", "包内数据更新"
    if loc_max and ((not pack_max) or loc_max > pack_max):
        return "keep_local", "本地数据更新"
    # 最新日期相同：比较历史覆盖与行数
    pack_covers = pack_min and ((not loc_min) or pack_min < loc_min or
                                (pack_min == loc_min and pack_rows > loc_rows))
    if pack_covers:
        return "update", "包内历史更长"
    return "keep_local", "本地覆盖不短于包内（默认保留本地）"

def _decide_sidecar(reg, f: dict, target: str, mode: str, data_status: str):
    if mode == "overwrite":
        return ("update", "覆盖模式：替换本地文件") if os.path.isfile(target) else ("new", "覆盖模式：本地缺失")
    if data_status in ("new", "update"):
        if not os.path.isfile(target):
            return "new", "随主数据新增"
        try:
            if os.path.getsize(target) == int(f.get("bytes") or -1) and \
                    _sha256_file(target) == f.get("sha256"):
                return "same", "内容一致"
        except OSError:
            pass
        return "update", "随主数据更新"
    if data_status == "same":
        if not os.path.isfile(target):
            return "new", "本地缺失 sidecar"
        try:
            if os.path.getsize(target) == int(f.get("bytes") or -1) and \
                    _sha256_file(target) == f.get("sha256"):
                return "same", "内容一致"
        except OSError:
            pass
        return "keep_local", "主数据一致但 sidecar 本地不同（保留本地）"
    return "keep_local", "主数据保留本地"
