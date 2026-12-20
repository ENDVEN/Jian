# data/pack_verify.py
"""离线数据包 · 校验（DATA-PACK DP1 拆件）。"""
from __future__ import annotations

import hashlib
import os
import zipfile

from data import pack_adapters as ad
from data.pack_common import (
    _ASSET_KEYS, _FILE_KEYS, _ID_RE, _MAX_MANIFEST_BYTES, _MAX_UNCOMPRESSED,
    _MAX_ZIP_MEMBERS, _SHA_RE, _TOP_KEYS, PackError, VerifyReport,
    _app_version, _json_loads_strict, _pair_ok, _safe_manifest_rel,
    _safe_pack_path, _sidecar_base, _version_key,
)
from data.pack_registry import (
    PACK_FORMAT, PACK_SCHEMA, PackRegistryError, asset_for,
)

__all__ = ["verify_pack"]

def verify_pack(pack_path: str, *, app_version: str = None) -> VerifyReport:
    """校验数据包：结构 / manifest / 哈希 / 列合约 / 白名单 / 未篡改。"""
    report = VerifyReport()
    path = str(pack_path or "")
    if not os.path.isfile(path):
        report.errors.append(f"文件不存在: {path}")
        return report
    if not zipfile.is_zipfile(path):
        report.errors.append("不是合法的 .jianpack（zip）文件")
        return report
    app_v = str(app_version if app_version is not None else _app_version())
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _verify_zip(zf, report, app_v)
    except zipfile.BadZipFile as e:
        report.errors.append(f"压缩包损坏: {e}")
    except Exception as e:  # noqa: BLE001
        report.errors.append(f"校验异常: {type(e).__name__}: {e}")
    report.ok = not report.errors
    return report

