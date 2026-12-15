"""宽基 ETF 份额专题 · 视觉小组件（★2.30 / ETF-FLOW-TOPIC）。

- 圆环信号仪表、指标卡、双榜（放量 / 份额净申购）、状态 chip；
- QSS 集中在 `ETF_FLOW_QSS`（不写字体族，字体由主窗口统一注入）。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy,
                             QVBoxLayout, QWidget)

from ui.widgets.styles import ui_font

__all__ = ["ETF_FLOW_QSS", "SignalGauge", "MetricCard", "MiniBar",
           "RankList", "make_chip", "TONE_COLORS"]

TONE_COLORS = {
    "idle": "#8A94A6",
    "quiet": "#5B7FB5",
    "mild": "#C9971A",
    "strong": "#D97706",
    "very_strong": "#C62828",
}
_UP_GREEN = "#2E7D32"
_DOWN_RED = "#C62828"
_BLUE = "#1976D2"

ETF_FLOW_QSS = """
QWidget#EtfFlowPage { background: #F7F9FC; }
QFrame#EtfCard { background: #FFFFFF; border: 1px solid #E7EAF0; border-radius: 10px; }
QFrame#EtfHero { background: #FFFFFF; border: 1px solid #DCE6F7; border-radius: 12px; }
QLabel#EtfTitle { font-size: 20px; font-weight: 700; color: #1F2A3A; }
QLabel#EtfSub { font-size: 12px; color: #7D8795; }
QLabel#EtfChip { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: #5D6878; }
QLabel#EtfChipBlue { background: #EDF3FF; border: 1px solid #C9D8FB; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: #2856D8; }
QLabel#EtfChipWarn { background: #FFF8E1; border: 1px solid #FFE082; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: #8A5A16; }
QLabel#EtfCardTitle { font-size: 13.5px; font-weight: 700; color: #1F2A3A; }
QLabel#EtfCardMeta { font-size: 11.5px; color: #8A94A6; }
QLabel#EtfMetricLabel { font-size: 11.5px; color: #7D8795; }
QLabel#EtfMetricValue { font-size: 22px; font-weight: 700; color: #1F2A3A; }
QLabel#EtfMetricFoot { font-size: 11px; color: #8A94A6; }
QLabel#EtfVerdict { font-size: 20px; font-weight: 700; color: #1F2A3A; }
QLabel#EtfVerdictTag { border-radius: 10px; padding: 3px 10px; font-size: 12px; font-weight: 700; }
QLabel#EtfDesc { font-size: 12.5px; color: #4C5868; }
QLabel#EtfNote { font-size: 11px; color: #8A94A6; }
QLabel#EtfEmpty { font-size: 12.5px; color: #8A94A6; padding: 24px; }
QPushButton#EtfPrimaryBtn { background: #1976D2; color: #FFFFFF; border: 1px solid #1976D2;
    border-radius: 8px; padding: 7px 14px; font-size: 12.5px; font-weight: 600; }
QPushButton#EtfPrimaryBtn:hover { background: #1E88E5; }
QPushButton#EtfPrimaryBtn:disabled { background: #A8C6E8; border-color: #A8C6E8; }
QPushButton#EtfGhostBtn { background: #FFFFFF; color: #334052; border: 1px solid #D9E0EA;
    border-radius: 8px; padding: 7px 12px; font-size: 12.5px; font-weight: 600; }
QPushButton#EtfGhostBtn:hover { border-color: #A9C7EA; color: #1976D2; }
QTabWidget#EtfTabs::pane { border: none; background: transparent; top: -1px; }
QTabWidget#EtfTabs QTabBar { background: transparent; }
QTabWidget#EtfTabs QTabBar::tab { background: transparent; color: #8A94A6; font-size: 13.5px;
    font-weight: bold; padding: 9px 18px; border: none; border-bottom: 2px solid transparent; }
QTabWidget#EtfTabs QTabBar::tab:hover { color: #1976D2; }
QTabWidget#EtfTabs QTabBar::tab:selected { color: #1976D2; border-bottom: 2px solid #1976D2; }
QTreeWidget#EtfTree { background: #FFFFFF; border: 1px solid #E7EAF0; border-radius: 10px;
    alternate-background-color: #FAFBFD; }
