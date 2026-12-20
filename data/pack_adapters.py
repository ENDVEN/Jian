# data/pack_adapters.py
"""离线数据包 · 存储适配器（DATA-PACK DP1）。

把“某种存储布局怎样枚举文件、读 parquet footer、算目标路径、取包内路径”收在一处。
新增数据类型时：复用已有适配器，或在这里补一个 storage 分支即可；打包/校验/导入主流程不变。
纯文件/IO 逻辑，零 Qt、零网络。
"""
from __future__ import annotations

import fnmatch
import io
import logging
import os
from dataclasses import dataclass

import pandas as pd
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)

__all__ = [
    "PackRoots", "AssetUnit", "asset_folder", "local_target_path", "pack_path_for",
    "is_ignored_name", "matches_extra", "iter_local_units", "list_data_files",
    "list_clearable_files",
    "inspect_parquet", "validate_contract", "validate_json_bytes",
    "local_asset_summary",
]


@dataclass(frozen=True)
class PackRoots:
    """数据包读写根目录（测试可注入临时目录，绝不碰真实用户库）。"""
    user_data_dir: str
    lake_root: str = ""

    def __post_init__(self):
        if not self.lake_root:
            object.__setattr__(self, "lake_root",
                               os.path.join(self.user_data_dir, "data_lake"))

    @classmethod
    def default(cls) -> "PackRoots":
        from config import settings
        return cls(user_data_dir=str(settings.USER_DATA_DIR))

    @classmethod
    def for_user(cls, user_data_dir: str) -> "PackRoots":
        return cls(user_data_dir=str(user_data_dir))


@dataclass(frozen=True)
class AssetUnit:
    path: str        # 资产内相对文件名（parquet/sidecar 的文件名，或 json 的 rel_path）
    abs_path: str    # 本机绝对路径
    kind: str        # data / sidecar


