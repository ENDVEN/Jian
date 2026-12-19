"""国家队跟踪 · 成本跟踪页组件（★2.53 / design/2.53-etf-cost-tracking）。

- 颜色全部来自 `ui.theme.theme_tokens()`（浅/深 token 均可读）；绿正红负；
- 轮次时间轴 / 历史出金分布条自绘（QPainter + 开源字体栈），风格沿用 2.30/2.36；
- 成本明细表只读：指数组行点击展开成员 ETF 明细；本页无任何成员/池编辑入口。
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import MiniBar, qss_color, to_qcolor
from ui.widgets.index_val_parts import band_soft_qcolor
from ui.widgets.styles import ui_font

__all__ = [
    "CostKpiCard", "DualCostCard", "FactorConfCard", "ReflowKpiCard",
    "RoundTimelineWidget", "ExitDistributionBar", "CostGroupTable",
    "CostDailyChart",
]


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _fmt_num(v, digits: int = 2, signed: bool = False) -> str:
    x = _num(v)
    if x is None:
        return "—"
    sign = "+" if (signed and x > 0) else ("−" if (signed and x < 0) else "")
    return f"{sign}{abs(x):,.{digits}f}"


def _fmt_pct(v, digits: int = 2, signed: bool = True) -> str:
    x = _num(v)
    if x is None:
        return "—"
    if abs(x) <= 1.5 and not signed:
        x *= 100.0
    sign = "+" if (signed and x > 0) else ("−" if (signed and x < 0) else "")
    return f"{sign}{abs(x):.{digits}f}%"


def _decimal_pct(v, digits: int = 2) -> str:
    """小数比率 → 百分比文本（0.0192 → +1.92%）。"""
    x = _num(v)
    if x is None:
        return "—"
    sign = "+" if x > 0 else ("−" if x < 0 else "")
    return f"{sign}{abs(x) * 100.0:.{digits}f}%"


def _decimal_plain_pct(v, digits: int = 1) -> str:
    x = _num(v)
    if x is None:
        return "—"
    return f"{x * 100.0:.{digits}f}%"


def _set_tone(widget: QFrame, tone: str) -> None:
    tone = tone if tone in ("accent", "positive", "negative", "neutral") else "neutral"
    widget.setProperty("tone", tone)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _value_color(tone: str, t) -> str:
    return {
        "positive": t.positive, "negative": t.negative,
        "accent": t.accent, "muted": t.muted,
    }.get(tone, t.text)


def _tag_style(label: str, kind: str, t) -> tuple[str, str, str]:
    if kind == "strong" or label == "全池确认":
        return t.positive_soft, t.positive_border, t.positive
    if kind == "group" or label == "组内确认":
        return t.accent_soft, t.accent_border, t.accent
    if kind == "local" or label == "局部异动":
        return t.warning_soft, t.warning_border, t.warning
    return t.surface_alt, t.border, t.muted


class CostKpiCard(QFrame):
    """风格稿 KPI 卡：顶部 3px 语义色条 + 标签/提示 + 大数字 + 脚注。"""

    def __init__(self, label: str = "", hint: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCostKpi")
        self.setProperty("tone", "neutral")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 11)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.lbl_label = QLabel(label)
        self.lbl_label.setObjectName("EtfCostKpiLabel")
        top.addWidget(self.lbl_label)
        top.addStretch(1)
        self.lbl_hint = QLabel(hint)
        self.lbl_hint.setObjectName("EtfCostKpiHint")
        top.addWidget(self.lbl_hint)
        lay.addLayout(top)
        vrow = QHBoxLayout()
        vrow.setSpacing(4)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfCostKpiValue")
        vrow.addWidget(self.lbl_value, 0, Qt.AlignmentFlag.AlignBaseline)
        self.lbl_unit = QLabel("")
        self.lbl_unit.setObjectName("EtfCostKpiUnit")
        vrow.addWidget(self.lbl_unit, 0, Qt.AlignmentFlag.AlignBaseline)
        vrow.addStretch(1)
        lay.addLayout(vrow)
        self._body = QVBoxLayout()
        self._body.setContentsMargins(0, 2, 0, 0)
        self._body.setSpacing(4)
        lay.addLayout(self._body)
        lay.addStretch(1)
        self.lbl_foot = QLabel("—")
        self.lbl_foot.setObjectName("EtfCostKpiFoot")
        self.lbl_foot.setWordWrap(True)
        lay.addWidget(self.lbl_foot)

    def set_data(self, label: str, value_text: str, unit: str = "", foot: str = "",
                 tone: str = "neutral", value_tone: str | None = None,
                 hint: str | None = None) -> None:
        t = theme_tokens()
        self.lbl_label.setText(label)
        if hint is not None:
            self.lbl_hint.setText(hint)
        _set_tone(self, tone)
        vt = value_tone if value_tone is not None else (
            tone if tone in ("positive", "negative") else "neutral")
        self.lbl_value.setText(str(value_text))
        self.lbl_value.setStyleSheet(f"color:{qss_color(_value_color(vt, t))};")
        self.lbl_unit.setText(str(unit or ""))
        self.lbl_unit.setVisible(bool(unit))
        self.lbl_foot.setText(str(foot or ""))
        self.setToolTip("" if not foot else str(foot))


class DualCostCard(QFrame):
    """第二排：全池成本偏离双口径（NAV / VWAP）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCostKpi")
        self.setProperty("tone", "accent")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 11)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.lbl_label = QLabel("全池成本偏离 · 双口径")
        self.lbl_label.setObjectName("EtfCostKpiLabel")
        top.addWidget(self.lbl_label)
        top.addStretch(1)
        self.lbl_hint = QLabel("NAV / VWAP")
        self.lbl_hint.setObjectName("EtfCostKpiHint")
        top.addWidget(self.lbl_hint)
        lay.addLayout(top)
        cells = QHBoxLayout()
        cells.setSpacing(8)
        self.cell_nav = self._make_cell("NAV", "一级申赎")
        self.cell_vwap = self._make_cell("VWAP", "二级成交")
        cells.addWidget(self.cell_nav["frame"], 1)
        cells.addWidget(self.cell_vwap["frame"], 1)
        lay.addLayout(cells)
        lay.addStretch(1)
        self.lbl_foot = QLabel("指数组成本点见明细；展开成员可看 ETF 自身 NAV / VWAP")
        self.lbl_foot.setObjectName("EtfCostKpiFoot")
        self.lbl_foot.setWordWrap(True)
        lay.addWidget(self.lbl_foot)

    @staticmethod
    def _make_cell(tag: str, sub: str) -> dict:
        fr = QFrame()
        fr.setObjectName("EtfCostCell")
        lay = QVBoxLayout(fr)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(1)
        tg = QLabel(tag)
        tg.setObjectName("EtfCostCellTag")
        lay.addWidget(tg)
        val = QLabel("—")
        val.setObjectName("EtfCostCellValue")
        lay.addWidget(val)
        sb = QLabel(sub)
        sb.setObjectName("EtfCostCellSub")
        lay.addWidget(sb)
        return {"frame": fr, "tag": tg, "value": val, "sub": sb}

    def set_data(self, label: str, nav_dev, vwap_dev, foot: str = "",
                 hint: str = "NAV / VWAP") -> None:
        t = theme_tokens()
        self.lbl_label.setText(label)
        self.lbl_hint.setText(hint)
        for cell, val in ((self.cell_nav, nav_dev), (self.cell_vwap, vwap_dev)):
            x = _num(val)
            txt = _decimal_plain_pct(x, 2) if x is not None else "—"
            cell["value"].setText(txt)
            color = t.positive if (x is not None and x > 0) else (
                t.negative if (x is not None and x < 0) else t.muted)
            cell["value"].setStyleSheet(f"color:{qss_color(color)};")
        self.lbl_foot.setText(str(foot or ""))


