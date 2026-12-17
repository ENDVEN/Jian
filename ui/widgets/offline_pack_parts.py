# ui/widgets/offline_pack_parts.py
"""离线数据包弹窗的纯展示件（DATA-PACK DP2）—— 不碰文件/线程，方便单测与复用。"""
from __future__ import annotations

__all__ = ["fmt_bytes", "installed_text", "pack_info_text", "asset_item_text",
           "plan_summary_data", "plan_summary_text", "import_receipt_text",
           "verify_installed_text", "selected_asset_keys",
           "export_asset_text", "export_asset_tooltip",
           "export_summary_text", "export_receipt_text"]


def selected_asset_keys(asset_list) -> list:
    """从 QListWidget 读取已勾选的资产 key（供弹窗预览/导入共用）。"""
    from PyQt6.QtCore import Qt
    out = []
    for i in range(asset_list.count()):
        item = asset_list.item(i)
        if not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            continue
        if item.checkState() == Qt.CheckState.Checked:
            key = item.data(Qt.ItemDataRole.UserRole)
            if key:
                out.append(str(key))
    return out


def fmt_bytes(num) -> str:
    try:
        value = float(num)
    except (TypeError, ValueError):
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"


def installed_text(st: dict) -> str:
    """已安装状态卡片文案。"""
    packs = (st or {}).get("packs") or {}
    latest = (st or {}).get("latest")
    if not packs or not latest:
        return ("尚未安装离线数据包。\n"
                "可在项目 GitHub Releases 页面下载 `.jianpack` 后，点下方「选择离线数据包…」导入。")
    dr = latest.get("date_range")
    if dr is None:
        dates = []
        for a in (latest.get("assets") or {}).values():
            r = a.get("date_range") or ["", ""]
            if r[0]:
                dates.append(r[0])
            if r[1]:
                dates.append(r[1])
        dr = [min(dates), max(dates)] if dates else ["", ""]
    total_files = sum(int((a or {}).get("file_count") or 0)
                      for a in (latest.get("assets") or {}).values())
    total_bytes = sum(int((a or {}).get("bytes") or 0)
                      for a in (latest.get("assets") or {}).values())
    extra = " · 覆盖所选分区" if latest.get("mode") == "overwrite" else ""
    return (
        f"已安装：{latest.get('pack_id')} · 版本 {latest.get('pack_version')}"
        f"（{latest.get('pack_type')}）\n"
        f"数据截至 {latest.get('data_cutoff') or '—'} · "
        f"导入于 {latest.get('installed_at') or '—'}{extra}\n"
        f"共 {len(latest.get('assets') or {})} 个资产 · {total_files} 个文件 · "
        f"{fmt_bytes(total_bytes)} · 日期 {dr[0] or '—'} ~ {dr[1] or '—'}")


def pack_info_text(manifest: dict, warnings=None) -> str:
    m = manifest or {}
    txt = (f"数据包：{m.get('pack_id')} · 版本 {m.get('pack_version')} "
           f"（{m.get('pack_type')}）· 数据截至 {m.get('data_cutoff') or '—'} · "
           f"生成于 {m.get('generated_at')}")
    if warnings:
        txt += "\n⚠ " + "；".join(str(w) for w in warnings)
    return txt


def asset_item_text(key: str, a: dict) -> str:
    c = (a or {}).get("counts") or {}
    dr = (a or {}).get("date_range") or ["", ""]
    return (f"{key} · {(a or {}).get('display_name') or key}  "
            f"[新增 {c.get('new', 0)} · 更新 {c.get('update', 0)} · "
            f"跳过 {c.get('same', 0)} · 保留本地 {c.get('keep_local', 0)}]\n"
            f"    {(a or {}).get('file_count', 0)} 个文件 / "
            f"{fmt_bytes((a or {}).get('bytes', 0))} / "
            f"{dr[0] or '—'} ~ {dr[1] or '—'}")


def plan_summary_data(plan: dict, keys, overwrite: bool) -> dict:
    key_set = set(keys or [])
    counts = {"new": 0, "update": 0, "same": 0, "keep_local": 0}
    write_bytes = 0
    for it in (plan or {}).get("items") or []:
        if it.get("asset_key") not in key_set:
            continue
        st = it.get("status")
        if st in counts:
            counts[st] += 1
        if st in ("new", "update"):
            write_bytes += int(it.get("bytes") or 0)
    removed = 0
    if overwrite:
        for k in key_set:
            a = ((plan or {}).get("assets") or {}).get(k) or {}
            removed += len(a.get("removed_extra") or [])
    return {"counts": counts, "write_bytes": write_bytes, "removed": removed,
            "selected": len(key_set)}