def _verify_manifest_shape(manifest: dict, app_v: str, report: VerifyReport) -> dict:
    """校验 manifest 顶层与资产字段；返回 assets 元信息（用于后续文件校验）。"""
    if not isinstance(manifest, dict):
        report.errors.append("manifest 顶层不是对象")
        return {}
    unknown = set(manifest) - _TOP_KEYS
    if unknown:
        report.errors.append(f"manifest 含未知字段: {sorted(unknown)}")
    if manifest.get("format") != PACK_FORMAT:
        report.errors.append("不是 Jian 离线数据包（format 不匹配）")
    if manifest.get("pack_schema") != PACK_SCHEMA:
        report.errors.append(f"pack_schema 不受支持: {manifest.get('pack_schema')!r}")
    pack_id = str(manifest.get("pack_id") or "")
    if not _ID_RE.match(pack_id):
        report.errors.append(f"pack_id 非法: {pack_id!r}")
    if not str(manifest.get("pack_version") or "").strip():
        report.errors.append("缺少 pack_version")
    if manifest.get("pack_type") not in ("full", "test"):
        report.errors.append("pack_type 只能是 full / test")
    if manifest.get("private_data") is not False:
        report.errors.append("私有数据边界声明非法（private_data 必须为 false）")
    min_v = str(manifest.get("min_app_version") or "")
    if not min_v:
        report.errors.append("缺少 min_app_version")
    elif _version_key(min_v) > _version_key(app_v):
        report.errors.append(f"数据包需要更高版本的软件（需要 ≥ {min_v}，当前 {app_v}）")
    if manifest.get("parts") not in (None, []):
        report.errors.append("当前版本暂不支持分卷数据包（parts 非空）")
    if manifest.get("base_pack_id") not in (None, ""):
        report.errors.append("当前版本暂不支持增量数据包（base_pack_id 非空）")
    assets = manifest.get("assets")
    if not isinstance(assets, dict) or not assets:
        report.errors.append("manifest.assets 为空或不是对象")
        return {}
    meta: dict = {}
    seen_pack_paths: set = set()
    for key, ma in assets.items():
        if not isinstance(ma, dict):
            report.errors.append(f"资产 {key} manifest 不是对象")
            continue
        unknown_a = set(ma) - _ASSET_KEYS
        if unknown_a:
            report.errors.append(f"资产 {key} 含未知字段: {sorted(unknown_a)}")
        try:
            reg = asset_for(key)
        except PackRegistryError:
            report.warnings.append(f"包含当前版本不支持的数据类型: {key}（导入时将跳过）")
            meta[key] = {"compatible": False, "reg": None,
                         "reason": "当前版本不支持的数据类型"}
            # 未知资产仍做基本结构校验（不因新类型阻断旧软件校验其余部分）
            _verify_unknown_asset_shape(key, ma, report, seen_pack_paths)
            continue
        compatible = True
        reason = ""
        if ma.get("storage") != reg.storage or ma.get("rel_path") != reg.rel_path:
            report.errors.append(f"资产 {key} 的存储定义与登记表不一致")
            compatible = False
            reason = "manifest 与软件登记表不一致"
        if ma.get("category") != reg.category or ma.get("publishable") != reg.publishable:
            report.errors.append(f"资产 {key} 的发布/分类标记与登记表不一致")
            compatible = False
            reason = "发布策略不一致"
        if reg.publishable == "forbidden":
            report.errors.append(f"资产 {key} 禁止发布")
            compatible = False
            reason = "禁止发布"
        sv = ma.get("schema_version")
        if not isinstance(sv, int) or sv < 1:
            report.errors.append(f"资产 {key} schema_version 非法")
        elif sv > int(reg.schema_version):
            compatible = False
            reason = f"数据资产版本较新（包 {sv} > 软件支持 {reg.schema_version}）"
            report.warnings.append(f"资产 {key} 版本较新，导入时将跳过（{reason}）")
        note = str(ma.get("source_note") or "").strip()
        if not note:
            report.errors.append(f"资产 {key} 缺少 source_note（来源说明）")
        srcs = ma.get("sources")
        if not isinstance(srcs, list) or not srcs or not all(isinstance(s, str) for s in srcs):
            report.errors.append(f"资产 {key} sources 非法")
        files = ma.get("files")
        if not isinstance(files, list) or not files:
            report.errors.append(f"资产 {key} files 为空或不是数组")
            continue
        if not isinstance(ma.get("file_count"), int) or ma.get("file_count") != len(files):
            report.errors.append(f"资产 {key} file_count 与文件数不一致")
        if not isinstance(ma.get("bytes"), int) or ma.get("bytes") < 0:
            report.errors.append(f"资产 {key} bytes 非法")
        if not isinstance(ma.get("date_range"), list) or len(ma.get("date_range") or []) != 2:
            report.errors.append(f"资产 {key} date_range 非法")
        entries = []
        declared_paths = {str(x.get("path") or "") for x in files if isinstance(x, dict)}
        for i, f in enumerate(files):
            if not isinstance(f, dict):
                report.errors.append(f"资产 {key} files[{i}] 不是对象")
                continue
            unknown_f = set(f) - _FILE_KEYS
            if unknown_f:
                report.errors.append(f"资产 {key} files[{i}] 含未知字段: {sorted(unknown_f)}")
            try:
                rel = _safe_manifest_rel(f.get("path"))
                pack_path = _safe_pack_path(f.get("pack_path"))
                expected = ad.pack_path_for(reg, rel)
                if pack_path != expected:
                    raise ValueError(f"包内路径与登记表不一致（应为 {expected}）")
            except ValueError as e:
                report.errors.append(f"资产 {key} 文件路径非法: {e}")
                continue
            if pack_path in seen_pack_paths:
                report.errors.append(f"包内文件路径重复: {pack_path}")
            seen_pack_paths.add(pack_path)
            kind = str(f.get("kind") or "")
            # 校验 data / sidecar 与实际规则一致
            if reg.storage == "json_doc":
                if rel != reg.rel_path or kind != "data":
                    report.errors.append(f"资产 {key} json 文件定义非法: {rel}")
            elif reg.storage == "json_dir":
                if kind != "data" or not rel.lower().endswith(".json"):
                    report.errors.append(f"资产 {key} json 文件定义非法: {rel}")
            elif rel.lower().endswith(".parquet"):
                if kind != "data":
                    report.errors.append(f"资产 {key} parquet 文件 kind 非法: {rel}")
            elif _sidecar_base(rel, reg) and _sidecar_base(rel, reg) in declared_paths:
                if kind != "sidecar":
                    report.errors.append(f"资产 {key} sidecar 文件 kind 非法: {rel}")
            elif ad.matches_extra(reg, rel):
                if kind != "data":
                    report.errors.append(f"资产 {key} 随附文件 kind 非法: {rel}")
            elif _sidecar_base(rel, reg):
                if kind != "sidecar":
                    report.errors.append(f"资产 {key} sidecar 文件 kind 非法: {rel}")
            else:
                report.errors.append(f"资产 {key} 含登记表不支持的扩展文件: {rel}")
            if not isinstance(f.get("bytes"), int) or f.get("bytes") < 0:
                report.errors.append(f"资产 {key} {rel} bytes 非法")
            if not _SHA_RE.match(str(f.get("sha256") or "")):
                report.errors.append(f"资产 {key} {rel} sha256 非法")
            entries.append(f)
        meta[key] = {"compatible": compatible, "reg": reg, "reason": reason,
                     "entries": entries, "declared": ma,
                     "pair_ok": _check_pair_ok(reg, files, report, key)}
    return meta