def _safe_rel(rel: str) -> str:
    text = str(rel or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    if not text or text.startswith("/") or text.endswith("/"):
        raise ValueError(f"不安全/空的相对路径: {rel!r}")
    parts = text.split("/")
    if any(p in ("", ".", "..") or ":" in p for p in parts):
        raise ValueError(f"不安全相对路径: {rel!r}")
    return text


def asset_folder(asset, roots: PackRoots) -> str:
    """资产在数据湖里所在目录（json_doc 用 user_data_dir；json_dir 用 user 下子目录）。"""
    if asset.source_root == "user":
        if asset.storage == "json_dir":
            return os.path.join(roots.user_data_dir,
                                *str(asset.rel_path).replace("\\", "/").split("/"))
        return roots.user_data_dir
    return os.path.join(roots.lake_root, *str(asset.rel_path).replace("\\", "/").split("/"))


def local_target_path(asset, rel_path: str, roots: PackRoots) -> str:
    """manifest 文件 → 本机目标绝对路径（只按登记表映射，绝不信任任意绝对路径）。"""
    if asset.source_root == "user":
        if asset.storage == "json_dir":
            safe = _safe_rel(rel_path)
            base = asset_folder(asset, roots)
            target = os.path.join(base, *safe.split("/"))
            base_abs = os.path.abspath(base)
            target_abs = os.path.abspath(target)
            if os.path.commonpath([base_abs, target_abs]) != base_abs:
                raise ValueError(f"目标路径越出资产目录: {rel_path!r}")
            return target_abs
        # json_doc：目标就是登记表的 rel_path；manifest 的 path 也必须是它
        return os.path.join(roots.user_data_dir,
                            *str(asset.rel_path).replace("\\", "/").split("/"))
    safe = _safe_rel(rel_path)
    base = asset_folder(asset, roots)
    target = os.path.join(base, *safe.split("/"))
    # 防路径穿越兜底：解析后必须仍在资产目录内
    base_abs = os.path.abspath(base)
    target_abs = os.path.abspath(target)
    if os.path.commonpath([base_abs, target_abs]) != base_abs:
        raise ValueError(f"目标路径越出资产目录: {rel_path!r}")
    return target_abs


def pack_path_for(asset, rel_path: str) -> str:
    """文件在 .jianpack zip 里的相对路径（POSIX 分隔符）。"""
    prefix = "aux" if asset.source_root == "user" else "lake"
    safe = _safe_rel(rel_path)
    if asset.source_root == "user":
        if asset.storage == "json_dir":
            base = str(asset.rel_path).replace("\\", "/").strip("/")
            return f"{prefix}/{base}/{safe}" if base else f"{prefix}/{safe}"
        # rel_path 必须等于登记表 rel_path（json_doc 单文件）
        expected = str(asset.rel_path).replace("\\", "/").strip("/")
        if safe != expected:
            raise ValueError(f"json 资产路径不等于登记表 rel_path: {safe!r} != {expected!r}")
        return f"{prefix}/{safe}"
    base = str(asset.rel_path).replace("\\", "/").strip("/")
    return f"{prefix}/{base}/{safe}" if base else f"{prefix}/{safe}"


def is_ignored_name(name: str) -> bool:
    """数据湖临时/隐藏文件一律不入包（如残留 `.xxx.tmp`）。"""
    n = str(name or "")
    return (not n) or n.startswith(".") or n.lower().endswith(".tmp")


def matches_extra(asset, name: str) -> bool:
    """文件名是否命中资产登记的随附文件通配（`AssetDef.extras`）。"""
    pats = tuple(getattr(asset, "extras", ()) or ())
    if not pats:
        return False
    text = str(name or "")
    return any(fnmatch.fnmatchcase(text, str(pat)) for pat in pats)


def iter_local_units(asset, roots: PackRoots) -> list[AssetUnit]:
    """扫描本机该资产已有文件（含成对 sidecar）；按文件名排序。"""
    if asset.storage == "json_dir":
        folder = asset_folder(asset, roots)
        if not os.path.isdir(folder):
            return []
        out: list[AssetUnit] = []
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return []
        for name in names:
            if is_ignored_name(name) or not name.lower().endswith(".json"):
                continue
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                out.append(AssetUnit(path=_safe_rel(name), abs_path=path, kind="data"))
        return out
    if asset.source_root == "user" or asset.storage == "json_doc":
        target = local_target_path(asset, asset.rel_path, roots)
        if os.path.isfile(target):
            return [AssetUnit(path=_safe_rel(asset.rel_path), abs_path=target, kind="data")]
        return []
    folder = asset_folder(asset, roots)
    if not os.path.isdir(folder):
        return []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    out: list[AssetUnit] = []
    for name in names:
        if is_ignored_name(name) or not name.lower().endswith(".parquet"):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        out.append(AssetUnit(path=name, abs_path=path, kind="data"))
        stem = name[:-len(".parquet")]
        for suffix in getattr(asset, "sidecars", ()) or ():
            sc_name = stem + suffix
            sc_path = os.path.join(folder, sc_name)
            if os.path.isfile(sc_path):
                out.append(AssetUnit(path=sc_name, abs_path=sc_path, kind="sidecar"))
    # 随附文件（不需要配对 parquet，如孤立主源状态 json/维护回执）；按普通数据文件入包
    extra_pats = tuple(getattr(asset, "extras", ()) or ())
    if extra_pats:
        seen = {u.path for u in out}
        for name in names:
            if name in seen or is_ignored_name(name) or not matches_extra(asset, name):
                continue
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                out.append(AssetUnit(path=name, abs_path=path, kind="data"))
                seen.add(name)
    return out


def list_data_files(asset, roots: PackRoots) -> list[AssetUnit]:
    return [u for u in iter_local_units(asset, roots) if u.kind == "data"]


def local_asset_summary(asset, roots: PackRoots) -> dict:
    """导出界面用：本机已有主文件数 / 含 sidecar 总文件数 / 总体积（不读 footer）。"""
    units = iter_local_units(asset, roots)
    total = 0
    for u in units:
        try:
            total += os.path.getsize(u.abs_path)
        except OSError:
            pass
    return {
        "data_files": sum(1 for u in units if u.kind == "data"),
        "file_count": len(units),
        "bytes": total,
    }


def list_clearable_files(asset, roots: PackRoots) -> list[AssetUnit]:
    """覆盖所选分区时要备份/清空的本地文件（目录下全部普通文件）。"""
    if asset.storage == "json_dir":
        folder = asset_folder(asset, roots)
        if not os.path.isdir(folder):
            return []
        out: list[AssetUnit] = []
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return []
        for name in names:
            p = os.path.join(folder, name)
            if not os.path.isfile(p):
                continue
            out.append(AssetUnit(path=_safe_rel(name), abs_path=p,
                                 kind="data" if name.lower().endswith(".json") else "other"))
        return out
    if asset.source_root == "user" or asset.storage == "json_doc":
        target = local_target_path(asset, asset.rel_path, roots)
        if os.path.isfile(target):
            return [AssetUnit(path=_safe_rel(asset.rel_path), abs_path=target, kind="data")]
        return []
    folder = asset_folder(asset, roots)
    if not os.path.isdir(folder):
        return []
    out: list[AssetUnit] = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    for name in names:
        p = os.path.join(folder, name)
        if not os.path.isfile(p):
            continue
        out.append(AssetUnit(path=name, abs_path=p,
                             kind="data" if name.lower().endswith(".parquet") else "other"))
    return out


def _fmt_day(value) -> str | None:
    if value is None:
        return None
    try:
        ts = pd.to_datetime(value, errors="coerce")
        if pd.isna(ts):
            return None
        return ts.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None


def inspect_parquet(source, date_col: str = "date") -> dict:
    """只读 parquet footer：行数 / 列名 / 日期范围；坏文件/空表由调用方处理。"""
    fileobj = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    try:
        pf = pq.ParquetFile(fileobj)
        meta = pf.metadata
        cols = list(pf.schema_arrow.names)
        rows = int(meta.num_rows)
        dmin = dmax = None
        if date_col and date_col in cols and meta.num_row_groups > 0:
            idx = cols.index(date_col)
            for rg in range(meta.num_row_groups):
                try:
                    st = meta.row_group(rg).column(idx).statistics
                except Exception:  # noqa: BLE001
                    st = None
                if st is None or not getattr(st, "has_min_max", False):
                    continue
                a, b = _fmt_day(st.min), _fmt_day(st.max)
                if a and (dmin is None or a < dmin):
                    dmin = a
                if b and (dmax is None or b > dmax):
                    dmax = b
        return {"rows": rows, "columns": cols, "date_min": dmin or "",
                "date_max": dmax or ""}
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"parquet 无法读取: {type(e).__name__}: {e}") from None


def validate_contract(asset, columns) -> list[str]:
    """按 lake_schema / contracts 校验必需列；未登记合约的资产只要求可读非空。"""
    have = set(columns or ())
    required: tuple = ()
    try:
        from data import contracts, lake_schema
        zone = str(getattr(asset, "zone", "") or "")
        dataset = str(getattr(asset, "dataset", "") or "")
        if zone and zone in lake_schema.SCHEMA:
            required = lake_schema.schema_for(zone).required
        elif dataset and dataset in contracts.DATASETS:
            required = contracts.spec_for(dataset).required
    except Exception as e:  # noqa: BLE001 —— 合约加载失败不该误伤打包
        logger.debug("读取列合约失败（按无合约处理）: %s", e)
    return [c for c in required if c not in have]


def validate_json_bytes(data: bytes) -> str:
    """返回错误文案；空串 = 合法 JSON。"""
    import json
    try:
        json.loads(bytes(data).decode("utf-8"))
        return ""
    except Exception as e:  # noqa: BLE001
        return f"JSON 无法解析: {type(e).__name__}: {e}"
