"""救市监测 · 公开事件可选本地注记存储（独立 JSON，不与自动压力区段混存）。

设计目标（2026-12-20，用户强调防冲突/显示 bug）：
  · 自动压力区段完全由 `detect_pressure_episodes()` 从两融数据派生，只读；
  · 本模块只维护用户/本地可选的公开事件注记，不参与区段计算；
  · 注记按日期可多条、可缺失、可损坏：缺失/损坏回落空列表，不让页面崩溃；
    若损坏文件被覆盖保存，先保留 `.corrupt.bak`，避免丢用户数据；
  · 原子写（tmp + os.replace），校验日期/标题，重复 id 去重且不静默丢条目；
  · 所有读写路径都基于 `settings.USER_DATA_DIR`，测试可切临时目录隔离。
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
import os
import uuid

from config import settings

logger = logging.getLogger(__name__)

__all__ = [
    "NOTES_FILE", "NOTES_VERSION", "notes_path", "notes_mtime",
    "load_notes_safe", "load_notes", "save_notes",
    "add_note", "update_note", "delete_note", "seed_example_notes",
]

NOTES_FILE = "rescue_event_notes.json"
NOTES_VERSION = 1
_MAX_TITLE = 120
_MAX_TEXT = 500
_MAX_SOURCE = 120


def notes_path() -> str:
    return os.path.join(settings.USER_DATA_DIR, NOTES_FILE)


def notes_mtime() -> float:
    try:
        return float(os.path.getmtime(notes_path()))
    except OSError:
        return 0.0


def _date_str(v) -> str:
    if v is None:
        return ""
    try:
        if hasattr(v, "strftime"):
            return v.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        pass
    s = str(v).strip()[:10]
    if len(s) != 10:
        return ""
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return ""
    return s


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean_text(v, limit: int) -> str:
    if v is None:
        return ""
    s = str(v).replace("\r\n", "\n").replace("\r", "\n").strip()
    return s[:limit]


def _derive_id(date: str, title: str) -> str:
    raw = f"{date}|{title}".encode("utf-8")
    return "n_" + hashlib.sha1(raw).hexdigest()[:12]


def _normalize_note(raw, index: int = 0) -> dict | None:
    if not isinstance(raw, dict):
        return None
    date = _date_str(raw.get("date"))
    title = _clean_text(raw.get("title"), _MAX_TITLE)
    if not date or not title:
        return None
    raw_id = _clean_text(raw.get("id"), 64)
    nid = raw_id or _derive_id(date, title)
    now = _now()
    created = _clean_text(raw.get("created_at"), 32) or now
    updated = _clean_text(raw.get("updated_at"), 32) or created
    return {
        "id": nid,
        "date": date,
        "title": title,
        "note": _clean_text(raw.get("note"), _MAX_TEXT),
        "source": _clean_text(raw.get("source"), _MAX_SOURCE),
        "created_at": created,
        "updated_at": updated,
    }


def _normalize_list(raw_items) -> list[dict]:
    if not isinstance(raw_items, list):
        return []
    out: list[dict] = []
    seen_ids: set[str] = set()
    for i, raw in enumerate(raw_items):
        item = _normalize_note(raw, i)
        if item is None:
            continue
        base = item["id"]
        if base in seen_ids:
            # 重复 id 不丢条目：生成稳定后缀，保证两条都可编辑且不互相覆盖
            k = 2
            while f"{base}_{k}" in seen_ids:
                k += 1
            item["id"] = f"{base}_{k}"
        seen_ids.add(item["id"])
        out.append(item)
    out.sort(key=lambda n: (n["date"], n["id"]))
    return out


def _read_raw() -> tuple[object, bool, str]:
    """返回 (raw, exists, error)。"""
    p = notes_path()
    if not os.path.exists(p):
        return None, False, ""
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh), True, ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取救市注记失败：%s", exc)
        return None, True, f"注记文件读取失败：{exc}"


def _raw_to_notes(raw) -> list:
    if isinstance(raw, dict):
        return raw.get("notes") if isinstance(raw.get("notes"), list) else []
    if isinstance(raw, list):
        return raw
    return []


def load_notes_safe() -> dict:
    """读取本地注记；损坏文件不抛异常、不删文件，返回错误原因供 UI 提示。"""
    raw, exists, error = _read_raw()
    if not exists:
        return {"ok": True, "notes": [], "error": "", "exists": False, "corrupt": False}
    if error:
        return {"ok": False, "notes": [], "error": error, "exists": True, "corrupt": True}
    notes = _normalize_list(_raw_to_notes(raw))
    return {"ok": True, "notes": notes, "error": "", "exists": True, "corrupt": False}


def load_notes() -> list[dict]:
    return list(load_notes_safe().get("notes") or [])


def _backup_corrupt() -> None:
    p = notes_path()
    if not os.path.exists(p):
        return
    raw, _exists, error = _read_raw()
    if not error:
        return
    try:
        bak = p + ".corrupt.bak"
        if os.path.exists(bak):
            bak = p + f".corrupt.{datetime.now().strftime('%Y%m%d%H%M%S')}.bak"
        os.replace(p, bak)
    except Exception as exc:  # noqa: BLE001
        logger.warning("备份损坏注记失败：%s", exc)


def save_notes(notes) -> bool:
    """规整并原子写；若旧文件已损坏，先备份为 `.corrupt.bak` 再覆盖。"""
    clean = _normalize_list(notes)
    p = notes_path()
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        _backup_corrupt()
        payload = {"version": NOTES_VERSION, "updated_at": _now(), "notes": clean}
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("保存救市注记失败：%s", exc)
        return False


def add_note(date, title, note: str = "", source: str = "") -> dict | None:
    """新增一条注记；日期/标题非法返回 None，不写入。"""
    d = _date_str(date)
    t = _clean_text(title, _MAX_TITLE)
    if not d or not t:
        return None
    now = _now()
    item = {
        "id": uuid.uuid4().hex[:12],
        "date": d,
        "title": t,
        "note": _clean_text(note, _MAX_TEXT),
        "source": _clean_text(source, _MAX_SOURCE),
        "created_at": now,
        "updated_at": now,
    }
    notes = load_notes()
    notes.append(item)
    if not save_notes(notes):
        return None
    return item


def update_note(note_id: str, date=None, title=None, note=None,
                source=None) -> dict | None:
    """按 id 更新注记；id 不存在或字段非法返回 None，不丢其他条目。"""
    nid = str(note_id or "").strip()
    if not nid:
        return None
    notes = load_notes()
    idx = next((i for i, n in enumerate(notes) if n.get("id") == nid), None)
    if idx is None:
        return None
    cur = dict(notes[idx])
    if date is not None:
        d = _date_str(date)
        if not d:
            return None
        cur["date"] = d
    if title is not None:
        t = _clean_text(title, _MAX_TITLE)
        if not t:
            return None
        cur["title"] = t
    if note is not None:
        cur["note"] = _clean_text(note, _MAX_TEXT)
    if source is not None:
        cur["source"] = _clean_text(source, _MAX_SOURCE)
    cur["updated_at"] = _now()
    notes[idx] = cur
    if not save_notes(notes):
        return None
    return cur


def delete_note(note_id: str) -> bool:
    nid = str(note_id or "").strip()
    if not nid:
        return False
    notes = load_notes()
    kept = [n for n in notes if n.get("id") != nid]
    if len(kept) == len(notes):
        return False
    return bool(save_notes(kept))


def seed_example_notes(examples, overwrite: bool = False) -> list[dict]:
    """写入公开事件示例注记（仅在空文件或 overwrite=True 时）；不覆盖已有用户注记。"""
    existing = load_notes()
    if existing and not overwrite:
        return existing
    out: list[dict] = []
    now = _now()
    for ev in examples or []:
        if not isinstance(ev, dict):
            continue
        d = _date_str(ev.get("date"))
        t = _clean_text(ev.get("label") or ev.get("title"), _MAX_TITLE)
        if not d or not t:
            continue
        out.append({
            "id": _derive_id(d, t),
            "date": d,
            "title": t,
            "note": "",
            "source": _clean_text(ev.get("source"), _MAX_SOURCE),
            "created_at": now,
            "updated_at": now,
        })
    if out:
        save_notes(out)
    return load_notes()