class FactorConfCard(QFrame):
    """本轮置信度：分数 + 四因子分解微条。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCostKpi")
        self.setProperty("tone", "neutral")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 11)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.lbl_label = QLabel("本轮置信度")
        self.lbl_label.setObjectName("EtfCostKpiLabel")
        top.addWidget(self.lbl_label)
        top.addStretch(1)
        self.lbl_tag = QLabel("—")
        self.lbl_tag.setObjectName("EtfCostTag")
        top.addWidget(self.lbl_tag)
        lay.addLayout(top)
        vrow = QHBoxLayout()
        vrow.setSpacing(4)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfCostKpiValue")
        vrow.addWidget(self.lbl_value, 0, Qt.AlignmentFlag.AlignBaseline)
        unit = QLabel("/ 100")
        unit.setObjectName("EtfCostKpiUnit")
        vrow.addWidget(unit, 0, Qt.AlignmentFlag.AlignBaseline)
        vrow.addStretch(1)
        lay.addLayout(vrow)
        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        self._factor_bars: dict[str, tuple[QLabel, MiniBar]] = {}
        self._factor_names = {
            "scale": "资金强度", "breadth": "参与广度",
            "persistence": "持续度", "quality": "证据质量",
        }
        for i, (key, name) in enumerate((("scale", "资金强度"), ("breadth", "参与广度"),
                                         ("persistence", "持续度"), ("quality", "证据质量"))):
            lb = QLabel(f"{name} —")
            lb.setObjectName("EtfCostKpiFoot")
            bar = MiniBar(height=4)
            grid.addWidget(lb, i // 2, (i % 2) * 2)
            grid.addWidget(bar, i // 2, (i % 2) * 2 + 1)
            self._factor_bars[key] = (lb, bar)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        lay.addStretch(1)
        self.lbl_foot = QLabel("规模=本轮振幅/滚动AUM · 广度=参与指数组占比 · 持续=阶段同向交易日占比")
        self.lbl_foot.setObjectName("EtfCostKpiFoot")
        self.lbl_foot.setWordWrap(True)
        lay.addWidget(self.lbl_foot)

    def set_data(self, label: str, score, factors: dict | None, conf_label: str = "",
                 foot: str = "") -> None:
        t = theme_tokens()
        self.lbl_label.setText(label)
        x = _num(score)
        self.lbl_value.setText("—" if x is None else f"{int(round(x))}")
        self.lbl_value.setStyleSheet(f"color:{qss_color(t.text)};")
        label = str(conf_label or "低置信")
        kind = {"全池确认": "strong", "组内确认": "group",
                "局部异动": "local"}.get(label, "low")
        soft, border, fg = _tag_style(label, kind, t)
        self.lbl_tag.setText(label)
        self.lbl_tag.setStyleSheet(
            f"background:{qss_color(soft)}; border:1px solid {qss_color(border)};"
            f" color:{qss_color(fg)}; border-radius:9px; padding:2px 8px;"
            " font-size:10.5px; font-weight:700;")
        fac = factors if isinstance(factors, dict) else {}
        for key, (lb, bar) in self._factor_bars.items():
            v = fac.get(key)
            vn = _num(v)
            name = self._factor_names.get(key, key)
            lb.setText(f"{name} {'—' if vn is None else int(round(vn))}")
            if vn is None:
                bar.set_value(0.0, t.track)
            else:
                bar.set_value(max(0.02, min(1.0, vn / 100.0)),
                              t.positive if key == "quality" else t.accent)
        if foot:
            self.lbl_foot.setText(str(foot))
        else:
            self.lbl_foot.setText("规模=本轮振幅/滚动AUM · 广度=参与指数组占比 · 持续=阶段同向交易日占比")


class ReflowKpiCard(QFrame):
    """回流比例：数值 + 强度条。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCostKpi")
        self.setProperty("tone", "accent")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 11)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.lbl_label = QLabel("回流比例")
        self.lbl_label.setObjectName("EtfCostKpiLabel")
        top.addWidget(self.lbl_label)
        top.addStretch(1)
        self.lbl_hint = QLabel("本轮净流入 ÷ |上一轮净流出|")
        self.lbl_hint.setObjectName("EtfCostKpiHint")
        top.addWidget(self.lbl_hint)
        lay.addLayout(top)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfCostKpiValue")
        lay.addWidget(self.lbl_value)
        self.bar = MiniBar(height=6)
        lay.addWidget(self.bar)
        lay.addStretch(1)
        self.lbl_foot = QLabel("首轮/上一轮无出货净流出显示 —")
        self.lbl_foot.setObjectName("EtfCostKpiFoot")
        self.lbl_foot.setWordWrap(True)
        lay.addWidget(self.lbl_foot)

    def set_data(self, label: str, ratio, foot: str = "") -> None:
        t = theme_tokens()
        self.lbl_label.setText(label)
        x = _num(ratio)
        self.lbl_value.setText(_decimal_plain_pct(x, 1) if x is not None else "—")
        self.lbl_value.setStyleSheet(f"color:{qss_code(_value_color('accent' if x is not None else 'muted', t))};")
        self.bar.set_value(min(1.0, max(0.0, (x or 0.0))), t.accent)
        if foot:
            self.lbl_foot.setText(str(foot))


def qss_code(value: str) -> str:
    return qss_color(value)


