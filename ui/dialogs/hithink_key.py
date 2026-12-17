"""同花顺金融数据 API Key 配置对话框（★2.48）—— 设置页「账号与数据源」唯一入口。

【形态】单个掩码输入框 + 保存 / 打开申请页 / 清除本机 Key / 关闭；
  粘贴后立刻隐藏输入（QLineEdit.Password），保存后清空输入框，状态只显示来源与加密标志。
【纪律】存储/解析/状态全在 `data/hithink_credentials.py`（ui 不直连落盘）；永不回显 Key。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QVBoxLayout)

from data import hithink_credentials as hc
from ui.widgets.custom_widgets import FLAT_QSS, OUTLINE_QSS

_TITLE_QSS = "font-size:14.5px; font-weight:bold; color:#20242C;"
_DESC_QSS = "font-size:12.5px; color:#616B7A;"
_STATUS_QSS = ("font-size:12.5px; color:#5B6472; background:#FBFCFE;"
               " border:1px solid #E6EAF0; border-radius:9px; padding:8px 10px;")
_WARN_QSS = "font-size:12px; color:#8A94A6;"


class HithinkKeyDialog(QDialog):
    """配置同花顺 API Key（本机加密保存；环境变量优先）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("配置同花顺金融数据 API Key（开发/可选）")
        self.setMinimumWidth(600)
        self._result_text = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        title = QLabel("🔑 同花顺金融数据 API Key（开发/可选）")
        title.setStyleSheet(_TITLE_QSS)
        root.addWidget(title)

        desc = QLabel(
            "普通用户无需配置：离线包、本地自算与已上线功能不依赖此 Key。\n"
            "此入口仅用于开发验证 / 可选校对（财务、估值快照、基金、Market Dumps 等）。\n"
            f"在 {hc.status()['admin_url']} 登录管理页即可签发/查看 API Key；"
            "本软件只需要 Key，不保存同花顺账号密码。")
        desc.setStyleSheet(_DESC_QSS)
        desc.setWordWrap(True)
        root.addWidget(desc)

        self.editor = QLineEdit()
        self.editor.setEchoMode(QLineEdit.EchoMode.Password)
        self.editor.setClearButtonEnabled(True)
        self.editor.setPlaceholderText("粘贴 API Key（sk-fuyao-…）或 HITHINK_FINANCE_API_KEY=…")
        self.editor.setMinimumHeight(34)
        self.editor.returnPressed.connect(self._on_save)
        root.addWidget(self.editor)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_save = QPushButton("保存")
        self.btn_save.setStyleSheet(FLAT_QSS)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self._on_save)
        self.btn_open = QPushButton("打开申请页")
        self.btn_open.setStyleSheet(OUTLINE_QSS)
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.setToolTip(hc.status()["admin_url"])
        self.btn_open.clicked.connect(self._on_open_admin)
        self.btn_clear = QPushButton("清除本机 Key")
        self.btn_clear.setStyleSheet(OUTLINE_QSS)
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self._on_clear)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setStyleSheet(OUTLINE_QSS)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_save)
        row.addWidget(self.btn_open)
        row.addWidget(self.btn_clear)
        row.addStretch()
        row.addWidget(self.btn_close)
        root.addLayout(row)

        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet(_STATUS_QSS)
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)

        warn = QLabel(
            f"Key 只存本机 ~/.jian_data/{hc.KEY_FILE}（优先 Windows DPAPI 加密），"
            "不进仓库、不进离线包、不随配置导出；界面与日志永不回显 Key 值。\n"
            "环境变量 HITHINK_FINANCE_API_KEY 若已设置，会优先于本机保存值。")
        warn.setStyleSheet(_WARN_QSS)
        warn.setWordWrap(True)
        root.addWidget(warn)

        self._refresh_status()

    # ---------------- 状态 / 交互 ----------------
    def _refresh_status(self) -> None:
        st = hc.status()
        if st["env_present"]:
            head = "当前：**已配置** · 来源：环境变量 HITHINK_FINANCE_API_KEY（优先）"
            if st["local_present"]:
                head += " · 本机另有存档"
        elif st["local_present"]:
            enc = "已加密" if st["encrypted"] else "⚠ 明文（DPAPI 不可用）"
            head = f"当前：**已配置** · 来源：本机存储 · {enc}"
            if st["saved_at"]:
                head += f" · {st['saved_at']}"
        else:
            head = "当前：**未配置**（可选/开发辅助；普通用户无需配置）"
        self.lbl_status.setText(
            f"{head}\n本机文件：{st['path']}"
            + ("（文件存在但读取失败/为空）"
               if st["file_present"] and not st["local_present"] and not st["env_present"]
               else ""))

    def _on_save(self) -> None:
        raw = self.editor.text()
        key = hc.parse_key_text(raw)
        if not key:
            self.lbl_status.setText(
                "⚠ 没识别到有效 API Key —— 请粘贴完整 Key（或 `HITHINK_FINANCE_API_KEY=…`），"
                "不能含空格/换行。")
            return
        if not hc.save(key):
            self.lbl_status.setText("⚠ 保存失败（详情见日志）；本机凭据未被改动。")
            return
        self.editor.clear()                  # 保存后立刻清空，避免留在屏幕上
        st = hc.status()
        enc = "已加密" if st["encrypted"] else "⚠ 明文（DPAPI 不可用）"
        self._result_text = f"已保存同花顺 API Key（本机 · {enc}）"
        self._refresh_status()
        self.lbl_status.setText(f"✅ {self._result_text}——新开取数任务生效。")

    def _on_open_admin(self) -> None:
        QDesktopServices.openUrl(QUrl(hc.status()["admin_url"]))
        self.lbl_status.setText("已打开同花顺金融数据管理页（在浏览器里签发/查看 API Key）。")

    def _on_clear(self) -> None:
        had = hc.clear()
        self.editor.clear()
        self._result_text = ("已清除本机保存的同花顺 API Key"
                             if had else "本机没有保存中的同花顺 API Key")
        if hc.status()["env_present"]:
            self._result_text += "（环境变量 HITHINK_FINANCE_API_KEY 仍生效）"
        self._refresh_status()
        self.lbl_status.setText(f"✅ {self._result_text}")

    @property
    def result_text(self) -> str:
        return self._result_text


def open_key_dialog(parent=None) -> str:
    """打开配置对话框（模态）⇒ 返回给设置页的回执（不回显 Key）。"""
    dlg = HithinkKeyDialog(parent)
    dlg.exec()
    return dlg.result_text
