# data/pack_common.py
"""离线数据包 · 公共类型与小工具（DATA-PACK DP1 拆件）。"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger(__name__)

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_MAX_MANIFEST_BYTES = 8 * 1024 * 1024
_MAX_ZIP_MEMBERS = 200000
_MAX_UNCOMPRESSED = 20 * 1024 * 1024 * 1024
_DISK_MARGIN = 16 * 1024 * 1024
_TOP_KEYS = {
    "format", "pack_schema", "pack_id", "pack_version", "pack_type",
    "generated_at", "data_cutoff", "app_version", "min_app_version",
    "private_data", "base_pack_id", "parts", "notes", "assets",
}
_ASSET_KEYS = {
    "display_name", "category", "storage", "rel_path", "schema_version",
    "publishable", "sources", "source_note", "license_note", "file_count",
    "bytes", "date_range", "files",
}
_FILE_KEYS = {"path", "pack_path", "bytes", "sha256", "kind", "rows",
              "date_min", "date_max"}


class PackError(RuntimeError):
    """数据包构建/校验/导入失败（文案面向用户可读）。"""


class PackCancelled(PackError):
    """导入被用户取消（已回滚已写入文件）。"""


@dataclass
class VerifyReport:
    ok: bool = False
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    manifest: dict = field(default_factory=dict)
    assets: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "errors": list(self.errors),
                "warnings": list(self.warnings), "manifest": self.manifest,
                "assets": self.assets}


@dataclass
class PlanItem:
    asset_key: str
    path: str
    pack_path: str
    target_path: str
    status: str           # new / update / same / keep_local
    bytes: int = 0
    sha256: str = ""
    kind: str = "data"
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "asset_key": self.asset_key, "path": self.path,
            "pack_path": self.pack_path, "target_path": self.target_path,
            "status": self.status, "bytes": self.bytes,
            "sha256": self.sha256, "kind": self.kind, "reason": self.reason,
        }


@dataclass
class ImportPlan:
    pack_id: str = ""
    pack_version: str = ""
    pack_type: str = ""
    generated_at: str = ""
    data_cutoff: str = ""
    mode: str = "merge"
    items: list = field(default_factory=list)
    assets: dict = field(default_factory=dict)
    skipped_assets: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def counts(self) -> dict:
        out = {"new": 0, "update": 0, "same": 0, "keep_local": 0}
        for it in self.items:
            if it.status in out:
                out[it.status] += 1
        out["write"] = out["new"] + out["update"]
        return out

    def to_dict(self) -> dict:
        return {
            "pack_id": self.pack_id, "pack_version": self.pack_version,
            "pack_type": self.pack_type, "generated_at": self.generated_at,
            "data_cutoff": self.data_cutoff, "mode": self.mode,
            "counts": self.counts(), "assets": self.assets,
            "skipped_assets": self.skipped_assets, "warnings": self.warnings,
            "items": [x.to_dict() for x in self.items],
        }


# ==========================================
# 基础工具
# ==========================================
def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _version_key(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _app_version() -> str:
    try:
        from config import settings
        return str(settings.APP_VERSION)
    except Exception:  # noqa: BLE001
        return "0"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(bytes(data)).hexdigest()


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _sidecar_base(path: str, asset) -> str:
    for suffix in getattr(asset, "sidecars", ()) or ():
        if str(path).endswith(suffix):
            return str(path)[:-len(suffix)] + ".parquet"
    return ""


def _safe_manifest_rel(path) -> str:
    text = str(path or "")
    if not text or "\\" in text or text.startswith("/") or text.endswith("/"):
        raise ValueError(f"非法文件路径: {path!r}")
    parts = text.split("/")
    if any(p in ("", ".", "..") or ":" in p for p in parts):
        raise ValueError(f"非法文件路径: {path!r}")
    return text


def _safe_pack_path(path) -> str:
    text = str(path or "")
    _safe_manifest_rel(text)
    if not (text.startswith("lake/") or text.startswith("aux/")):
        raise ValueError(f"包内路径必须位于 lake/ 或 aux/ 下: {path!r}")
    return text


def _json_loads_strict(data: bytes):
    def no_dup(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"JSON 重复 key: {k}")
            out[k] = v
        return out

    def reject_const(x):
        raise ValueError(f"非法 JSON 常量: {x}")

    return json.loads(bytes(data).decode("utf-8"),
                      object_pairs_hook=no_dup, parse_constant=reject_const)


def _top_allowed(asset) -> tuple:
    return tuple(getattr(asset, "sidecars", ()) or ())


def _pair_ok(asset, files: list) -> list:
    """检查 sidecar 是否有对应主文件；返回问题列表。"""
    problems = []
    paths = {f.get("path") for f in files if isinstance(f, dict)}
    for f in files:
        if not isinstance(f, dict) or f.get("kind") != "sidecar":
            continue
        base = _sidecar_base(f.get("path"), asset)
        if not base or base not in paths:
            problems.append(f"sidecar 缺少配对的 parquet: {f.get('path')}")
    return problems


# ==========================================