class RoundTimelineWidget(QWidget):
    """横向量化轮次时间轴：按轮次时长/固定最小宽绘制，点击切换。"""

    roundClicked = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rounds: list[dict] = []
        self._selected: int = 0
        self._segments: list[tuple[QRectF, int]] = []
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_rounds(self, rounds, selected_index: int | None = None) -> None:
        self._rounds = [dict(r) for r in (rounds or []) if isinstance(r, dict)]
        if selected_index is not None:
            self._selected = int(selected_index)
        elif self._rounds:
            self._selected = int(self._rounds[-1].get("index") or 0)
        n = max(1, len(self._rounds))
        gap = 4
        self.setFixedWidth(max(260, n * 110 + (n - 1) * gap))
        self.update()

    def set_selected(self, index: int) -> None:
        self._selected = int(index)
        self.update()

    @staticmethod
    def _ym(d: str) -> str:
        s = str(d or "")[:10]
        return f"{s[:4]}-{s[5:7]}" if len(s) >= 7 else s

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._segments = []
        if not self._rounds:
            p.setPen(QPen(to_qcolor(t.faint)))
            p.setFont(ui_font(11))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "暂无轮次")
            p.end()
            return
        n = len(self._rounds)
        gap = 4.0
        w = max(30.0, (self.width() - gap * (n - 1)) / max(1, n))
        y = 2.0
        h = self.height() - 4.0
        fm_title = QFontMetrics(ui_font(10, bold=True))
        fm_sub = QFontMetrics(ui_font(8))
        for i, r in enumerate(self._rounds):
            ridx = int(r.get("index") or 0)
            rect = QRectF(i * (w + gap), y, w, h)
            self._segments.append((rect, ridx))
            is_sel = ridx == self._selected
            completed = bool(r.get("completed"))
            if is_sel:
                bg, border, fg = t.accent_soft, t.accent, t.accent
            elif completed:
                bg, border, fg = t.surface_alt, t.border, t.muted
            else:
                bg, border, fg = t.accent_soft, t.accent_border, t.accent
            p.setPen(QPen(to_qcolor(border), 1.2 if is_sel else 1.0))
            p.setBrush(to_qcolor(bg))
            p.drawRoundedRect(rect, 7, 7)
            p.save()
            p.setClipRect(rect.adjusted(1, 1, -1, -1))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(to_qcolor(t.accent if not completed else t.faint))
            p.drawEllipse(int(round(rect.left() + 8)), int(round(rect.top() + 8)), 6, 6)
            inner_w = max(10, int(rect.width()) - 22)
            title = f"第 {ridx} 轮" + ("" if completed else " · 进行中")
            p.setFont(ui_font(10, bold=is_sel))
            p.setPen(QPen(to_qcolor(fg)))
            p.drawText(QRectF(rect.left() + 17, rect.top() + 3, inner_w, 15),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       fm_title.elidedText(title, Qt.TextElideMode.ElideRight, inner_w))
            sub = f"{self._ym(r.get('start'))} → {self._ym(r.get('end'))}"
            p.setFont(ui_font(8))
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(rect.left() + 8, rect.top() + 20, max(10, int(rect.width()) - 14), 14),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       fm_sub.elidedText(sub, Qt.TextElideMode.ElideRight, max(10, int(rect.width()) - 14)))
            p.restore()
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            x = float(event.position().x())
            for rect, ridx in self._segments:
                if rect.left() <= x <= rect.right():
                    self.roundClicked.emit(int(ridx))
                    break
        super().mousePressEvent(event)