def plan_summary_text(plan: dict, keys, overwrite: bool) -> str:
    d = plan_summary_data(plan, keys, overwrite)
    c = d["counts"]
    txt = (f"导入预览（{'覆盖所选分区' if overwrite else '默认合并'}）："
           f"新增 {c['new']} · 更新 {c['update']} · 跳过相同 {c['same']} · "
           f"保留本地 {c['keep_local']} · 将写入 {fmt_bytes(d['write_bytes'])}")
    if overwrite:
        txt += (f"\n覆盖模式：先备份所选分区现有文件，再清空替换；"
                f"包外文件将移除 {d['removed']} 个（备份可恢复）。")
    if not d["selected"]:
        txt += "\n请至少勾选一个资产。"
    return txt


def import_receipt_text(rep: dict) -> str:
    r = rep or {}
    backup = f" · 备份 {r.get('backup_dir')}" if r.get("backup_dir") else ""
    warn = (f" · ⚠ {'；'.join(r.get('warnings') or [])}"
            if r.get("warnings") else "")
    return (f"导入完成：新增 {r.get('new_files', 0)} · 更新 {r.get('updated_files', 0)} · "
            f"跳过相同 {r.get('skipped_same', 0)} · 保留本地 {r.get('kept_local', 0)} · "
            f"移除 {r.get('removed_files', 0)} · 写入 {fmt_bytes(r.get('bytes_written', 0))} · "
            f"用时 {r.get('elapsed', 0)}s{backup}{warn}")


def verify_installed_text(rep: dict) -> tuple:
    """返回 (文案, 是否全部通过)。"""
    packs = (rep or {}).get("packs") or {}
    if not packs:
        return "尚未安装离线数据包，无需校验。", True
    ok_all = bool((rep or {}).get("ok"))
    parts = []
    for pid, info in packs.items():
        if info.get("ok"):
            parts.append(f"{pid}：校验通过（{info.get('checked', 0)} 个文件）")
        elif info.get("error"):
            parts.append(f"{pid}：{info.get('error')}")
        else:
            parts.append(f"{pid}：缺失 {len(info.get('missing') or [])} 个 · "
                         f"被改动 {len(info.get('changed') or [])} 个")
    return "；".join(parts), ok_all


def export_asset_text(key: str, asset, stats: dict) -> str:
    st = stats or {}
    files = int(st.get("data_files") or 0)
    if files <= 0:
        detail = "本地无数据（跳过）"
    else:
        detail = f"{files} 个主文件 / {fmt_bytes(st.get('bytes', 0))}"
    return f"{key} · {asset.display_name}  [{asset.publishable}]  {detail}"


def export_asset_tooltip(asset) -> str:
    return (f"来源：{' / '.join(asset.sources or ()) or '见备注'}\n"
            f"口径：{asset.source_note}\n"
            f"许可：{asset.license_note or '—'}\n"
            f"合并策略：{asset.merge_policy} · 存储：{asset.storage}")


def export_summary_text(keys, stats_by_key: dict) -> str:
    keys = list(keys or [])
    files = sum(int((stats_by_key.get(k) or {}).get("file_count") or 0)
                for k in keys)
    total = sum(int((stats_by_key.get(k) or {}).get("bytes") or 0)
                for k in keys)
    return (f"已选 {len(keys)} 个资产 · {files} 个文件 · {fmt_bytes(total)}；"
            "只导出登记表白名单内的公共数据，不含私有/凭据/派生缓存。")


def export_receipt_text(result: dict) -> str:
    r = result or {}
    m = r.get("manifest") or {}
    files = sum(int((a or {}).get("file_count") or 0)
                for a in (m.get("assets") or {}).values())
    return (
        f"导出完成：{r.get('out_path') or '—'}\n"
        f"包 {m.get('pack_id')} · 版本 {m.get('pack_version')}（{m.get('pack_type')}）· "
        f"{len(m.get('assets') or {})} 个资产 / {files} 个文件 / "
        f"{fmt_bytes(r.get('bytes', 0))} · 数据截至 {m.get('data_cutoff') or '—'}\n"
        f"SHA256：{r.get('sha256') or '—'}")
