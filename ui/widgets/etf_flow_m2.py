"""国家队跟踪 M2 组件：摘要卡 / 双向强度条 / 归一化份额折线图 / 可点选图例。

- 颜色全部来自 `ui.theme.theme_tokens()`，不写死 hex；
- 折线图按项目规范自绘（QPainter + 开源字体栈），不引入新绘图管线；
- 字体/对齐统一用 `ui.widgets.styles.ui_font` 与基线/垂直居中布局。
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QFontMetrics, QPainter, QPainterPath, QPen)
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy,
                             QVBoxLayout, QWidget)

from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import qss_color, to_qcolor
from ui.widgets.styles import ui_font

__all__ = [
    "M2SummaryCard", "RatioMeter", "TrendLineChart", "TrendLegendItem",
    "dash_style",
]


def dash_style(name: str) -> Qt.PenStyle:
    return {
        "solid": Qt.PenStyle.SolidLine,
        "dash": Qt.PenStyle.DashLine,
        "dot": Qt.PenStyle.DotLine,
        "dashdot": Qt.PenStyle.DashDotLine,
        "dashdotdot": Qt.PenStyle.DashDotDotLine,
    }.get(str(name or "solid").lower(), Qt.PenStyle.SolidLine)


def _fmt_value(v) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):,.1f}"
    except (TypeError, ValueError):
        return "—"


class RatioMeter(QWidget):
    """以 0 为中线的双向强度条（正=绿，负=红）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ratio: float | None = None
        self._scale = 0.40
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_ratio(self, ratio: float | None, scale: float = 0.40) -> None:
        try:
            self._ratio = None if ratio is None else float(ratio)
        except (TypeError, ValueError):
            self._ratio = None
        try:
            self._scale = max(0.05, float(scale or 0.40))
        except (TypeError, ValueError):
            self._scale = 0.40
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        rad = r.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.track))
        p.drawRoundedRect(r, rad, rad)
        cx = r.width() / 2.0
        p.setPen(QPen(to_qcolor(t.border_strong), 1))
        p.drawLine(int(round(cx)), 0, int(round(cx)), r.height())
        if self._ratio is not None and r.width() > 2:
            frac = min(1.0, abs(self._ratio) / self._scale)
            half = frac * (r.width() / 2.0)
            if half > 0:
                color = to_qcolor(t.positive if self._ratio >= 0 else t.negative)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                if self._ratio >= 0:
                    rect = QRectF(cx, 0, half, r.height())
                else:
                    rect = QRectF(cx - half, 0, half, r.height())
                p.drawRoundedRect(rect, rad, rad)
        p.end()


