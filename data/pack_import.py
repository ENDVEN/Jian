# data/pack_import.py
"""离线数据包 · 导入执行/备份回滚（DATA-PACK DP1 拆件）。"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tempfile
import time
import zipfile

from data import pack_adapters as ad
from data.pack_common import (
    PackCancelled, PackError, _DISK_MARGIN, _now, _safe_manifest_rel,
)
from data.pack_plan import plan_import
from data.pack_registry import asset_for
from data.pack_state import (
    new_backup_dir, prune_backups, read_state, save_installed_manifest,
    write_state,
)
from data.pack_verify import verify_pack

logger = logging.getLogger(__name__)

__all__ = ["import_pack", "inspect_pack"]

def import_pack(pack_path: str, *, roots: ad.PackRoots = None, mode: str = "merge",
                asset_keys=None, app_version: str = None, progress_cb=None,
                should_stop=None, keep_backups: int = 3) -> dict:
    """执行导入。默认合并；overwrite=覆盖所选资产分区。失败/取消自动回滚。"""
    t0 = time.perf_counter()
    roots = roots or ad.PackRoots.default()
    report = verify_pack(pack_path, app_version=app_version)
    if not report.ok:
        raise PackError("数据包校验失败: " + "；".join(report.errors[:3]))
    manifest = report.manifest
    plan = plan_import(pack_path, roots=roots, mode=mode, asset_keys=asset_keys,
                       app_version=app_version, manifest=manifest, verify_report=report)
    if not plan.assets:
        raise PackError("没有可导入的资产（所选资产不兼容或为空）")
    os.makedirs(roots.user_data_dir, exist_ok=True)
    need = int(sum(float(a.get("bytes_to_write") or 0) for a in plan.assets.values()) +
               sum(float(a.get("backup_bytes") or 0) for a in plan.assets.values()) +
               _DISK_MARGIN)
    try:
        free = shutil.disk_usage(roots.user_data_dir).free
    except OSError:
        free = need
    if free < need:
        raise PackError(f"磁盘空间不足：需要约 {need // (1024 * 1024)} MB，"
                        f"可用 {free // (1024 * 1024)} MB")
    to_write = [it for it in plan.items if it.status in ("new", "update")]
    backup_root = ""
    journal: list = []
    progress_total = max(1, len(to_write))
    done = 0

    def _call_progress(msg):
        if progress_cb:
            try:
                progress_cb(done, progress_total, msg)
            except Exception:  # noqa: BLE001
                pass

    def _stop_requested():
        try:
            return bool(should_stop and should_stop())
        except Exception:  # noqa: BLE001
            return False

    try:
        with zipfile.ZipFile(pack_path, "r") as zf:
            for key in plan.assets:
                if _stop_requested():
                    raise PackCancelled("导入已取消")
                reg = asset_for(key)
                items = [it for it in plan.items if it.asset_key == key]
                if mode == "overwrite":
                    clearables = ad.list_clearable_files(reg, roots)
                    if clearables:
                        if not backup_root:
                            backup_root = new_backup_dir(roots, plan.pack_id)
                        for u in clearables:
                            if _stop_requested():
                                raise PackCancelled("导入已取消")
                            bk = _backup_one(u.abs_path, backup_root, key, u.path)
                            journal.append({"op": "removed", "target": u.abs_path,
                                            "backup": bk})
                            try:
                                os.remove(u.abs_path)
                            except OSError as e:
                                raise PackError(f"清空旧文件失败 [{key}/{u.path}]: {e}") from None
                for it in items:
                    if it.status not in ("new", "update"):
                        continue
                    if _stop_requested():
                        raise PackCancelled("导入已取消")
                    target = it.target_path
                    if it.status == "update" and os.path.isfile(target) and mode != "overwrite":
                        if not backup_root:
                            backup_root = new_backup_dir(roots, plan.pack_id)
                        bk = _backup_one(target, backup_root, key, it.path)
                        journal.append({"op": "written", "target": target, "backup": bk})
                    else:
                        journal.append({"op": "written", "target": target, "backup": None})
                    _extract_verified(zf, it.pack_path, target, it.sha256, it.bytes)
                    done += 1
                    _call_progress(f"{key} · {it.path}")
    except PackCancelled:
        errs = _rollback(journal)
        if errs:
            logger.warning("取消回滚存在少量失败: %s", errs[:3])
        raise
    except PackError:
        errs = _rollback(journal)
        if errs:
            logger.warning("导入回滚存在少量失败: %s", errs[:3])
        raise
    except Exception as e:  # noqa: BLE001
        errs = _rollback(journal)
        msg = f"导入失败（已回滚）: {type(e).__name__}: {e}"
        if errs:
            msg += f"；回滚告警: {errs[:2]}"
        raise PackError(msg) from None

    # 成功：写状态 + 安装清单副本（失败不撤销已写入数据，只告警）
    warnings = []
    try:
        manifest_rel = save_installed_manifest(roots, manifest)
    except Exception as e:  # noqa: BLE001
        manifest_rel = ""
        warnings.append(f"安装清单副本保存失败: {e}")
    st = read_state(roots)
    now = _now()
    counts = plan.counts()
    assets_state = {
        k: {
            "file_count": int(a.get("file_count") or 0),
            "bytes": int(a.get("bytes") or 0),
            "date_range": list(a.get("date_range") or ["", ""]),
            "counts": dict(a.get("counts") or {}),
            "written": int((a.get("counts") or {}).get("new", 0)) +
                       int((a.get("counts") or {}).get("update", 0)),
        }
        for k, a in plan.assets.items()
    }
    backup_rel = ""
    if backup_root:
        try:
            backup_rel = os.path.relpath(backup_root, roots.user_data_dir).replace("\\", "/")
        except ValueError:
            backup_rel = backup_root
    pack_state = {
        "pack_id": manifest.get("pack_id", ""),
        "pack_version": manifest.get("pack_version", ""),
        "pack_type": manifest.get("pack_type", ""),
        "generated_at": manifest.get("generated_at", ""),
        "data_cutoff": manifest.get("data_cutoff", ""),
        "installed_at": now,
        "mode": mode,
        "manifest_path": manifest_rel,
        "assets": assets_state,
        "last_backup": backup_rel,
    }
    st["packs"][plan.pack_id] = pack_state
    st["active_pack_id"] = plan.pack_id
    st["last_import"] = {
        "pack_id": plan.pack_id, "pack_version": plan.pack_version,
        "at": now, "mode": mode, "new_files": counts["new"],
        "updated_files": counts["update"], "skipped_same": counts["same"],
        "kept_local": counts["keep_local"],
        "removed_files": sum(len(a.get("removed_extra") or []) for a in plan.assets.values()),
    }
    if not write_state(roots, st):
        warnings.append("状态文件写入失败（下次启动不会显示已安装版本）")
    if backup_root:
        prune_backups(roots, keep=keep_backups)
    report_out = {
        "ok": True,
        "pack_id": plan.pack_id,
        "pack_version": plan.pack_version,
        "pack_type": plan.pack_type,
        "generated_at": plan.generated_at,
        "data_cutoff": plan.data_cutoff,
        "mode": mode,
        "new_files": counts["new"],
        "updated_files": counts["update"],
        "skipped_same": counts["same"],
        "kept_local": counts["keep_local"],
        "written_files": len(to_write),
        "bytes_written": int(sum(it.bytes for it in to_write)),
        "removed_files": sum(len(a.get("removed_extra") or []) for a in plan.assets.values()),
        "backup_dir": backup_rel,
        "skipped_assets": list(plan.skipped_assets),
        "assets": plan.assets,
        "warnings": warnings,
        "elapsed": round(time.perf_counter() - t0, 2),
    }
    logger.info("离线数据包导入完成: %s %s (%s) 新增 %d 更新 %d 保留 %d",
                plan.pack_id, plan.pack_version, mode,
                counts["new"], counts["update"], counts["keep_local"])
    return report_out

def inspect_pack(pack_path: str, *, roots: ad.PackRoots = None, mode: str = "merge",
                 asset_keys=None, app_version: str = None) -> dict:
    """校验 + 导入计划（UI 预览用；不写盘）。"""
    report = verify_pack(pack_path, app_version=app_version)
    out = {"verify": report.to_dict(), "plan": None}
    if not report.ok:
        return out
    try:
        plan = plan_import(pack_path, roots=roots, mode=mode, asset_keys=asset_keys,
                           app_version=app_version, manifest=report.manifest,
                           verify_report=report)
        out["plan"] = plan.to_dict()
    except PackError as e:
        out["plan_error"] = str(e)
    return out

def _rollback(journal: list) -> list:
    errors = []
    for act in reversed(journal):
        try:
            target = act["target"]
            if act["op"] == "written":
                backup = act.get("backup")
                if backup and os.path.isfile(backup):
                    ad_parent = os.path.dirname(target)
                    os.makedirs(ad_parent, exist_ok=True)
                    shutil.copy2(backup, target)
                elif os.path.isfile(target):
                    os.remove(target)
            elif act["op"] == "removed":
                backup = act.get("backup")
                if backup and os.path.isfile(backup):
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copy2(backup, target)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{act.get('target')}: {e}")
    return errors

def _backup_one(src: str, backup_root: str, asset_key: str, rel_path: str) -> str:
    rel = _safe_manifest_rel(rel_path)
    dst = os.path.join(backup_root, asset_key, *rel.split("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    return dst

def _extract_verified(zf: zipfile.ZipFile, zip_name: str, target: str,
                      expected_sha: str, expected_bytes: int) -> None:
    info = zf.getinfo(zip_name)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".pack_import_", suffix=".tmp", dir=parent)
    os.close(fd)
    h = hashlib.sha256()
    size = 0
    try:
        with zf.open(info, "r") as src, open(tmp, "wb") as dst:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > expected_bytes:
                    raise PackError(f"包内文件大于清单声明: {zip_name}")
                h.update(chunk)
                dst.write(chunk)
        if size != expected_bytes or h.hexdigest() != expected_sha:
            raise PackError(f"导入时校验失败（文件内容不一致）: {zip_name}")
        os.replace(tmp, target)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
