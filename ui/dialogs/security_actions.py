"""标的双击操作确认对话框（★2.49）：加入自选 / 查看K线图（成分股与未来关联 ETF/LOF 共用）。

【交互】用户双击成分股（或场内 ETF/LOF）后弹出本确认窗，明确二选一：
  · 加入自选（已在自选则显示「已在自选」不可重复添加）；
  · 查看K线图（跳转行情工作台并载入该标的 K 线）；
  · 取消 / Esc 关闭（不做任何事）。
【纪律】本对话框只收集用户选择，不直接写存储/切页；落库与跳转由调用方执行。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout)

from ui.widgets.custom_widgets import FLAT_QSS, OUTLINE_QSS

_TITLE_QSS = "font-size:14.5px; font-weight:bold; color:#20242C;"
_DESC_QSS = "font-size:12.5px; color:#616B7A;"
_HINT_QSS = "font-size:12px; color:#8A94A6;"


class SecurityActionDialog(QDialog):
    """双击标的后的操作确认窗；`choice` 为 `'watch'` / `'kline'` / `''`。"""

    def __init__(self, parent=None, name: str = "", code: str = "",
                 *, in_watchlist: bool = False, kind: str = "stock"):
        super().__init__(parent)
        self.choice = ""
        self.name = str(name or "").strip()
        self.code = str(code or "").strip()
        tag = "场内基金" if kind == "fund" else "成分股"
        label = f"{self.name}（{self.code}）" if self.name else self.code
        self.setWindowTitle(f"{tag} · 选择操作")
        self.setMinimumWidth(430)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        title = QLabel(f"要对 {label} 执行什么操作？")
        title.setStyleSheet(_TITLE_QSS)
        title.setWordWrap(True)
        root.addWidget(title)
        desc = QLabel(
            "加入自选：写入本机自选股列表（可在「行情工作台」自选股中查看）；\n"
            "查看K线图：跳转到「行情工作台」并载入该标的 K 线详情。")
        desc.setStyleSheet(_DESC_QSS)
        desc.setWordWrap(True)
        root.addWidget(desc)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_watch = QPushButton("已在自选" if in_watchlist else "加入自选")
        self.btn_watch.setStyleSheet(FLAT_QSS)
        self.btn_watch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_watch.setEnabled(not in_watchlist)
        self.btn_watch.clicked.connect(lambda: self._choose("watch"))
        self.btn_kline = QPushButton("查看K线图")
        self.btn_kline.setStyleSheet(OUTLINE_QSS)
        self.btn_kline.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_kline.clicked.connect(lambda: self._choose("kline"))
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setStyleSheet(OUTLINE_QSS)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_watch)
        row.addWidget(self.btn_kline)
        row.addStretch(1)
        row.addWidget(self.btn_cancel)
        root.addLayout(row)

        hint = QLabel("按 Esc 或点「取消」不做任何操作。")
        hint.setStyleSheet(_HINT_QSS)
        root.addWidget(hint)

    def _choose(self, action: str) -> None:
        self.choice = str(action or "")
        self.accept()


def ask_security_action(parent, name: str = "", code: str = "",
                        *, in_watchlist: bool = False,
                        kind: str = "stock") -> str:
    """打开确认窗（模态）⇒ 返回 `'watch'` / `'kline'` / `''`。"""
    dlg = SecurityActionDialog(parent, name, code,
                               in_watchlist=in_watchlist, kind=kind)
    dlg.exec()
    return dlg.choice or ""


__all__ = ["SecurityActionDialog", "ask_security_action"]
