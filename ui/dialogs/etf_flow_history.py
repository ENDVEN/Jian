"""国家队跟踪 · 历史回看日历弹窗（★2.31 / ETF-FLOW-TOPIC §16，含 C 按需回补）。

- 本地可用交易日高亮；点本地范围外更早日期 → 标记“需回补历史”，确认后后台回补；
- 点非交易日/无数据日（本地范围及之后）自动**只向前**回退到最近有数据日；
- 底部「回到最新」退出历史回看；「回看 / 回看并补历史」确认；
- 颜色全部来自 `ui.theme.theme_tokens()`，浅/深 token 均可读。
"""
from __future__ import annotations

from PyQt6.QtCore import QDate, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QTextCharFormat
from PyQt6.QtWidgets import (QCalendarWidget, QDialog, QFrame, QHBoxLayout,
                             QLabel, QPushButton, QVBoxLayout)

from core.etf_flow_metrics import resolve_history_date
from data.etf_flow_contracts import HISTORY_EARLIEST_DATE
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import qss_color, to_qcolor

__all__ = ["HistoryDateDialog", "build_history_qss"]


def build_history_qss(tokens=None) -> str:
    t = tokens or theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QDialog {{ background: {c['bg']}; }}
QFrame#HistCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#HistTitle {{ font-size: 16px; font-weight: 700; color: {c['text']}; }}
QLabel#HistHint {{ font-size: 11.5px; color: {c['muted']}; }}
QLabel#HistInfo {{ font-size: 11.5px; color: {c['text_secondary']}; }}
QLabel#HistRange {{ font-size: 10.5px; color: {c['faint']}; }}
QCalendarWidget {{ background: {c['surface']}; color: {c['text']}; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {c['surface_alt']};
    border-bottom: 1px solid {c['border']}; }}
QCalendarWidget QToolButton {{ color: {c['text_secondary']}; background: transparent;
    border: 0; border-radius: 6px; padding: 4px 8px; font-size: 12px; font-weight: 600; }}
QCalendarWidget QToolButton:hover {{ background: {c['accent_soft']}; color: {c['accent']}; }}
QCalendarWidget QSpinBox {{ background: {c['surface']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 6px; padding: 2px 6px; }}
QCalendarWidget QAbstractItemView:enabled {{ background: {c['surface']}; color: {c['text']};
    selection-background-color: {c['accent_soft']}; selection-color: {c['accent']};
    outline: 0; }}
QCalendarWidget QAbstractItemView:disabled {{ color: {c['faint']}; }}
QPushButton#HistPrimary {{ background: {c['accent']}; color: {c['on_accent']}; border: 1px solid {c['accent']};
    border-radius: 8px; padding: 7px 14px; font-size: 12.5px; font-weight: 600; }}
QPushButton#HistPrimary:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#HistPrimary:disabled {{ background: {c['border_strong']}; border-color: {c['border_strong']}; }}
QPushButton#HistGhost {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 7px 12px;
    font-size: 12.5px; font-weight: 600; }}