def _verify_unknown_asset_shape(key, ma, report, seen_pack_paths) -> None:
    files = ma.get("files")
    if not isinstance(files, list) or not files:
        report.errors.append(f"未知资产 {key} 缺少文件清单")
        return
    for f in files:
        if not isinstance(f, dict):
            report.errors.append(f"未知资产 {key} 文件条目非法")
            continue
        try:
            _safe_manifest_rel(f.get("path"))
            pp = _safe_pack_path(f.get("pack_path"))
        except ValueError as e:
            report.errors.append(f"未知资产 {key} 路径非法: {e}")
            continue
        if pp in seen_pack_paths:
            report.errors.append(f"包内文件路径重复: {pp}")
        seen_pack_paths.add(pp)
        if not _SHA_RE.match(str(f.get("sha256") or "")):
            report.errors.append(f"未知资产 {key} sha256 非法")

def _check_pair_ok(reg, files, report, key) -> bool:
    problems = _pair_ok(reg, files)
    for p in problems:
        report.errors.append(f"资产 {key} {p}")
    return not problems

def _verify_zip(zf: zipfile.ZipFile, report: VerifyReport, app_v: str) -> None:
    infos = zf.infolist()
    names = [i.filename for i in infos]
    if len(names) != len(set(names)):
        report.errors.append("zip 内含重复文件名")
        return
    if len(infos) > _MAX_ZIP_MEMBERS:
        report.errors.append("zip 文件数超过安全上限")
        return
    total_size = sum(int(i.file_size or 0) for i in infos)
    if total_size > _MAX_UNCOMPRESSED:
        report.errors.append("zip 解压体积超过安全上限")
        return
    for n in names:
        if "\\" in n or n.startswith("/") or ".." in n.split("/") or ":" in n:
            report.errors.append(f"zip 含不安全路径: {n!r}")
            return
    if "manifest.json" not in names:
        report.errors.append("缺少 manifest.json")
        return
    mi = zf.getinfo("manifest.json")
    if mi.file_size > _MAX_MANIFEST_BYTES:
        report.errors.append("manifest.json 超过大小上限")
        return
    try:
        raw = zf.read("manifest.json")
        manifest = _json_loads_strict(raw)
    except Exception as e:  # noqa: BLE001
        report.errors.append(f"manifest.json 无法解析: {e}")
        return
    report.manifest = manifest if isinstance(manifest, dict) else {}
    meta = _verify_manifest_shape(report.manifest, app_v, report)
    if not isinstance(report.manifest, dict):
        return
    if not report.manifest.get("assets"):
        return
    expected_names = {"manifest.json", "SOURCES.md", "LICENSE.txt"}
    all_entries = []
    for key, m in meta.items():
        for f in (m.get("entries") or m.get("manifest_files") or []):
            if isinstance(f, dict) and f.get("pack_path"):
                expected_names.add(f["pack_path"])
                all_entries.append((key, m, f))
        if m.get("reg") is None:
            # 未知资产：从 declared manifest 取 files 用于哈希校验
            for f in (m.get("declared") or {}).get("files") or []:
                if isinstance(f, dict) and f.get("pack_path"):
                    all_entries.append((key, m, f))
    extra = set(names) - expected_names
    if extra:
        report.errors.append(f"包内含未登记文件: {sorted(extra)[:5]}")
    missing = expected_names - set(names)
    if missing:
        report.errors.append(f"包内缺少清单声明的文件: {sorted(missing)[:5]}")

    # 校验逐文件哈希 + parquet 接口
    checked_hash = 0
    # 去重（known meta entries 可能被重复收集）
    seen = set()
    for key, m, f in all_entries:
        pp = f.get("pack_path")
        if pp in seen or pp not in names or pp not in expected_names:
            continue
        seen.add(pp)
        info = zf.getinfo(pp)
        decl_bytes = f.get("bytes")
        if not isinstance(decl_bytes, int) or info.file_size != decl_bytes:
            report.errors.append(f"文件大小与清单不符: {pp}")
        h = hashlib.sha256()
        size = 0
        chunks = []
        need_bytes = True   # 需要解析 parquet/json 的文件才留在内存
        if not str(pp).lower().endswith((".parquet", ".json")):
            need_bytes = False
        try:
            with zf.open(info, "r") as fp:
                while True:
                    chunk = fp.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > _MAX_UNCOMPRESSED:
                        raise ValueError("解压体积超限")
                    h.update(chunk)
                    if need_bytes:
                        chunks.append(chunk)
                    if isinstance(decl_bytes, int) and size > decl_bytes + 1:
                        raise ValueError("实际内容大于清单声明")
        except Exception as e:  # noqa: BLE001
            report.errors.append(f"读取文件失败 {pp}: {e}")
            continue
        digest = h.hexdigest()
        if digest != str(f.get("sha256") or "").lower():
            report.errors.append(f"文件哈希不匹配（可能被篡改）: {pp}")
        checked_hash += 1
        reg = m.get("reg")
        compatible = bool(m.get("compatible"))
        if reg is None:
            continue
        data = b"".join(chunks) if need_bytes else b""
        if str(reg.storage).startswith("parquet") and str(pp).lower().endswith(".parquet"):
            try:
                pi = ad.inspect_parquet(data, reg.date_col)
            except ValueError as e:
                report.errors.append(f"资产 {key} 文件损坏 {f.get('path')}: {e}")
                continue
            if pi["rows"] <= 0:
                report.errors.append(f"资产 {key} 文件为空表 {f.get('path')}")
            if isinstance(f.get("rows"), int) and f.get("rows") != pi["rows"]:
                report.errors.append(f"资产 {key} {f.get('path')} rows 与清单不符")
            for field_name in ("date_min", "date_max"):
                want = str(f.get(field_name) or "")
                got = str(pi.get(field_name) or "")
                if want and want != got:
                    report.errors.append(f"资产 {key} {f.get('path')} {field_name} 与清单不符")
            if compatible:
                sv = f.get("schema_version")
                reg_sv = int(getattr(reg, "schema_version", 1) or 1)
                declared_sv = (m.get("declared") or {}).get("schema_version", 1)
                if not isinstance(declared_sv, int) or declared_sv <= reg_sv:
                    missing_cols = ad.validate_contract(reg, pi["columns"])
                    if missing_cols:
                        report.errors.append(
                            f"资产 {key} {f.get('path')} 缺必需列: {','.join(missing_cols)}")
        elif str(pp).lower().endswith(".json"):
            err = ad.validate_json_bytes(data)
            if err:
                report.errors.append(f"资产 {key} JSON 损坏 {f.get('path')}: {err}")

    # 资产元信息汇总 + 日期范围/文件数/字节对账
    for key, m in meta.items():
        decl = m.get("declared") or {}
        compatible = bool(m.get("compatible"))
        if m.get("reg") is not None:
            reported_files = decl.get("file_count")
            total_declared = 0
            dmin = dmax = ""
            for f in decl.get("files") or []:
                if not isinstance(f, dict):
                    continue
                total_declared += int(f.get("bytes") or 0)
                if f.get("kind") == "data":
                    a, b = str(f.get("date_min") or ""), str(f.get("date_max") or "")
                    if a and (not dmin or a < dmin):
                        dmin = a
                    if b and (not dmax or b > dmax):
                        dmax = b
            if decl.get("bytes") != total_declared:
                report.errors.append(f"资产 {key} bytes 与文件清单之和不符")
            if isinstance(reported_files, int) and reported_files != len(decl.get("files") or []):
                report.errors.append(f"资产 {key} file_count 与文件数不符")
            dr = decl.get("date_range") or ["", ""]
            if dr != [dmin, dmax]:
                report.errors.append(f"资产 {key} date_range 与文件清单不符")
            report.assets[key] = {
                "compatible": compatible,
                "reason": str(m.get("reason") or ""),
                "file_count": len(decl.get("files") or []),
                "bytes": total_declared,
                "date_range": [dmin, dmax],
                "display_name": str(decl.get("display_name") or key),
            }
        else:
            report.assets[key] = {
                "compatible": False,
                "reason": str(m.get("reason") or "当前版本不支持的数据类型"),
                "file_count": 0, "bytes": 0, "date_range": ["", ""],
                "display_name": str(decl.get("display_name") or key),
            }
    if not report.errors:
        report.warnings = list(dict.fromkeys(report.warnings))
