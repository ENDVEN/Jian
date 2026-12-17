# ui/workers_pack.py
"""离线数据包后台任务（DATA-PACK DP2/DP3）—— QThread 只允许出现在 ui/workers*.py。

四个任务：解析预览（校验+导入计划）、执行导入（可取消/失败回滚）、校验已安装完整性、
构建导出（可取消）。只做线程调度与回包，所有文件操作在 data/ 包管线。
"""
from __future__ import annotations

import hashlib
import os

from PyQt6.QtCore import QThread, pyqtSignal

from data.data_pack import (PackCancelled, build_pack, import_pack,
                            inspect_pack, verify_installed)
from data.pack_adapters import PackRoots
from data.pack_registry import PACK_SUFFIX

__all__ = ["DataPackInspectWorker", "DataPackImportWorker",
           "DataPackVerifyInstalledWorker", "DataPackBuildWorker"]


class DataPackInspectWorker(QThread):
    """校验数据包 + 计算导入预览（不写盘）。"""
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, pack_path: str, *, roots: PackRoots = None,
                 mode: str = "merge", asset_keys=None, parent=None):
        super().__init__(parent)
        self._path = str(pack_path or "")
        self._roots = roots
        self._mode = str(mode or "merge")
        self._keys = list(asset_keys) if asset_keys is not None else None

    def run(self):
        try:
            res = inspect_pack(self._path, roots=self._roots, mode=self._mode,
                               asset_keys=self._keys)
            self.finished_ok.emit(res)
        except Exception as e:  # noqa: BLE001 —— 线程内兜底，回包必须有
            self.failed.emit(f"{type(e).__name__}: {e}")


class DataPackImportWorker(QThread):
    """执行导入；支持取消（回滚已写入文件）。"""
    progress = pyqtSignal(int, int, str)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal(str)

    def __init__(self, pack_path: str, *, roots: PackRoots = None,
                 mode: str = "merge", asset_keys=None, parent=None):
        super().__init__(parent)
        self._path = str(pack_path or "")
        self._roots = roots
        self._mode = str(mode or "merge")
        self._keys = list(asset_keys) if asset_keys is not None else None
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            rep = import_pack(
                self._path, roots=self._roots, mode=self._mode,
                asset_keys=self._keys,
                progress_cb=lambda d, t, msg: self.progress.emit(int(d), int(t), str(msg)),
                should_stop=lambda: self._cancel,
            )
            self.finished_ok.emit(rep)
        except PackCancelled as e:
            self.cancelled.emit(str(e))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class DataPackVerifyInstalledWorker(QThread):
    """校验已安装文件与安装清单的一致性。"""
    progress = pyqtSignal(int, int, str)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, *, roots: PackRoots = None, parent=None):
        super().__init__(parent)
        self._roots = roots
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            rep = verify_installed(
                self._roots,
                progress_cb=lambda d, t, msg: self.progress.emit(int(d), int(t), str(msg)),
                should_stop=lambda: self._cancel,
            )
            self.finished_ok.emit(rep)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class DataPackBuildWorker(QThread):
    """把本机公共数据导出为 `.jianpack`；支持取消（临时文件清理，旧输出不被破坏）。"""
    progress = pyqtSignal(int, int, str)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal(str)

    def __init__(self, out_path: str, *, roots: PackRoots = None,
                 asset_keys=None, pack_type: str = "full",
                 pack_id: str = "jian-market", pack_version: str = None,
                 symbols=None, limit_symbols: int = 0, source_notes: dict = None,
                 overwrite: bool = True, parent=None):
        super().__init__(parent)
        out = str(out_path or "").strip()
        if out and not out.lower().endswith(PACK_SUFFIX):
            out = out + PACK_SUFFIX
        self._out = out
        self._roots = roots
        self._keys = list(asset_keys) if asset_keys is not None else None
        self._pack_type = str(pack_type or "full")
        self._pack_id = str(pack_id or "jian-market")
        self._version = str(pack_version or "").strip() or None
        self._symbols = symbols
        self._limit = max(0, int(limit_symbols or 0))
        self._notes = dict(source_notes or {})
        self._overwrite = bool(overwrite)
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            manifest = build_pack(
                self._out, asset_keys=self._keys, roots=self._roots,
                pack_type=self._pack_type, pack_id=self._pack_id,
                pack_version=self._version, symbols=self._symbols,
                limit_symbols=self._limit, source_notes=self._notes or None,
                overwrite=self._overwrite,
                progress_cb=lambda d, t, msg: self.progress.emit(int(d), int(t), str(msg)),
                should_stop=lambda: self._cancel,
            )
            if self._cancel:
                raise PackCancelled("构建已取消")
            size = os.path.getsize(self._out) if os.path.isfile(self._out) else 0
            digest = ""
            if os.path.isfile(self._out):
                h = hashlib.sha256()
                with open(self._out, "rb") as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(chunk)
                digest = h.hexdigest()
            self.finished_ok.emit({
                "ok": True, "out_path": self._out, "bytes": int(size),
                "sha256": digest, "manifest": manifest,
            })
        except PackCancelled as e:
            self.cancelled.emit(str(e) or "构建已取消")
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))
