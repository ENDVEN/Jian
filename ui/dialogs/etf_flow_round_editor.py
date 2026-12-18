"""成本跟踪 · 调整轮次边界弹窗（★2.53 / design/2.53-etf-cost-tracking ?dialog=boundary）。

- 曲线 + 轮次色带 + 可拖拽起点/终点手柄（自绘，不引入新绘图管线）；
- 只改轮次边界（保存为独立覆盖 JSON），不改 ETF 池/成员/原始份额数据；
- 可切换轮次列表中的任意轮次，恢复自动分段、取消、保存并应用。
"""
from __future__ import annotations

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
    """累计净流入曲线 + 轮次色带 + 可拖拽边界手柄。"""

    boundariesChanged = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._curve: list[dict] = []
        self._dates: list[str] = []
        self._cums: list[float] = []
        self._rounds: list[dict] = []
        self._selected_index: int = 0
        self._start_date: str = ""
        self._end_date: str = ""
        self._drag: str = ""
        self._plot = QRectF()
        self._start_x = 0.0
        self._end_x = 0.0
        self._view_lo = 0
        self._view_hi = 0
        self.setMinimumHeight(230)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_data(self, curve, rounds, selected_index: int,
                 start_date: str, end_date: str) -> None:
        pts = []
        for r in (curve or []):
            if not isinstance(r, dict):
                continue
            d = str(r.get("date") or "")[:10]
            c = r.get("cum_yi")
            if d and c is not None:
                pts.append((d, float(c)))
        pts.sort(key=lambda x: x[0])
        self._curve = [{"date": d, "cum": c} for d, c in pts]
        self._dates = [d for d, _c in pts]
        self._cums = [c for _d, c in pts]
        self._rounds = [dict(r) for r in (rounds or []) if isinstance(r, dict)]
        self._selected_index = int(selected_index or 0)
        self._start_date = str(start_date or "")[:10]
        self._end_date = str(end_date or "")[:10]
        self._clamp_dates()
        n = len(self._dates)
        if n:
            s_i = self._index_of(self._start_date)
            e_i = self._index_of(self._end_date)
            span = max(1, e_i - s_i)
            pad = max(5, int(span * 0.18))
            self._view_lo = max(0, s_i - pad * 2)
            self._view_hi = min(n - 1, e_i + pad)
            if self._view_hi - self._view_lo < 5:
                self._view_hi = min(n - 1, self._view_lo + 5)
        else:
            self._view_lo = self._view_hi = 0
        self.update()

    def set_boundaries(self, start_date: str, end_date: str) -> None:
        self._start_date = str(start_date or "")[:10]
        self._end_date = str(end_date or "")[:10]
        self._clamp_dates()
        self.update()

    def boundaries(self) -> tuple[str, str]:
        return self._start_date, self._end_date

    def _clamp_dates(self) -> None:
        if not self._dates:
            return
        if self._start_date not in self._dates:
            self._start_date = self._nearest_date(self._start_date)
        if self._end_date not in self._dates:
            self._end_date = self._nearest_date(self._end_date)
        if self._start_date > self._end_date:
            self._start_date, self._end_date = self._end_date, self._start_date

    def _nearest_date(self, d: str) -> str:
        if not self._dates:
            return ""
        target = str(d or "")[:10]
        if not target:
            return self._dates[-1]
        # 最近交易日（简单线性）
        best = min(self._dates, key=lambda x: abs(int(x.replace("-", "")) - int(target.replace("-", "")))
                   if x.replace("-", "").isdigit() and target.replace("-", "").isdigit() else 0)
        return best

    def _index_of(self, d: str) -> int:
        try:
            return self._dates.index(str(d or "")[:10])
        except ValueError:
            return len(self._dates) - 1 if self._dates else 0

    def _x_of_index(self, idx: int) -> float:
        lo, hi = int(self._view_lo), int(self._view_hi)
        span = max(1, hi - lo)
        i = max(lo, min(hi, int(idx)))
        return self._plot.left() + ((i - lo) / span) * self._plot.width()

    def _index_from_x(self, x: float) -> int:
        if not self._dates:
            return 0
        w = max(1.0, self._plot.width())
        frac = max(0.0, min(1.0, (x - self._plot.left()) / w))
        lo, hi = int(self._view_lo), int(self._view_hi)
        return int(round(lo + frac * max(1, hi - lo)))

    def _round_bounds(self, rec: dict) -> tuple[int, int]:
        if not self._dates:
            return 0, 0
        s = self._index_of(str(rec.get("start") or "")[:10])
        e = self._index_of(str(rec.get("end") or "")[:10])
        return (min(s, e), max(s, e))

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._plot = QRectF(self.rect()).adjusted(46, 22, -18, -44)
        super().resizeEvent(event)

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
        self._plot = r.adjusted(46, 22, -18, -44)
        plot = self._plot
        lo, hi = int(self._view_lo), int(self._view_hi)
        view_cums = self._cums[lo:hi + 1] if hi >= lo else self._cums
        cmin, cmax = min(view_cums), max(view_cums)
        if cmax - cmin < 1e-6:
            cmax = cmin + 1.0
        pad = (cmax - cmin) * 0.08
        cmin -= pad
        cmax += pad

        def y_of(val: float) -> float:
            return plot.bottom() - (val - cmin) / max(1e-9, (cmax - cmin)) * plot.height()

        # 网格 + 0 轴
        p.setFont(ui_font(9))
        p.setPen(QPen(to_qcolor(t.border), 1))
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = plot.top() + frac * plot.height()
            p.setPen(QPen(to_qcolor(t.border), 1, Qt.PenStyle.DashLine if frac == 0.5 else Qt.PenStyle.SolidLine))
            p.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
        if cmin < 0 < cmax:
            y0 = y_of(0.0)
            p.setPen(QPen(to_qcolor(t.border_strong), 1, Qt.PenStyle.DashLine))
            p.drawLine(int(plot.left()), int(y0), int(plot.right()), int(y0))

        # 轮次色带：非选中用很浅 accent；选中用 heat（橙）色带（只画窗口内相交轮次）
        for rec in self._rounds:
            s_idx, e_idx = self._round_bounds(rec)
            if e_idx < lo or s_idx > hi:
                continue
            x1 = self._x_of_index(max(lo, s_idx))
            x2 = self._x_of_index(min(hi, e_idx))
            if x2 < x1:
                x1, x2 = x2, x1
            is_sel = int(rec.get("index") or 0) == int(self._selected_index or 0)
            band_color = t.heat_soft if is_sel else t.accent_soft
            p.setPen(Qt.PenStyle.NoPen)
            col = to_qcolor(band_color)
            col.setAlpha(150 if is_sel else 62)
            p.setBrush(col)
            p.drawRect(QRectF(x1, plot.top(), max(1.0, x2 - x1), plot.height()))

        # 累计净流入曲线（只画窗口内，采样避免绘制过慢）
        curve_path = QPainterPath()
        view_idx = list(range(lo, hi + 1))
        stride = max(1, len(view_idx) // 700)
        sampled = view_idx[::stride]
        if sampled and sampled[-1] != hi:
            sampled.append(hi)
        xs = [self._x_of_index(i) for i in sampled]
        ys = [y_of(self._cums[i]) for i in sampled]
        if xs:
            curve_path.moveTo(xs[0], ys[0])
            for x, y in zip(xs[1:], ys[1:]):
                curve_path.lineTo(x, y)
        p.setPen(QPen(to_qcolor(t.positive), 2.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(curve_path)

        # 日期刻度（窗口范围）
        p.setFont(ui_font(9))
        p.setPen(QPen(to_qcolor(t.faint)))
        fm = QFontMetrics(p.font())
        v_dates = self._dates[lo:hi + 1] if hi >= lo else self._dates
        p.drawText(int(plot.left()), int(plot.bottom() + 17), v_dates[0])
        last_txt = v_dates[-1]
        p.drawText(int(plot.right() - fm.horizontalAdvance(last_txt)), int(plot.bottom() + 17), last_txt)
        mid_txt = v_dates[len(v_dates) // 2]
        p.drawText(int(plot.center().x() - fm.horizontalAdvance(mid_txt) / 2), int(plot.bottom() + 17), mid_txt)

        # 边界手柄
        s_idx = self._index_of(self._start_date)
        e_idx = self._index_of(self._end_date)
        sx = self._x_of_index(s_idx)
        ex = self._x_of_index(e_idx)
        for x, color, label, is_start in ((sx, t.heat, self._start_date, True),
                                          (ex, t.accent, self._end_date, False)):
            p.setPen(QPen(to_qcolor(color), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(int(x), int(plot.top()), int(x), int(plot.bottom()))
            p.setPen(QPen(to_qcolor(t.surface), 2))
            p.setBrush(to_qcolor(t.surface))
            p.drawEllipse(int(x) - 7, int(plot.top()) - 7, 14, 14)
            p.setPen(QPen(to_qcolor(color), 2.2))
            p.setBrush(to_qcolor(t.surface))
            p.drawEllipse(int(x) - 6, int(plot.top()) - 6, 12, 12)
            p.setFont(ui_font(9, bold=True))
            p.setPen(QPen(to_qcolor(color)))
            txt = ("起点 " if is_start else "终点 ") + label
            tw = fm.horizontalAdvance(txt)
            tx = x + 9 if is_start else max(plot.left(), x - tw - 9)
            if tx + tw > plot.right():
                tx = max(plot.left(), plot.right() - tw)
            p.drawText(int(tx), int(plot.top() + 14), txt)
        # 图例
        p.setFont(ui_font(9))
        p.setPen(QPen(to_qcolor(t.faint)))
        p.drawText(int(plot.left()), int(self.height() - 10),
                   "拖动橙色起点/终点手柄微调；仅预览，点「保存并应用」后生效")
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or not self._dates:
            super().mousePressEvent(event)
            return
        x = float(event.position().x())
        if not self._plot.contains(event.position().x(), self._plot.top()):
            super().mousePressEvent(event)
            return
        sx = self._x_of_index(self._index_of(self._start_date))
        ex = self._x_of_index(self._index_of(self._end_date))
        dist_s = abs(x - sx)
        dist_e = abs(x - ex)
        if min(dist_s, dist_e) <= 16:
            self._drag = "start" if dist_s <= dist_e else "end"
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not self._dates:
            return
        x = float(event.position().x())
        if self._drag:
            idx = self._index_from_x(x)
            s_idx = self._index_of(self._start_date)
            e_idx = self._index_of(self._end_date)
            if self._drag == "start":
                idx = max(int(self._view_lo), min(idx, e_idx - 1 if e_idx > self._view_lo else self._view_lo))
                self._start_date = self._dates[idx]
            else:
                idx = max(s_idx + 1 if s_idx < self._view_hi else s_idx,
                          min(idx, int(self._view_hi)))
                self._end_date = self._dates[idx]
            self.boundariesChanged.emit(self._start_date, self._end_date)
            self.update()
            return
        sx = self._x_of_index(self._index_of(self._start_date))
        ex = self._x_of_index(self._index_of(self._end_date))
        if min(abs(x - sx), abs(x - ex)) <= 16 and self._plot.top() <= event.position().y() <= self._plot.bottom() + 6:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag:
            self._drag = ""
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return
        super().mouseReleaseEvent(event)


class RoundBoundaryDialog(QDialog):
    """调整轮次边界弹窗：返回 result_data（round_index/start/end/reset）。"""

    def __init__(self, data: dict, selected_index: int | None = None, parent=None):
        super().__init__(parent)
        self._data = dict(data or {})
        self._rounds = [dict(r) for r in (self._data.get("rounds") or []) if isinstance(r, dict)]
        self._selected = int(selected_index or self._data.get("selected_index") or 0)
        if not self._rounds:
            self._selected = 0
        self._auto_start = ""
        self._auto_end = ""
        self.result_data: dict | None = None
        self._pending_reset = False
        self.setObjectName("EtfCostRoundDialog")
        self.setModal(True)
        self.setWindowTitle("调整轮次边界")
        self.setMinimumSize(980, 690)
        self.setStyleSheet(self._dialog_qss())
        self._build()
        self._select_round(self._selected, initial=True)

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
    border-radius: 8px; padding: 7px 12px; color: {c['text_secondary']}; font-size: 12px; font-weight: 600; }}
QPushButton#EtfCostDialogGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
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
        tl.addWidget(make_chip("只改轮次，不改池/成员", "normal"))
        tl.addStretch(1)
        title_box.addLayout(tl)
        sub = QLabel("自动分段默认按全池累计净流入滞回波段识别；可拖动边界微调轮次起止，"
                     "保存后本页按手动边界重算成本/置信度，不修改 ETF 池、成员名单或原始份额数据。")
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
        ct = QLabel("全池累计净流入曲线 · 拖动边界手柄微调")
        ct.setObjectName("EtfCostDialogPanelTitle")
        ch.addWidget(ct)
        ch.addStretch(1)
        for txt, col in (("■ 前序轮次（已完成）", t.accent_soft), ("■ 选中轮次", t.heat_soft),
                         ("— 累计净流入（选中轮窗景）", t.positive)):
            lb = QLabel(txt)
            lb.setObjectName("EtfCostDialogNote")
            lb.setStyleSheet(f"color:{qss_color(col if '■' in txt else t.positive)}; font-weight:600;")
            ch.addWidget(lb)
        cl.addLayout(ch)
        self.curve_widget = BoundaryCurveWidget()
        self.curve_widget.boundariesChanged.connect(self._on_curve_changed)
        cl.addWidget(self.curve_widget)
        readout = QHBoxLayout()
        readout.setSpacing(14)
        self.lbl_start_readout = QLabel("起点：—")
        self.lbl_end_readout = QLabel("终点：—")
        for lb in (self.lbl_start_readout, self.lbl_end_readout):
            lb.setObjectName("EtfCostDialogNote")
            readout.addWidget(lb)
        readout.addStretch(1)
        hint = QLabel("拖动时仅预览，点「保存并应用」后生效")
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
        lt = QLabel("轮次列表")
        lt.setObjectName("EtfCostDialogPanelTitle")
        lh.addWidget(lt)
        lh.addStretch(1)
        lnote = QLabel(f"当前池 · {len(self._rounds)} 轮")
        lnote.setObjectName("EtfCostDialogNote")
        lh.addWidget(lnote)
        ll.addLayout(lh)
        self._pick_group = QButtonGroup(self)
        self._pick_group.setExclusive(True)
        self._pick_buttons: dict[int, QPushButton] = {}
        pick_scroll = QScrollArea()
        pick_scroll.setObjectName("EtfScroll")
        pick_scroll.setWidgetResizable(True)
        pick_scroll.setFrameShape(QFrame.Shape.NoFrame)
        pick_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        pick_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pick_scroll.setFixedHeight(188)
        pick_host = QWidget()
        pick_host.setObjectName("EtfScrollBody")
        pick_lay = QVBoxLayout(pick_host)
        pick_lay.setContentsMargins(0, 0, 4, 0)
        pick_lay.setSpacing(4)
        for rec in self._rounds:
            ridx = int(rec.get("index") or 0)
            status = "进行中" if not rec.get("completed") else "已完成"
            btn = QPushButton(f"第 {ridx} 轮 · {status}\n{rec.get('start') or '—'} → {rec.get('end') or '—'}")
            btn.setObjectName("EtfCostRoundPick")
            btn.setCheckable(True)
            btn.setFixedHeight(38)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=ridx: self._select_round(k))
            self._pick_group.addButton(btn)
            self._pick_buttons[ridx] = btn
            pick_lay.addWidget(btn)
        pick_lay.addStretch(1)
        pick_scroll.setWidget(pick_host)
        self._pick_scroll = pick_scroll
        ll.addWidget(pick_scroll)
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
        rn = QLabel("拖动后更新")
        rn.setObjectName("EtfCostDialogNote")
        rh.addWidget(rn)
        rl.addLayout(rh)
        fields = QGridLayout()
        fields.setHorizontalSpacing(6)
        fields.setVerticalSpacing(6)
        self.lbl_field_start = QLabel("起点 —")
        self.lbl_field_end = QLabel("终点 —")
        self.lbl_field_mode = QLabel("分段方式：手动边界 · 基于自动 v1")
        self.lbl_field_scope = QLabel("影响范围：仅成本跟踪页轮次")
        for i, lb in enumerate((self.lbl_field_start, self.lbl_field_end,
                                self.lbl_field_mode, self.lbl_field_scope)):
            lb.setObjectName("EtfCostFieldChip")
            fields.addWidget(lb, i // 2, i % 2)
        rl.addLayout(fields)
        tips = QLabel("边界置信度由边界日流量规模、参与指数组/ETF 数（广度）与数据质量合成；"
                      "低置信边界会保留提示，不假装确定。手动边界仅在当前池/规则版本一致时生效。")
        tips.setObjectName("EtfCostDialogNote")
        tips.setWordWrap(True)
        rl.addWidget(tips)
        rl.addStretch(1)
        grid_wrap.addWidget(right_card, 1)
        root.addLayout(grid_wrap)

        # 底部
        foot = QHBoxLayout()
        foot.setSpacing(8)
        note = QLabel("说明：保存只写本地 etf_flow_round_overrides.json（原子写、可按池/规则版本隔离、可恢复自动），"
                      "不改动池配置与原始份额/行情数据。")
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

    def _round_rec(self, ridx: int) -> dict | None:
        return next((r for r in self._rounds if int(r.get("index") or 0) == int(ridx)), None)

    def _select_round(self, ridx: int, initial: bool = False) -> None:
        rec = self._round_rec(ridx)
        if rec is None:
            return
        self._selected = int(ridx)
        self._pending_reset = False
        self._auto_start = str(rec.get("auto_start") or rec.get("start") or "")[:10]
        self._auto_end = str(rec.get("auto_end") or rec.get("end") or "")[:10]
        self._curve_start = str(rec.get("start") or "")[:10]
        self._curve_end = str(rec.get("end") or "")[:10]
        for k, btn in self._pick_buttons.items():
            btn.setChecked(k == self._selected)
        if self._selected in self._pick_buttons:
            btn = self._pick_buttons[self._selected]
            self._pick_scroll.ensureWidgetVisible(btn)
            QTimer.singleShot(0, lambda b=btn: self._pick_scroll.ensureWidgetVisible(b))
        self.curve_widget.set_data(self._data.get("curve") or [], self._rounds,
                                   self._selected, self._curve_start, self._curve_end)
        self._update_readouts(self._curve_start, self._curve_end)
        mode = "手动边界 · 基于自动 v1" if rec.get("manual") else "自动分段 v1"
        self.lbl_field_mode.setText(f"分段方式：{mode}")
        if not initial:
            self.curve_widget.update()

    def _update_readouts(self, start: str, end: str) -> None:
        ridx = self._selected
        self.lbl_start_readout.setText(f"第 {ridx} 轮起点：{start or '—'}（上一轮终点）")
        self.lbl_end_readout.setText(f"第 {ridx} 轮终点：{end or '—'}（数据日/当前）")
        self.lbl_field_start.setText(f"第 {ridx} 轮起点：{start or '—'}")
        self.lbl_field_end.setText(f"第 {ridx} 轮终点：{end or '—'}")

    def _on_curve_changed(self, start: str, end: str) -> None:
        self._curve_start, self._curve_end = start, end
        self._pending_reset = False
        self._update_readouts(start, end)
        self.lbl_field_mode.setText("分段方式：手动边界 · 基于自动 v1")

    def _on_reset(self) -> None:
        self._pending_reset = True
        self._curve_start = self._auto_start
        self._curve_end = self._auto_end
        self.curve_widget.set_boundaries(self._auto_start, self._auto_end)
        self._update_readouts(self._auto_start, self._auto_end)
        self.lbl_field_mode.setText("分段方式：自动分段 v1（点保存后恢复）")

    def _on_save(self) -> None:
        start, end = self.curve_widget.boundaries()
        if not start or not end or start > end:
            return
        auto_same = (start == self._auto_start and end == self._auto_end)
        self.result_data = {
            "round_index": int(self._selected),
            "start": start,
            "end": end,
            "reset": bool(self._pending_reset and auto_same),
        }
        self.accept()
