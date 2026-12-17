"""同花顺金融数据 API Key 凭据出口（★2.48）—— 本机加密存储 + 环境变量兼容。

【定位】同花顺「扶摇」金融数据服务（https://fuyao.aicubes.cn）的 API Key 唯一读写口：
  · 设置页「账号与数据源 → 配置同花顺 API Key」只经本模块保存；数据层只经 `resolve()` 取 Key；
  · 落 `~/.jian_data/hithink_key.json`（**不进仓库、不进离线包、不导出到配置 JSON**）；
  · 优先 Windows DPAPI 加密（与东财凭据 `data/em_auth.py` 同口径）；DPAPI 不可用时降级明文并在状态里标明；
  · 环境变量 `HITHINK_FINANCE_API_KEY` 可选（便于临时测试/CI），**优先级高于本机文件**；
  · 界面/日志/回执**永不回显 Key 值**（只报是否配置、来源、是否加密与保存时间）。
【不做】不联网校验 Key（避免设置页保存时发请求）；不读浏览器；不写偏好/不参与配置导出。
"""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import time
from ctypes import wintypes

from config import settings

logger = logging.getLogger(__name__)

__all__ = [
    "ENV_NAME", "KEY_FILE", "parse_key_text", "env_present", "resolve",
    "load", "save", "clear", "status", "status_text", "status_detail",
]

ENV_NAME = "HITHINK_FINANCE_API_KEY"
KEY_FILE = "hithink_key.json"
_ADMIN_URL = "https://fuyao.aicubes.cn/admin/"


# ==========================================
# Windows DPAPI（零新依赖；失败则降级明文并在状态里标明）
# ==========================================
class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(raw: bytes, protect: bool) -> bytes:
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()
    fn = (ctypes.windll.crypt32.CryptProtectData if protect
          else ctypes.windll.crypt32.CryptUnprotectData)
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"DPAPI {'加密' if protect else '解密'}失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _path() -> str:
    return os.path.join(settings.USER_DATA_DIR, KEY_FILE)


def _encode(key: str) -> tuple[str, bool]:
    raw = json.dumps({"key": key}, ensure_ascii=False).encode("utf-8")
    try:
        return base64.b64encode(_dpapi(raw, True)).decode("ascii"), True
    except Exception as exc:  # noqa: BLE001 —— 降级但不隐藏事实
        logger.warning("同花顺凭据 DPAPI 不可用（降级为明文存储，状态里会标明）: %s",
                       type(exc).__name__)
        return raw.decode("utf-8"), False


def _decode(payload: str, encrypted: bool) -> str:
    if encrypted:
        raw = _dpapi(base64.b64decode(payload.encode("ascii")), False)
    else:
        raw = str(payload or "").encode("utf-8")
    data = json.loads(raw.decode("utf-8"))
    if isinstance(data, dict):
        return str(data.get("key") or "").strip()
    return ""


# ==========================================
# 输入清洗 / 解析
# ==========================================
def parse_key_text(text: str) -> str:
    """把用户粘贴内容解析成 Key；支持原始 Key、引号包裹、`HITHINK_FINANCE_API_KEY=…` 或 `export …`。

    解析不出（空/带空白）⇒ 返回空串（上层据此提示，不保存垃圾值）。
    """
    raw = str(text or "").strip().lstrip("\ufeff").strip()
    if not raw:
        return ""
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("export "):
            s = s[7:].strip()
        if s.startswith(ENV_NAME + "="):
            s = s.split("=", 1)[1].strip()
        raw = s
        break
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1].strip()
    if not raw or any(ch.isspace() for ch in raw):
        return ""
    return raw


# ==========================================
# 存取（原子写；坏档一律当"未配置"，绝不抛）
# ==========================================
def load() -> str:
    """本机文件里的 Key（没有/坏档/解不开 ⇒ 空串）。**调用方不得把返回值写日志**。"""
    path = _path()
    if not os.path.exists(path):
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        return _decode(str(doc.get("payload") or ""), bool(doc.get("encrypted"))).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("同花顺凭据读取失败（按未配置处理，不阻断）: %s", type(exc).__name__)
        return ""


def save(key: str) -> bool:
    """保存 Key（原子写；空/含空白 ⇒ False；日志只报加密标志）。"""
    clean = parse_key_text(key)
    if not clean:
        return False
    payload, encrypted = _encode(clean)
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "payload": payload, "encrypted": encrypted,
                       "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                      fh, ensure_ascii=False)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        os.replace(tmp, path)
        logger.info("同花顺 API Key 已保存（加密=%s）", encrypted)
        return True
    except OSError as exc:
        logger.warning("同花顺凭据写入失败: %s", exc)
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def clear() -> bool:
    """清除本机保存的 Key（环境变量不受影响）。返回是否删掉了文件。"""
    path = _path()
    if not os.path.exists(path):
        return False
    try:
        os.remove(path)
        logger.info("同花顺本机 API Key 已清除")
        return True
    except OSError as exc:
        logger.warning("删除同花顺凭据失败: %s", exc)
        return False


# ==========================================
# 解析 / 状态（只报来源与元数据，绝不回显 Key）
# ==========================================
def _env_key() -> str:
    return parse_key_text(os.environ.get(ENV_NAME, ""))


def env_present() -> bool:
    return bool(_env_key())


def resolve() -> str:
    """取当前生效 Key：环境变量优先，其次本机文件；都没有 ⇒ 空串。"""
    return _env_key() or load()


def status() -> dict:
    """给设置页/回执的状态（**不含 Key 值**）。"""
    path = _path()
    env_ok = env_present()
    local_present = False
    encrypted = False
    saved_at = ""
    file_present = os.path.exists(path)
    if file_present:
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            encrypted = bool(doc.get("encrypted"))
            saved_at = str(doc.get("saved_at") or "")
        except Exception:  # noqa: BLE001
            pass
        local_present = bool(load())
    source = "env" if env_ok else ("file" if local_present else "")
    return {
        "configured": bool(source),
        "source": source,
        "env_present": env_ok,
        "local_present": local_present,
        "file_present": file_present,
        "encrypted": encrypted,
        "saved_at": saved_at,
        "path": path,
        "admin_url": _ADMIN_URL,
    }


def status_text() -> str:
    """设置页状态行的人话（不包含任何 Key 片段）。"""
    st = status()
    if st["env_present"]:
        tail = " · 本机也有存档" if st["local_present"] else ""
        return "已配置 · 环境变量（优先）" + tail
    if st["local_present"]:
        enc = "已加密" if st["encrypted"] else "⚠ 明文（DPAPI 不可用）"
        tail = f" · 存于 {st['saved_at']}" if st["saved_at"] else ""
        return f"已配置 · 本机{enc}{tail}"
    return "未配置（可选/开发辅助；普通用户无需配置）"


def status_detail() -> str:
    st = status()
    lines = [
        "普通用户无需配置：本软件离线包、本地自算与已上线的指数估值/自选/组合功能均不依赖此 Key。",
        "本入口仅用于开发验证 / 可选参考数据源；同花顺金融数据服务（扶摇）可用于财务、估值快照、基金与 Market Dumps 校对。",
        f"申请/管理页：{_ADMIN_URL}",
        "优先级：环境变量 HITHINK_FINANCE_API_KEY > 本机凭据文件。",
        f"本机文件：{st['path']}（优先 DPAPI 加密；不进仓库、不进离线包、不随配置导出）",
        "界面、日志与回执永不回显 Key 值；随时可在下方清除本机 Key。",
    ]
    return "\n".join(lines)