class ExitDistributionBar(QWidget):
    """历史出金获利分布：P25~P75 带 + 中位线 + 当前轮浮盈标记（-10%~+50%）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._median = None
        self._p25 = None
        self._p75 = None
        self._current = None
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_data(self, median, p25, p75, current) -> None:
        self._median = _num(median)
        self._p25 = _num(p25)
        self._p75 = _num(p75)
        self._current = _num(current)
        self.update()

    @staticmethod
    def _pos(v: float) -> float:
        return max(0.0, min(1.0, (v * 100.0 + 10.0) / 60.0))

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        track_h = 24.0
        track = QRectF(0.0, 2.0, max(10.0, w), track_h)
        rad = track_h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.surface_alt))
        p.drawRoundedRect(track, rad, rad)
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(track, rad, rad)
        if self._p25 is not None and self._p75 is not None:
            x1 = self._pos(self._p25) * w
            x2 = self._pos(self._p75) * w
            band = QRectF(min(x1, x2), 2.0, max(2.0, abs(x2 - x1)), track_h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(to_qcolor(t.positive_soft))
            p.drawRoundedRect(band, 5, 5)
            p.setPen(QPen(to_qcolor(t.positive_border), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(band, 5, 5)
        if self._median is not None:
            xm = self._pos(self._median) * w
            p.setPen(QPen(to_qcolor(t.positive), 2.2))
            p.drawLine(int(round(xm)), int(track.top()), int(round(xm)), int(track.bottom()))
        if self._current is not None:
            xc = self._pos(self._current) * w
            p.setPen(QPen(to_qcolor(t.accent), 2.2))
            p.drawLine(int(round(xc)), int(track.top() - 3), int(round(xc)), int(track.bottom() + 3))
            p.setPen(QPen(to_qcolor(t.surface), 2))
            p.setBrush(to_qcolor(t.accent))
            p.drawEllipse(int(round(xc)) - 5, int(track.top() - 5), 10, 10)
        # 刻度
        p.setFont(ui_font(9))
        p.setPen(QPen(to_qcolor(t.faint)))
        fm = QFontMetrics(p.font())
        for tick in (-10, 0, 10, 20, 30, 40, 50):
            x = self._pos(tick / 100.0) * w
            txt = f"{tick:+d}%" if tick else "0%"
            tw = fm.horizontalAdvance(txt)
            if tick == -10:
                tx = 0.0
            elif tick == 50:
                tx = w - tw
            else:
                tx = x - tw / 2.0
            p.drawText(int(round(tx)), int(track.bottom()) + 15, txt)
        p.end()


class _CostRowFrame(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self._key = str(key)
        self.setObjectName("EtfCostRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
        super().mousePressEvent(event)


class CostGroupTable(QWidget):
    """指数组成本明细（只读；点击行展开成员 ETF 明细；本页无任何编辑入口）。"""

    _COLS = (
        ("指数组 / 成员", 1.65, "left"),
        ("本轮净流入", 1.15, "right"),
        ("浮盈亏", 0.95, "right"),
        ("成本偏离", 0.95, "right"),
        ("测算成本（NAV / VWAP / 区间）", 1.90, "left"),
        ("最新点位", 1.00, "right"),
        ("上一轮净流出", 1.20, "right"),
        ("回流比例", 1.05, "right"),
        ("置信度", 1.40, "left"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cost: dict = {}
        self._etfs: list[dict] = []
        self._expanded: set[str] = set()
        self.setObjectName("EtfCostTableWrap")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # header
        head = QFrame()
        head.setObjectName("EtfCostTableHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(8)
        for text, stretch, align in self._COLS:
            lb = QLabel(text)
            lb.setObjectName("EtfCostTh")
            lb.setAlignment(
                (Qt.AlignmentFlag.AlignRight if align == "right" else Qt.AlignmentFlag.AlignLeft)
                | Qt.AlignmentFlag.AlignVCenter)
            lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            hl.addWidget(lb, int(stretch * 100))
        lay.addWidget(head)
        self._rows_host = QWidget()
        self._rows_lay = QVBoxLayout(self._rows_host)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(0)
        lay.addWidget(self._rows_host)
        self.lbl_empty = QLabel("当前轮暂无可用成本明细（先刷新数据或检查池内份额覆盖）")
        self.lbl_empty.setObjectName("EtfEmpty")
        self.lbl_empty.setVisible(False)
        lay.addWidget(self.lbl_empty)

    def set_expanded(self, keys) -> None:
        self._expanded = {str(k) for k in (keys or [])}
        self._rebuild()

    def toggle(self, key: str) -> None:
        k = str(key)
        if k in self._expanded:
            self._expanded.discard(k)
        else:
            self._expanded.add(k)
        self._rebuild()

    def set_data(self, cost: dict, etfs: list[dict] | None = None,
                 expanded=None) -> None:
        self._cost = dict(cost or {})
        self._etfs = [dict(x) for x in (etfs if etfs is not None else self._cost.get("etfs") or [])]
        if expanded is not None:
            self._expanded = {str(k) for k in expanded}
        self._rebuild()

    def _clear(self) -> None:
        while self._rows_lay.count():
            it = self._rows_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _rebuild(self) -> None:
        self._clear()
        groups = list(self._cost.get("groups") or [])
        self.lbl_empty.setVisible(not groups)
        groups.sort(key=lambda g: float(g.get("net_inflow_yi") or 0.0), reverse=True)
        for g in groups:
            row = self._build_group_row(g)
            self._rows_lay.addWidget(row)
            gname = str(g.get("index_name") or "")
            if gname in self._expanded:
                self._rows_lay.addWidget(self._build_member_panel(g))
        self._rows_lay.addStretch(1)

    @staticmethod
    def _cell(text: str = "", align: str = "left", object_name: str = "EtfCostTd") -> QLabel:
        lb = QLabel(text)
        lb.setObjectName(object_name)
        lb.setAlignment(
            (Qt.AlignmentFlag.AlignRight if align == "right" else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignVCenter)
        lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        return lb

    def _build_group_row(self, g: dict) -> QWidget:
        t = theme_tokens()
        gname = str(g.get("index_name") or "")
        row = _CostRowFrame(gname)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(8)

        # 1 指数组 + 成员 badge + 展开箭头
        w0 = QWidget()
        h0 = QHBoxLayout(w0)
        h0.setContentsMargins(0, 0, 0, 0)
        h0.setSpacing(7)
        exp = QPushButton("▸" if gname not in self._expanded else "▾")
        exp.setObjectName("EtfCostExpandBtn")
        exp.setFixedSize(22, 22)
        exp.setCursor(Qt.CursorShape.PointingHandCursor)
        exp.setToolTip("展开/收起成员 ETF 明细（只读）")
        exp.clicked.connect(lambda _=False, k=gname: self.toggle(k))
        h0.addWidget(exp, 0, Qt.AlignmentFlag.AlignVCenter)
        name_box = QVBoxLayout()
        name_box.setSpacing(1)
        name_box.setContentsMargins(0, 0, 0, 0)
        nm = QLabel(gname or "—")
        nm.setObjectName("EtfCostGroupName")
        name_box.addWidget(nm)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(5)
        active = int(g.get("members_active") or 0)
        total = int(g.get("members_total") or 0)
        chip = QLabel(f"成员 {active}/{total}")
        chip.setObjectName("EtfCostMemberChip")
        chip.setProperty("full", "1" if (total and active >= total) else "0")
        meta_row.addWidget(chip)
        meta_row.addStretch(1)
        name_box.addLayout(meta_row)
        h0.addLayout(name_box, 1)
        w0.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        hl.addWidget(w0, int(self._COLS[0][1] * 100))

        # 2 净流入
        net = _num(g.get("net_inflow_yi"))
        lb_net = self._cell(_fmt_num(net, 2, signed=True), "right", "EtfCostTdStrong")
        lb_net.setStyleSheet(f"color:{qss_color(t.positive if (net or 0) >= 0 else t.negative)};")
        hl.addWidget(lb_net, int(self._COLS[1][1] * 100))

        # 3 浮盈亏
        pnl = _num(g.get("pnl_nav_yi"))
        lb_pnl = self._cell(_fmt_num(pnl, 2, signed=True), "right", "EtfCostTdStrong")
        lb_pnl.setStyleSheet(f"color:{qss_color(t.positive if (pnl or 0) >= 0 else t.negative)};")
        hl.addWidget(lb_pnl, int(self._COLS[2][1] * 100))

        # 4 成本偏离
        dev = _num(g.get("cost_dev_nav"))
        lb_dev = self._cell(_decimal_pct(dev, 2), "right", "EtfCostTdStrong")
        lb_dev.setStyleSheet(f"color:{qss_color(t.positive if (dev or 0) >= 0 else t.negative)};")
        if dev is None:
            gnet = _num(g.get("net_inflow_yi"))
            lb_dev.setToolTip(
                "该组本轮为净流出，成本偏离不适用" if (gnet is not None and gnet <= 0)
                else "该组本轮缺少 NAV 覆盖，数据不足")
        hl.addWidget(lb_dev, int(self._COLS[3][1] * 100))

        # 5 测算成本（指数点 NAV / VWAP / 区间）
        w4 = QWidget()
        v4 = QVBoxLayout(w4)
        v4.setContentsMargins(0, 0, 0, 0)
        v4.setSpacing(1)
        navp = _num(g.get("cost_nav_point"))
        vwp = _num(g.get("cost_vwap_point"))
        if navp is None and vwp is None:
            line1 = "—"
        else:
            line1 = f"NAV {_fmt_num(navp, 2)}  ·  VWAP {_fmt_num(vwp, 2)}"
        lb_cost1 = QLabel(line1)
        lb_cost1.setObjectName("EtfCostCostLine")
        v4.addWidget(lb_cost1)
        lo, hi = _num(g.get("cost_range_low")), _num(g.get("cost_range_high"))
        line2 = f"区间 {_fmt_num(lo, 2)} – {_fmt_num(hi, 2)}" if (lo is not None and hi is not None) else "区间 —"
        lb_cost2 = QLabel(line2)
        lb_cost2.setObjectName("EtfCostCostSub")
        v4.addWidget(lb_cost2)
        w4.setToolTip(f"点位来源：{g.get('point_source') or '—'} {g.get('point_code') or ''}".strip())
        w4.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        hl.addWidget(w4, int(self._COLS[4][1] * 100))

        # 6 最新点位
        lp = _num(g.get("latest_point"))
        hl.addWidget(self._cell(_fmt_num(lp, 2), "right", "EtfCostTdStrong"),
                     int(self._COLS[5][1] * 100))

        # 7 上一轮净流出
        prev_out = _num(g.get("prev_outflow_yi"))
        lb_prev = self._cell(_fmt_num(prev_out, 2, signed=True), "right", "EtfCostTd")
        if prev_out is not None and prev_out < 0:
            lb_prev.setStyleSheet(f"color:{qss_color(t.negative)};")
        hl.addWidget(lb_prev, int(self._COLS[6][1] * 100))

        # 8 回流比例 + 强度条
        rf = _num(g.get("reflux_ratio"))
        w7 = QWidget()
        h7 = QHBoxLayout(w7)
        h7.setContentsMargins(0, 0, 0, 0)
        h7.setSpacing(6)
        h7.addStretch(1)
        meter = MiniBar(width=42, height=6)
        if rf is not None:
            meter.set_value(max(0.02, min(1.0, rf)), t.accent)
        else:
            meter.set_value(0.0, t.track)
        h7.addWidget(meter)
        lb_rf = QLabel(_decimal_plain_pct(rf, 1) if rf is not None else "—")
        lb_rf.setObjectName("EtfCostTdStrong")
        lb_rf.setFixedWidth(44)
        lb_rf.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if rf is not None and rf > 1.0:
            lb_rf.setStyleSheet(f"color:{qss_color(t.accent)};")
        if rf is None:
            gnet = _num(g.get("net_inflow_yi"))
            lb_rf.setToolTip(
                "该组本轮无净流入或上一轮无出货净流出，回流比例不适用"
                if (gnet is not None and gnet <= 0)
                else "首轮/上一轮未完成出货或无数据，回流比例不适用")
        h7.addWidget(lb_rf)
        hl.addWidget(w7, int(self._COLS[7][1] * 100))

        # 9 置信度：分数 + 状态标签 + 微条
        cscore = _num(g.get("conf_score"))
        clabel = str(g.get("conf_label") or "低置信")
        ckind = str(g.get("conf_kind") or "low")
        w8 = QWidget()
        v8 = QVBoxLayout(w8)
        v8.setContentsMargins(0, 0, 0, 0)
        v8.setSpacing(3)
        top8 = QHBoxLayout()
        top8.setSpacing(6)
        lb_s = QLabel("—" if cscore is None else f"{int(round(cscore))}/100")
        lb_s.setObjectName("EtfCostConfScore")
        top8.addWidget(lb_s)
        top8.addStretch(1)
        tag = QLabel(clabel)
        tag.setObjectName("EtfCostTag")
        soft, border, fg = _tag_style(clabel, ckind, t)
        tag.setStyleSheet(
            f"background:{qss_color(soft)}; border:1px solid {qss_color(border)};"
            f" color:{qss_color(fg)}; border-radius:8px; padding:1px 6px;"
            " font-size:10px; font-weight:700;")
        top8.addWidget(tag)
        v8.addLayout(top8)
        bar = MiniBar(height=5)
        if cscore is None:
            bar.set_value(0.0, t.track)
        else:
            bar.set_value(max(0.02, min(1.0, cscore / 100.0)),
                          t.positive if ckind == "strong" else (
                              t.accent if ckind == "group" else (
                                  t.warning if ckind == "local" else t.faint)))
        v8.addWidget(bar)
        hl.addWidget(w8, int(self._COLS[8][1] * 100))
        row.clicked.connect(lambda k=gname: self.toggle(k))
        return row

    _MEMBER_COLS = (
        ("成员 ETF / 代码", 2.8, "left"),
        ("本轮净申购(亿)", 1.25, "right"),
        ("成本 NAV", 1.0, "right"),
        ("成本 VWAP", 1.0, "right"),
        ("成本区间", 1.75, "right"),
        ("最新 NAV", 1.0, "right"),
        ("置信度", 1.65, "left"),
        ("覆盖", 1.0, "right"),
    )

    def _build_member_panel(self, g: dict) -> QWidget:
        t = theme_tokens()
        gname = str(g.get("index_name") or "")
        panel = QFrame()
        panel.setObjectName("EtfCostMemberPanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 8, 16, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel(f"{gname} · 成员明细")
        title.setObjectName("EtfCostMemberTitle")
        head.addWidget(title)
        note = QLabel(f"{int(g.get('members_active') or 0)}/{int(g.get('members_total') or 0)} 有本轮净申购 · 只读")
        note.setObjectName("EtfCostMemberNote")
        head.addWidget(note)
        head.addStretch(1)
        pill = QLabel("只读 · 来自池配置")
        pill.setObjectName("EtfChip")
        head.addWidget(pill)
        lay.addLayout(head)

        members = [e for e in (getattr(self, "_etfs", None) or [])
                   if str(e.get("index_name") or "") == gname]
        members.sort(key=lambda e: float(e.get("net_inflow_yi") or 0.0), reverse=True)
        wrap = QFrame()
        wrap.setObjectName("EtfCostMemberTableWrap")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        head_row = QFrame()
        head_row.setObjectName("EtfCostMemberHead")
        hl = QHBoxLayout(head_row)
        hl.setContentsMargins(10, 6, 10, 6)
        hl.setSpacing(8)
        for label, stretch, align in self._MEMBER_COLS:
            lb = QLabel(label)
            lb.setObjectName("EtfCostMemberHeadTd")
            lb.setAlignment((Qt.AlignmentFlag.AlignRight if align == "right"
                             else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
            lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            hl.addWidget(lb, int(stretch * 100))
        wl.addWidget(head_row)
        for m in members:
            row = QFrame()
            row.setObjectName("EtfCostMemberRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 5, 10, 5)
            rl.setSpacing(8)
            # 1 名称 + 代码徽标
            w0 = QWidget()
            h0 = QHBoxLayout(w0)
            h0.setContentsMargins(0, 0, 0, 0)
            h0.setSpacing(6)
            nm = QLabel(str(m.get("name") or m.get("code") or "—"))
            nm.setObjectName("EtfCostMemberName")
            h0.addWidget(nm)
            cd = QLabel(str(m.get("code") or ""))
            cd.setObjectName("EtfCostMemberCode")
            h0.addWidget(cd)
            h0.addStretch(1)
            w0.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            rl.addWidget(w0, int(self._MEMBER_COLS[0][1] * 100))
            # 2 本轮净申购（红绿语义）
            net = _num(m.get("net_inflow_yi"))
            lb_net = QLabel(_fmt_num(net, 2, signed=True))
            lb_net.setObjectName("EtfCostMemberTdStrong")
            lb_net.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lb_net.setStyleSheet(
                f"color:{qss_color(t.positive if (net or 0) >= 0 else t.negative)};")
            rl.addWidget(lb_net, int(self._MEMBER_COLS[1][1] * 100))
            # 3 成本 NAV（核心成本优先）
            cnav = _num(m.get("cost_nav_core"))
            if cnav is None:
                cnav = _num(m.get("cost_nav"))
            lb_nav = QLabel(_fmt_num(cnav, 4))
            lb_nav.setObjectName("EtfCostMemberTdStrong")
            lb_nav.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lb_nav.setToolTip("核心成本（高置信日，NAV 口径）")
            rl.addWidget(lb_nav, int(self._MEMBER_COLS[2][1] * 100))
            # 4 成本 VWAP
            cvw = _num(m.get("cost_vwap_core"))
            if cvw is None:
                cvw = _num(m.get("cost_vwap"))
            lb_vw = QLabel(_fmt_num(cvw, 4))
            lb_vw.setObjectName("EtfCostMemberTd")
            lb_vw.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lb_vw.setToolTip("核心成本（高置信日，VWAP 二级成交口径）")
            rl.addWidget(lb_vw, int(self._MEMBER_COLS[3][1] * 100))
            # 5 成本区间
            lo, hi = _num(m.get("range_low")), _num(m.get("range_high"))
            rng = (f"{_fmt_num(lo, 2)} – {_fmt_num(hi, 2)}"
                   if (lo is not None and hi is not None) else "—")
            lb_rng = QLabel(rng)
            lb_rng.setObjectName("EtfCostMemberRange")
            lb_rng.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rl.addWidget(lb_rng, int(self._MEMBER_COLS[4][1] * 100))
            # 6 最新 NAV + 浮亏提示色
            latest_nav = _num(m.get("latest_nav"))
            dev = _num(m.get("cost_dev_nav"))
            lb_latest = QLabel(_fmt_num(latest_nav, 4))
            lb_latest.setObjectName("EtfCostMemberTdStrong")
            lb_latest.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if dev is not None:
                lb_latest.setStyleSheet(
                    f"color:{qss_color(t.positive if dev >= 0 else t.negative)};")
            rl.addWidget(lb_latest, int(self._MEMBER_COLS[5][1] * 100))
            # 7 置信度 分数 + 状态标签
            w6 = QWidget()
            h6 = QHBoxLayout(w6)
            h6.setContentsMargins(0, 0, 0, 0)
            h6.setSpacing(5)
            cscore = _num(m.get("conf_score"))
            clabel = str(m.get("conf_label") or "低置信")
            ckind = str(m.get("conf_kind") or "low")
            lb_sc = QLabel("—" if cscore is None else f"{int(round(cscore))}")
            lb_sc.setObjectName("EtfCostConfScore")
            h6.addWidget(lb_sc)
            tag = QLabel(clabel)
            tag.setObjectName("EtfCostTag")
            soft, border, fg = _tag_style(clabel, ckind, t)
            tag.setStyleSheet(
                f"background:{qss_color(soft)}; border:1px solid {qss_color(border)};"
                f" color:{qss_color(fg)}; border-radius:8px; padding:1px 6px;"
                " font-size:10px; font-weight:700;")
            h6.addWidget(tag)
            h6.addStretch(1)
            w6.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            rl.addWidget(w6, int(self._MEMBER_COLS[6][1] * 100))
            # 8 覆盖（净值覆盖率；缺失 —）
            nav_cov = _num(m.get("nav_coverage_pct"))
            lb_cov = QLabel(f"净值 {nav_cov:.0f}%" if nav_cov is not None else "—")
            lb_cov.setObjectName("EtfCostMemberTd")
            lb_cov.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rl.addWidget(lb_cov, int(self._MEMBER_COLS[7][1] * 100))
            wl.addWidget(row)
        lay.addWidget(wrap)
        return panel


class CostDailyChart(QWidget):
    """轮次下方日线窗口：全池累计净流入日线（与调整轮次曲线同源）。

    · 点击轮次/切换轮次 ⇒ 自动聚焦对应区间（带前后窗景 padding）；
    · 滚轮缩放（以鼠标位置为锚点）、按住拖动平移、双击回到选中轮区间；
    · 选中轮区间始终以橙色色带/边界线标注；若缩放/平移到视图外，
      顶部持续显示「第 N 轮在视图左/右侧 · 双击聚焦」且底部全览条始终保留色带；
    · 支持底部全览条点击/拖动定位（解决“一缩放就找不到轮次”）。
    """

    roundFocused = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dates: list[str] = []
        self._cums: list[float] = []
        self._rounds: list[dict] = []
        self._selected = 0
        self._view_lo = 0
        self._view_hi = 0
        self._dragging = False
        self._drag_x = 0.0
        self._drag_lo = 0
        self._drag_hi = 0
        self._ov_dragging = False
        self._bench_closes: dict[str, float] = {}
        self._bench_enabled: bool = True
        self._bench_name: str = "中证全指"
        self._bands: dict | None = None
        self.setFixedHeight(270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("滚轮缩放 · 拖动平移 · 双击聚焦当前轮")

    def _rects(self) -> tuple[QRectF, QRectF]:
        r = QRectF(self.rect())
        plot = r.adjusted(56, 18, -54, -66)
        overview = QRectF(plot.left(), plot.bottom() + 34, plot.width(), 16)
        return plot, overview

    def _selected_rec(self) -> dict | None:
        return next((r for r in self._rounds
                     if int(r.get("index") or 0) == int(self._selected or 0)), None)

    def _index_of(self, d: str) -> int:
        if not self._dates:
            return 0
        target = str(d or "")[:10]
        try:
            return self._dates.index(target)
        except ValueError:
            pass
        # 最近交易日
        try:
            import bisect
            pos = bisect.bisect_left(self._dates, target)
            if pos <= 0:
                return 0
            if pos >= len(self._dates):
                return len(self._dates) - 1
            return pos if self._dates[pos] == target else pos - 1
        except Exception:  # noqa: BLE001
            return max(0, len(self._dates) - 1)

    def set_data(self, curve, rounds, selected_index: int) -> None:
        pts = []
        for r in (curve or []):
            if not isinstance(r, dict):
                continue
            d = str(r.get("date") or "")[:10]
            c = r.get("cum_yi")
            if d and c is not None:
                pts.append((d, float(c)))
        pts.sort(key=lambda x: x[0])
        self._dates = [d for d, _c in pts]
        self._cums = [c for _d, c in pts]
        self._rounds = [dict(r) for r in (rounds or []) if isinstance(r, dict)]
        try:
            self._selected = int(selected_index or 0)
        except (TypeError, ValueError):
            self._selected = 0
        self._focus_selected()
        self.update()

    def set_bands(self, bands: dict | None) -> None:
        """设置选中轮次的累计净流入分界值（p10/p30/p70/p90），绘制 5 档背景色带。"""
        self._bands = dict(bands) if isinstance(bands, dict) else None
        self.update()

    def set_benchmark(self, benchmark: dict | None, enabled: bool | None = None) -> None:
        """设置可选叠加的指数基准（中证全指日收盘点位，右轴显示；缺失不绘制）。"""
        closes: dict[str, float] = {}
        if isinstance(benchmark, dict):
            self._bench_name = str(benchmark.get("name") or "中证全指")
            for rec in benchmark.get("series") or []:
                if not isinstance(rec, dict):
                    continue
                d = str(rec.get("date") or "")[:10]
                v = _num(rec.get("close"))
                if d and v is not None and v > 0:
                    closes[d] = float(v)
        self._bench_closes = closes
        if enabled is not None:
            self._bench_enabled = bool(enabled)
        self.update()

    def set_benchmark_enabled(self, on: bool) -> None:
        self._bench_enabled = bool(on)
        self.update()

    def has_benchmark(self) -> bool:
        return bool(self._bench_closes)

    def focus_round(self, round_index: int | None = None) -> None:
        if round_index is not None:
            try:
                self._selected = int(round_index)
            except (TypeError, ValueError):
                pass
        self._focus_selected()
        self.update()

    def _focus_selected(self) -> None:
        n = len(self._dates)
        if n == 0:
            self._view_lo = self._view_hi = 0
            return
        rec = self._selected_rec()
        if rec is None:
            self._view_lo, self._view_hi = 0, n - 1
            return
        s_i = self._index_of(str(rec.get("start") or "")[:10])
        e_i = self._index_of(str(rec.get("end") or "")[:10])
        if s_i > e_i:
            s_i, e_i = e_i, s_i
        span = max(1, e_i - s_i)
        pad = max(10, int(span * 0.28))
        lo = max(0, s_i - pad)
        hi = min(n - 1, e_i + pad)
        if hi - lo < min(20, n - 1):
            hi = min(n - 1, lo + min(20, n - 1))
            lo = max(0, hi - min(20, n - 1))
        self._view_lo, self._view_hi = int(lo), int(hi)

    def _span(self) -> int:
        return max(1, int(self._view_hi) - int(self._view_lo))

    def _x_of_index(self, idx: float, plot: QRectF | None = None) -> float:
        rect = plot or self._rects()[0]
        lo, hi = int(self._view_lo), int(self._view_hi)
        span = max(1, hi - lo)
        return rect.left() + ((float(idx) - lo) / span) * rect.width()

    def _set_view(self, lo: float, hi: float) -> None:
        n = len(self._dates)
        if n <= 1:
            self._view_lo = self._view_hi = 0
            return
        span = max(2.0, min(float(n - 1), float(hi) - float(lo)))
        lo = float(lo)
        hi = lo + span
        if lo < 0:
            lo, hi = 0.0, span
        if hi > n - 1:
            hi = float(n - 1)
            lo = max(0.0, hi - span)
        self._view_lo = int(round(lo))
        self._view_hi = int(round(hi))
        if self._view_hi <= self._view_lo:
            self._view_hi = min(n - 1, self._view_lo + 1)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.surface_alt))
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        if not self._dates:
            p.setPen(QPen(to_qcolor(t.faint)))
            p.setFont(ui_font(11))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "暂无累计净流入日线数据")
            p.end()
            return
        plot, overview = self._rects()
        n = len(self._dates)
        lo, hi = int(self._view_lo), int(self._view_hi)
        if hi <= lo:
            lo, hi = 0, max(1, n - 1)
            self._view_lo, self._view_hi = lo, hi
        view_cums = self._cums[lo:hi + 1]
        cmin, cmax = min(view_cums), max(view_cums)
        if cmax - cmin < 1e-6:
            cmax = cmin + 1.0
        pad = (cmax - cmin) * 0.10
        cmin -= pad
        cmax += pad

        def y_of(val: float) -> float:
            return plot.bottom() - (val - cmin) / max(1e-9, cmax - cmin) * plot.height()

        # 分位色带（选中轮次内累计净流入 p10/p30/p70/p90 → 极低/较低/中性/较高/极高）
        if self._bands:
            raw = []
            for key in ("p10", "p30", "p70", "p90"):
                v = _num(self._bands.get(key))
                raw.append(v)
            if all(v is not None for v in raw):
                clamped = sorted(min(cmax, max(cmin, float(v))) for v in raw)
                edges = [cmin, *clamped, cmax]
                smooth = [edges[0]]
                for ev in edges[1:]:
                    smooth.append(max(smooth[-1], ev))
                band_keys = ("extlow", "low", "mid", "high", "exthigh")
                for i in range(5):
                    y_hi = y_of(smooth[i + 1])
                    y_lo = y_of(smooth[i])
                    top = min(y_hi, y_lo)
                    height = abs(y_lo - y_hi)
                    if height < 0.5:
                        continue
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(band_soft_qcolor(band_keys[i], t))
                    p.drawRect(QRectF(plot.left(), top, plot.width(), height))

        # 网格 + 零轴
        p.setFont(ui_font(9))
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = plot.top() + frac * plot.height()
            p.setPen(QPen(to_qcolor(t.border), 1, Qt.PenStyle.DashLine if frac == 0.5 else Qt.PenStyle.SolidLine))
            p.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
            val = cmin + (1.0 - frac) * (cmax - cmin)
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(0, y - 7, plot.left() - 8, 14),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       f"{val:,.0f}")
        if cmin < 0 < cmax:
            y0 = y_of(0.0)
            p.setPen(QPen(to_qcolor(t.border_strong), 1, Qt.PenStyle.DashLine))
            p.drawLine(int(plot.left()), int(y0), int(plot.right()), int(y0))

        # 选中轮区间色带（始终在数据坐标；视图外时顶部给方向提示）
        rec = self._selected_rec()
        if rec is not None:
            s_i = self._index_of(str(rec.get("start") or "")[:10])
            e_i = self._index_of(str(rec.get("end") or "")[:10])
            if s_i > e_i:
                s_i, e_i = e_i, s_i
            ridx = int(rec.get("index") or 0)
            r_start = str(rec.get("start") or "")[:10]
            r_end = str(rec.get("end") or "")[:10]
            if e_i >= lo and s_i <= hi:
                cx1 = self._x_of_index(max(lo, s_i), plot)
                cx2 = self._x_of_index(min(hi, e_i), plot)
                band = QRectF(cx1, plot.top(), max(2.0, cx2 - cx1), plot.height())
                p.setPen(Qt.PenStyle.NoPen)
                col = to_qcolor(t.heat_soft)
                col.setAlpha(130)
                p.setBrush(col)
                p.drawRect(band)
                for x in (cx1, cx2):
                    p.setPen(QPen(to_qcolor(t.heat), 1.4, Qt.PenStyle.DashLine))
                    p.drawLine(int(x), int(plot.top()), int(x), int(plot.bottom()))
                p.setFont(ui_font(9, bold=True))
                p.setPen(QPen(to_qcolor(t.heat_text)))
                label = f"第 {ridx} 轮 · {r_start[5:]} → {r_end[5:]}"
                fm = QFontMetrics(p.font())
                tw = fm.horizontalAdvance(label) + 12
                lx = min(max(plot.left() + 4, cx1 + 4), max(plot.left() + 4, plot.right() - tw - 4))
                ly = plot.top() + 5
                pill = QRectF(lx, ly, tw, 18)
                p.setPen(QPen(to_qcolor(t.heat_border), 1))
                p.setBrush(to_qcolor(t.heat_soft))
                p.drawRoundedRect(pill, 5, 5)
                p.setPen(QPen(to_qcolor(t.heat_text)))
                p.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), label)
            else:
                side = "左侧" if e_i < lo else "右侧"
                text = f"第 {ridx} 轮区间在视图{side} · 双击聚焦当前轮"
                p.setFont(ui_font(9, bold=True))
                fm = QFontMetrics(p.font())
                tw = fm.horizontalAdvance(text) + 14
                pill = QRectF(plot.left() + 6, plot.top() + 5, tw, 20)
                p.setPen(QPen(to_qcolor(t.heat_border), 1))
                p.setBrush(to_qcolor(t.heat_soft))
                p.drawRoundedRect(pill, 6, 6)
                p.setPen(QPen(to_qcolor(t.heat_text)))
                p.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), text)

        # 曲线（只画视图内，采样）
        view_idx = list(range(lo, hi + 1))
        stride = max(1, len(view_idx) // 800)
        sampled = view_idx[::stride]
        if sampled and sampled[-1] != hi:
            sampled.append(hi)
        path = QPainterPath()
        xs = [self._x_of_index(i, plot) for i in sampled]
        ys = [y_of(self._cums[i]) for i in sampled]
        if xs:
            path.moveTo(xs[0], ys[0])
            for x, y in zip(xs[1:], ys[1:]):
                path.lineTo(x, y)
        p.setPen(QPen(to_qcolor(t.positive), 2.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        # 中证全指基准叠加（右轴，可选开关；缺失/跨长假不硬连）
        if self._bench_enabled and self._bench_closes and plot.width() > 10:
            import bisect as _bisect
            keys = sorted(self._bench_closes)
            pts_b: list[tuple[int, float]] = []
            for i in range(lo, hi + 1):
                d = self._dates[i]
                pos = _bisect.bisect_right(keys, d) - 1
                if pos < 0:
                    continue
                kd = keys[pos]
                if kd > d:
                    continue
                try:
                    gap = abs(int(d.replace("-", "")) - int(kd.replace("-", "")))
                except ValueError:
                    gap = 99
                if gap > 15:
                    continue
                pts_b.append((i, self._bench_closes[kd]))
            if len(pts_b) >= 2:
                bvals = [v for _i, v in pts_b]
                bmin, bmax = min(bvals), max(bvals)
                if bmax - bmin < 1e-9:
                    bmax = bmin + 1.0
                bpad = (bmax - bmin) * 0.08
                bmin -= bpad
                bmax += bpad

                def by_val(v: float) -> float:
                    return plot.bottom() - (v - bmin) / max(1e-9, bmax - bmin) * plot.height()

                bpath = QPainterPath()
                bpath.moveTo(self._x_of_index(pts_b[0][0], plot), by_val(pts_b[0][1]))
                for bi, bv in pts_b[1:]:
                    bpath.lineTo(self._x_of_index(bi, plot), by_val(bv))
                p.setPen(QPen(to_qcolor(t.accent), 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(bpath)
                p.setFont(ui_font(8))
                fm_b = QFontMetrics(p.font())
                for frac_b in (0.0, 0.5, 1.0):
                    val = bmin + (1.0 - frac_b) * (bmax - bmin)
                    yy = plot.top() + frac_b * plot.height()
                    p.setPen(QPen(to_qcolor(t.accent)))
                    p.drawText(QRectF(plot.right() + 5, yy - 7, 46, 14),
                               int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                               fm_b.elidedText(f"{val:,.0f}", Qt.TextElideMode.ElideRight, 46))
                label = f"{self._bench_name} {pts_b[-1][1]:,.2f}"
                p.setFont(ui_font(9, bold=True))
                fm_l = QFontMetrics(p.font())
                tw = fm_l.horizontalAdvance(label) + 16
                pill = QRectF(plot.right() - tw - 4, plot.top() + 5, tw, 18)
                p.setPen(QPen(to_qcolor(t.accent_border), 1))
                p.setBrush(to_qcolor(t.accent_soft))
                p.drawRoundedRect(pill, 5, 5)
                p.setPen(QPen(to_qcolor(t.accent)))
                p.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), label)

        # X 日期刻度
        p.setPen(QPen(to_qcolor(t.faint)))
        p.setFont(ui_font(9))
        fm = QFontMetrics(p.font())
        v_dates = self._dates[lo:hi + 1]
        ticks = 3 if plot.width() < 520 else 5
        last_right = -1e9
        for k in range(ticks):
            idx = int(round((len(v_dates) - 1) * k / max(1, ticks - 1))) if ticks > 1 else 0
            txt = v_dates[idx]
            tw = fm.horizontalAdvance(txt)
            x = self._x_of_index(lo + idx, plot)
            if k == 0:
                tx, align = plot.left(), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            elif k == ticks - 1:
                tx, align = plot.right() - tw, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            else:
                tx, align = x - tw / 2.0, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            if tx <= last_right:
                continue
            last_right = tx + tw
            p.drawText(QRectF(tx, plot.bottom() + 6, tw + 2, 15), align, txt)

        # 底部全览条（全历史 + 选中轮色带 + 当前视口框）
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(to_qcolor(t.surface))
        p.drawRoundedRect(overview, 4, 4)
        if n > 1:
            all_min, all_max = min(self._cums), max(self._cums)
            if all_max - all_min < 1e-6:
                all_max = all_min + 1.0
            path_all = QPainterPath()
            st = max(1, n // 600)
            for j, i in enumerate(list(range(0, n, st)) + ([n - 1] if (n - 1) % st else [])):
                xx = overview.left() + (i / (n - 1)) * overview.width()
                yy = overview.bottom() - 2 - (self._cums[i] - all_min) / (all_max - all_min) * (overview.height() - 4)
                if j == 0:
                    path_all.moveTo(xx, yy)
                else:
                    path_all.lineTo(xx, yy)
            p.setPen(QPen(to_qcolor(t.positive), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path_all)
            if rec is not None:
                s_i = self._index_of(str(rec.get("start") or "")[:10])
                e_i = self._index_of(str(rec.get("end") or "")[:10])
                if s_i > e_i:
                    s_i, e_i = e_i, s_i
                x1 = overview.left() + (s_i / (n - 1)) * overview.width()
                x2 = overview.left() + (e_i / (n - 1)) * overview.width()
                col = to_qcolor(t.heat_soft)
                col.setAlpha(180)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawRect(QRectF(min(x1, x2), overview.top() + 1,
                                  max(2.0, abs(x2 - x1)), overview.height() - 2))
            vx1 = overview.left() + (lo / (n - 1)) * overview.width()
            vx2 = overview.left() + (hi / (n - 1)) * overview.width()
            vcol = to_qcolor(t.accent)
            vcol.setAlpha(46)
            p.setPen(QPen(to_qcolor(t.accent), 1.4))
            p.setBrush(vcol)
            p.drawRect(QRectF(min(vx1, vx2), overview.top(), max(3.0, abs(vx2 - vx1)), overview.height()))
        p.end()

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self._dates:
            return
        plot, _overview = self._rects()
        if not plot.contains(event.position()):
            event.ignore()
            return
        delta = event.angleDelta().y()
        if not delta:
            return
        n = len(self._dates)
        span = self._span()
        min_span = max(8, int(n * 0.01))
        factor = 0.80 if delta > 0 else 1.25
        new_span = max(min_span, min(max(min_span, n - 1), span * factor))
        frac = max(0.0, min(1.0, (float(event.position().x()) - plot.left()) / max(1.0, plot.width())))
        anchor = self._view_lo + frac * span
        new_lo = anchor - frac * new_span
        self._set_view(new_lo, new_lo + new_span)
        self.update()
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or not self._dates:
            super().mousePressEvent(event)
            return
        plot, overview = self._rects()
        pos = event.position()
        n = len(self._dates)
        if overview.contains(pos) and overview.width() > 0:
            self._ov_dragging = True
            frac = max(0.0, min(1.0, (float(pos.x()) - overview.left()) / overview.width()))
            span = self._span()
            center = frac * (n - 1)
            self._set_view(center - span / 2.0, center + span / 2.0)
            self.update()
            event.accept()
            return
        if plot.contains(pos):
            self._dragging = True
            self._drag_x = float(pos.x())
            self._drag_lo = int(self._view_lo)
            self._drag_hi = int(self._view_hi)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        plot, overview = self._rects()
        pos = event.position()
        n = len(self._dates)
        if self._ov_dragging and n > 1:
            frac = max(0.0, min(1.0, (float(pos.x()) - overview.left()) / max(1.0, overview.width())))
            span = self._span()
            center = frac * (n - 1)
            self._set_view(center - span / 2.0, center + span / 2.0)
            self.update()
            return
        if self._dragging and n > 1:
            dx = float(pos.x()) - self._drag_x
            span = self._drag_hi - self._drag_lo
            shift = -dx / max(1.0, plot.width()) * span
            new_lo = self._drag_lo + shift
            new_hi = self._drag_hi + shift
            if new_lo < 0:
                new_lo, new_hi = 0.0, float(span)
            if new_hi > n - 1:
                new_hi = float(n - 1)
                new_lo = max(0.0, new_hi - span)
            self._set_view(new_lo, new_hi)
            self.update()
            return
        if plot.contains(pos) or overview.contains(pos):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._dragging = False
        self._ov_dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._focus_selected()
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
