# data/pack_state.py
"""离线数据包 · 安装状态 / 备份目录 / 原子落盘（DATA-PACK DP1）。

状态文件：`USER_DATA_DIR/data_pack_state.json`（公共包安装状态，不含用户隐私）。
安装清单副本：`USER_DATA_DIR/data_pack_installed/<pack_id>/manifest.json`（供离线校验完整性）。
备份目录：`USER_DATA_DIR/data_pack_backups/<时间>_<pack_id>/`（失败回滚/手动恢复用）。
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from datetime import datetime

from data.pack_adapters import PackRoots
from data.pack_registry import STATE_SCHEMA

logger = logging.getLogger(__name__)

__all__ = [
    "STATE_FILE", "INSTALLED_DIR", "BACKUPS_DIR",
    "state_path", "installed_dir", "backups_root", "read_state", "write_state",
    "mark_empty_prompt_dismissed", "installed_status",
    "save_installed_manifest", "load_installed_manifest",
    "new_backup_dir", "prune_backups",
]

STATE_FILE = "data_pack_state.json"
INSTALLED_DIR = "data_pack_installed"
BACKUPS_DIR = "data_pack_backups"
_KEEP_BACKUPS = 3


def state_path(roots: PackRoots) -> str:
    return os.path.join(roots.user_data_dir, STATE_FILE)


def installed_dir(roots: PackRoots) -> str:
    return os.path.join(roots.user_data_dir, INSTALLED_DIR)


def backups_root(roots: PackRoots) -> str:
    return os.path.join(roots.user_data_dir, BACKUPS_DIR)


def _default_state() -> dict:
    return {
        "schema": STATE_SCHEMA,
        "empty_prompt_dismissed": False,
        "active_pack_id": "",
        "packs": {},
        "last_import": {},
    }


def read_state(roots: PackRoots) -> dict:
    """读状态；缺失/损坏一律回落默认（绝不因状态文件坏阻断导入/启动）。"""
    path = state_path(roots)
    base = _default_state()
    if not os.path.isfile(path):
        return base
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return base
        out = dict(base)
        out["empty_prompt_dismissed"] = bool(raw.get("empty_prompt_dismissed", False))
        out["active_pack_id"] = str(raw.get("active_pack_id") or "")
        packs = raw.get("packs")
        out["packs"] = packs if isinstance(packs, dict) else {}
        last = raw.get("last_import")
        out["last_import"] = last if isinstance(last, dict) else {}
        out["schema"] = STATE_SCHEMA
        return out
    except Exception as e:  # noqa: BLE001
        logger.warning("离线数据包状态文件读取失败（按空状态处理）: %s", e)
        return base


def write_state(roots: PackRoots, state: dict) -> bool:
    """原子写状态文件（同目录临时文件 + os.replace）。"""
    try:
        os.makedirs(roots.user_data_dir, exist_ok=True)
        path = state_path(roots)
        data = dict(state or {})
        data["schema"] = STATE_SCHEMA
        fd, tmp = tempfile.mkstemp(prefix=".data_pack_state_", suffix=".tmp",
                                   dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("离线数据包状态文件写入失败: %s", e)
        return False


def mark_empty_prompt_dismissed(roots: PackRoots, dismissed: bool = True) -> bool:
    st = read_state(roots)
    st["empty_prompt_dismissed"] = bool(dismissed)
    return write_state(roots, st)


def installed_status(roots: PackRoots = None) -> dict:
    """给 UI 用的安装状态摘要（不含文件路径外的任何隐私）。"""
    roots = roots or PackRoots.default()
    st = read_state(roots)
    packs = dict(st.get("packs") or {})
    latest = None
    active = str(st.get("active_pack_id") or "")
    if active and active in packs:
        latest = dict(packs[active])
    elif packs:
        latest = dict(next(reversed(list(packs.values()))))
    return {
        "empty_prompt_dismissed": bool(st.get("empty_prompt_dismissed")),
        "active_pack_id": active,
        "packs": packs,
        "latest": latest,
        "last_import": dict(st.get("last_import") or {}),
    }


def save_installed_manifest(roots: PackRoots, manifest: dict) -> str:
    """保存该包的 manifest 副本；返回相对 USER_DATA_DIR 的路径。"""
    pack_id = str(manifest.get("pack_id") or "").strip()
    folder = os.path.join(installed_dir(roots), pack_id)
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, "manifest.json")
    fd, tmp = tempfile.mkstemp(prefix=".manifest_", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return f"{INSTALLED_DIR}/{pack_id}/manifest.json"


def load_installed_manifest(roots: PackRoots, rel_path: str):
    """读安装的 manifest 副本；坏/缺 ⇒ None。"""
    if not rel_path:
        return None
    p = os.path.join(roots.user_data_dir, *str(rel_path).replace("\\", "/").split("/"))
    try:
        with open(p, "r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else None
    except Exception:  # noqa: BLE001
        return None


def new_backup_dir(roots: PackRoots, pack_id: str) -> str:
    stem = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{str(pack_id or 'pack')}"
    root = backups_root(roots)
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, stem)
    i = 1
    while os.path.exists(path):
        i += 1
        path = os.path.join(root, f"{stem}_{i}")
    return path


def prune_backups(roots: PackRoots, keep: int = _KEEP_BACKUPS) -> int:
    """只保留最近 N 个备份目录；返回清理个数。"""
    root = backups_root(roots)
    if not os.path.isdir(root):
        return 0
    try:
        dirs = [d for d in os.listdir(root)
                if os.path.isdir(os.path.join(root, d))]
        dirs.sort(reverse=True)          # 时间戳前缀 ⇒ 字典序即新旧
        removed = 0
        for name in dirs[max(1, int(keep)):]:
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)
            removed += 1
        return removed
    except Exception as e:  # noqa: BLE001
        logger.warning("清理离线数据包旧备份失败: %s", e)
        return 0