QTreeWidget#EtfTree::item { padding: 4px 2px; }
QHeaderView::section { background: #F7F9FC; border: none; border-bottom: 1px solid #E7EAF0;
    padding: 6px 8px; color: #5D6878; font-weight: bold; font-size: 11.5px; }
QTableWidget#EtfTable { background: #FFFFFF; border: 1px solid #E7EAF0; border-radius: 10px;
    gridline-color: #EEF1F5; }
QScrollArea#EtfScroll { background: transparent; border: none; }
QWidget#EtfScrollBody { background: transparent; }
"""


class MiniBar(QWidget):
    """细条：指标卡/榜单用；纯绘制，无局部样式表。"""

    def __init__(self, width: int = 90, height: int = 8, parent=None):
        super().__init__(parent)
        self._ratio = 0.0
        self._color = QColor(_BLUE)
        self.setFixedSize(width, height)

    def set_value(self, ratio: float, color: str = _BLUE) -> None:
        self._ratio = max(0.0, min(1.0, float(ratio or 0.0)))
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#EEF1F5"))
        p.drawRoundedRect(r, 4, 4)
        w = int(round(r.width() * self._ratio))
        if w > 0:
            p.setBrush(self._color)
            p.drawRoundedRect(0, 0, max(3, w), r.height(), 4, 4)
        p.end()


class SignalGauge(QWidget):
    """0–100 圆环信号仪表（270° 弧）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._score: float | None = None
        self._tone = "idle"
        self.setFixedSize(136, 136)

    def set_data(self, score, tone: str = "idle") -> None:
        try:
            self._score = None if score is None else float(score)
        except (TypeError, ValueError):
            self._score = None
        self._tone = tone or "idle"
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        side = min(w, h) - 18
        rect = self.rect().adjusted(9, 9, -9, -9)
        pen = QPen(QColor("#E7EAF0"), 10)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        # 270° 弧：从 225° 到 -45°（Qt 角度逆时针为正，这里向下扫）
        p.drawArc(rect, int(225 * 16), int(-270 * 16))
        color = TONE_COLORS.get(self._tone, TONE_COLORS["idle"])
        if self._score is not None:
            frac = max(0.0, min(1.0, self._score / 100.0))
            pen = QPen(QColor(color), 10)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, int(225 * 16), int(-270 * 16 * frac))
        # 中心数字
        p.setPen(QPen(QColor(color if self._score is not None else "#8A94A6")))
        font = ui_font(30, bold=True)
        p.setFont(font)
        val = "—" if self._score is None else str(int(round(self._score)))
        fm = QFontMetrics(font)
        num_rect = rect.adjusted(0, -14, 0, 0)
        p.drawText(num_rect, int(Qt.AlignmentFlag.AlignCenter), val)
        small = ui_font(11)
        p.setFont(small)
        p.setPen(QPen(QColor("#8A94A6")))
        p.drawText(rect.adjusted(0, 34, 0, 0), int(Qt.AlignmentFlag.AlignHCenter),
                   "/100")
        p.setFont(ui_font(11.5, bold=True))
        p.setPen(QPen(QColor("#5D6878")))
        p.drawText(rect.adjusted(0, 56, 0, 0), int(Qt.AlignmentFlag.AlignHCenter),
                   "信号强度")
        p.end()


class MetricCard(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(4)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("EtfMetricLabel")
        lay.addWidget(self.lbl_title)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfMetricValue")
        lay.addWidget(self.lbl_value)
        self.lbl_foot = QLabel("—")
        self.lbl_foot.setObjectName("EtfMetricFoot")
        lay.addWidget(self.lbl_foot)
        self.bar = MiniBar(120, 6)
        lay.addWidget(self.bar)

    def set_data(self, value_text: str, foot_text: str = "—",
                 bar_ratio: float | None = None, color: str | None = None) -> None:
        self.lbl_value.setText(value_text)
        self.lbl_foot.setText(foot_text)
        if bar_ratio is None:
            self.bar.set_value(0.0, "#EEF1F5")
        else:
            self.bar.set_value(bar_ratio, color or _BLUE)
        if color:
            self.lbl_value.setStyleSheet(f"color:{color};")
        else:
            self.lbl_value.setStyleSheet("")


class _RankRow(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, symbol: str, name: str, value_text: str, ratio: float,
                 color: str, parent=None):
        super().__init__(parent)
        self._symbol = symbol
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{name}（{symbol}）")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)
        left = QVBoxLayout()
        left.setSpacing(0)
        nm = QLabel(name)
        nm.setStyleSheet("font-size:11.5px;color:#2C3A4D;font-weight:600;background:transparent;")
        nm.setMaximumWidth(108)
        nm.setToolTip(f"{name}（{symbol}）")
        left.addWidget(nm)
        cd = QLabel(symbol)
        cd.setStyleSheet("font-size:10px;color:#8A94A6;background:transparent;")
        left.addWidget(cd)
        lay.addLayout(left, 1)
        self.bar = MiniBar(74, 7)
        self.bar.set_value(ratio, color)
        lay.addWidget(self.bar)
        val = QLabel(value_text)
        val.setStyleSheet(f"font-size:11.5px;font-weight:700;color:{color};background:transparent;")
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        val.setMinimumWidth(56)
        lay.addWidget(val)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._symbol)
        super().mousePressEvent(event)


class RankList(QFrame):
    row_clicked = pyqtSignal(str)

    def __init__(self, title: str, meta: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("EtfCardTitle")
        head.addWidget(t)
        head.addStretch(1)
        self.lbl_meta = QLabel(meta)
        self.lbl_meta.setObjectName("EtfCardMeta")
        head.addWidget(self.lbl_meta)
        lay.addLayout(head)
        self._body = QVBoxLayout()
        self._body.setSpacing(2)
        lay.addLayout(self._body)
        lay.addStretch(1)

    def _clear(self) -> None:
        while self._body.count():
            item = self._body.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def set_rows(self, rows, *, formatter, diverging: bool = False,
                 hot: float | None = None, empty_text: str = "暂无数据") -> None:
        self._clear()
        rows = list(rows or [])
        if not rows:
            lbl = QLabel(empty_text)
            lbl.setObjectName("EtfEmpty")
            self._body.addWidget(lbl)
            return
        max_abs = max(abs(float(r.get("value") or 0)) for r in rows) or 1.0
        for r in rows:
            sym = str(r.get("symbol") or "")
            name = str(r.get("name") or sym)
            val = float(r.get("value") or 0)
            if diverging:
                color = _UP_GREEN if val >= 0 else _DOWN_RED
            else:
                color = "#D97706" if (hot is not None and val >= hot) else _BLUE
            ratio = abs(val) / max_abs
            row = _RankRow(sym, name, formatter(val), ratio, color)
            row.clicked.connect(self.row_clicked)
            self._body.addWidget(row)


def make_chip(text: str, kind: str = "normal") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName({"normal": "EtfChip", "blue": "EtfChipBlue",
                       "warn": "EtfChipWarn"}.get(kind, "EtfChip"))
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return lbl
