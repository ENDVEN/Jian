"""区间详情 · 大图控件（2026-12-16 重做）。

- 手绘 QPainter（零外部依赖、便于精确命中测试/拖动/截图）：
  · 上证收盘线 + 纵轴刻度 + 年份刻度 + 网格；
  · 涨/跌/震荡背景淡色带 + 底部色带；
  · 每段**直接标起止日期**（重叠自动错行 + 虚线引导）—— 不再用悬停读数；
  · 样本内蓝区 / 样本外橙区 + 顶部括号标签（重叠自动错行）；
  · 4 个**拖动选区手柄**（内起/内止/外起/外止），实时约束顺序；
  · 点击色带 = 该段样本内 + 紧随段样本外；Shift+点 = 只设样本外（发信号由弹窗预览）；
  · 滚轮缩放 / 空白处拖动平移 / 全部·近5年·近3年·聚焦区间。
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, datetime, timedelta

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget

from ui.widgets.styles import ui_font
from ui.theme import qcolor as theme_qcolor

REGIME_COLORS = {"up": "#2f7b62", "down": "#a5453d", "sideways": "#64748b"}
REGIME_NAMES = {"up": "单边上涨", "down": "单边下跌", "sideways": "震荡箱体"}
SHORT_NAMES = {"up": "涨", "down": "跌", "sideways": "震荡"}
IS_COLOR = "#2856d8"
OOS_COLOR = "#b46a1f"
HANDLES = (("is_start", "拖动调整样本内起点"), ("is_end", "拖动调整样本内终点"),
           ("oos_start", "拖动调整样本外起点"), ("oos_end", "拖动调整样本外终点"))


def _qdate(iso: str) -> date | None:
    try:
        return datetime.strptime(str(iso or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


class RangePriceChart(QWidget):
    """区间详情主图（纯显示 + 交互信号；不读盘、不写表单）。"""

    segment_picked = pyqtSignal(str, str, str, str)   # 点段：(内起,内止,外起,外止)
    segment_oos_picked = pyqtSignal(str, str)         # Shift+点：只设样本外
    selection_changed = pyqtSignal(str, str, str, str)  # 拖手柄实时预览
    selection_drag_finished = pyqtSignal()
    view_changed = pyqtSignal()
    notice = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._segments: list[dict] = []
        self._closes: list[tuple[str, float]] = []
        self._dates: list[str] = []
        self._window = 60
        self._hint = "暂无切块数据 —— 点右侧「⟳ 重新切块」生成"
        self._marks: tuple[str, str, str, str] | None = None
        self._view_lo: date | None = None
        self._view_hi: date | None = None
        self._drag_key: str | None = None
        self._press_pos: QPointF | None = None
        self._press_view: tuple[date, date] | None = None
        self._panning = False
        self._handle_boxes: list[tuple[str, QRectF]] = []
        self._label_boxes: list[dict] = []
        self.setMinimumHeight(330)
        self.setMouseTracking(True)
        self.setFont(ui_font(12))
        self.setToolTip("点击色带预览区间；拖蓝/橙手柄调整样本内/外；滚轮缩放、拖动平移")

    # ---------------- 数据 ----------------
    def set_payload(self, payload, closes=None) -> None:
        segs = (payload or {}).get("segments") or []
        self._segments = [dict(s) for s in segs
                          if isinstance(s, dict) and s.get("start") and s.get("end")]
        try:
            self._window = int(((payload or {}).get("params") or {}).get("window") or 60)
        except (TypeError, ValueError):
            self._window = 60
        self._closes = []
        self._dates = []
        if closes is not None and len(closes):
            for idx, val in zip(closes.index, closes.to_numpy(dtype=float)):
                try:
                    fv = float(val)
                except (TypeError, ValueError):
                    continue
                if fv != fv:
                    continue
                iso = str(idx)[:10]
                self._closes.append((iso, fv))
                self._dates.append(iso)
        if not (self._segments or self._closes):
            self._hint = "暂无切块数据 —— 点右侧「⟳ 重新切块」生成"
        bounds = self._bounds()
        if bounds and (self._view_lo is None or self._view_hi is None
                       or self._view_lo < bounds[0] or self._view_hi > bounds[1]
                       or self._view_lo >= self._view_hi):
            self._set_view_dates(bounds[0], bounds[1])
        self.update()

    def set_marks(self, is_start: str, is_end: str,
                  oos_start: str, oos_end: str) -> None:
        vals = (str(is_start or ""), str(is_end or ""),
                str(oos_start or ""), str(oos_end or ""))
        self._marks = vals if all(vals) else None
        self.update()

    def set_selection(self, iv) -> None:
        """`iv` = StudyInterval / 带四日期属性的对象。"""
        self.set_marks(getattr(iv, "is_start", ""), getattr(iv, "is_end", ""),
                       getattr(iv, "oos_start", ""), getattr(iv, "oos_end", ""))

    def selection(self) -> tuple[str, str, str, str] | None:
        return self._marks

    def _all_dates(self) -> list[str]:
        if self._dates:
            return self._dates
        pts = [s["start"] for s in self._segments] + [s["end"] for s in self._segments]
        return sorted(set(pts))

    def _bounds(self) -> tuple[date, date] | None:
        ds = []
        for raw in [*(p[0] for p in self._closes), *(s["start"] for s in self._segments),
                    *(s["end"] for s in self._segments)]:
            d = _qdate(raw)
            if d is not None:
                ds.append(d)
        return (min(ds), max(ds)) if ds else None

    def _snap(self, d: date) -> date:
        dates = self._all_dates()
        if not dates:
            return d
        target = d.isoformat()
        i = bisect_left(dates, target)
        if i <= 0:
            return _qdate(dates[0]) or d
        if i >= len(dates):
            return _qdate(dates[-1]) or d
        a, b = _qdate(dates[i - 1]), _qdate(dates[i])
        if a is None or b is None:
            return d
        return a if abs((d - a).days) <= abs((b - d).days) else b

    # ---------------- 视图 ----------------
    def _set_view_dates(self, lo: date, hi: date) -> None:
        bounds = self._bounds()
        if bounds:
            lo = max(bounds[0], min(lo, bounds[1]))
            hi = max(bounds[0], min(hi, bounds[1]))
        if hi < lo:
            lo, hi = hi, lo
        if hi == lo:
            hi = lo + timedelta(days=1)
        self._view_lo, self._view_hi = lo, hi
        self.view_changed.emit()
        self.update()

    def view_all(self) -> None:
        bounds = self._bounds()
        if bounds:
            self._set_view_dates(*bounds)

    def view_recent_years(self, years: int = 3) -> None:
        bounds = self._bounds()
        if bounds:
            self._set_view_dates(bounds[1] - timedelta(days=int(years) * 365 + 1), bounds[1])

    def focus_selection(self) -> None:
        bounds = self._bounds()
        if not bounds:
            return
        if not self._marks:
            self.view_recent_years(5)
            return
        ds = [_qdate(x) for x in self._marks]
        ds = [d for d in ds if d is not None]
        if not ds:
            self.view_recent_years(5)
            return
        lo, hi = min(ds), max(ds)
        span = max(30, (hi - lo).days)
        pad = timedelta(days=max(30, int(span * 0.25)))
        self._set_view_dates(lo - pad, hi + pad)

    def view_range(self) -> tuple[date, date] | None:
        if self._view_lo is None or self._view_hi is None:
            return None
        return self._view_lo, self._view_hi

    # ---------------- 坐标与兼容命中测试 ----------------
    def _geom(self):
        w, h = max(1, self.width()), max(1, self.height())
        left, right = 68.0, 24.0
        top = 82.0
        axis_y = h - 12.0
        band_h = 16.0
        band_y = axis_y - 22.0
        plot_bottom = band_y - 8.0
        return {"w": w, "h": h, "left": left, "right": right, "top": top,
                "plot_bottom": max(top + 40.0, plot_bottom),
                "band_y": band_y, "band_h": band_h, "axis_y": axis_y}

    def _x_of(self, iso: str, lo: date, hi: date, width: float) -> float:
        """按日期线性映射到 [0, width]（旧测试口径；与视图无关）。"""
        d = _qdate(iso)
        if d is None or hi <= lo:
            return 0.0
        return (d - lo).days / max(1, (hi - lo).days) * width

    def _seg_at(self, x: float) -> dict | None:
        """按整段数据范围命中（旧测试口径；x 越界返回 None）。"""
        bounds = self._bounds()
        if bounds is None or x < 0 or x > self.width():
            return None
        lo, hi = bounds
        day = lo + timedelta(days=int(round((hi - lo).days * (x / max(1, self.width())))))
        for seg in self._segments:
            a, b = _qdate(seg["start"]), _qdate(seg["end"])
            if a and b and a <= day <= b:
                return seg
        return None

    def _x_in_view(self, iso: str, g) -> float | None:
        if self._view_lo is None or self._view_hi is None:
            return None
        d = _qdate(iso)
        if d is None:
            return None
        span = max(1, (self._view_hi - self._view_lo).days)
        return g["left"] + (d - self._view_lo).days / span * (g["w"] - g["left"] - g["right"])

    def _date_at_x(self, x: float) -> date | None:
        g = self._geom()
        if self._view_lo is None or self._view_hi is None:
            return None
        ratio = (x - g["left"]) / max(1.0, g["w"] - g["left"] - g["right"])
        ratio = max(0.0, min(1.0, ratio))
        span = (self._view_hi - self._view_lo).days
        raw = self._view_lo + timedelta(days=int(round(ratio * span)))
        return self._snap(raw)

    def _visible_closes(self) -> list[tuple[str, float]]:
        if self._view_lo is None or self._view_hi is None:
            return []
        lo, hi = self._view_lo.isoformat(), self._view_hi.isoformat()
        return [(d, v) for d, v in self._closes if lo <= d <= hi]

    # ---------------- 绘制 ----------------
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        g = self._geom()
        p.fillRect(0, 0, g["w"], g["h"], theme_qcolor("#ffffff"))
        self._handle_boxes = []
        self._label_boxes = []
        if not (self._segments or self._closes):
            p.setPen(QPen(theme_qcolor("#8a94a6")))
            p.setFont(ui_font(12))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._hint)
            p.end()
            return
        if self._view_lo is None or self._view_hi is None:
            self.view_all()
        lo, hi = self._view_lo, self._view_hi
        L, R = g["left"], g["w"] - g["right"]
        T, PB = g["top"], g["plot_bottom"]
        # ① 横向网格 + 纵轴刻度
        vis = self._visible_closes()
        if len(vis) > 1:
            ys = [v for _d, v in vis]
            y0, y1 = min(ys), max(ys)
            pad = max(1e-9, (y1 - y0) * 0.08)
            y0 -= pad
            y1 += pad
        else:
            y0, y1 = 0.0, 1.0

        def y_of(v: float) -> float:
            return PB - (v - y0) / max(1e-9, y1 - y0) * (PB - T)

        fm10 = ui_font(10)
        p.setFont(fm10)
        for k in range(6):
            v = y0 + (y1 - y0) * k / 5.0
            y = y_of(v)
            p.setPen(QPen(theme_qcolor("#eef1f5"), 1))
            p.drawLine(int(L), int(y), int(R), int(y))
            p.setPen(QPen(theme_qcolor("#93a0b0")))
            p.drawText(QRectF(4, y - 9, L - 10, 18),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       f"{v:,.0f}")
        # ② 年份刻度（按可视宽度自适应间隔，避免挤成一串）
        year_step = max(1, int((hi.year - lo.year) / 8) + (1 if (hi.year - lo.year) % 8 else 0))
        for yr in range(lo.year + 1, hi.year + 1):
            if yr % year_step != 0:
                continue
            d = date(yr, 1, 1)
            if d < lo or d > hi:
                continue
            x = L + (d - lo).days / max(1, (hi - lo).days) * (R - L)
            p.setPen(QPen(theme_qcolor("#f0f2f6"), 1))
            p.drawLine(int(x), int(T), int(x), int(g["band_y"] + g["band_h"]))
            p.setPen(QPen(theme_qcolor("#93a0b0")))
            p.drawText(QRectF(x - 24, g["axis_y"] - 12, 48, 18),
                       int(Qt.AlignmentFlag.AlignCenter), str(yr))
        # ③ 切块背景 + 底部色带
        for seg in self._segments:
            a, b = _qdate(seg["start"]), _qdate(seg["end"])
            if not a or not b or b < lo or a > hi:
                continue
            x0 = L + (max(a, lo) - lo).days / max(1, (hi - lo).days) * (R - L)
            x1 = L + (min(b, hi) - lo).days / max(1, (hi - lo).days) * (R - L)
            c = theme_qcolor(REGIME_COLORS.get(seg.get("regime"), "#64748b"))
            tint = QColor(c)
            tint.setAlpha(14)
            p.fillRect(QRectF(x0, T, max(1.0, x1 - x0), PB - T), tint)
            solid = QColor(c)
            solid.setAlpha(225)
            p.fillRect(QRectF(x0, g["band_y"], max(1.0, x1 - x0), g["band_h"]), solid)
            if x1 - x0 > 52:
                p.setPen(QPen(theme_qcolor("#ffffff")))
                p.setFont(ui_font(10, bold=True))
                txt = REGIME_NAMES.get(seg.get("regime"), "") if x1 - x0 > 88 \
                    else SHORT_NAMES.get(seg.get("regime"), "")
                p.drawText(QRectF(x0, g["band_y"], x1 - x0, g["band_h"]),
                           int(Qt.AlignmentFlag.AlignCenter), txt)
        # ④ 选择区间底色 + 顶部括号标签
        self._paint_selection(p, g, lo, hi, L, R, T, PB)
        # ⑤ 价格线
        if len(vis) > 1:
            poly = QPolygonF([QPointF(
                L + (_qdate(d) - lo).days / max(1, (hi - lo).days) * (R - L), y_of(v))
                for d, v in vis if _qdate(d)])
            p.setPen(QPen(theme_qcolor("#334155"), 1.8))
            p.drawPolyline(poly)
        # ⑥ 每段起止日期（直接标在图上；重叠错行）
        self._paint_segment_labels(p, g, lo, hi, L, R, T)
        # ⑦ 边界线 + 拖动柄
        self._paint_handles(p, g, lo, hi, L, R, T)
        p.end()

    def _paint_selection(self, p: QPainter, g, lo: date, hi: date,
                         L: float, R: float, T: float, PB: float) -> None:
        if not self._marks:
            return
        span = max(1, (hi - lo).days)

        def xof(iso: str) -> float:
            d = _qdate(iso)
            return L + ((d or lo) - lo).days / span * (R - L)

        specs = (("is_start", "is_end", IS_COLOR, theme_qcolor("#eef3ff"),
                  theme_qcolor("#c6d6fb"), "样本内"),
                 ("oos_start", "oos_end", OOS_COLOR, theme_qcolor("#fff5e7"),
                  theme_qcolor("#ecd3ae"), "样本外"))
        fm = ui_font(11, bold=True)
        p.setFont(fm)
        labels = []
        for s0, s1, color, soft, border, tag in specs:
            a, b = _qdate(self._marks[0 if tag == "样本内" else 2]), \
                _qdate(self._marks[1 if tag == "样本内" else 3])
            if not a or not b or b < lo or a > hi:
                continue
            x0, x1 = max(L, xof(self._marks[0 if tag == "样本内" else 2])), \
                min(R, xof(self._marks[1 if tag == "样本内" else 3]))
            if x1 <= x0:
                continue
            tint = theme_qcolor(color)
            tint.setAlpha(26)
            p.fillRect(QRectF(x0, T, x1 - x0, g["band_y"] + g["band_h"] - T), tint)
            # 括号
            by = 36 if not labels else 60
            p.setPen(QPen(theme_qcolor(color), 1.6))
            p.drawLine(int(x0), by, int(x0), by - 5)
            p.drawLine(int(x0), by - 5, int(x1), by - 5)
            p.drawLine(int(x1), by - 5, int(x1), by)
            # 标签
            days = 0
            if a and b:
                days = sum(1 for d in self._all_dates()
                           if a.isoformat() <= d <= b.isoformat())
            text = f"{tag} · {self._marks[0 if tag == '样本内' else 2]} → " \
                   f"{self._marks[1 if tag == '样本内' else 3]} · {days} 日"
            tw = p.fontMetrics().horizontalAdvance(text) + 22
            mid = (x0 + x1) / 2
            lx = max(L, min(R - tw, mid - tw / 2))
            ly = 10 if by == 36 else 34
            p.setPen(QPen(border, 1))
            p.setBrush(soft)
            p.drawRoundedRect(QRectF(lx, ly, tw, 22), 7, 7)
            p.setPen(QPen(theme_qcolor(color)))
            p.drawText(QRectF(lx, ly, tw, 22), int(Qt.AlignmentFlag.AlignCenter), text)
            labels.append((lx, lx + tw))
            p.setBrush(Qt.BrushStyle.NoBrush)
        # 若两个标签水平重叠，重画样本外标签到第二行（简单可靠：只影响视觉）
        if len(labels) == 2 and not (labels[0][1] + 8 < labels[1][0]
                                     or labels[1][1] + 8 < labels[0][0]):
            self._paint_selection_overlap_fix(p, g, lo, hi, L, R)

    def _paint_selection_overlap_fix(self, p: QPainter, g, lo: date, hi: date,
                                     L: float, R: float) -> None:
        """两标签重叠时，把样本外标签重画到第二行（不重画底色/括号）。"""
        if not self._marks:
            return
        a, b = _qdate(self._marks[2]), _qdate(self._marks[3])
        if not a or not b or b < lo or a > hi:
            return
        span = max(1, (hi - lo).days)
        x0 = L + (max(a, lo) - lo).days / span * (R - L)
        x1 = L + (min(b, hi) - lo).days / span * (R - L)
        if x1 <= x0:
            return
        days = sum(1 for d in self._all_dates()
                   if a.isoformat() <= d <= b.isoformat())
        text = f"样本外 · {self._marks[2]} → {self._marks[3]} · {days} 日"
        p.setFont(ui_font(11, bold=True))
        tw = p.fontMetrics().horizontalAdvance(text) + 22
        mid = (x0 + x1) / 2
        lx = max(L, min(R - tw, mid - tw / 2))
        p.setPen(QPen(theme_qcolor("#ecd3ae"), 1))
        p.setBrush(theme_qcolor("#fff5e7"))
        p.drawRoundedRect(QRectF(lx, 34, tw, 22), 7, 7)
        p.setPen(QPen(theme_qcolor(OOS_COLOR)))
        p.drawText(QRectF(lx, 34, tw, 22), int(Qt.AlignmentFlag.AlignCenter), text)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_segment_labels(self, p: QPainter, g, lo: date, hi: date,
                              L: float, R: float, T: float) -> None:
        fm = QFontMetrics(ui_font(10, bold=True))
        p.setFont(ui_font(10, bold=True))
        items = []
        for seg in self._segments:
            a, b = _qdate(seg["start"]), _qdate(seg["end"])
            if not a or not b or b < lo or a > hi:
                continue
            span = max(1, (hi - lo).days)
            x0 = L + (max(a, lo) - lo).days / span * (R - L)
            x1 = L + (min(b, hi) - lo).days / span * (R - L)
            l1, l2 = seg["start"], "~ " + seg["end"]
            w = max(fm.horizontalAdvance(l1), fm.horizontalAdvance(l2)) + 14
            items.append({"seg": seg, "cx": (x0 + x1) / 2, "w": w, "lane": 0})
        lanes: list[float] = []
        for it in items:
            lane = 0
            while lane < len(lanes) and lanes[lane] > it["cx"] - it["w"] / 2 - 4:
                lane += 1
            if lane == len(lanes):
                lanes.append(-1e9)
            lanes[lane] = it["cx"] + it["w"] / 2 + 4
            it["lane"] = lane
        for it in items:
            x = max(L + 2, min(R - it["w"] - 2, it["cx"] - it["w"] / 2))
            y = T + 6 + it["lane"] * 30
            c = theme_qcolor(REGIME_COLORS.get(it["seg"].get("regime"), "#64748b"))
            border = QColor(c)
            border.setAlpha(120)
            bg = theme_qcolor("#ffffff")
            bg.setAlpha(232)
            p.setPen(QPen(border, 1))
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(x, y, it["w"], 26), 5, 5)
            p.setPen(QPen(c))
            p.drawText(QRectF(x, y + 1, it["w"], 13), int(Qt.AlignmentFlag.AlignCenter),
                       it["seg"]["start"])
            p.drawText(QRectF(x, y + 13, it["w"], 13), int(Qt.AlignmentFlag.AlignCenter),
                       "~ " + it["seg"]["end"])
            if it["lane"] > 0:
                p.setPen(QPen(QColor(120, 130, 145, 100), 1, Qt.PenStyle.DashLine))
                p.drawLine(int(it["cx"]), int(y + 26), int(it["cx"]), int(g["band_y"]))
            self._label_boxes.append({**it, "rect": QRectF(x, y, it["w"], 26)})
            p.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_handles(self, p: QPainter, g, lo: date, hi: date,
                       L: float, R: float, T: float) -> None:
        if not self._marks:
            return
        span = max(1, (hi - lo).days)
        font = ui_font(10, bold=True)
        fm = QFontMetrics(font)
        for key, tip in HANDLES:
            idx = {"is_start": 0, "is_end": 1, "oos_start": 2, "oos_end": 3}[key]
            iso = self._marks[idx]
            d = _qdate(iso)
            if not d or d < lo or d > hi:
                continue
            x = L + (d - lo).days / span * (R - L)
            color = theme_qcolor(IS_COLOR if key.startswith("is") else OOS_COLOR)
            p.setPen(QPen(color, 1.4))
            p.drawLine(int(x), 36, int(x), int(g["band_y"] + g["band_h"]))
            rect = QRectF(x - 6, T - 14, 12, 24)
            p.setPen(QPen(color, 1.8))
            p.setBrush(theme_qcolor("#ffffff"))
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(QPen(color, 1.2))
            p.drawLine(int(x - 1.5), int(T - 5), int(x - 1.5), int(T + 4))
            p.drawLine(int(x + 1.5), int(T - 5), int(x + 1.5), int(T + 4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._handle_boxes.append((key, rect.adjusted(-8, -8, 8, 12)))
            if self._drag_key == key:
                p.setFont(font)
                tw = fm.horizontalAdvance(iso) + 16
                lx = max(L, min(R - tw, x - tw / 2))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme_qcolor("#26364b"))
                p.drawRoundedRect(QRectF(lx, T - 42, tw, 21), 6, 6)
                p.setPen(QPen(theme_qcolor("#ffffff")))
                p.drawText(QRectF(lx, T - 42, tw, 21), int(Qt.AlignmentFlag.AlignCenter), iso)
                p.setBrush(Qt.BrushStyle.NoBrush)

    # ---------------- 交互 ----------------
    def _handle_at(self, pos: QPointF) -> str | None:
        for key, rect in self._handle_boxes:
            if rect.contains(pos):
                return key
        return None

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pos = ev.position()
        key = self._handle_at(pos)
        if key is not None:
            self._drag_key = key
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.update()
            return
        g = self._geom()
        if g["left"] <= pos.x() <= g["w"] - g["right"]:
            self._press_pos = QPointF(pos)
            self._press_view = (self._view_lo, self._view_hi) if self._view_lo else None
            self._panning = False

    def mouseMoveEvent(self, ev) -> None:  # noqa: N802
        pos = ev.position()
        if self._drag_key is not None:
            d = self._date_at_x(pos.x())
            if d is not None:
                self._apply_drag(self._drag_key, d)
            return
        if self._press_pos is not None and self._press_view and self._view_lo and self._view_hi:
            dx = pos.x() - self._press_pos.x()
            if abs(dx) > 4:
                self._panning = True
                g = self._geom()
                span_days = (self._press_view[1] - self._press_view[0]).days
                delta = int(round(dx / max(1.0, g["w"] - g["left"] - g["right"]) * span_days))
                self._set_view_dates(self._press_view[0] - timedelta(days=delta),
                                     self._press_view[1] - timedelta(days=delta))
            return
        # 悬停手柄 / 色带：只换光标，不显示读数（用户 2026-12-16 要求抛弃悬停读数）
        if self._handle_at(pos) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor
                           if self._segment_at_x(pos.x()) else Qt.CursorShape.ArrowCursor)

    def _segment_at_x(self, x: float) -> tuple[int, dict] | None:
        g = self._geom()
        if self._view_lo is None or self._view_hi is None:
            return None
        d = self._date_at_x(x)
        if d is None:
            return None
        for i, seg in enumerate(self._segments):
            a, b = _qdate(seg["start"]), _qdate(seg["end"])
            if a and b and a <= d <= b:
                return i, seg
        return None

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag_key is not None:
            self._drag_key = None
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.update()
            self.selection_drag_finished.emit()
            return
        if self._press_pos is None:
            return
        was_pan = self._panning
        pos = ev.position()
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._press_pos = None
        self._press_view = None
        self._panning = False
        if was_pan:
            return
        hit = self._segment_at_x(pos.x())
        if hit is None:
            return
        idx, seg = hit
        if shift:
            self.segment_oos_picked.emit(seg["start"], seg["end"])
            return
        nxt = self._segments[idx + 1] if idx + 1 < len(self._segments) else None
        if nxt is None:
            self.notice.emit("这是最后一段，没有紧随段可配样本外；请拖样本外手柄或选右侧预设")
            return
        self.segment_picked.emit(seg["start"], seg["end"], nxt["start"], nxt["end"])

    def wheelEvent(self, ev) -> None:  # noqa: N802
        if not self._view_lo or not self._view_hi:
            return
        g = self._geom()
        span = (self._view_hi - self._view_lo).days
        factor = 0.82 if ev.angleDelta().y() > 0 else 1.22
        new_span = max(45, min(20000, int(round(span * factor))))
        if new_span == span:
            return
        center = self._date_at_x(ev.position().x()) or \
            (self._view_lo + timedelta(days=span // 2))
        lo = center - timedelta(days=new_span // 2)
        hi = center + timedelta(days=new_span - new_span // 2)
        self._set_view_dates(lo, hi)
        ev.accept()

    def _apply_drag(self, key: str, target: date) -> None:
        if not self._marks:
            return
        dates = self._all_dates()
        if dates:
            d = self._snap(target)
            idx = bisect_left(dates, d.isoformat())
            idx = max(0, min(len(dates) - 1, idx))
            if idx > 0 and dates[idx] != d.isoformat():
                prev = dates[idx - 1]
                if abs((d - (_qdate(prev) or d)).days) < abs(((_qdate(dates[idx]) or d) - d).days):
                    idx -= 1
            cur = []
            for iso in self._marks:
                i = bisect_left(dates, iso)
                cur.append(max(0, min(len(dates) - 1, i)))
            a, b, c, e = cur
            if key == "is_start":
                a = min(idx, b)
            elif key == "is_end":
                b = max(a, min(idx, max(a, c - 1)))
            elif key == "oos_start":
                c = max(b + 1, min(idx, e)) if e > b else min(len(dates) - 1, b + 1)
            elif key == "oos_end":
                e = max(c, idx)
            # 统一兜底：保证 a <= b < c <= e（且 b 不顶到最后一个交易日）
            b = max(0, min(b, len(dates) - 2))
            a = max(0, min(a, b))
            c = max(b + 1, min(c, len(dates) - 1))
            e = max(c, min(e, len(dates) - 1))
            new = (dates[a], dates[b], dates[c], dates[e])
        else:
            # 无交易日历（仅极端兜底）：按日历日约束
            a, b, c, e = (_qdate(x) or target for x in self._marks)
            target = target
            if key == "is_start":
                a = min(target, b)
            elif key == "is_end":
                b = max(a, min(target, c - timedelta(days=1)))
            elif key == "oos_start":
                c = max(b + timedelta(days=1), min(target, e))
            elif key == "oos_end":
                e = max(c, target)
            if c <= b:
                c = b + timedelta(days=1)
                e = max(e, c)
            new = tuple(x.isoformat() for x in (a, b, c, e))
        if new == self._marks:
            return
        self._marks = new
        self.update()
        self.selection_changed.emit(*new)


__all__ = ["RangePriceChart", "REGIME_COLORS", "REGIME_NAMES", "SHORT_NAMES"]
