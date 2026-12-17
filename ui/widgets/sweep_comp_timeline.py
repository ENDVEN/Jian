"""区间详情 · 组合成分时间轴（2026-12-16）。

- 只读展示：当前成分快照（每只一行，权重降序）+ 本机日线覆盖 + 样本内/外竖带 + 缺口/缺失；
- 点击任意成分行 → 发 `member_selected(symbol)`（弹窗显示详情条）；
- 调仓事件：只画带完整日期（`at_iso`）的新记录；旧记录缺年份由弹窗列表诚实标注；
- 纯显示件：不读盘、不算统计；数据由弹窗按 `core.portfolio_coverage` 准备好传入。
"""
from __future__ import annotations

from bisect import bisect_left

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen
from PyQt6.QtWidgets import QScrollArea, QWidget

from ui.widgets.styles import ui_font
from ui.theme import qcolor as theme_qcolor

IS_COLOR = "#2856d8"
OOS_COLOR = "#b46a1f"
LEFT_W = 226
HEAD_H = 28
ROW_H = 44
EVENT_H = 42
RIGHT_PAD = 12


class _CompositionCanvas(QWidget):
    member_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        self._calendar: list[str] = []
        self._events: list[dict] = []
        self._selection: tuple[str, str, str, str] | None = None
        self._selected: str | None = None
        self.setMouseTracking(True)
        self.setFont(ui_font(12))
        self.setMinimumHeight(HEAD_H + EVENT_H + 30)

    def set_data(self, rows, calendar, events, selection) -> None:
        self._rows = list(rows or [])
        self._calendar = [str(d) for d in (calendar or [])]
        self._events = list(events or [])
        self._selection = selection if selection and all(selection) else None
        self.setMinimumHeight(max(120, HEAD_H + len(self._rows) * ROW_H + EVENT_H + 14))
        self.update()

    def set_selected(self, symbol: str | None) -> None:
        self._selected = symbol or None
        self.update()

    def selected_symbol(self) -> str | None:
        return self._selected

    # ---------------- 坐标 ----------------
    def _track_rect(self) -> QRectF:
        return QRectF(LEFT_W, 0, max(40.0, self.width() - LEFT_W - RIGHT_PAD), 1)

    def _x_of(self, day: str) -> float:
        n = len(self._calendar)
        if n <= 1:
            return LEFT_W
        i = bisect_left(self._calendar, str(day or "")[:10])
        i = max(0, min(n - 1, i))
        return LEFT_W + i / (n - 1) * max(1.0, self.width() - LEFT_W - RIGHT_PAD)

    def _row_at(self, y: float) -> int | None:
        if y < HEAD_H:
            return None
        i = int((y - HEAD_H) // ROW_H)
        return i if 0 <= i < len(self._rows) else None

    def mouseMoveEvent(self, ev) -> None:  # noqa: N802
        self.setCursor(Qt.CursorShape.PointingHandCursor
                       if self._row_at(ev.position().y()) is not None
                       else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        idx = self._row_at(ev.position().y())
        if idx is None:
            return
        sym = str(self._rows[idx].get("symbol") or "")
        self.member_selected.emit(sym)

    # ---------------- 绘制 ----------------
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, theme_qcolor("#ffffff"))
        if not self._rows:
            p.setPen(QPen(theme_qcolor("#8a94a6")))
            p.setFont(ui_font(12))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "组合没有成分，或本机还没有成分日线数据")
            p.end()
            return
        x_left, x_right = float(LEFT_W), float(w - RIGHT_PAD)
        # 顶部年份刻度（自适应间隔，避免 20052006… 挤在一起）
        p.setFont(ui_font(10))
        if self._calendar:
            y0, y1 = int(self._calendar[0][:4]), int(self._calendar[-1][:4])
            step = max(1, int((y1 - y0) / 8) + (1 if (y1 - y0) % 8 else 0))
            for yr in range(y0, y1 + 1):
                if yr % step != 0 and yr not in (y0, y1):
                    continue
                day = f"{yr}-01-01"
                x = self._x_of(day)
                if x < x_left - 1 or x > x_right + 1:
                    continue
                p.setPen(QPen(theme_qcolor("#9aa4b0")))
                p.drawText(QRectF(x - 26, 4, 52, 18), int(Qt.AlignmentFlag.AlignCenter), str(yr))
        p.setPen(QPen(theme_qcolor("#eef1f5"), 1))
        p.drawLine(0, HEAD_H - 1, w, HEAD_H - 1)
        # 行
        sel = self._selection
        for i, row in enumerate(self._rows):
            y = HEAD_H + i * ROW_H
            selected = self._selected == row.get("symbol")
            if selected:
                p.fillRect(QRectF(0, y, w, ROW_H), theme_qcolor("#f3f7ff"))
                p.fillRect(QRectF(0, y, 3, ROW_H), theme_qcolor(IS_COLOR))
            # 标签列（先算徽标宽度，再决定名字可用宽度，避免重叠）
            miss_is = int(row.get("missing_is") or 0)
            miss_oos = int(row.get("missing_oos") or 0)
            badge = ""
            bw = 0.0
            if miss_is + miss_oos > 0:
                badge = "样本外缺数据" if (miss_oos > 0 and miss_is == 0) \
                    else f"区间内缺 {miss_is + miss_oos} 天"
                p.setFont(ui_font(9, bold=True))
                bw = p.fontMetrics().horizontalAdvance(badge) + 10
            p.setFont(ui_font(12, bold=True))
            p.setPen(QPen(theme_qcolor(IS_COLOR if selected else "#2c3a4d")))
            name = str(row.get("name") or row.get("symbol") or "")
            name_w = max(40.0, LEFT_W - 68 - (bw + 6 if badge else 0))
            p.drawText(QRectF(10, y + 4, name_w, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(name_w)))
            p.setFont(ui_font(11, bold=True))
            p.setPen(QPen(theme_qcolor("#334052")))
            p.drawText(QRectF(LEFT_W - 60, y + 4, 50, 18),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       f"{float(row.get('weight') or 0):g}%")
            if badge:
                bx = max(10.0, LEFT_W - 60 - bw - 6)
                p.setFont(ui_font(9, bold=True))
                p.setPen(QPen(theme_qcolor("#ecc9c5"), 1))
                p.setBrush(theme_qcolor("#fbefed"))
                p.drawRoundedRect(QRectF(bx, y + 6, bw, 15), 7, 7)
                p.setPen(QPen(theme_qcolor("#9a3f37")))
                p.drawText(QRectF(bx, y + 6, bw, 15), int(Qt.AlignmentFlag.AlignCenter), badge)
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.setFont(ui_font(10))
            p.setPen(QPen(theme_qcolor("#8d99a6")))
            sub = f"{row.get('symbol')} · {row.get('start') or '无数据'} ~ {row.get('end') or '无数据'}"
            p.drawText(QRectF(10, y + 22, LEFT_W - 18, 16),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       p.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, LEFT_W - 22))
            # 轨道
            track = QRectF(LEFT_W, y + 6, max(20.0, x_right - x_left), 32)
            p.setPen(QPen(theme_qcolor("#eef1f5"), 1))
            p.setBrush(theme_qcolor("#f8fafc"))
            p.drawRoundedRect(track, 6, 6)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.save()
            p.setClipRect(track)
            # 年份网格
            if self._calendar:
                y0, y1 = int(self._calendar[0][:4]), int(self._calendar[-1][:4])
                for yr in range(y0 + 1, y1 + 1):
                    gx = self._x_of(f"{yr}-01-01")
                    if track.left() <= gx <= track.right():
                        p.setPen(QPen(theme_qcolor("#e8ecf2"), 1))
                        p.drawLine(int(gx), int(track.top()), int(gx), int(track.bottom()))
            # 样本内/外竖带
            if sel:
                for a, b, color, alpha in ((sel[0], sel[1], IS_COLOR, 28),
                                           (sel[2], sel[3], OOS_COLOR, 26)):
                    if not a or not b:
                        continue
                    xa, xb = self._x_of(a), self._x_of(b)
                    if xb < xa:
                        xa, xb = xb, xa
                    tint = theme_qcolor(color)
                    tint.setAlpha(alpha)
                    p.fillRect(QRectF(xa, track.top(), max(1.0, xb - xa), track.height()), tint)
            # 覆盖条
            start, end = row.get("start"), row.get("end")
            if start and end:
                xa, xb = self._x_of(start), self._x_of(end)
                bar = QRectF(xa, track.top() + 8, max(2.0, xb - xa), 14)
                p.setPen(QPen(QColor(40, 86, 216, 50), 1))
                p.setBrush(theme_qcolor("#9fb5e8"))
                p.drawRoundedRect(bar, 4, 4)
                p.setBrush(Qt.BrushStyle.NoBrush)
                # 成分自身缺口（红条）
                for ga, gb in row.get("gaps") or ():
                    gx0, gx1 = self._x_of(ga), self._x_of(gb)
                    p.setPen(QPen(theme_qcolor("#e0a39a"), 1))
                    p.setBrush(theme_qcolor("#e58a7d"))
                    p.drawRoundedRect(QRectF(gx0, track.top() + 8,
                                             max(2.0, gx1 - gx0), 14), 4, 4)
                    p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                p.setFont(ui_font(10))
                p.setPen(QPen(theme_qcolor("#9aa4b0")))
                p.drawText(track, int(Qt.AlignmentFlag.AlignCenter), "本机无日线")
            # 区间内缺失（红斜纹）
            for ra, rb in (row.get("missing_ranges_is") or []) + \
                    (row.get("missing_ranges_oos") or []):
                gx0, gx1 = self._x_of(ra), self._x_of(rb)
                p.setPen(QPen(QColor(165, 69, 61, 90), 1))
                p.setBrush(QBrush(QColor(165, 69, 61, 55), Qt.BrushStyle.BDiagPattern))
                p.drawRect(QRectF(gx0, track.top() + 6, max(2.0, gx1 - gx0), 18))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.restore()
            p.setPen(QPen(theme_qcolor("#f0f2f6"), 1))
            p.drawLine(0, y + ROW_H - 1, w, y + ROW_H - 1)
        # 调仓事件行
        ey = HEAD_H + len(self._rows) * ROW_H
        p.fillRect(QRectF(0, ey, w, EVENT_H), theme_qcolor("#fcfdff"))
        p.setPen(QPen(theme_qcolor("#f0f2f6"), 1))
        p.drawLine(0, ey, w, ey)
        p.setFont(ui_font(11))
        p.setPen(QPen(theme_qcolor("#7a8596")))
        p.drawText(QRectF(10, ey, LEFT_W - 14, EVENT_H),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   "调仓事件（有完整日期）")
        if self._calendar:
            for ev in self._events:
                day = str(ev.get("date") or "")
                if not day:
                    continue
                x = self._x_of(day)
                p.setPen(QPen(theme_qcolor("#c7d3e6"), 1, Qt.PenStyle.DashLine))
                p.drawLine(int(x), ey + 4, int(x), ey + EVENT_H - 6)
                p.setPen(QPen(theme_qcolor("#ffffff"), 1))
                p.setBrush(theme_qcolor(IS_COLOR))
                cx, cy = x, ey + EVENT_H / 2
                p.drawPolygon([QPointF(cx, cy - 5), QPointF(cx + 5, cy),
                               QPointF(cx, cy + 5), QPointF(cx - 5, cy)])
                p.setBrush(Qt.BrushStyle.NoBrush)
        p.end()


class CompositionTimeline(QScrollArea):
    """组合成分时间轴（可滚动；点击行发 `member_selected`）。"""

    member_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea { background: transparent; }")
        self.canvas = _CompositionCanvas(self)
        self.canvas.member_selected.connect(self.member_selected)
        self.setWidget(self.canvas)

    def set_data(self, rows, calendar, events, selection) -> None:
        self.canvas.set_data(rows, calendar, events, selection)

    def set_selected(self, symbol: str | None) -> None:
        self.canvas.set_selected(symbol)

    def selected_symbol(self) -> str | None:
        return self.canvas.selected_symbol()

    def row_count(self) -> int:
        return len(self.canvas._rows)


__all__ = ["CompositionTimeline", "LEFT_W"]