QPushButton#HistGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
"""


class HistoryDateDialog(QDialog):
    batch_requested = pyqtSignal()

    def __init__(self, parent=None, dates=None, current: str | None = None,
                 earliest_date: str = HISTORY_EARLIEST_DATE,
                 trading_dates=None, calendar_dates=None,
                 latest_view_date: str = ""):
        super().__init__(parent)
        self.setWindowTitle("历史回看")
        self.setModal(True)
        self.setMinimumSize(440, 530)
        self.setStyleSheet(build_history_qss())
        self._dates = sorted({str(d) for d in (dates or []) if str(d)})
        self._latest_view = str(latest_view_date or (self._dates[-1] if self._dates else ""))
        self._view_dates = sorted(set(self._dates) | ({self._latest_view} if self._latest_view else set()))
        self._available = set(self._view_dates)
        self._current = str(current or "")
        self._earliest = str(earliest_date or HISTORY_EARLIEST_DATE)
        self._trading_dates = {str(d) for d in (trading_dates or []) if str(d)}
        self._calendar_dates = {str(d) for d in (calendar_dates or []) if str(d)}
        self._resolved: str | None = None
        self._result: str | None = None
        self._needs_backfill = False
        self._snapped = False
        self._snapped_from = ""
        self._batch = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        title = QLabel("选择回看日期")
        title.setObjectName("HistTitle")
        root.addWidget(title)
        hint = QLabel(
            "高亮 = 本地可查看数据；斜体 = 本地没有可用历史（回看时按需后台回补）；"
            "最新交易日（含今天）可直接查看（份额未披露时显示待披露）；"
            "非交易日会自动向前回退到最近有数据日。")
        hint.setObjectName("HistHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        card = QFrame()
        card.setObjectName("HistCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(8, 8, 8, 8)
        cl.setSpacing(6)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(
            QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.setNavigationBarVisible(True)
        cl.addWidget(self.calendar)
        root.addWidget(card, 1)

        today = QDate.currentDate()
        qmin = QDate.fromString(self._earliest, "yyyy-MM-dd")
        if self._dates:
            local_min = QDate.fromString(self._dates[0], "yyyy-MM-dd")
            local_max = QDate.fromString(self._dates[-1], "yyyy-MM-dd")
            if local_min < qmin:
                qmin = local_min
            qmax = today if today > local_max else local_max
        else:
            qmax = today
        if qmax < qmin:
            qmax = qmin
        lv_q = QDate.fromString(self._latest_view, "yyyy-MM-dd") if self._latest_view else QDate()
        if lv_q.isValid() and lv_q > qmax:
            qmax = lv_q
        self.calendar.setDateRange(qmin, qmax)
        self._paint_formats(qmin, qmax)

        if self._dates:
            init = (self._current if self._current in self._available
                    else (self._latest_view or self._dates[-1]))
            self.calendar.setSelectedDate(QDate.fromString(init, "yyyy-MM-dd"))
            self._resolved = init
            self._result = init
            lv_txt = (f"；最新数据日 {self._latest_view}（可直接查看）"
                      if self._latest_view else "")
            range_lbl = QLabel(
                f"本地可用：{self._dates[0]} ~ {self._dates[-1]}（共 {len(self._dates)} 个交易日）{lv_txt}；"
                f"更早或本地缺失的交易日（最早 {self._earliest}）可在回看时按需回补。")
        else:
            self.calendar.setSelectedDate(qmax)
            self._resolved = None
            self._result = None
            range_lbl = QLabel(
                f"本地暂无历史数据；选择日期后可按需回补（最早 {self._earliest}）。")
        range_lbl.setObjectName("HistRange")
        range_lbl.setWordWrap(True)
        root.addWidget(range_lbl)

        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("HistInfo")
        self.lbl_info.setWordWrap(True)
        root.addWidget(self.lbl_info)
        self._update_info()

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_latest = QPushButton("回到最新")
        self.btn_latest.setObjectName("HistGhost")
        self.btn_latest.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_latest.clicked.connect(self._accept_latest)
        btns.addWidget(self.btn_latest)
        self.btn_batch = QPushButton("批量回补…")
        self.btn_batch.setObjectName("HistGhost")
        self.btn_batch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch.setToolTip("按区间批量回补长期缺失的历史份额/净值")
        self.btn_batch.clicked.connect(self._request_batch)
        btns.addWidget(self.btn_batch)
        btns.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("HistGhost")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        btns.addWidget(self.btn_cancel)
        self.btn_ok = QPushButton("回看")
        self.btn_ok.setObjectName("HistPrimary")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self._accept_selected)
        btns.addWidget(self.btn_ok)
        root.addLayout(btns)

        self.calendar.clicked.connect(self._on_clicked)
        self.calendar.activated.connect(self._on_clicked)
        self._sync_buttons()

    # ---- helpers ----
    def _paint_formats(self, qmin: QDate, qmax: QDate) -> None:
        t = theme_tokens()
        avail_fmt = QTextCharFormat()
        avail_fmt.setFontWeight(QFont.Weight.Bold)
        avail_fmt.setForeground(to_qcolor(t.accent))
        off_fmt = QTextCharFormat()
        off_fmt.setForeground(to_qcolor(t.faint))
        backfill_fmt = QTextCharFormat()
        backfill_fmt.setFontItalic(True)
        backfill_fmt.setForeground(to_qcolor(t.text_secondary))
        local_min = self._dates[0] if self._dates else ""
        local_max = self._dates[-1] if self._dates else ""
        d = qmin
        while d <= qmax:
            iso = d.toString("yyyy-MM-dd")
            if iso in self._available:
                fmt = avail_fmt
            elif self._dates and local_min <= iso <= local_max:
                fmt = backfill_fmt if self._is_trading_day(iso) else off_fmt
            elif self._dates and iso > local_max:
                fmt = backfill_fmt if self._is_trading_day(iso) else off_fmt
            else:
                fmt = backfill_fmt
            self.calendar.setDateTextFormat(d, fmt)
            d = d.addDays(1)

    def _is_trading_day(self, date: str) -> bool:
        """本地日线已覆盖 / 本机交易日历命中 → 交易日；无日历时仅按工作日兜底。"""
        if date in self._trading_dates:
            return True
        if self._calendar_dates:
            return date in self._calendar_dates
        q = QDate.fromString(date, "yyyy-MM-dd")
        return q.isValid() and q.dayOfWeek() <= 5

    def _resolve(self, qdate: QDate) -> tuple[str | None, bool, bool]:
        """返回 (有效日期, 是否需回补, 是否向前回退)。"""
        requested = qdate.toString("yyyy-MM-dd")
        if not self._dates:
            return requested, True, False
        if self._latest_view and requested == self._latest_view:
            # 最新数据日（今天/最新交易日）直接可看（份额未披露显示待披露），绝不回补/跳回前一日
            return self._latest_view, False, False
        if requested in self._view_dates:
            return requested, False, False
        local_min = self._dates[0]
        if requested < local_min:
            # 早于本地缓存：按需回补（回补服务内部只向前落到最近交易日）
            return requested, True, False
        if self._is_trading_day(requested):
            # 是交易日但本地没有可用份额/净值历史 → 不是“跳到更早日”，而是按需回补
            return requested, True, False
        resolved = resolve_history_date(requested, self._view_dates)
        snapped = bool(resolved and resolved != requested)
        return resolved, False, snapped

    def _update_info(self) -> None:
        if self._needs_backfill:
            self.lbl_info.setText(
                f"本地尚无 {self._resolved} 的可用份额/净值历史；点击「回看并补历史」将后台回补"
                "（约 45 个交易日；非交易日向前回退）。")
            return
        if not self._resolved:
            self.lbl_info.setText("请选择日期；早于本地范围可回看并补历史。")
            return
        if self._snapped and self._snapped_from:
            self.lbl_info.setText(
                f"{self._snapped_from} 无数据，已向前回退到最近有数据日 {self._resolved}。")
            return
        if self._latest_view and self._resolved == self._latest_view:
            self.lbl_info.setText(
                f"最新数据日：{self._resolved}（所有面板统一按该日；份额未披露时显示待披露，不借用前一交易日）。")
            return
        prefix = "当前回看：" if self._current else "历史回看："
        self.lbl_info.setText(f"{prefix}{self._resolved}")

    def _sync_buttons(self) -> None:
        self.btn_ok.setEnabled(bool(self._resolved))
        if self._needs_backfill:
            self.btn_ok.setText("回看并补历史")
        elif self._latest_view and self._resolved == self._latest_view:
            self.btn_ok.setText("查看最新")
        else:
            self.btn_ok.setText("回看")

    def _on_clicked(self, qdate: QDate) -> None:
        requested = qdate.toString("yyyy-MM-dd")
        resolved, need_backfill, snapped = self._resolve(qdate)
        self._resolved = resolved
        self._needs_backfill = need_backfill
        self._snapped = snapped
        self._snapped_from = requested if snapped else ""
        if snapped and resolved:
            # 自动跳到最近有数据日（只向前）
            self.calendar.blockSignals(True)
            self.calendar.setSelectedDate(QDate.fromString(resolved, "yyyy-MM-dd"))
            self.calendar.blockSignals(False)
        self._update_info()
        self._sync_buttons()

    def _accept_selected(self) -> None:
        if not self._resolved:
            return
        self._result = self._resolved
        self.accept()

    def _accept_latest(self) -> None:
        self._result = None
        self._needs_backfill = False
        self.accept()

    def _request_batch(self) -> None:
        self._batch = True
        self.batch_requested.emit()
        self.accept()

    def wants_batch(self) -> bool:
        """是否点击了「批量回补…」（由页面在 exec() 返回后打开批量弹窗）。"""
        return bool(self._batch)

    def selected_date(self) -> str | None:
        """返回选中的回看日期；None 表示回到最新。"""
        return self._result

    def needs_backfill(self) -> bool:
        """所选日期是否早于本地缓存、需要按需回补。"""
        return bool(self._needs_backfill)
