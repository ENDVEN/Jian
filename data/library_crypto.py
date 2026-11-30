# data/library_crypto.py
"""函数库迁移包的可选密码加密（AES-256-GCM + PBKDF2-HMAC-SHA256）。

【边界】只保护文件内容的机密性/完整性：
- 正确密码才能解密；错误密码/被改文件一律失败；
- 买家拿到密码后仍可解密并转卖，**这不是 DRM，也不能防复制**；
- 忘记密码无法恢复（不存任何后门）。

不自造密码算法；依赖 `cryptography`（requirements 固定版本）。
"""
from __future__ import annotations

import base64
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from data.library_transfer import TransferError, canonical_json

ENCRYPTED_FORMAT = "jian.function-library.encrypted"
ENCRYPTION_SCHEMA = 1
KDF_ITERATIONS = 600_000
SALT_BYTES = 16
NONCE_BYTES = 12
MIN_PASSWORD_CHARS = 8
_MAX_ITERATIONS = 5_000_000

__all__ = ["ENCRYPTED_FORMAT", "MIN_PASSWORD_CHARS", "CryptoError",
           "is_encrypted", "encrypt_bundle", "decrypt_bundle"]


class CryptoError(ValueError):
    """密码错误、文件损坏或加密格式不支持。"""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(value, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise CryptoError(f"加密字段 {field} 缺失")
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except Exception:  # noqa: BLE001
        raise CryptoError(f"加密字段 {field} 非法") from None


def is_encrypted(raw) -> bool:
    """快速判断文件是否为加密包；坏 JSON 一律当作未加密交给普通解析报错。"""
    try:
        payload = raw if isinstance(raw, dict) else json.loads(
            raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
        return isinstance(payload, dict) and payload.get("format") == ENCRYPTED_FORMAT
    except Exception:  # noqa: BLE001
        return False


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_CHARS:
        raise CryptoError(f"密码至少 {MIN_PASSWORD_CHARS} 位")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                     iterations=iterations)
    return kdf.derive(password.encode("utf-8"))


def encrypt_bundle(bundle: dict, password: str) -> dict:
    """把明文 bundle 加密封装成可保存的 JSON 对象；失败抛 CryptoError。"""
    if not isinstance(bundle, dict):
        raise CryptoError("只能加密迁移包对象")
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_CHARS:
        raise CryptoError(f"密码至少 {MIN_PASSWORD_CHARS} 位")
    try:
        plaintext = canonical_json(bundle).encode("utf-8")
    except TransferError as e:
        raise CryptoError(str(e)) from None
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    iterations = KDF_ITERATIONS
    key = _derive(password, salt, iterations)
    ciphertext = AESGCM(key).encrypt(
        nonce, plaintext, b"jian.function-library.encrypted:v1")
    return {
        "format": ENCRYPTED_FORMAT,
        "encryption": {
            "schema_version": ENCRYPTION_SCHEMA,
            "algorithm": "AES-256-GCM",
            "kdf": "PBKDF2-HMAC-SHA256",
            "iterations": iterations,
            "salt": _b64(salt),
            "nonce": _b64(nonce),
        },
        "ciphertext": _b64(ciphertext),
    }


def decrypt_bundle(raw, password: str) -> dict:
    """解密并返回明文 bundle；密码错误/文件被改统一报同一句，不泄露细节。"""
    try:
        payload = raw if isinstance(raw, dict) else json.loads(
            raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
    except Exception:  # noqa: BLE001
        raise CryptoError("加密文件无法读取") from None
    if not isinstance(payload, dict) or payload.get("format") != ENCRYPTED_FORMAT:
        raise CryptoError("不是加密的函数库文件")
    allowed = {"format", "encryption", "ciphertext"}
    if set(payload) - allowed:
        raise CryptoError("加密文件含未知字段")
    meta = payload.get("encryption")
    if not isinstance(meta, dict):
        raise CryptoError("加密元数据缺失")
    if meta.get("schema_version") != ENCRYPTION_SCHEMA:
        raise CryptoError("加密文件版本不受支持")
    if meta.get("algorithm") != "AES-256-GCM" or meta.get("kdf") != "PBKDF2-HMAC-SHA256":
        raise CryptoError("加密算法不受支持")
    iterations = meta.get("iterations")
    if not isinstance(iterations, int) or not 100_000 <= iterations <= _MAX_ITERATIONS:
        raise CryptoError("加密参数非法")
    salt = _unb64(meta.get("salt"), "salt")
    nonce = _unb64(meta.get("nonce"), "nonce")
    if len(salt) != SALT_BYTES or len(nonce) != NONCE_BYTES:
        raise CryptoError("加密参数长度非法")
    ciphertext = _unb64(payload.get("ciphertext"), "ciphertext")
    try:
        key = _derive(password, salt, iterations)
        plaintext = AESGCM(key).decrypt(
            nonce, ciphertext, b"jian.function-library.encrypted:v1")
        decoded = json.loads(plaintext.decode("utf-8"))
    except CryptoError:
        raise
    except InvalidTag:
        raise CryptoError("密码错误或文件已被修改") from None
    except Exception:  # noqa: BLE001
        raise CryptoError("密码错误或文件已被修改") from None
    if not isinstance(decoded, dict):
        raise CryptoError("解密内容不是迁移包")
    return decoded
