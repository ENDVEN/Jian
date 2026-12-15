"""区间详情 · 教学引导（顶部引导条 + 「？怎么用」浮层，2026-12-16）。

- 引导条：三步大字（可收起为「操作提示」按钮）；
- 浮层：右上角 ✕ + 底部「关闭」+ 底部左侧「不再显示」（QMessageBox 二次确认）；
- 确认「不再显示」后由弹窗写入偏好并隐藏引导条；「？怎么用」始终可手动打开。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)


class _GuideStep(QWidget):
    def __init__(self, num: str, color: str, text: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)
        n = QLabel(num)
        n.setObjectName("GuideNum")
        n.setFixedSize(22, 22)
        n.setAlignment(Qt.AlignmentFlag.AlignCenter)
        n.setStyleSheet(f"background:{color};")
        lay.addWidget(n, 0, Qt.AlignmentFlag.AlignTop)
        t = QLabel(text)
        t.setObjectName("GuideText")
        t.setWordWrap(True)
        t.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(t, 1)


class GuideStrip(QFrame):
    """顶部引导条（步骤 + 收起/重开）。"""

    def __init__(self, steps, parent=None):
        super().__init__(parent)
        self.setObjectName("Guide")
        self._min = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 8, 9)
        lay.setSpacing(14)
        self._steps = []
        for num, color, text in steps:
            step = _GuideStep(num, color, text)
            self._steps.append(step)
            lay.addWidget(step, 1)
        self._close = QPushButton("✕")
        self._close.setObjectName("GuideClose")
        self._close.setFixedSize(24, 24)
        self._close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close.clicked.connect(lambda: self.set_minimized(True))
        lay.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)
        self._reopen = QPushButton("操作提示")
        self._reopen.setObjectName("GuideReopen")
        self._reopen.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reopen.clicked.connect(lambda: self.set_minimized(False))
        self._reopen.setVisible(False)
        lay.addWidget(self._reopen, 0, Qt.AlignmentFlag.AlignTop)

    def set_minimized(self, mini: bool) -> None:
        self._min = bool(mini)
        self._close.setVisible(not self._min)
        self._reopen.setVisible(self._min)
        for step in self._steps:
            step.setVisible(not self._min)

    def is_minimized(self) -> bool:
        return self._min


class GuideOverlay(QWidget):
    """「？怎么用」浮层（关闭 / 不再显示 + 二次确认）。"""

    def __init__(self, parent, on_never=None):
        super().__init__(parent)
        self._on_never = on_never
        self.setObjectName("HelpOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 30, 40, 30)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        card = QFrame()
        card.setObjectName("HelpCard")
        card.setFixedWidth(600)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(22, 20, 22, 16)
        cl.setSpacing(8)
        top = QHBoxLayout()
        title = QLabel("这个窗口怎么用？")
        title.setObjectName("HelpTitle")
        top.addWidget(title, 1)
        btn_x = QPushButton("✕")
        btn_x.setObjectName("CloseBtn")
        btn_x.setFixedSize(28, 26)
        btn_x.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_x.clicked.connect(self.hide_help)
        top.addWidget(btn_x)
        cl.addLayout(top)
        lead = QLabel("目标只有一个：帮你在「调参区间（样本内）」和「验证区间（样本外）」之间做选择。"
                      "四种操作任选其一即可。")
        lead.setObjectName("HelpLead")
        lead.setWordWrap(True)
        cl.addWidget(lead)
        steps = [
            ("1", "#2856d8", "懒人用法：点预设，或点色带",
             "右侧「自动切块预设」点一条 = 直接选好内/外。图上点任意一段色带 = "
             "这一段做样本内，紧随其后的那一段做样本外；不需要自己填日期。"),
            ("2", "#b46a1f", "只改样本外：Shift + 点色带",
             "按住 Shift 再点一段色带，只把这一段设为「样本外」，样本内保持不动。"
             "样本外必须晚于样本内。"),
            ("3", "#2f7b62", "自由调整：拖动边界手柄",
             "图上蓝色竖线手柄改「样本内」起止，橙色竖线手柄改「样本外」起止；"
             "拖动时日期实时更新。也可在左栏四个日期框里手工微调。"),
            ("4", "#2856d8", "最后：点「应用区间」",
             "在这里点选、拖动都只是预览，不会改左栏；点右下角「应用区间」才会写回并作废旧结果。"
             "若验证区间已用过，会提示使用次数，但仍可覆盖；重跑样本外时还会再确认一次。"),
        ]
        for num, color, h, body in steps:
            item = QHBoxLayout()
            item.setSpacing(10)
            n = QLabel(num)
            n.setObjectName("HelpNum")
            n.setFixedSize(28, 28)
            n.setAlignment(Qt.AlignmentFlag.AlignCenter)
            n.setStyleSheet(f"background:{color};color:#ffffff;")
            item.addWidget(n, 0, Qt.AlignmentFlag.AlignTop)
            vb = QVBoxLayout()
            vb.setSpacing(2)
            hlbl = QLabel(h)
            hlbl.setObjectName("HelpH")
            vb.addWidget(hlbl)
            plbl = QLabel(body)
            plbl.setObjectName("HelpP")
            plbl.setWordWrap(True)
            vb.addWidget(plbl)
            item.addLayout(vb, 1)
            cl.addLayout(item)
        foot = QHBoxLayout()
        self.btn_never = QPushButton("不再显示")
        self.btn_never.setObjectName("GhostBtn")
        self.btn_never.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_never.clicked.connect(self._confirm_never)
        foot.addWidget(self.btn_never)
        foot.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.hide_help)
        foot.addWidget(btn_close)
        cl.addLayout(foot)
        row.addWidget(card)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)

    def show_help(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self.setVisible(True)
        self.raise_()

    def hide_help(self) -> None:
        self.setVisible(False)

    def _confirm_never(self) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("以后不再显示这个引导？")
        box.setText("确认后，这个窗口的自动引导（顶部提示条与教学浮层）将不再自动出现；\n"
                    "你仍然可以随时点右上角「？怎么用」手动打开。")
        b_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        b_ok = box.addButton("确认不再显示", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(b_cancel)
        box.exec()
        if box.clickedButton() is b_ok:
            self.hide_help()
            if callable(self._on_never):
                self._on_never()


__all__ = ["GuideStrip", "GuideOverlay"]
