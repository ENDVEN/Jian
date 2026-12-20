# data/pack_build.py
"""离线数据包 · 构建（DATA-PACK DP1 拆件）。"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import zipfile
from datetime import datetime

from data import pack_adapters as ad
from data.pack_common import (
    PackCancelled, PackError, _ID_RE, _app_version, _now, _read_bytes,
    _sha256_bytes, _sidecar_base,
)
from data.pack_registry import (
    PACK_FORMAT, PACK_SCHEMA, PACK_SUFFIX, PackRegistryError, asset_for,
    resolve_asset_keys,
)

logger = logging.getLogger(__name__)

__all__ = ["build_pack", "asset_bytes_sum"]

def build_pack(out_path: str, *, asset_keys=None, roots: ad.PackRoots = None,
               pack_type: str = "full", pack_id: str = "jian-market",
               pack_version: str = None, symbols=None, limit_symbols: int = 0,
               source_notes: dict = None, generated_at: str = None,
               overwrite: bool = False, progress_cb=None,
               should_stop=None) -> dict:
    """构建 `.jianpack`（zip）。返回 manifest dict；可取消（临时文件清理，不破坏旧输出）。"""
    roots = roots or ad.PackRoots.default()

    def _stop_requested() -> bool:
        try:
            return bool(should_stop and should_stop())
        except Exception:  # noqa: BLE001
            return False

    def _progress(done: int, total: int, msg: str) -> None:
        if not progress_cb:
            return
        try:
            progress_cb(int(done), int(total), str(msg))
        except Exception:  # noqa: BLE001
            pass
    if pack_type not in ("full", "test"):
        raise PackError(f"pack_type 只能是 full / test: {pack_type!r}")
    pack_id = str(pack_id or "").strip()
    if not _ID_RE.match(pack_id):
        raise PackError("pack_id 只能由字母数字 . _ - 组成（≤64 字符）")
    version = str(pack_version or datetime.now().strftime("%Y%m%d")).strip()
    if not _ID_RE.match(version):
        raise PackError("pack_version 只能由字母数字 . _ - 组成（≤64 字符）")
    if not str(out_path).lower().endswith(PACK_SUFFIX):
        out_path = str(out_path) + PACK_SUFFIX
    out_path = os.path.abspath(str(out_path))
    if os.path.exists(out_path) and not overwrite:
        raise PackError(f"输出文件已存在（如需覆盖请加 --force）: {out_path}")
    try:
        keys = resolve_asset_keys(asset_keys)
    except PackRegistryError as e:
        raise PackError(str(e)) from None
    source_notes = dict(source_notes or {})
    sym_set = set()
    if isinstance(symbols, str):
        symbols = [s.strip() for s in symbols.replace("，", ",").split(",") if s.strip()]
    if symbols:
        sym_set = {str(s).strip() for s in symbols if str(s).strip()}
    limit_n = max(0, int(limit_symbols or 0))
    generated_at = str(generated_at or _now())
    app_version = _app_version()

    manifest_assets: dict = {}
    zip_items: list = []          # (pack_path, abs_path, sha256, bytes, compress)
    cutoff = ""
    total_files_all = 0
    for key in keys:
        if _stop_requested():
            raise PackCancelled("构建已取消")
        try:
            asset = asset_for(key)
        except PackRegistryError as e:
            raise PackError(str(e)) from None
        note = str(source_notes.get(key, asset.source_note) or "").strip()
        if not note:
            raise PackError(f"资产 {key} 缺少 source_note（打包必须填写来源说明）")
        units = ad.iter_local_units(asset, roots)
        data_units = [u for u in units if u.kind == "data"]
        if not data_units:
            logger.info("离线数据包：跳过空资产 %s（本地无文件）", key)
            continue
        if sym_set:
            def _match(u):
                stem = os.path.splitext(os.path.basename(u.path))[0]
                return stem in sym_set or stem.split("@")[0] in sym_set
            data_units = [u for u in data_units if _match(u)]
        if limit_n:
            data_units = data_units[:limit_n]
        if not data_units:
            logger.info("离线数据包：资产 %s 抽样后无文件，跳过", key)
            continue
        allowed_data = {u.path for u in data_units}
        selected = []
        for u in units:
            if u.kind == "data" and u.path in allowed_data:
                selected.append(u)
            elif u.kind == "sidecar":
                base = _sidecar_base(u.path, asset)
                if base and base in allowed_data:
                    selected.append(u)
        files_entries = []
        amin = amax = ""
        asset_bytes = 0
        skipped_bad = 0
        for u in selected:
            if _stop_requested():
                raise PackCancelled("构建已取消")
            try:
                data = _read_bytes(u.abs_path)
            except OSError as e:
                logger.warning("离线数据包：读取失败，跳过 %s/%s: %s", key, u.path, e)
                skipped_bad += 1
                continue
            entry = {
                "path": u.path, "pack_path": ad.pack_path_for(asset, u.path),
                "bytes": len(data), "sha256": _sha256_bytes(data),
                "kind": u.kind, "rows": 0, "date_min": "", "date_max": "",
            }
            if u.kind == "data":
                if (str(asset.storage).startswith("parquet")
                        and u.path.lower().endswith(".parquet")):
                    try:
                        info = ad.inspect_parquet(data, asset.date_col)
                    except ValueError as e:
                        logger.warning("离线数据包：坏 parquet 跳过 %s/%s: %s", key, u.path, e)
                        skipped_bad += 1
                        continue
                    missing = ad.validate_contract(asset, info["columns"])
                    if info["rows"] <= 0:
                        logger.warning("离线数据包：空表跳过 %s/%s", key, u.path)
                        skipped_bad += 1
                        continue
                    if missing:
                        logger.warning("离线数据包：缺必需列跳过 %s/%s: %s",
                                       key, u.path, ",".join(missing))
                        skipped_bad += 1
                        continue
                    entry.update(rows=int(info["rows"]),
                                 date_min=info["date_min"], date_max=info["date_max"])
                    if info["date_min"] and (not amin or info["date_min"] < amin):
                        amin = info["date_min"]
                    if info["date_max"] and (not amax or info["date_max"] > amax):
                        amax = info["date_max"]
                else:
                    err = ad.validate_json_bytes(data)
                    if err:
                        raise PackError(f"资产 {key} 文件 {u.path} {err}")
            elif u.path.lower().endswith(".json"):
                err = ad.validate_json_bytes(data)
                if err:
                    raise PackError(f"资产 {key} sidecar {u.path} {err}")
            files_entries.append(entry)
            asset_bytes += len(data)
        if not files_entries:
            logger.info("离线数据包：资产 %s 无有效文件（跳过 %d 个坏文件）", key, skipped_bad)
            continue
        if skipped_bad:
            logger.warning("离线数据包：资产 %s 跳过 %d 个坏/空文件", key, skipped_bad)
        # sidecar 孤儿检查：若某个 sidecar 的主表被跳过，就一并剔除 sidecar
        valid_paths = {e["path"] for e in files_entries}
        cleaned = []
        for e in files_entries:
            if e["kind"] == "sidecar":
                base = _sidecar_base(e["path"], asset)
                if not base or base not in valid_paths:
                    continue
            cleaned.append(e)
        files_entries = cleaned
        asset_bytes = sum(int(e["bytes"]) for e in files_entries)
        if not files_entries:
            continue
        manifest_assets[key] = {
            "display_name": asset.display_name,
            "category": asset.category,
            "storage": asset.storage,
            "rel_path": asset.rel_path,
            "schema_version": int(asset.schema_version),
            "publishable": asset.publishable,
            "sources": list(asset.sources),
            "source_note": note,
            "license_note": str(asset.license_note or ""),
            "file_count": len(files_entries),
            "bytes": asset_bytes,
            "date_range": [amin, amax],
            "files": files_entries,
        }
        if amax and (not cutoff or amax > cutoff):
            cutoff = amax
        total_files_all += len(files_entries)
        for e in files_entries:
            # 找本机绝对路径（从 selected 映射）
            src = next(u.abs_path for u in selected if u.path == e["path"])
            compress = (zipfile.ZIP_STORED if e["path"].lower().endswith(".parquet")
                        else zipfile.ZIP_DEFLATED)
            zip_items.append((e["pack_path"], src, e["sha256"], int(e["bytes"]), compress))
        _progress(0, 0, f"已扫描 {asset.display_name}（{len(files_entries)} 个文件）")
    if not manifest_assets:
        raise PackError("没有可打包的数据（所选资产在本地均为空或文件均不可用）")

    manifest = {
        "format": PACK_FORMAT,
        "pack_schema": PACK_SCHEMA,
        "pack_id": pack_id,
        "pack_version": version,
        "pack_type": pack_type,
        "generated_at": generated_at,
        "data_cutoff": cutoff,
        "app_version": app_version,
        "min_app_version": app_version,
        "private_data": False,
        "base_pack_id": None,
        "parts": [],
        "notes": f"Jian 离线数据包（{pack_type}）；由离线数据包导出工具生成",
        "assets": manifest_assets,
    }
    sources_md = _render_sources_md(manifest)
    license_txt = _render_license_txt()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".pack_build_", suffix=".tmp",
                                    dir=os.path.dirname(out_path) or ".")
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_path, "w", allowZip64=True) as zf:
            zf.writestr("manifest.json",
                        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
                        compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("SOURCES.md", sources_md, compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("LICENSE.txt", license_txt, compress_type=zipfile.ZIP_DEFLATED)
            ordered = sorted(zip_items, key=lambda x: x[0])
            total_zip = max(1, len(ordered))
            for i, (pack_path, src, sha, size, compress) in enumerate(ordered):
                if _stop_requested():
                    raise PackCancelled("构建已取消")
                data = _read_bytes(src)
                if len(data) != size or _sha256_bytes(data) != sha:
                    raise PackError(f"构建期间源文件发生变化（请重试）: {src}")
                zf.writestr(pack_path, data, compress_type=compress)
                if i == 0 or i % 20 == 0 or i + 1 == total_zip:
                    _progress(i + 1, total_zip, f"写入包内文件 {i + 1}/{total_zip}")
        if _stop_requested():
            raise PackCancelled("构建已取消")
        os.replace(tmp_path, out_path)
        _progress(len(zip_items), max(1, len(zip_items)), "构建完成")
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise
    logger.info("离线数据包已生成: %s（%d 资产 / %d 文件 / %.1f MB）",
                out_path, len(manifest_assets), total_files_all,
                (asset_bytes_sum(manifest_assets) / (1024 * 1024)))
    return manifest

def asset_bytes_sum(assets: dict) -> int:
    return sum(int((a or {}).get("bytes", 0) or 0) for a in (assets or {}).values())

def _render_sources_md(manifest: dict) -> str:
    lines = ["# 数据来源与口径说明", "",
             f"- 数据包：`{manifest.get('pack_id')}` · 版本 `{manifest.get('pack_version')}`",
             f"- 生成时间：{manifest.get('generated_at')}",
             f"- 数据截至：{manifest.get('data_cutoff') or '—'}", ""]
    for key, a in sorted((manifest.get("assets") or {}).items()):
        dr = a.get("date_range") or ["", ""]
        lines += [f"## {a.get('display_name') or key}（`{key}`）", "",
                  f"- 来源：{' / '.join(a.get('sources') or []) or '见备注'}",
                  f"- 来源与口径：{a.get('source_note') or ''}",
                  f"- 许可/免责：{a.get('license_note') or '—'}",
                  f"- 文件数：{a.get('file_count')} · 体积：{a.get('bytes')} 字节 · "
                  f"日期范围：{dr[0] or '—'} ~ {dr[1] or '—'}", ""]
    return "\n".join(lines).rstrip() + "\n"

def _render_license_txt() -> str:
    return (
        "Jian 离线数据包\n"
        "================\n\n"
        "本数据包与 Jian 软件本体的许可证（GPLv3）相互独立。\n"
        "数据包内数据由公开渠道整理，按各数据源条款与许可说明使用；\n"
        "本软件/数据包维护者不对数据的准确性、完整性或适用性作任何担保。\n"
        "具体来源与口径见 SOURCES.md 与 manifest.json。\n"
    )