class M2SummaryCard(QFrame):
    """高对比摘要卡：顶部语义色条 + 大数字 + 箭头 + 可选 0 轴强度条/胶囊。"""

    def __init__(self, label: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("EtfM2Card")
        self.setProperty("tone", "neutral")
        self.setMinimumHeight(116)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 13, 16, 12)
        lay.setSpacing(4)

        self.lbl_label = QLabel(label)
        self.lbl_label.setObjectName("EtfM2Label")
        lay.addWidget(self.lbl_label)

        self._value_wrap = QWidget()
        self._value_wrap.setFixedHeight(42)
        vrow = QHBoxLayout(self._value_wrap)
        vrow.setContentsMargins(0, 0, 0, 0)
        vrow.setSpacing(5)
        vrow.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_arrow = QLabel("")
        self.lbl_arrow.setObjectName("EtfM2Arrow")
        self.lbl_arrow.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        vrow.addWidget(self.lbl_arrow)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfM2Value")
        self.lbl_value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        vrow.addWidget(self.lbl_value)
        self.lbl_unit = QLabel("")
        self.lbl_unit.setObjectName("EtfM2Unit")
        self.lbl_unit.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        vrow.addWidget(self.lbl_unit)
        self.lbl_pill = QLabel("")
        self.lbl_pill.setObjectName("EtfM2Pill")
        self.lbl_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_pill.setVisible(False)
        vrow.addWidget(self.lbl_pill)
        vrow.addStretch(1)
        lay.addWidget(self._value_wrap)

        self.meter = RatioMeter()
        self.meter.setVisible(False)
        lay.addWidget(self.meter)
        lay.addStretch(1)

        self.lbl_foot = QLabel("—")
        self.lbl_foot.setObjectName("EtfM2Foot")
        self.lbl_foot.setWordWrap(True)
        lay.addWidget(self.lbl_foot)

    def _tone_name(self, tone: str) -> str:
        return tone if tone in ("accent", "positive", "negative", "neutral") else "neutral"

    def _apply_tone(self, tone: str) -> None:
        name = self._tone_name(tone)
        self.setProperty("tone", name)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _tone_fg(self, tone: str, t) -> str:
        return {
            "positive": t.positive,
            "negative": t.negative,
            "accent": t.accent,
            "neutral": t.text,
        }.get(self._tone_name(tone), t.text)

    def set_data(self, label: str, value_text: str, unit: str = "",
                 foot: str = "—", tone: str = "neutral", arrow: str = "",
                 value_tone: str | None = None,
                 meter: float | None = None, meter_scale: float = 0.40) -> None:
        t = theme_tokens()
        self.lbl_label.setText(label)
        self._apply_tone(tone)
        if value_tone is not None:
            vt = self._tone_name(value_tone)
        elif self._tone_name(tone) in ("positive", "negative"):
            vt = self._tone_name(tone)
        else:
            vt = "neutral"
        fg = self._tone_fg(vt, t)
        self.lbl_arrow.setVisible(bool(arrow))
        self.lbl_arrow.setText(arrow)
        self.lbl_arrow.setStyleSheet(f"color:{qss_color(fg)};")
        self.lbl_value.setVisible(True)
        self.lbl_value.setText(value_text)
        self.lbl_value.setStyleSheet(f"color:{qss_color(fg)};")
        self.lbl_unit.setVisible(bool(unit))
        self.lbl_unit.setText(unit)
        self.lbl_pill.setVisible(False)
        self.meter.setVisible(meter is not None)
        if meter is not None:
            self.meter.set_ratio(meter, meter_scale)
        self.lbl_foot.setText(foot)

    def set_pill(self, label: str, text: str, tone: str, foot: str = "—") -> None:
        t = theme_tokens()
        name = self._tone_name(tone)
        self.lbl_label.setText(label)
        self._apply_tone(name)
        self.lbl_arrow.setVisible(False)
        self.lbl_value.setVisible(False)
        self.lbl_unit.setVisible(False)
        self.meter.setVisible(False)
        soft = {"positive": t.positive_soft, "negative": t.negative_soft,
                "accent": t.accent_soft}.get(name, t.surface_alt)
        border = {"positive": t.positive_border, "negative": t.negative_border,
                  "accent": t.accent_border}.get(name, t.border)
        fg = {"positive": t.positive, "negative": t.negative,
              "accent": t.accent}.get(name, t.muted)
        self.lbl_pill.setText(text)
        self.lbl_pill.setStyleSheet(
            f"background:{qss_color(soft)}; border:1px solid {qss_color(border)};"
            f" color:{qss_color(fg)}; border-radius:15px; padding:4px 12px;"
            " font-size:14px; font-weight:800;")
        self.lbl_pill.setVisible(True)
        self.lbl_foot.setText(foot)


class _LineSwatch(QWidget):
    def __init__(self, color: str, dash: str = "solid", parent=None):
        super().__init__(parent)
        self._color = color
        self._dash = dash
        self.setFixedSize(24, 10)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(to_qcolor(self._color), 2.6)
        pen.setStyle(dash_style(self._dash))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        y = self.height() / 2.0
        p.drawLine(QPointF(1, y), QPointF(self.width() - 1, y))
        p.end()


