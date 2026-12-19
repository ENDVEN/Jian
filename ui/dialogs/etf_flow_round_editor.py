"""成本跟踪 · 调整轮次边界弹窗（★2.53 / 2026-12-19 底层与交互重写）。

新能力（相对初版）：
- 坐标轴可缩放/平移：滚轮缩放（鼠标锚点）、左键拖动平移、底部全览条点击/拖动定位、
  「全览」按钮复位；不再被选中轮区间锁死，可编辑任意长周期；
- 任意分界可拖动：悬停/拖动内侧分界手柄，实时移动相邻两轮边界（保持至少 1 个交易日）；
- 轮次数量可变：双击曲线在对应日期插入分界（拆分），或「拆分所选」「与上一轮/下一轮合并」
  （删除分界）；轮次不再固定为自动分段数量，也不会出现区间叠加冲突；
- 保存为完整轮次分区（etf_flow_round_overrides.json v2：rounds=[{start,end}]），
  后端用 `core.etf_cost_metrics.rounds_from_partition` 重算每轮 peak/状态/置信度/成本；
- 支持恢复自动分段、只预览不落盘；不改 ETF 池/成员/原始份额数据。
"""
from __future__ import annotations

import bisect

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import make_chip, qss_color, to_qcolor
from ui.widgets.styles import ui_font

__all__ = ["BoundaryCurveWidget", "RoundBoundaryDialog"]


