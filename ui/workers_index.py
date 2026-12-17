"""指数估值 · 后台刷新线程（★2.43 / INDEX-VALUATION）。

页面不直接联网、不自造 QThread：统一经 `ui.workers.IndexValuationRefreshWorker`。
"""
from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

__all__ = ["IndexValuationRefreshWorker", "IndexValuationDetailWorker"]


class IndexValuationRefreshWorker(QThread):
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def run(self) -> None:  # noqa: D401
        try:
            res = self._service.refresh()
            self.finished.emit(res if isinstance(res, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) or type(exc).__name__)


class IndexValuationDetailWorker(QThread):
    """指数详情按需补全（历史底稿 / 10Y 国债收益率 / 成分股）；仍只在 workers 层。"""

    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, service, code: str, force: bool = False, parent=None):
        super().__init__(parent)
        self._service = service
        self._code = str(code or "")
        self._force = bool(force)

    def run(self) -> None:  # noqa: D401
        try:
            res = self._service.refresh_detail(self._code, force=self._force)
            self.finished.emit(res if isinstance(res, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) or type(exc).__name__)