class TrendLegendItem(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, key: str, name: str, color: str, dash: str = "solid",
                 latest_text: str = "", hidden: bool = False, parent=None):
        super().__init__(parent)
        self._key = key
        self.setObjectName("EtfLegendItem")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{name}：点击隐藏/显示")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(6)
        lay.addWidget(_LineSwatch(color, dash))
        self.lbl_name = QLabel(name)
        self.lbl_name.setObjectName("EtfLegendName")
        lay.addWidget(self.lbl_name)
        self.lbl_value = QLabel(latest_text, self)
        self.lbl_value.setObjectName("EtfLegendValue")
        self.lbl_value.setStyleSheet(f"color:{qss_color(color)};")
        # ★顺序铁律：必须先 addWidget（拿到父件）再 setVisible —— 旧写法在无父件时
        #   setVisible(True) 会把 QLabel 当成独立顶层窗口弹一下（用户看到的小白窗）。
        lay.addWidget(self.lbl_value)
        self.lbl_value.setVisible(bool(latest_text))
        # ★2026-12-19：不再挂 QGraphicsOpacityEffect（Qt 6.11.2 下 graphics effect
        #   参与绘制曾在 CI 触发原生崩溃，与 download_bar/queue_panel 同一类坑）；
        #   隐藏态改用文字颜色透明度表达，渲染路径与普通 QLabel 完全一致。
        self._color = str(color or "")
        self._apply_hidden_style(bool(hidden))

    def _apply_hidden_style(self, hidden: bool) -> None:
        t = theme_tokens()
        self.lbl_name.setStyleSheet(
            f"color:{qss_color(t.muted if hidden else t.text_secondary)};")
        col = to_qcolor(self._color, t.chart_1)
        col.setAlphaF(0.35 if hidden else 1.0)
        self.lbl_value.setStyleSheet(
            f"color: rgba({col.red()},{col.green()},{col.blue()},{col.alpha()});")

    def set_hidden_state(self, hidden: bool) -> None:
        self._apply_hidden_style(bool(hidden))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
        super().mousePressEvent(event)


