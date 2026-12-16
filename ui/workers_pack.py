# ui/workers_pack.py
"""离线数据包后台任务（DATA-PACK DP2）—— QThread 只允许出现在 ui/workers*.py。

三个任务：解析预览（校验+导入计划）、执行导入（可取消/失败回滚）、校验已安装完整性。
只做线程调度与回包，所有文件操作在 data/data_pack.py。
"""
from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from data.data_pack import (PackCancelled, import_pack, inspect_pack,
                            verify_installed)
from data.pack_adapters import PackRoots

__all__ = ["DataPackInspectWorker", "DataPackImportWorker",
           "DataPackVerifyInstalledWorker"]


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
