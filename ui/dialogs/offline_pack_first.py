# ui/dialogs/offline_pack_first.py
"""首次启动（空数据湖）二选一引导弹窗（DATA-PACK DP2）。

⚠ 只提示去项目 GitHub Releases 页面下载，**不直接显示网址**。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ui.widgets.custom_widgets import FLAT_QSS_WIDE

_PRIMARY_QSS = ("QPushButton { background:#1976D2; color:white; font-weight:bold; "
                "padding:8px 18px; border:none; border-radius:8px; }"
                "QPushButton:hover { background:#1565C0; }"
                "QPushButton:disabled { background:#AFC7E3; }")

__all__ = ["FirstRunPackDialog"]


class FirstRunPackDialog(QDialog):
    """空数据湖首次启动：导入离线数据包 / 在线下载 / 以后再说。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.choice = ""
        self.setWindowTitle("首次启动：准备数据")
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        title = QLabel("本地还没有行情数据 —— 先选一种开始方式")
        title.setStyleSheet("font-size:17px; font-weight:bold; color:#212121;")
        title.setWordWrap(True)
        self.lbl_title = title
        lay.addWidget(title)
        body = QLabel(
            "① 导入「离线数据包」（推荐）：预置历史数据，装好即用，不用等在线抓取。\n"
            "    请到项目的 GitHub Releases 页面下载 `.jianpack` 文件，再在这里选择导入。\n\n"
            "② 在线下载：现在联网抓取当天/历史数据（较慢，可能受网络与限流影响）。\n\n"
            "也可以点「以后再说」，之后随时在「🗄 数据管理 → 📦 离线数据包」进入。")
        body.setWordWrap(True)
        body.setStyleSheet("font-size:13px; color:#3A4352;")
        self.lbl_body = body
        lay.addWidget(body)
        row = QHBoxLayout()
        row.addStretch()
        self.btn_later = QPushButton("以后再说")
        self.btn_later.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_later.clicked.connect(lambda: self._pick("later"))
        row.addWidget(self.btn_later)
        self.btn_online = QPushButton("在线下载")
        self.btn_online.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_online.clicked.connect(lambda: self._pick("online"))
        row.addWidget(self.btn_online)
        self.btn_import = QPushButton("导入离线数据包")
        self.btn_import.setStyleSheet(_PRIMARY_QSS)
        self.btn_import.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import.clicked.connect(lambda: self._pick("import"))
        row.addWidget(self.btn_import)
        lay.addLayout(row)

    def _pick(self, choice: str):
        self.choice = str(choice)
        self.accept()