class TrendLineChart(QWidget):
    """多组归一化份额折线图：网格/坐标/折线/末端圆点/悬停竖线 + 读数信号。"""

    hovered = pyqtSignal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dates: list[str] = []
        self._series: list[dict] = []
        self._hidden: set[str] = set()
        self._hover_idx = -1
        self._plot_rect = QRectF()
        self.setMinimumHeight(330)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMouseTracking(True)

    def set_data(self, dates, series) -> None:
        self._dates = [str(d) for d in (dates or [])]
        self._series = list(series or [])
        self._hover_idx = -1
        self.update()

    def set_hidden(self, hidden) -> None:
        self._hidden = set(hidden or ())
        self.update()

    def _visible(self) -> list[dict]:
        out = []
        for s in self._series:
            if str(s.get("key")) in self._hidden:
                continue
            vals = s.get("values") or []
            if any(v is not None for v in vals):
                out.append(s)
        return out

    @staticmethod
    def _nice_ticks(lo: float, hi: float, count: int = 4) -> list[float]:
        if lo != lo or hi != hi or not (lo < float("inf")) or not (hi < float("inf")):
            return [0.0, 1.0]
        if hi <= lo:
            lo, hi = lo - 1.0, hi + 1.0
        span = hi - lo
        step0 = span / max(1, count)
        import math
        mag = 10 ** math.floor(math.log10(step0)) if step0 > 0 else 1.0
        norm = step0 / mag
        step = mag * (1 if norm <= 1 else 2 if norm <= 2 else 5 if norm <= 5 else 10)
        start = math.floor(lo / step) * step
        ticks = []
        v = start
        while v <= hi + step * 0.5:
            ticks.append(round(v, 6))
            v += step
            if len(ticks) > 12:
                break
        return ticks or [lo, hi]

    def _calc_plot_rect(self) -> QRectF:
        left, right, top, bottom = 64.0, 22.0, 16.0, 34.0
        w = max(10.0, self.width() - left - right)
        h = max(10.0, self.height() - top - bottom)
        return QRectF(left, top, w, h)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dates = self._dates
        series = self._visible()
        if not dates or not series:
            p.setFont(ui_font(12))
            p.setPen(QPen(to_qcolor(t.muted)))
            msg = "请选择至少一个分组并添加成分" if self._series else "暂无足够的份额历史数据"
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), msg)
            p.end()
            self._plot_rect = QRectF()
            return
        plot = self._calc_plot_rect()
        self._plot_rect = plot
        vals: list[float] = []
        for s in series:
            for v in s.get("values") or []:
                if v is not None:
                    try:
                        vals.append(float(v))
                    except (TypeError, ValueError):
                        pass
        if not vals:
            p.end()
            return
        lo, hi = min(vals), max(vals)
        pad = (hi - lo) * 0.08 or 1.0
        ticks = self._nice_ticks(lo - pad, hi + pad, 4)
        y_min = min(ticks[0], lo - pad)
        y_max = max(ticks[-1], hi + pad)
        n = len(dates)

        def xs(i: int) -> float:
            return plot.center().x() if n <= 1 else plot.left() + plot.width() * i / (n - 1)

        def ys(v: float) -> float:
            return plot.bottom() - plot.height() * (v - y_min) / (y_max - y_min or 1.0)

        # 网格与 y 轴标签
        p.setFont(ui_font(11))
        fm = QFontMetrics(p.font())
        for tick in ticks:
            y = ys(float(tick))
            p.setPen(QPen(to_qcolor(t.track), 1))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QPen(to_qcolor(t.muted)))
            label = f"{float(tick):,.0f}"
            rect = QRectF(0, y - 9, plot.left() - 10, 18)
            p.drawText(rect, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), label)
        p.setPen(QPen(to_qcolor(t.border_strong), 1.2))
        p.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))

        # x 轴标签（最多 5 个）
        idxs = sorted({0, (n - 1) // 4, (n - 1) // 2, (n - 1) * 3 // 4, n - 1})
        for i in idxs:
            if 0 <= i < n:
                x = xs(i)
                label = dates[i][5:] if len(dates[i]) >= 10 else dates[i]
                rect = QRectF(x - 34, plot.bottom() + 8, 68, 18)
                p.setPen(QPen(to_qcolor(t.muted)))
                p.drawText(rect, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), label)

        # 折线
        for s in series:
            color = to_qcolor(str(s.get("color") or t.accent))
            pen = QPen(color, 3.0)
            pen.setStyle(dash_style(str(s.get("dash") or "solid")))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            started = False
            vals_s = s.get("values") or []
            last_point = None
            for i, v in enumerate(vals_s):
                if v is None:
                    started = False
                    continue
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    started = False
                    continue
                pt = QPointF(xs(i), ys(fv))
                if started:
                    path.lineTo(pt)
                else:
                    path.moveTo(pt)
                    started = True
                last_point = pt
            p.drawPath(path)
            if last_point is not None:
                p.setPen(QPen(to_qcolor(t.surface), 1.8))
                p.setBrush(color)
                p.drawEllipse(last_point, 4.2, 4.2)

        # 悬停竖线与点
        if 0 <= self._hover_idx < n:
            x = xs(self._hover_idx)
            pen = QPen(to_qcolor(t.muted), 1.2)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            for s in series:
                vals_s = s.get("values") or []
                if self._hover_idx < len(vals_s) and vals_s[self._hover_idx] is not None:
                    try:
                        fv = float(vals_s[self._hover_idx])
                    except (TypeError, ValueError):
                        continue
                    p.setPen(QPen(to_qcolor(t.surface), 1.5))
                    p.setBrush(to_qcolor(str(s.get("color") or t.accent)))
                    p.drawEllipse(QPointF(x, ys(fv)), 3.8, 3.8)
        p.end()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        dates = self._dates
        if not dates:
            return
        plot = self._plot_rect
        if plot.width() <= 0:
            plot = self._calc_plot_rect()
        x = float(event.position().x())
        n = len(dates)
        if n <= 1:
            idx = 0
        else:
            idx = int(round((x - plot.left()) / plot.width() * (n - 1)))
        idx = max(0, min(n - 1, idx))
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
            items = []
            for s in self._visible():
                vals_s = s.get("values") or []
                v = vals_s[idx] if idx < len(vals_s) else None
                items.append((str(s.get("name") or ""), _fmt_value(v),
                              str(s.get("color") or "")))
            self.hovered.emit(dates[idx], items)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        self.hovered.emit("", [])
        super().leaveEvent(event)
