"""指数详情页自绘图表（★2.46 / INDEX-VALUATION S2）。

- `IndexQuoteChart`：日线收盘走势（面积 + 折线 + 悬停）；
- `IndexMetricChart`：估值走势 / ROE 通用图（5 档分位背景带 + 主曲线 + 可选叠加：
  收盘价右轴 / 区间均值 / ±1σ / 70日均线 + 悬停）；
- `IndexPerformanceChart`：指数业绩（净值/回撤 + 100 基准虚线 + 悬停）；
- `IndexDonutChart`：申万一级行业权重环图（无数据不画假环）。
所有颜色实时读 `ui.theme.theme_tokens()`（浅/深主题切换后 `update()` 即跟随）；
字体统一走 `ui.widgets.styles.ui_font`；不引入第三方绘图库。
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from core.index_valuation_detail import fmt_num, fmt_signed, percentile_rank
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import to_qcolor
from ui.widgets.index_val_parts import band_color, band_soft_qcolor
from ui.widgets.styles import ui_font

__all__ = ["IndexQuoteChart", "IndexMetricChart", "IndexPerformanceChart",
           "IndexDonutChart", "detail_palette"]

_ALIGN_L = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
_ALIGN_R = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
_ALIGN_C = int(Qt.AlignmentFlag.AlignCenter)


def detail_palette(tokens=None) -> list[str]:
    t = tokens or theme_tokens()
    return [t.chart_1, t.chart_2, t.chart_3, t.chart_4,
            t.turnover, t.warning, t.watch_entry, t.watch_exit]


def _with_alpha(color, alpha: float) -> QColor:
    """按比例叠加不透明度（保留深色 token 自带的 rgba alpha，避免过亮）。"""
    c = QColor(to_qcolor(color)) if not isinstance(color, QColor) else QColor(color)
    c.setAlphaF(max(0.0, min(1.0, c.alphaF() * float(alpha))))
    return c


def _fmt_axis(v: float, suffix: str = "", decimals: int = 0) -> str:
    if suffix:
        return f"{v:.{decimals}f}{suffix}"
    if abs(v) >= 100:
        return f"{v:.0f}"
    return f"{v:.{max(1, decimals)}f}"


def _paint_tooltip(p: QPainter, bounds: QRectF, anchor_x: float,
                   title: str, lines: list[tuple[str, str]], t) -> None:
    title_font = ui_font(11, bold=True)
    body_font = ui_font(11)
    fm_t = QFontMetrics(title_font)
    fm_b = QFontMetrics(body_font)
    text_w = fm_t.horizontalAdvance(str(title))
    for label, val in lines:
        text_w = max(text_w, fm_b.horizontalAdvance(str(label))
                     + fm_b.horizontalAdvance(str(val)) + 18)
    w = max(140.0, text_w + 20.0)
    line_h = 16.0
    h = 12.0 + 17.0 + len(lines) * line_h
    x = anchor_x + 12.0
    if x + w > bounds.right() - 4:
        x = anchor_x - 12.0 - w
    x = max(bounds.left() + 4.0, min(x, max(bounds.left() + 4.0, bounds.right() - w - 4.0)))
    y = bounds.top() + 8.0
    box = QRectF(x, y, w, h)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(to_qcolor(t.border), 1))
    p.setBrush(to_qcolor(t.surface))
    p.drawRoundedRect(box, 8.0, 8.0)
    p.setFont(title_font)
    p.setPen(QPen(to_qcolor(t.text)))
    p.drawText(QRectF(x + 10, y + 6, w - 20, 16), _ALIGN_L, str(title))
    p.setFont(body_font)
    yy = y + 23.0
    for label, val in lines:
        p.setPen(QPen(to_qcolor(t.muted)))
        p.drawText(QRectF(x + 10, yy, w - 20, line_h), _ALIGN_L, str(label))
        p.setPen(QPen(to_qcolor(t.text)))
        p.drawText(QRectF(x + 10, yy, w - 20, line_h), _ALIGN_R, str(val))
        yy += line_h
    p.restore()


def _paint_empty(p: QPainter, rect: QRectF, t, text: str = "暂无数据") -> None:
    p.setFont(ui_font(12))
    p.setPen(QPen(to_qcolor(t.muted)))
    p.drawText(rect, _ALIGN_C, text)


def _path_from(points: list[QPointF]) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(points[0])
    for pt in points[1:]:
        path.lineTo(pt)
    return path


def _grid_intervals(plot_h: float, min_n: int = 4) -> int:
    """随绘图高度自适应的纵轴刻度段数（放大窗口后网格更细）。"""
    return max(int(min_n), min(8, int(round(float(plot_h) / 78.0))))


def _axis_px(plot_h: float, base: int = 10) -> int:
    """放大后坐标轴字号略增，保证全屏可读；卡片内保持原字号。"""
    if plot_h >= 600.0:
        return max(base, 12)
    if plot_h >= 420.0:
        return max(base, 11)
    return base


class _HoverChart(QWidget):
    """悬停基类：子类实现 `_paint_content` 与 `_hover_at`。"""

    def __init__(self, parent=None, min_height: int = 180):
        super().__init__(parent)
        self._hover_idx = -1
        self._plot_rect = QRectF()
        self._x_positions: list[float] = []
        self._expandable = False
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(int(min_height))
        self.setMinimumWidth(320)

    def set_expandable(self, on: bool = True) -> None:
        """全屏/放大窗口模式：解除固定高度，随窗口宽高重绘。"""
        self._expandable = bool(on)
        if self._expandable:
            self.setMinimumHeight(240)
            self.setMaximumHeight(16777215)
            self.setSizePolicy(QSizePolicy.Policy.Expanding,
                               QSizePolicy.Policy.Expanding)
        else:
            self.setSizePolicy(QSizePolicy.Policy.Expanding,
                               QSizePolicy.Policy.Fixed)
        self.updateGeometry()
        self.update()

    def is_expandable(self) -> bool:
        return self._expandable

    def clear_hover(self) -> None:
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.clear_hover()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        x = float(event.position().x())
        idx = -1
        if (self._x_positions and self._plot_rect.left() <= x <= self._plot_rect.right()):
            if len(self._x_positions) == 1:
                idx = 0
            else:
                span = self._plot_rect.width()
                frac = (x - self._plot_rect.left()) / span if span > 0 else 0.0
                idx = max(0, min(len(self._x_positions) - 1,
                                 int(round(frac * (len(self._x_positions) - 1)))))
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
        super().mouseMoveEvent(event)

    def _draw_x_dates(self, p: QPainter, dates: list[str], rect: QRectF, t,
                      ticks: int = 6) -> None:
        if not dates:
            return
        n = len(dates)
        font_px = _axis_px(rect.height())
        font = ui_font(font_px)
        fm = QFontMetrics(font)
        # 日期标签网格：按可用宽度自适应数量，放大后自动增加刻度且不重叠
        label_w = max(fm.horizontalAdvance("2026-12-17"), 60)
        max_ticks = int(rect.width() / (label_w + 78)) + 1
        max_ticks = max(2, min(10, max_ticks))
        ticks = min(n, max_ticks) if n > 1 else 1
        p.setFont(font)
        p.setPen(QPen(to_qcolor(t.faint)))
        for i in range(ticks):
            idx = int(round((n - 1) * i / (ticks - 1)))
            x = self._x_positions[idx]
            label = dates[idx]
            w = fm.horizontalAdvance(label) + 4
            if i == 0:
                lx, align = x, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            elif i == ticks - 1:
                lx, align = x - w, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            else:
                lx, align = x - w / 2.0, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            p.drawText(QRectF(lx, rect.bottom() + 6, w, 18), align, label)


class IndexQuoteChart(_HoverChart):
    def __init__(self, parent=None):
        super().__init__(parent, min_height=190)
        self._rows: list[dict] = []
        self._points: list[QPointF] = []
        self._color_key = "positive"
        self.setFixedHeight(190)

    def set_data(self, rows) -> None:
        self._rows = [dict(r) for r in (rows or [])
                      if isinstance(r, dict) and r.get("close") is not None]
        self._hover_idx = -1
        self._points = []
        self.update()

    def has_data(self) -> bool:
        return bool(self._rows)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        if not self._rows:
            self._x_positions = []
            _paint_empty(p, rect, t, "暂无行情数据")
            p.end()
            return
        rows = self._rows
        closes = [float(r["close"]) for r in rows]
        lo, hi = min(closes), max(closes)
        if hi == lo:
            lo, hi = lo - 1.0, hi + 1.0
        pad = (hi - lo) * 0.08
        lo -= pad
        hi += pad
        plot = rect.adjusted(54, 12, -14, -24)
        self._plot_rect = plot
        n = len(rows)
        self._x_positions = [plot.left() + (plot.width() / 2.0 if n <= 1
                                            else plot.width() * i / (n - 1))
                             for i in range(n)]

        def y_of(v: float) -> float:
            return plot.top() + (hi - v) / (hi - lo) * plot.height()

        grid_font = ui_font(_axis_px(plot.height()))
        p.setFont(grid_font)
        grid_n = _grid_intervals(plot.height())
        for i in range(grid_n + 1):
            v = lo + (hi - lo) * i / float(grid_n)
            yy = y_of(v)
            p.setPen(QPen(to_qcolor(t.border), 1))
            p.drawLine(QPointF(plot.left(), yy), QPointF(plot.right(), yy))
            label = f"{v:.0f}" if abs(hi) >= 100 else f"{v:.2f}"
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(rect.left() + 4, yy - 8, plot.left() - 10, 16),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), label)

        points = [QPointF(self._x_positions[i], y_of(closes[i])) for i in range(n)]
        self._points = points
        up = closes[-1] >= closes[0]
        self._color_key = "positive" if up else "negative"
        line_color = to_qcolor(t.positive if up else t.negative)
        soft = _with_alpha(t.positive_soft if up else t.negative_soft, 0.85)
        area = QPainterPath()
        area.moveTo(points[0].x(), plot.bottom())
        for pt in points:
            area.lineTo(pt)
        area.lineTo(points[-1].x(), plot.bottom())
        area.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(soft)
        p.drawPath(area)
        pen = QPen(line_color, 1.7)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(_path_from(points))
        p.setPen(QPen(to_qcolor(t.surface), 1.2))
        p.setBrush(line_color)
        p.drawEllipse(points[-1], 3.2, 3.2)

        self._draw_x_dates(p, [str(r["date"]) for r in rows], plot, t, ticks=5)
        if 0 <= self._hover_idx < n:
            pt = points[self._hover_idx]
            pen = QPen(to_qcolor(t.border_strong), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(pt.x(), plot.top()), QPointF(pt.x(), plot.bottom()))
            p.setPen(QPen(to_qcolor(t.surface), 1.5))
            p.setBrush(line_color)
            p.drawEllipse(pt, 3.5, 3.5)
            row = rows[self._hover_idx]
            _paint_tooltip(p, rect, pt.x(), str(row["date"]),
                           [("收盘", f"{float(row['close']):.2f}")], t)
        p.end()


class IndexMetricChart(_HoverChart):
    def __init__(self, parent=None):
        super().__init__(parent, min_height=340)
        self.setFixedHeight(340)
        self._payload: dict = {"empty": True, "rows": []}
        self._overlays = {"close": False, "mean": False, "std": False, "ma70": False}
        self._points: list[QPointF] = []

    def set_data(self, payload: dict, overlays: dict | None) -> None:
        self._payload = dict(payload or {"empty": True, "rows": []})
        base = {"close": False, "mean": False, "std": False, "ma70": False}
        base.update({k: bool(v) for k, v in (overlays or {}).items() if k in base})
        self._overlays = base
        self._hover_idx = -1
        self._points = []
        self.update()

    def overlays(self) -> dict:
        return dict(self._overlays)

    def has_data(self) -> bool:
        return not bool(self._payload.get("empty"))

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        payload = self._payload or {}
        rows = payload.get("rows") or []
        if payload.get("empty") or not rows:
            self._x_positions = []
            _paint_empty(p, rect, t, "暂无历史数据")
            p.end()
            return
        meta = payload.get("meta") or {}
        values = [float(r["value"]) for r in rows]
        show_close = bool(self._overlays.get("close") and payload.get("has_close"))
        avg = payload.get("avg")
        std = payload.get("std")
        p10, p30 = payload.get("p10"), payload.get("p30")
        p70, p90 = payload.get("p70"), payload.get("p90")
        lo = min(min(values), p10 if p10 is not None else values[0])
        hi = max(max(values), p90 if p90 is not None else values[0])
        if self._overlays.get("std") and avg is not None and std is not None:
            lo = min(lo, avg - std)
            hi = max(hi, avg + std)
        if hi == lo:
            hi += 1.0
            lo -= 1.0
        pad = (hi - lo) * 0.08
        lo -= pad
        hi += pad
        plot = rect.adjusted(58, 20, -64 if show_close else -18, -28)
        self._plot_rect = plot
        n = len(rows)
        self._x_positions = [plot.left() + (plot.width() / 2.0 if n <= 1
                                            else plot.width() * i / (n - 1))
                             for i in range(n)]

        def y_of(v: float) -> float:
            return plot.top() + (hi - v) / (hi - lo) * plot.height()

        # ---- 5 档背景带（按所选区间 p10/p30/p70/p90；high 方向反向） ----
        if p10 is None or p30 is None or p70 is None or p90 is None:
            p10 = lo + (hi - lo) * 0.10
            p30 = lo + (hi - lo) * 0.30
            p70 = lo + (hi - lo) * 0.70
            p90 = lo + (hi - lo) * 0.90
        edges = [lo, p10, p30, p70, p90, hi]
        bands = (["exthigh", "high", "mid", "low", "extlow"]
                 if str(meta.get("direction") or "low") == "high"
                 else ["extlow", "low", "mid", "high", "exthigh"])
        for i in range(5):
            y_top = y_of(edges[i + 1])
            y_bot = y_of(edges[i])
            color = band_soft_qcolor(bands[i], t)
            color.setAlphaF(min(1.0, color.alphaF() * 1.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRect(QRectF(plot.left(), y_top, plot.width(), max(0.0, y_bot - y_top)))

        # ---- 网格 + 左轴刻度（随高度自适应） ----
        suffix = str(meta.get("suffix") or "")
        digits = int(meta.get("digits") or 2)
        axis_px = _axis_px(plot.height())
        grid_n = _grid_intervals(plot.height())
        p.setFont(ui_font(axis_px))
        for i in range(grid_n + 1):
            v = lo + (hi - lo) * i / float(grid_n)
            yy = y_of(v)
            p.setPen(QPen(to_qcolor(t.border), 1))
            p.setOpacity(0.75)
            p.drawLine(QPointF(plot.left(), yy), QPointF(plot.right(), yy))
            p.setOpacity(1.0)
            if suffix:
                label = f"{v:.1f}{suffix}"
            elif abs(v) >= 100:
                label = f"{v:.0f}"
            else:
                label = f"{v:.2f}"
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(rect.left() + 2, yy - 8, plot.left() - 8, 16),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), label)

        # ---- 收盘价右轴 + 叠加线 ----
        c_lo, c_hi = 0.0, 1.0
        if show_close:
            closes = [float(r["close"]) for r in rows if r.get("close") is not None]
            if closes:
                c_lo, c_hi = min(closes), max(closes)
                if c_hi == c_lo:
                    c_hi += 1.0
                    c_lo -= 1.0
                cp = (c_hi - c_lo) * 0.08
                c_lo -= cp
                c_hi += cp
            p.setFont(ui_font(axis_px))
            for i in range(grid_n + 1):
                v = c_lo + (c_hi - c_lo) * i / float(grid_n)
                yy = plot.top() + (c_hi - v) / (c_hi - c_lo) * plot.height()
                p.setPen(QPen(to_qcolor(t.faint)))
                p.drawText(QRectF(plot.right() + 8, yy - 8, 56, 16), _ALIGN_L, f"{v:.0f}")

        def y_close(v: float) -> float:
            return plot.top() + (c_hi - v) / (c_hi - c_lo) * plot.height()

        if self._overlays.get("std") and avg is not None and std is not None:
            y1, y2 = y_of(avg + std), y_of(avg - std)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_with_alpha(t.muted, 0.12))
            p.drawRect(QRectF(plot.left(), y1, plot.width(), max(0.0, y2 - y1)))

        if show_close:
            cpts = [QPointF(self._x_positions[i], y_close(float(r["close"])))
                    for i, r in enumerate(rows) if r.get("close") is not None]
            if cpts:
                pen = QPen(_with_alpha(t.faint, 0.78), 1.1)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(_path_from(cpts))

        if self._overlays.get("ma70"):
            mpts = [QPointF(self._x_positions[i], y_of(float(r["ma70"])))
                    for i, r in enumerate(rows) if r.get("ma70") is not None]
            if mpts:
                pen = QPen(_with_alpha(t.warning, 0.9), 1.4)
                pen.setStyle(Qt.PenStyle.DashLine)
                pen.setDashPattern([6, 4])
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(_path_from(mpts))

        if self._overlays.get("mean") and avg is not None:
            yy = y_of(float(avg))
            pen = QPen(to_qcolor(t.muted), 1.2)
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([5, 4])
            p.setPen(pen)
            p.drawLine(QPointF(plot.left(), yy), QPointF(plot.right(), yy))
            p.setFont(ui_font(axis_px))
            p.setPen(QPen(to_qcolor(t.muted)))
            p.drawText(QRectF(plot.left(), yy - 18, plot.width() - 6, 16), _ALIGN_R,
                       "均值 " + fmt_num(avg, digits, suffix))

        # ---- 主曲线 ----
        points = [QPointF(self._x_positions[i], y_of(values[i])) for i in range(n)]
        self._points = points
        pen = QPen(to_qcolor(t.accent), 1.8)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(_path_from(points))
        dot_color = to_qcolor(band_color(str(payload.get("band") or "na"), t))
        p.setPen(QPen(to_qcolor(t.surface), 1.4))
        p.setBrush(dot_color)
        p.drawEllipse(points[-1], 3.3, 3.3)

        self._draw_x_dates(p, [str(r["date"]) for r in rows], plot, t, ticks=6)

        if 0 <= self._hover_idx < n:
            pt = points[self._hover_idx]
            row = rows[self._hover_idx]
            pen = QPen(to_qcolor(t.border_strong), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(pt.x(), plot.top()), QPointF(pt.x(), plot.bottom()))
            p.setPen(QPen(to_qcolor(t.surface), 1.5))
            p.setBrush(to_qcolor(t.accent))
            p.drawEllipse(pt, 3.8, 3.8)
            lines = [(str(meta.get("label") or ""),
                      fmt_num(row.get("value"), digits, suffix))]
            if show_close and row.get("close") is not None:
                lines.append(("收盘", f"{float(row['close']):.2f}"))
            if self._overlays.get("mean") and avg is not None:
                lines.append(("均值", fmt_num(avg, digits, suffix)))
            sub_pct = percentile_rank(row.get("value"), values)
            if sub_pct is not None:
                lines.append(("区间分位", f"{sub_pct:.2f}%"))
            _paint_tooltip(p, rect, pt.x(), str(row.get("date") or ""), lines, t)
        p.end()


class IndexPerformanceChart(_HoverChart):
    def __init__(self, parent=None):
        super().__init__(parent, min_height=330)
        self.setFixedHeight(330)
        self._series: list[dict] = []
        self._mode = "net"
        self._total_ret = None
        self._points: list[QPointF] = []

    def set_data(self, series, mode: str = "net", total_ret=None) -> None:
        self._series = [dict(r) for r in (series or []) if isinstance(r, dict)]
        self._mode = "dd" if str(mode) == "dd" else "net"
        self._total_ret = total_ret
        self._hover_idx = -1
        self._points = []
        self.update()

    def has_data(self) -> bool:
        return bool(self._series)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        series = self._series
        if not series:
            self._x_positions = []
            _paint_empty(p, rect, t, "暂无业绩数据")
            p.end()
            return
        mode = self._mode
        vals = [(float(r["net"]) if mode == "net" else float(r.get("drawdown") or 0.0))
                for r in series]
        lo, hi = min(vals), max(vals)
        if mode == "net":
            lo, hi = min(lo, 100.0), max(hi, 100.0)
        else:
            lo, hi = min(lo, 0.0), max(hi, 0.0)
        if hi == lo:
            hi += 1.0
            lo -= 1.0
        pad = (hi - lo) * 0.08
        lo -= pad
        hi += pad
        plot = rect.adjusted(58, 18, -18, -28)
        self._plot_rect = plot
        n = len(series)
        self._x_positions = [plot.left() + (plot.width() / 2.0 if n <= 1
                                            else plot.width() * i / (n - 1))
                             for i in range(n)]

        def y_of(v: float) -> float:
            return plot.top() + (hi - v) / (hi - lo) * plot.height()

        axis_px = _axis_px(plot.height())
        grid_n = _grid_intervals(plot.height())
        p.setFont(ui_font(axis_px))
        for i in range(grid_n + 1):
            v = lo + (hi - lo) * i / float(grid_n)
            yy = y_of(v)
            p.setPen(QPen(to_qcolor(t.border), 1))
            p.drawLine(QPointF(plot.left(), yy), QPointF(plot.right(), yy))
            label = (f"{v:.0f}" if mode == "net" else f"{v:.1f}%")
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(rect.left() + 2, yy - 8, plot.left() - 8, 16),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), label)

        if mode == "net":
            y100 = y_of(100.0)
            pen = QPen(to_qcolor(t.muted), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([5, 4])
            p.setPen(pen)
            p.setOpacity(0.65)
            p.drawLine(QPointF(plot.left(), y100), QPointF(plot.right(), y100))
            p.setOpacity(1.0)
            p.setPen(QPen(to_qcolor(t.muted)))
            p.drawText(QRectF(plot.left(), y100 - 18, plot.width() - 4, 16), _ALIGN_R, "100")

        points = [QPointF(self._x_positions[i], y_of(vals[i])) for i in range(n)]
        self._points = points
        up = (self._total_ret if self._total_ret is not None else 0.0) >= 0
        if mode == "dd":
            line_color = to_qcolor(t.negative)
            soft = _with_alpha(t.negative_soft, 0.75)
        else:
            line_color = to_qcolor(t.positive if up else t.negative)
            soft = _with_alpha(t.positive_soft if up else t.negative_soft, 0.75)
        area = QPainterPath()
        area.moveTo(points[0].x(), plot.bottom())
        for pt in points:
            area.lineTo(pt)
        area.lineTo(points[-1].x(), plot.bottom())
        area.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(soft)
        p.drawPath(area)
        pen = QPen(line_color, 1.8)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(_path_from(points))
        p.setPen(QPen(to_qcolor(t.surface), 1.4))
        p.setBrush(line_color)
        p.drawEllipse(points[-1], 3.4, 3.4)

        self._draw_x_dates(p, [str(r.get("date") or "") for r in series], plot, t, ticks=6)
        if 0 <= self._hover_idx < n:
            pt = points[self._hover_idx]
            row = series[self._hover_idx]
            pen = QPen(to_qcolor(t.border_strong), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(pt.x(), plot.top()), QPointF(pt.x(), plot.bottom()))
            p.setPen(QPen(to_qcolor(t.surface), 1.5))
            p.setBrush(line_color)
            p.drawEllipse(pt, 3.6, 3.6)
            if mode == "net":
                val = f"{float(row['net']):.2f}"
                first = ("净值", val)
            else:
                first = ("回撤", fmt_signed(row.get("drawdown")))
            lines = [first]
            if row.get("close") is not None:
                lines.append(("收盘", f"{float(row['close']):.2f}"))
            _paint_tooltip(p, rect, pt.x(), str(row.get("date") or ""), lines, t)
        p.end()


class IndexDonutChart(QWidget):
    """申万一级行业权重环图（中心显示行业数；无数据画灰环，不画假 100%）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[dict] = []
        self.setMinimumSize(196, 196)
        self.setMaximumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_data(self, industries) -> None:
        self._items = [dict(x) for x in (industries or []) if isinstance(x, dict)]
        self.update()

    def items(self) -> list[dict]:
        return list(self._items)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = float(min(self.width(), self.height()))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = size * 0.355
        ir = size * 0.218
        valid = [x for x in self._items
                 if (x.get("weight_pct") is not None and float(x.get("weight_pct") or 0) > 0)]
        total = sum(float(x.get("weight_pct") or 0.0) for x in valid)
        if total <= 0:
            pen = QPen(to_qcolor(t.track), max(2.0, r - ir))
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), (r + ir) / 2.0, (r + ir) / 2.0)
            p.setFont(ui_font(10.5))
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(cx - 60, cy - 18, 120, 16), _ALIGN_C, "申万一级")
            p.setFont(ui_font(12, bold=True))
            p.setPen(QPen(to_qcolor(t.muted)))
            p.drawText(QRectF(cx - 60, cy, 120, 20), _ALIGN_C, "暂无行业数据")
            p.end()
            return
        palette = detail_palette(t)

        def pt(rr: float, deg: float) -> QPointF:
            rad = math.radians(deg)
            return QPointF(cx + rr * math.cos(rad), cy - rr * math.sin(rad))

        outer = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        inner = QRectF(cx - ir, cy - ir, 2 * ir, 2 * ir)
        start = 90.0
        for i, item in enumerate(valid):
            frac = float(item.get("weight_pct") or 0.0) / total
            sweep = -360.0 * frac
            color = to_qcolor(palette[i % len(palette)])
            path = QPainterPath()
            path.moveTo(pt(r, start))
            path.arcTo(outer, start, sweep)
            path.lineTo(pt(ir, start + sweep))
            path.arcTo(inner, start + sweep, -sweep)
            path.closeSubpath()
            p.setPen(QPen(to_qcolor(t.surface), 1.5))
            p.setBrush(color)
            p.drawPath(path)
            start += sweep
        p.setFont(ui_font(10.5))
        p.setPen(QPen(to_qcolor(t.faint)))
        p.drawText(QRectF(cx - 70, cy - 20, 140, 16), _ALIGN_C, "申万一级")
        p.setFont(ui_font(13, bold=True))
        p.setPen(QPen(to_qcolor(t.text)))
        p.drawText(QRectF(cx - 70, cy - 2, 140, 20), _ALIGN_C, f"{len(valid)} 个行业")
        p.end()