class BoundaryCurveWidget(QWidget):
    """累计净流入曲线 + 可变轮次分区 + 可拖拽分界手柄 + 缩放平移。"""

    roundSelected = pyqtSignal(int)          # 1-based round index
    partitionChanged = pyqtSignal(list)       # [{"start": date, "end": date}, ...]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._curve: list[dict] = []
        self._dates: list[str] = []
        self._cums: list[float] = []
        self._ranges: list[list[int]] = []    # 连续分区 [[s_idx, e_idx], ...]（0-based）
        self._selected_pos: int = 0           # 0-based
        self._view_lo: int = 0
        self._view_hi: int = 0
        self._drag_mode: str = ""             # "" | "boundary" | "pan" | "overview"
        self._drag_boundary: int = -1         # 分界序号 j（ranges[j] 的终点）
        self._drag_dirty: bool = False
        self._drag_x: float = 0.0
        self._drag_lo: int = 0
        self._drag_hi: int = 0
        self.setMinimumHeight(280)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("滚轮缩放 · 拖动平移 · 拖动分界手柄调整 · 双击曲线插入分界")

    # ---------------- 数据/分区 ----------------
    def _rects(self) -> tuple[QRectF, QRectF]:
        r = QRectF(self.rect())
        plot = r.adjusted(48, 26, -18, -56)
        overview = QRectF(plot.left(), plot.bottom() + 24, plot.width(), 14)
        return plot, overview

    def set_data(self, curve, rounds, selected_index: int,
                 start_date: str = "", end_date: str = "") -> None:
        pts = []
        for r in (curve or []):
            if not isinstance(r, dict):
                continue
            d = str(r.get("date") or "")[:10]
            c = r.get("cum_yi")
            if d and c is not None:
                try:
                    pts.append((d, float(c)))
                except (TypeError, ValueError):
                    continue
        pts.sort(key=lambda x: x[0])
        self._curve = [{"date": d, "cum": c} for d, c in pts]
        self._dates = [d for d, _c in pts]
        self._cums = [c for _d, c in pts]
        n = len(self._dates)
        if n == 0:
            self._ranges = []
            self._selected_pos = 0
            self._view_lo = self._view_hi = 0
            self.update()
            return
        raw_rounds = [dict(r) for r in (rounds or []) if isinstance(r, dict)]
        ranges: list[list[int]] = []
        for rec in raw_rounds:
            s = self._index_of(str(rec.get("start") or "")[:10] or start_date)
            e = self._index_of(str(rec.get("end") or "")[:10] or end_date)
            if e < s:
                s, e = e, s
            if e <= s:
                continue
            ranges.append([s, e])
        ranges.sort(key=lambda x: (x[0], x[1]))
        norm: list[list[int]] = []
        cur = 0
        for _s, e in ranges:
            e = min(max(e, 0), n - 1)
            if e <= cur:
                continue
            norm.append([cur, e])
            cur = e
            if cur >= n - 1:
                break
        if not norm:
            norm = [[0, max(0, n - 1)]]
        elif cur < n - 1:
            norm[-1][1] = n - 1
        self._ranges = norm
        try:
            sel = int(selected_index or 0)
        except (TypeError, ValueError):
            sel = 0
        if sel <= 0 or sel > len(norm):
            sel = len(norm)
        self._selected_pos = sel - 1
        self._drag_mode = ""
        self._drag_boundary = -1
        self._drag_dirty = False
        if n > 1:
            self._focus_range(self._ranges[self._selected_pos][0],
                              self._ranges[self._selected_pos][1])
        else:
            self._view_lo = self._view_hi = 0
        self.update()

    def rounds(self) -> list[dict]:
        out = []
        for s, e in self._ranges:
            if 0 <= s < len(self._dates) and 0 <= e < len(self._dates):
                out.append({"start": self._dates[s], "end": self._dates[e]})
        return out

    def selected_pos(self) -> int:
        return int(self._selected_pos)

    def boundaries(self) -> tuple[str, str]:
        """兼容旧接口：所选轮次起止日期。"""
        if not self._ranges or not self._dates:
            return "", ""
        pos = max(0, min(self._selected_pos, len(self._ranges) - 1))
        s, e = self._ranges[pos]
        return self._dates[s], self._dates[e]

    def can_split(self) -> bool:
        if not self._ranges:
            return False
        pos = max(0, min(self._selected_pos, len(self._ranges) - 1))
        s, e = self._ranges[pos]
        return (e - s) >= 2

    def can_merge_prev(self) -> bool:
        return len(self._ranges) > 1 and 0 < self._selected_pos < len(self._ranges)

    def can_merge_next(self) -> bool:
        return len(self._ranges) > 1 and 0 <= self._selected_pos < len(self._ranges) - 1

    def _emit_partition(self) -> None:
        self.partitionChanged.emit(self.rounds())

    # ---------------- 选择/编辑 ----------------
    def _index_of(self, d: str) -> int:
        if not self._dates:
            return 0
        target = str(d or "")[:10]
        if not target:
            return 0
        try:
            return self._dates.index(target)
        except ValueError:
            pass
        pos = bisect.bisect_left(self._dates, target)
        if pos <= 0:
            return 0
        if pos >= len(self._dates):
            return len(self._dates) - 1
        return pos if self._dates[pos] == target else pos - 1

    def _range_pos_of_index(self, idx: int) -> int:
        for pos, (s, e) in enumerate(self._ranges):
            if s <= idx <= e:
                return pos
        return max(0, min(self._selected_pos, len(self._ranges) - 1))

    def select_round(self, round_index: int, focus: bool = False) -> None:
        try:
            pos = int(round_index) - 1
        except (TypeError, ValueError):
            return
        if 0 <= pos < len(self._ranges):
            self._selected_pos = pos
            if focus:
                s, e = self._ranges[pos]
                self._focus_range(s, e)
            self.update()

    def focus_selected(self) -> None:
        if not self._ranges:
            return
        pos = max(0, min(self._selected_pos, len(self._ranges) - 1))
        s, e = self._ranges[pos]
        self._focus_range(s, e)

    def fit_all(self) -> None:
        n = len(self._dates)
        if n > 1:
            self._set_view(0, n - 1)
        else:
            self._view_lo = self._view_hi = 0
        self.update()

    def split_selected(self, at_index: int | None = None) -> bool:
        """拆分所选轮次（默认在区间内累计净流入最高日插入分界）。"""
        if not self._ranges:
            return False
        pos = max(0, min(self._selected_pos, len(self._ranges) - 1))
        s, e = self._ranges[pos]
        if e - s < 2:
            return False
        if at_index is None:
            peak = max(range(s, e + 1), key=lambda i: self._cums[i])
            cut = peak if (s < peak < e) else (s + e) // 2
        else:
            try:
                cut = int(at_index)
            except (TypeError, ValueError):
                return False
        cut = max(s + 1, min(e - 1, cut))
        if not (s < cut < e):
            return False
        self._ranges[pos:pos + 1] = [[s, cut], [cut, e]]
        self._selected_pos = pos
        self._emit_partition()
        self.update()
        return True

    def merge_prev(self) -> bool:
        if not self.can_merge_prev():
            return False
        pos = self._selected_pos
        s0, _e0 = self._ranges[pos - 1]
        _s1, e1 = self._ranges[pos]
        self._ranges[pos - 1] = [s0, e1]
        del self._ranges[pos]
        self._selected_pos = pos - 1
        self._emit_partition()
        self.update()
        return True

    def merge_next(self) -> bool:
        if not self.can_merge_next():
            return False
        pos = self._selected_pos
        s0, _e0 = self._ranges[pos]
        _s1, e1 = self._ranges[pos + 1]
        self._ranges[pos] = [s0, e1]
        del self._ranges[pos + 1]
        self._selected_pos = pos
        self._emit_partition()
        self.update()
        return True

    def move_boundary(self, boundary_j: int, new_cut_idx: int) -> bool:
        """移动内侧分界 j（ranges[j] 终点）：保持相邻两轮各至少 1 个交易日。"""
        if boundary_j < 0 or boundary_j >= len(self._ranges) - 1:
            return False
        s = self._ranges[boundary_j][0]
        e = self._ranges[boundary_j + 1][1]
        cut = max(s + 1, min(e - 1, int(new_cut_idx)))
        old = self._ranges[boundary_j][1]
        if cut == old:
            return False
        self._ranges[boundary_j][1] = cut
        self._ranges[boundary_j + 1][0] = cut
        return True

    # ---------------- 视图缩放/平移 ----------------
    def _span(self) -> int:
        return max(1, int(self._view_hi) - int(self._view_lo))

    def _x_of_index(self, idx: float, plot: QRectF | None = None) -> float:
        rect = plot or self._rects()[0]
        lo, hi = int(self._view_lo), int(self._view_hi)
        span = max(1, hi - lo)
        return rect.left() + ((float(idx) - lo) / span) * rect.width()

    def _index_from_x(self, x: float, plot: QRectF | None = None) -> int:
        rect = plot or self._rects()[0]
        n = len(self._dates)
        if n <= 1 or rect.width() <= 0:
            return 0
        frac = max(0.0, min(1.0, (float(x) - rect.left()) / rect.width()))
        lo, hi = int(self._view_lo), int(self._view_hi)
        return int(max(0, min(n - 1, round(lo + frac * max(1, hi - lo)))))

    def _set_view(self, lo: float, hi: float) -> None:
        n = len(self._dates)
        if n <= 1:
            self._view_lo = self._view_hi = 0
            return
        min_span = max(4, int(n * 0.01)) if n > 4 else max(1, n - 1)
        span = max(float(min_span), min(float(n - 1), float(hi) - float(lo)))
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

    def _focus_range(self, s: int, e: int) -> None:
        n = len(self._dates)
        if n <= 1:
            self._view_lo = self._view_hi = 0
            return
        span = max(1, e - s)
        pad = max(8, int(span * 0.6))
        self._set_view(s - pad, e + pad)

    def _boundary_x(self, boundary_j: int, plot: QRectF) -> float:
        cut = self._ranges[boundary_j][1]
        return self._x_of_index(cut, plot)

    def _hit_boundary(self, x: float, y: float, plot: QRectF) -> int | None:
        if not plot.top() - 12 <= y <= plot.bottom() + 8:
            return None
        best = None
        best_dist = 9.0
        for j in range(len(self._ranges) - 1):
            bx = self._boundary_x(j, plot)
            dist = abs(x - bx)
            if dist <= best_dist:
                best_dist = dist
                best = j
        return best

    # ---------------- 绘制 ----------------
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
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "暂无累计净流入曲线数据")
            p.end()
            return
        plot, overview = self._rects()
        n = len(self._dates)
        lo, hi = int(self._view_lo), int(self._view_hi)
        if hi <= lo:
            lo, hi = 0, max(1, n - 1)
            self._view_lo, self._view_hi = lo, hi
        lo = max(0, lo)
        hi = min(n - 1, hi)
        view_cums = self._cums[lo:hi + 1]
        cmin, cmax = min(view_cums), max(view_cums)
        if cmax - cmin < 1e-6:
            cmax = cmin + 1.0
        pad_y = (cmax - cmin) * 0.08
        cmin -= pad_y
        cmax += pad_y

        def y_of(val: float) -> float:
            return plot.bottom() - (val - cmin) / max(1e-9, cmax - cmin) * plot.height()

        # 网格 + Y 轴刻度
        p.setFont(ui_font(9))
        fm_y = QFontMetrics(p.font())
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = plot.top() + frac * plot.height()
            p.setPen(QPen(to_qcolor(t.border), 1,
                          Qt.PenStyle.DashLine if frac == 0.5 else Qt.PenStyle.SolidLine))
            p.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
            val = cmin + (1.0 - frac) * (cmax - cmin)
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QRectF(4, y - 7, plot.left() - 10, 14),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       fm_y.elidedText(f"{val:,.0f}", Qt.TextElideMode.ElideRight,
                                       max(10, int(plot.left() - 10))))
        if cmin < 0 < cmax:
            y0 = y_of(0.0)
            p.setPen(QPen(to_qcolor(t.border_strong), 1, Qt.PenStyle.DashLine))
            p.drawLine(int(plot.left()), int(y0), int(plot.right()), int(y0))

        # 轮次色带
        for pos, (s, e) in enumerate(self._ranges):
            if e < lo or s > hi:
                continue
            x1 = self._x_of_index(max(lo, s), plot)
            x2 = self._x_of_index(min(hi, e), plot)
            is_sel = pos == self._selected_pos
            col = to_qcolor(t.heat_soft if is_sel else t.accent_soft)
            col.setAlpha(140 if is_sel else 36)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRect(QRectF(min(x1, x2), plot.top(), max(1.5, abs(x2 - x1)), plot.height()))

        # 内侧分界线与可拖拽手柄
        for j in range(len(self._ranges) - 1):
            cut = self._ranges[j][1]
            if cut < lo or cut > hi:
                continue
            bx = self._boundary_x(j, plot)
            is_sel_edge = j in (self._selected_pos - 1, self._selected_pos)
            dragging = self._drag_mode == "boundary" and self._drag_boundary == j
            color = t.heat if (is_sel_edge or dragging) else t.border_strong
            width = 2.0 if dragging else (1.6 if is_sel_edge else 1.1)
            p.setPen(QPen(to_qcolor(color), width, Qt.PenStyle.DashLine))
            p.drawLine(int(bx), int(plot.top()), int(bx), int(plot.bottom()))
            p.setPen(QPen(to_qcolor(t.surface), 2))
            p.setBrush(to_qcolor(t.surface))
            p.drawEllipse(int(bx) - 7, int(plot.top()) - 7, 14, 14)
            p.setPen(QPen(to_qcolor(t.heat), 2.2))
            p.setBrush(to_qcolor(t.heat_soft if not dragging else t.heat))
            p.drawEllipse(int(bx) - 5, int(plot.top()) - 5, 10, 10)

        # 累计净流入曲线（采样）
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

        # 所选轮次胶囊标签
        if self._ranges:
            pos = max(0, min(self._selected_pos, len(self._ranges) - 1))
            s, e = self._ranges[pos]
            label = f"第 {pos + 1} 轮 · {self._dates[s]} → {self._dates[e]}"
            p.setFont(ui_font(9, bold=True))
            fm_l = QFontMetrics(p.font())
            tw = fm_l.horizontalAdvance(label) + 14
            pill = QRectF(plot.left() + 6, plot.top() + 4, tw, 19)
            p.setPen(QPen(to_qcolor(t.heat_border), 1))
            p.setBrush(to_qcolor(t.heat_soft))
            p.drawRoundedRect(pill, 5, 5)
            p.setPen(QPen(to_qcolor(t.heat_text)))
            p.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), label)

        # 拖动分界时的实时日期提示
        if self._drag_mode == "boundary" and 0 <= self._drag_boundary < len(self._ranges) - 1:
            cut = self._ranges[self._drag_boundary][1]
            bx = self._boundary_x(self._drag_boundary, plot)
            txt = f"分界 {self._dates[cut]}"
            p.setFont(ui_font(9, bold=True))
            fm_d = QFontMetrics(p.font())
            tw = fm_d.horizontalAdvance(txt) + 12
            tx = max(plot.left(), min(plot.right() - tw, bx - tw / 2.0))
            box = QRectF(tx, plot.bottom() - 22, tw, 18)
            p.setPen(QPen(to_qcolor(t.heat_border), 1))
            p.setBrush(to_qcolor(t.surface))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QPen(to_qcolor(t.heat_text)))
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), txt)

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
            p.drawText(QRectF(tx, plot.bottom() + 5, tw + 2, 14), align, txt)

        # 底部全览条：全历史曲线 + 分界刻度 + 所选轮次带 + 视口框
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(to_qcolor(t.surface))
        p.drawRoundedRect(overview, 4, 4)
        if n > 1:
            all_min, all_max = min(self._cums), max(self._cums)
            if all_max - all_min < 1e-6:
                all_max = all_min + 1.0
            path_all = QPainterPath()
            st = max(1, n // 600)
            idx_all = list(range(0, n, st))
            if idx_all[-1] != n - 1:
                idx_all.append(n - 1)
            for j, i in enumerate(idx_all):
                xx = overview.left() + (i / (n - 1)) * overview.width()
                yy = overview.bottom() - 2 - (self._cums[i] - all_min) / (all_max - all_min) * (overview.height() - 4)
                if j == 0:
                    path_all.moveTo(xx, yy)
                else:
                    path_all.lineTo(xx, yy)
            p.setPen(QPen(to_qcolor(t.positive), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path_all)
            if self._ranges:
                pos = max(0, min(self._selected_pos, len(self._ranges) - 1))
                s, e = self._ranges[pos]
                x1 = overview.left() + (s / (n - 1)) * overview.width()
                x2 = overview.left() + (e / (n - 1)) * overview.width()
                col = to_qcolor(t.heat_soft)
                col.setAlpha(180)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawRect(QRectF(min(x1, x2), overview.top() + 1,
                                  max(2.0, abs(x2 - x1)), overview.height() - 2))
            for j in range(len(self._ranges) - 1):
                cut = self._ranges[j][1]
                bx = overview.left() + (cut / (n - 1)) * overview.width()
                p.setPen(QPen(to_qcolor(t.heat), 1))
                p.drawLine(int(round(bx)), int(overview.top() + 2),
                           int(round(bx)), int(overview.bottom() - 2))
            vx1 = overview.left() + (lo / (n - 1)) * overview.width()
            vx2 = overview.left() + (hi / (n - 1)) * overview.width()
            vcol = to_qcolor(t.accent)
            vcol.setAlpha(46)
            p.setPen(QPen(to_qcolor(t.accent), 1.4))
            p.setBrush(vcol)
            p.drawRect(QRectF(min(vx1, vx2), overview.top(),
                              max(3.0, abs(vx2 - vx1)), overview.height()))

        # 交互提示
        p.setPen(QPen(to_qcolor(t.faint)))
        p.setFont(ui_font(8.5))
        p.drawText(QRectF(self.rect().left(), self.height() - 18, self.width(), 14),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   "滚轮缩放 · 拖动平移 · 拖动分界手柄调整相邻两轮 · 双击曲线插入分界 · 底部全览条定位")
        p.end()

    # ---------------- 交互事件 ----------------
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
        min_span = max(4, int(n * 0.01)) if n > 4 else max(1, n - 1)
        factor = 0.80 if delta > 0 else 1.25
        new_span = max(float(min_span), min(float(max(min_span, n - 1)), span * factor))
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
        x = float(pos.x())
        n = len(self._dates)
        if overview.contains(pos) and overview.width() > 0 and n > 1:
            self._drag_mode = "overview"
            frac = max(0.0, min(1.0, (x - overview.left()) / overview.width()))
            center = frac * (n - 1)
            span = self._span()
            self._set_view(center - span / 2.0, center + span / 2.0)
            self.update()
            event.accept()
            return
        if plot.contains(pos):
            boundary_j = self._hit_boundary(x, float(pos.y()), plot)
            if boundary_j is not None:
                self._drag_mode = "boundary"
                self._drag_boundary = int(boundary_j)
                self._drag_dirty = False
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                self.update()
                event.accept()
                return
            idx = self._index_from_x(x, plot)
            new_pos = self._range_pos_of_index(idx)
            if new_pos != self._selected_pos:
                self._selected_pos = new_pos
                self.roundSelected.emit(new_pos + 1)
                self.update()
            self._drag_mode = "pan"
            self._drag_x = x
            self._drag_lo = int(self._view_lo)
            self._drag_hi = int(self._view_hi)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not self._dates:
            return
        plot, overview = self._rects()
        pos = event.position()
        x = float(pos.x())
        n = len(self._dates)
        if self._drag_mode == "overview" and n > 1:
            frac = max(0.0, min(1.0, (x - overview.left()) / max(1.0, overview.width())))
            span = self._span()
            center = frac * (n - 1)
            self._set_view(center - span / 2.0, center + span / 2.0)
            self.update()
            return
        if self._drag_mode == "boundary" and self._drag_boundary >= 0:
            idx = self._index_from_x(x, plot)
            if self.move_boundary(self._drag_boundary, idx):
                self._drag_dirty = True
                self.update()
            return
        if self._drag_mode == "pan" and n > 1:
            dx = x - self._drag_x
            span = self._drag_hi - self._drag_lo
            shift = -dx / max(1.0, plot.width()) * span
            self._set_view(self._drag_lo + shift, self._drag_hi + shift)
            self.update()
            return
        if plot.contains(pos):
            if self._hit_boundary(x, float(pos.y()), plot) is not None:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        mode = self._drag_mode
        dirty = bool(self._drag_dirty)
        self._drag_mode = ""
        self._drag_boundary = -1
        self._drag_dirty = False
        if mode == "boundary" and dirty:
            self._emit_partition()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        if mode:
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if (event.button() != Qt.MouseButton.LeftButton or not self._dates):
            super().mouseDoubleClickEvent(event)
            return
        plot, _overview = self._rects()
        pos = event.position()
        if not plot.contains(pos):
            super().mouseDoubleClickEvent(event)
            return
        idx = self._index_from_x(float(pos.x()), plot)
        rpos = self._range_pos_of_index(idx)
        if rpos < 0 or rpos >= len(self._ranges):
            return
        s, e = self._ranges[rpos]
        if idx <= s or idx >= e or e - s < 2:
            return
        self._selected_pos = rpos
        self.split_selected(at_index=idx)
        event.accept()


class RoundBoundaryDialog(QDialog):
    """调整轮次边界弹窗：返回 result_data（rounds/round_index/start/end/reset）。"""

    def __init__(self, data: dict, selected_index: int | None = None, parent=None):
        super().__init__(parent)
        self._data = dict(data or {})
        self._curve = list(self._data.get("curve") or [])
        cur_raw = sorted(
            [dict(r) for r in (self._data.get("rounds") or []) if isinstance(r, dict)],
            key=lambda r: int(r.get("index") or 0))
        self._current_rounds = [
            {"start": str(r.get("start") or "")[:10], "end": str(r.get("end") or "")[:10]}
            for r in cur_raw if r.get("start") and r.get("end")]
        auto_src = self._data.get("auto_rounds")
        if not isinstance(auto_src, list) or not auto_src:
            auto_src = cur_raw
        self._auto_rounds = [
            {"start": str(r.get("start") or "")[:10], "end": str(r.get("end") or "")[:10]}
            for r in auto_src if isinstance(r, dict) and r.get("start") and r.get("end")]
        self._auto_rounds.sort(key=lambda r: r["start"])
        self._selected_pos = 0
        try:
            sel = int(selected_index or self._data.get("selected_index") or 1)
        except (TypeError, ValueError):
            sel = 1
        if self._current_rounds:
            sel = max(1, min(sel, len(self._current_rounds)))
            self._selected_pos = sel - 1
        self.result_data: dict | None = None
        self._pending_reset = False
        self._pick_buttons: dict[int, QPushButton] = {}
        self.setObjectName("EtfCostRoundDialog")
        self.setModal(True)
        self.setWindowTitle("调整轮次边界")
        self.setMinimumSize(1080, 760)
        self.setStyleSheet(self._dialog_qss())
        self._build()
        self._apply_initial_data()

    @staticmethod
    def _dialog_qss() -> str:
        t = theme_tokens()
        c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
        return f"""
QDialog#EtfCostRoundDialog {{ background: {c['bg']}; }}
QFrame#EtfCostDialogCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#EtfCostDialogTitle {{ font-size: 16px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfCostDialogSub {{ font-size: 11.5px; color: {c['muted']}; }}
QLabel#EtfCostDialogPanelTitle {{ font-size: 11.5px; font-weight: 700; color: {c['text_secondary']}; }}
QLabel#EtfCostDialogNote {{ font-size: 10.5px; color: {c['faint']}; }}
QPushButton#EtfCostRoundPick {{ background: {c['surface_alt']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 7px 9px; text-align: left; color: {c['text_secondary']}; font-size: 11.5px; }}
QPushButton#EtfCostRoundPick:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#EtfCostRoundPick:checked {{ background: {c['accent_soft']}; border-color: {c['accent_border']}; color: {c['accent']}; font-weight: 700; }}
QPushButton#EtfCostDialogGhost {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 7px 10px; color: {c['text_secondary']}; font-size: 11.5px; font-weight: 600; }}
QPushButton#EtfCostDialogGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#EtfCostDialogGhost:disabled {{ color: {c['faint']}; border-color: {c['border']}; }}
QPushButton#EtfCostDialogPrimary {{ background: {c['accent']}; border: 1px solid {c['accent']};
    border-radius: 8px; padding: 7px 14px; color: {c['on_accent']}; font-size: 12px; font-weight: 700; }}
QPushButton#EtfCostDialogPrimary:hover {{ background: {c['accent_hover']}; }}
QLabel#EtfCostFieldChip {{ background: {c['surface_alt']}; border: 1px solid {c['border']};
    border-radius: 7px; padding: 5px 8px; font-size: 11px; color: {c['muted']}; }}
"""

    def _build(self) -> None:
        t = theme_tokens()
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        tl = QHBoxLayout()
        tl.setSpacing(8)
        title = QLabel("调整轮次边界")
        title.setObjectName("EtfCostDialogTitle")
        tl.addWidget(title)
        tl.addWidget(make_chip("自动分段 v1", "blue"))
        tl.addWidget(make_chip("可增删分界 · 轮次数可变", "normal"))
        tl.addWidget(make_chip("只改轮次，不改池/成员", "normal"))
        tl.addStretch(1)
        title_box.addLayout(tl)
        sub = QLabel("自动分段默认按全池累计净流入滞回波段识别；可滚轮缩放/拖动平移坐标轴，"
                     "拖动分界手柄微调、双击曲线插入分界或拆分/合并轮次；保存后按新分区重算"
                     "成本/置信度/出金统计，不修改 ETF 池、成员名单或原始份额数据。")
        sub.setObjectName("EtfCostDialogSub")
        sub.setWordWrap(True)
        title_box.addWidget(sub)
        head.addLayout(title_box, 1)
        close = QPushButton("×")
        close.setObjectName("EtfCostDialogGhost")
        close.setFixedSize(30, 30)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.reject)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        # 曲线卡
        chart_card = QFrame()
        chart_card.setObjectName("EtfCostDialogCard")
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(12, 10, 12, 9)
        cl.setSpacing(5)
        ch = QHBoxLayout()
        ct = QLabel("全池累计净流入曲线 · 拖动分界手柄 / 双击插入分界 / 缩放平移")
        ct.setObjectName("EtfCostDialogPanelTitle")
        ch.addWidget(ct)
        ch.addStretch(1)
        for txt, col in (("■ 前序轮次", t.accent_soft), ("■ 选中轮次", t.heat_soft),
                         ("— 累计净流入", t.positive)):
            lb = QLabel(txt)
            lb.setObjectName("EtfCostDialogNote")
            lb.setStyleSheet(f"color:{qss_color(col if '■' in txt else t.positive)}; font-weight:600;")
            ch.addWidget(lb)
        self.btn_fit = QPushButton("全览")
        self.btn_fit.setObjectName("EtfCostDialogGhost")
        self.btn_fit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fit.setToolTip("显示全历史曲线，便于做大周期轮次划分")
        self.btn_fit.clicked.connect(self._on_fit_all)
        ch.addWidget(self.btn_fit)
        cl.addLayout(ch)
        self.curve_widget = BoundaryCurveWidget()
        self.curve_widget.roundSelected.connect(self._on_round_selected)
        self.curve_widget.partitionChanged.connect(self._on_partition_changed)
        cl.addWidget(self.curve_widget)
        readout = QHBoxLayout()
        readout.setSpacing(14)
        self.lbl_start_readout = QLabel("起点：—")
        self.lbl_end_readout = QLabel("终点：—")
        for lb in (self.lbl_start_readout, self.lbl_end_readout):
            lb.setObjectName("EtfCostDialogNote")
            readout.addWidget(lb)
        readout.addStretch(1)
        hint = QLabel("拖动边界时仅预览，点「保存并应用」后生效")
        hint.setObjectName("EtfCostDialogNote")
        readout.addWidget(hint)
        cl.addLayout(readout)
        root.addWidget(chart_card)

        # 双栏：轮次列表 + 边界读值
        grid_wrap = QHBoxLayout()
        grid_wrap.setSpacing(10)
        left_card = QFrame()
        left_card.setObjectName("EtfCostDialogCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(12, 10, 12, 10)
        ll.setSpacing(6)
        lh = QHBoxLayout()
        lt = QLabel("轮次列表（可拆分/合并，数量可变）")
        lt.setObjectName("EtfCostDialogPanelTitle")
        lh.addWidget(lt)
        lh.addStretch(1)
        self.lbl_round_count = QLabel("当前 — 轮")
        self.lbl_round_count.setObjectName("EtfCostDialogNote")
        lh.addWidget(self.lbl_round_count)
        ll.addLayout(lh)
        self._pick_group = QButtonGroup(self)
        self._pick_group.setExclusive(True)
        pick_scroll = QScrollArea()
        pick_scroll.setObjectName("EtfScroll")
        pick_scroll.setWidgetResizable(True)
        pick_scroll.setFrameShape(QFrame.Shape.NoFrame)
        pick_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        pick_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pick_scroll.setFixedHeight(190)
        pick_host = QWidget()
        pick_host.setObjectName("EtfScrollBody")
        self._pick_lay = QVBoxLayout(pick_host)
        self._pick_lay.setContentsMargins(0, 0, 4, 0)
        self._pick_lay.setSpacing(4)
        self._pick_lay.addStretch(1)
        pick_scroll.setWidget(pick_host)
        self._pick_scroll = pick_scroll
        ll.addWidget(pick_scroll)
        ops = QHBoxLayout()
        ops.setSpacing(6)
        self.btn_split = QPushButton("拆分所选")
        self.btn_split.setObjectName("EtfCostDialogGhost")
        self.btn_split.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_split.setToolTip("在所选轮次内插入分界（累计净流入高点，否则中点），拆成两轮")
        self.btn_split.clicked.connect(self._on_split)
        ops.addWidget(self.btn_split)
        self.btn_merge_prev = QPushButton("与上一轮合并")
        self.btn_merge_prev.setObjectName("EtfCostDialogGhost")
        self.btn_merge_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_merge_prev.setToolTip("删除所选轮次与上一轮之间的分界")
        self.btn_merge_prev.clicked.connect(self._on_merge_prev)
        ops.addWidget(self.btn_merge_prev)
        self.btn_merge_next = QPushButton("与下一轮合并")
        self.btn_merge_next.setObjectName("EtfCostDialogGhost")
        self.btn_merge_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_merge_next.setToolTip("删除所选轮次与下一轮之间的分界")
        self.btn_merge_next.clicked.connect(self._on_merge_next)
        ops.addWidget(self.btn_merge_next)
        ll.addLayout(ops)
        ll.addStretch(1)
        grid_wrap.addWidget(left_card, 1)

        right_card = QFrame()
        right_card.setObjectName("EtfCostDialogCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(12, 10, 12, 10)
        rl.setSpacing(6)
        rh = QHBoxLayout()
        rt = QLabel("边界读值")
        rt.setObjectName("EtfCostDialogPanelTitle")
        rh.addWidget(rt)
        rh.addStretch(1)
        rn = QLabel("拖动/拆分后更新")
        rn.setObjectName("EtfCostDialogNote")
        rh.addWidget(rn)
        rl.addLayout(rh)
        fields = QGridLayout()
        fields.setHorizontalSpacing(6)
        fields.setVerticalSpacing(6)
        self.lbl_field_start = QLabel("起点 —")
        self.lbl_field_end = QLabel("终点 —")
        self.lbl_field_mode = QLabel("分段方式：自动分段 v1")
        self.lbl_field_scope = QLabel("影响范围：仅成本跟踪页轮次（共 — 轮）")
        for i, lb in enumerate((self.lbl_field_start, self.lbl_field_end,
                                self.lbl_field_mode, self.lbl_field_scope)):
            lb.setObjectName("EtfCostFieldChip")
            fields.addWidget(lb, i // 2, i % 2)
        rl.addLayout(fields)
        tips = QLabel("交互：滚轮缩放坐标轴（鼠标位置为锚点）；左键拖动曲线平移；"
                      "拖动橙色分界圆点调整相邻两轮边界；双击曲线在当前日期插入分界（拆分）；"
                      "底部全览条点击/拖动快速定位全历史；「全览」按钮复位视图。"
                      "分界按交易日对齐，相邻两轮至少保留 1 个交易日，不会出现区间叠加。"
                      "保存后按显式分区重算每轮峰值/状态/成本/置信度/出金行为，最后一段（截至数据日）为进行中。")
        tips.setObjectName("EtfCostDialogNote")
        tips.setWordWrap(True)
        rl.addWidget(tips)
        rl.addStretch(1)
        grid_wrap.addWidget(right_card, 1)
        root.addLayout(grid_wrap)

        # 底部
        foot = QHBoxLayout()
        foot.setSpacing(8)
        note = QLabel("说明：保存只写本地 etf_flow_round_overrides.json v2（原子写、可按池/规则版本隔离、"
                      "可恢复自动），不改动池配置与原始份额/行情数据。")
        note.setObjectName("EtfCostDialogNote")
        note.setWordWrap(True)
        foot.addWidget(note, 1)
        self.btn_reset = QPushButton("恢复自动分段")
        self.btn_reset.setObjectName("EtfCostDialogGhost")
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self._on_reset)
        foot.addWidget(self.btn_reset)
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("EtfCostDialogGhost")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)
        btn_save = QPushButton("保存并应用")
        btn_save.setObjectName("EtfCostDialogPrimary")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._on_save)
        foot.addWidget(btn_save)
        root.addLayout(foot)

    # ---------------- 初始化/刷新 ----------------
    def _apply_initial_data(self) -> None:
        self.curve_widget.set_data(self._curve, self._current_rounds,
                                   self._selected_pos + 1)
        self._refresh_round_buttons()
        self._update_readouts()

    @staticmethod
    def _norm_partition(rounds) -> list[tuple[str, str]]:
        out = []
        for rec in rounds or []:
            if not isinstance(rec, dict):
                continue
            s = str(rec.get("start") or "")[:10]
            e = str(rec.get("end") or "")[:10]
            if s and e:
                out.append((s, e))
        return out

    def _partition_equals_auto(self) -> bool:
        if not self._auto_rounds:
            return False
        return self._norm_partition(self.curve_widget.rounds()) == self._norm_partition(self._auto_rounds)

    def _refresh_round_buttons(self) -> None:
        rounds = self.curve_widget.rounds()
        # 清理旧按钮
        for btn in list(self._pick_buttons.values()):
            try:
                self._pick_group.removeButton(btn)
            except Exception:  # noqa: BLE001
                pass
            self._pick_lay.removeWidget(btn)
            btn.setParent(None)
            btn.deleteLater()
        self._pick_buttons = {}
        # 移除末尾 stretch 之前插入
        insert_at = max(0, self._pick_lay.count() - 1)
        last_i = len(rounds) - 1
        for pos, rec in enumerate(rounds):
            status = "进行中" if pos == last_i else "已完成"
            btn = QPushButton(f"第 {pos + 1} 轮 · {status}\n{rec.get('start')} → {rec.get('end')}")
            btn.setObjectName("EtfCostRoundPick")
            btn.setCheckable(True)
            btn.setFixedHeight(40)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=pos: self._select_round(p + 1, focus=True))
            self._pick_group.addButton(btn)
            self._pick_buttons[pos] = btn
            self._pick_lay.insertWidget(insert_at + pos, btn)
        self.lbl_round_count.setText(f"当前 {len(rounds)} 轮")
        self._sync_button_checks(ensure_visible=False)

    def _sync_button_checks(self, ensure_visible: bool = True) -> None:
        pos = self.curve_widget.selected_pos()
        for k, btn in self._pick_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(k == pos)
            btn.blockSignals(False)
        if ensure_visible and pos in self._pick_buttons:
            btn = self._pick_buttons[pos]
            self._pick_scroll.ensureWidgetVisible(btn)
            QTimer.singleShot(0, lambda b=btn: self._pick_scroll.ensureWidgetVisible(b))

    def _update_readouts(self) -> None:
        rounds = self.curve_widget.rounds()
        if not rounds:
            self.lbl_start_readout.setText("起点：—")
            self.lbl_end_readout.setText("终点：—")
            self.lbl_field_start.setText("起点 —")
            self.lbl_field_end.setText("终点 —")
            return
        pos = max(0, min(self.curve_widget.selected_pos(), len(rounds) - 1))
        rec = rounds[pos]
        start, end = str(rec.get("start") or ""), str(rec.get("end") or "")
        ridx = pos + 1
        self.lbl_start_readout.setText(f"第 {ridx} 轮起点：{start or '—'}（上一轮终点/数据起点）")
        self.lbl_end_readout.setText(f"第 {ridx} 轮终点：{end or '—'}（下一轮起点/数据日）")
        self.lbl_field_start.setText(f"第 {ridx} 轮起点：{start or '—'}")
        self.lbl_field_end.setText(f"第 {ridx} 轮终点：{end or '—'}")
        same_auto = self._partition_equals_auto()
        if self._pending_reset and same_auto:
            mode = "自动分段 v1（点保存后恢复）"
        elif same_auto:
            mode = "自动分段 v1"
        else:
            mode = "手动边界 · 基于自动 v1"
        self.lbl_field_mode.setText(f"分段方式：{mode}")
        self.lbl_field_scope.setText(
            f"影响范围：成本页轮次/成本/出金统计（共 {len(rounds)} 轮）")
        self.btn_split.setEnabled(self.curve_widget.can_split())
        self.btn_merge_prev.setEnabled(self.curve_widget.can_merge_prev())
        self.btn_merge_next.setEnabled(self.curve_widget.can_merge_next())

    # ---------------- 事件 ----------------
    def _on_round_selected(self, round_index: int) -> None:
        self._sync_button_checks(ensure_visible=True)
        self._update_readouts()

    def _select_round(self, round_index: int, focus: bool = False) -> None:
        self.curve_widget.select_round(round_index, focus=focus)
        self._sync_button_checks(ensure_visible=True)
        self._update_readouts()

    def _on_partition_changed(self, rounds) -> None:
        self._current_rounds = [dict(r) for r in (rounds or []) if isinstance(r, dict)]
        self._pending_reset = False
        self._refresh_round_buttons()
        self._update_readouts()

    def _on_fit_all(self) -> None:
        self.curve_widget.fit_all()

    def _on_split(self) -> None:
        self.curve_widget.split_selected()

    def _on_merge_prev(self) -> None:
        self.curve_widget.merge_prev()

    def _on_merge_next(self) -> None:
        self.curve_widget.merge_next()

    def _on_reset(self) -> None:
        if not self._auto_rounds:
            return
        self._pending_reset = True
        pos = max(0, min(self.curve_widget.selected_pos(), len(self._auto_rounds) - 1))
        self.curve_widget.set_data(self._curve, self._auto_rounds, pos + 1)
        self._refresh_round_buttons()
        self._update_readouts()

    def _on_save(self) -> None:
        rounds = self.curve_widget.rounds()
        if not rounds:
            return
        pos = max(0, min(self.curve_widget.selected_pos(), len(rounds) - 1))
        sel = rounds[pos]
        same_auto = self._norm_partition(rounds) == self._norm_partition(self._auto_rounds)
        self.result_data = {
            "round_index": pos + 1,
            "start": sel.get("start") or "",
            "end": sel.get("end") or "",
            "rounds": rounds,
            "reset": bool(self._pending_reset and same_auto),
        }
        self.accept()
