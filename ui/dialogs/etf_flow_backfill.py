"""国家队跟踪 · 批量回补历史弹窗（★2.35 / ETF-FLOW-TOPIC §19 后续）。

- 显示本地日线/份额覆盖与缺失区间，快捷档（缺失区间 / 近1年 / 近3年 / 2018至今）+ 自定义起止；
- 开始后经 `EtfFlowView` 启动后台 `EtfFlowRangeBackfillWorker`（页面不自造 QThread）；
- 进度/停止/完成摘要；取消保留已提交分块，可再次回补续传；
- 颜色全部来自 `ui.theme.theme_tokens()`。
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QDate, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                             QProgressBar, QPushButton, QVBoxLayout)

from data.etf_flow_contracts import HISTORY_EARLIEST_DATE
from ui.theme import theme_tokens
from ui.widgets.custom_widgets import NoWheelDateEdit
from ui.widgets.etf_flow_parts import qss_color
from ui.widgets.styles import date_edit_qss

__all__ = ["BackfillDialog", "build_backfill_qss"]


def build_backfill_qss(tokens=None) -> str:
    t = tokens or theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    date_qss = date_edit_qss(
        widget="QDateEdit", border=c["border"], radius=8, padding="4px 8px",
        font_size=12, color=c["text"], background=c["surface"],
        arrow=c["muted"],
    )
    return f"""
QDialog {{ background: {c['bg']}; }}
QFrame#BackfillCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#BackfillTitle {{ font-size: 16px; font-weight: 700; color: {c['text']}; }}
QLabel#BackfillHint {{ font-size: 11.5px; color: {c['muted']}; }}
QLabel#BackfillInfo {{ font-size: 11.5px; color: {c['text_secondary']}; }}
QLabel#BackfillStatus {{ font-size: 11.5px; color: {c['accent']}; font-weight: 600; }}
QLabel#BackfillResult {{ font-size: 11.5px; color: {c['text_secondary']}; }}
QCheckBox {{ color: {c['text_secondary']}; font-size: 11.5px; spacing: 6px; }}
QProgressBar#BackfillProgress {{ background: {c['track']}; border: none; border-radius: 5px; height: 10px; }}
QProgressBar#BackfillProgress::chunk {{ background: {c['accent']}; border-radius: 5px; }}
QPushButton#BackfillPrimary {{ background: {c['accent']}; color: {c['on_accent']};
    border: 1px solid {c['accent']}; border-radius: 8px; padding: 7px 14px;
    font-size: 12.5px; font-weight: 600; }}
QPushButton#BackfillPrimary:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#BackfillPrimary:disabled {{ background: {c['border_strong']}; border-color: {c['border_strong']}; }}
QPushButton#BackfillGhost {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 10px;
    font-size: 11.5px; font-weight: 600; }}
QPushButton#BackfillGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
{date_qss}
"""


def _weekdays_between(start: QDate, end: QDate) -> int:
    """粗略工作日数（仅用于估算文案，不冒充交易日历）。"""
    if not start.isValid() or not end.isValid() or end < start:
        return 0
    n = 0
    d = start
    while d <= end:
        if d.dayOfWeek() <= 5:
            n += 1
        d = d.addDays(1)
    return n


class BackfillDialog(QDialog):
    start_requested = pyqtSignal(str, str, bool)
    stop_requested = pyqtSignal()

    def __init__(self, coverage: dict | None = None, parent=None):
        super().__init__(parent)
        self._coverage = dict(coverage or {})
        self._running = False
        self._close_after_finish = False
        self.setWindowTitle("批量回补历史")
        self.setModal(True)
        self.setMinimumSize(520, 430)
        self.setStyleSheet(build_backfill_qss())

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel("批量回补历史")
        title.setObjectName("BackfillTitle")
        root.addWidget(title)
        hint = QLabel(
            "按当时已上市核心成分回补份额与净值；按块抓取并逐块落盘，"
            "可随时停止；已完成的块会保留，下次自动从缺口续传。")
        hint.setObjectName("BackfillHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        card = QFrame()
        card.setObjectName("BackfillCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(6)
        ctitle = QLabel("本地历史覆盖")
        ctitle.setObjectName("BackfillTitle")
        cl.addWidget(ctitle)
        self.lbl_cov_body = QLabel("")
        self.lbl_cov_body.setObjectName("BackfillInfo")
        self.lbl_cov_body.setWordWrap(True)
        cl.addWidget(self.lbl_cov_body)
        root.addWidget(card)

        self._earliest = str(self._coverage.get("earliest") or HISTORY_EARLIEST_DATE)
        self._daily_end = str(self._coverage.get("daily_end") or "")
        qmin = QDate.fromString(self._earliest, "yyyy-MM-dd")
        if not qmin.isValid():
            qmin = QDate.fromString(HISTORY_EARLIEST_DATE, "yyyy-MM-dd")
        qmax = QDate.fromString(self._daily_end, "yyyy-MM-dd")
        if not qmax.isValid() or qmax < qmin:
            qmax = QDate.currentDate()
        if qmax < qmin:
            qmax = qmin

        range_row = QHBoxLayout()
        range_row.setSpacing(8)
        range_row.addWidget(QLabel("回补区间"))
        self.date_start = NoWheelDateEdit(qmin)
        self.date_end = NoWheelDateEdit(qmax)
        for w in (self.date_start, self.date_end):
            w.setCalendarPopup(True)
            w.setDisplayFormat("yyyy-MM-dd")
            w.setMinimumDate(qmin)
            w.setMaximumDate(qmax)
            w.setMinimumWidth(118)
            w.dateChanged.connect(lambda _d: self._update_estimate())
        range_row.addWidget(self.date_start)
        range_row.addWidget(QLabel("至"))
        range_row.addWidget(self.date_end)
        range_row.addStretch(1)
        root.addLayout(range_row)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel("快捷"))
        self.preset_buttons: dict[str, QPushButton] = {}
        for key, text in (("missing", "缺失区间"), ("1y", "近 1 年"),
                          ("3y", "近 3 年"), ("all", "2018 至今")):
            b = QPushButton(text)
            b.setObjectName("BackfillGhost")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self.apply_preset(k))
            self.preset_buttons[key] = b
            preset_row.addWidget(b)
        preset_row.addStretch(1)
        root.addLayout(preset_row)

        self.chk_nav = QCheckBox("同时回补历史净值（较慢；缺净值自动用收盘价兜底并标注）")
        self.chk_nav.setChecked(True)
        root.addWidget(self.chk_nav)

        self.lbl_estimate = QLabel("")
        self.lbl_estimate.setObjectName("BackfillHint")
        self.lbl_estimate.setWordWrap(True)
        root.addWidget(self.lbl_estimate)

        self.progress = QProgressBar()
        self.progress.setObjectName("BackfillProgress")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        root.addWidget(self.progress)

        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("BackfillStatus")
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)

        self.lbl_result = QLabel("")
        self.lbl_result.setObjectName("BackfillResult")
        self.lbl_result.setWordWrap(True)
        root.addWidget(self.lbl_result)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setObjectName("BackfillGhost")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self._on_close)
        btns.addWidget(self.btn_close)
        btns.addStretch(1)
        self.btn_stop = QPushButton("停止回补")
        self.btn_stop.setObjectName("BackfillGhost")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.clicked.connect(self._on_stop)
        self.btn_stop.hide()
        btns.addWidget(self.btn_stop)
        self.btn_start = QPushButton("开始回补")
        self.btn_start.setObjectName("BackfillPrimary")
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self._on_start)
        btns.addWidget(self.btn_start)
        root.addLayout(btns)

        self._apply_default_range()
        self._update_coverage_text()
        self._update_estimate()

    # ---------------- 数据展示 ----------------
    def set_coverage(self, coverage: dict | None) -> None:
        if isinstance(coverage, dict):
            self._coverage = dict(coverage)
            self._daily_end = str(self._coverage.get("daily_end") or self._daily_end)
            self._update_coverage_text()
            self._update_estimate()

    def _update_coverage_text(self) -> None:
        c = self._coverage
        daily_s = str(c.get("daily_start") or "—")
        daily_e = str(c.get("daily_end") or "—")
        share_s = str(c.get("share_start") or "—")
        share_e = str(c.get("share_end") or "—")
        avail_s = str(c.get("available_start") or "—")
        avail_e = str(c.get("available_end") or "—")
        missing_days = int(c.get("missing_days") or 0)
        missing_first = str(c.get("missing_first") or "")
        missing_last = str(c.get("missing_last") or "")
        ranges = c.get("missing_ranges") or []
        lines = [
            f"日线可用：{daily_s} ~ {daily_e}",
            f"份额已覆盖：{share_s} ~ {share_e}",
            f"可回看交易日：{int(c.get('available_count') or 0)} 日（{avail_s} ~ {avail_e}）",
        ]
        if missing_days:
            miss_txt = f"待回补：{missing_days} 个交易日"
            if missing_first and missing_last:
                miss_txt += f"（{missing_first} ~ {missing_last}）"
            if len(ranges) > 1:
                miss_txt += f"，共 {len(ranges)} 段缺口"
            lines.append(miss_txt)
        else:
            lines.append("待回补：无（最早可回补日至今已覆盖）")
        lines.append(f"池内标的：{int(c.get('pool_size') or 0)} 只 · 最早可回补 {self._earliest}")
        self.lbl_cov_body.setText("\n".join(lines))

    def _set_dates(self, a: str, b: str) -> None:
        qa = QDate.fromString(a, "yyyy-MM-dd")
        qb = QDate.fromString(b, "yyyy-MM-dd")
        if not qa.isValid() or not qb.isValid():
            return
        if qb < qa:
            qa, qb = qb, qa
        self.date_start.setDate(max(qa, self.date_start.minimumDate()))
        self.date_end.setDate(min(qb, self.date_end.maximumDate()))
        self._update_estimate()

    def _apply_default_range(self) -> None:
        c = self._coverage
        if int(c.get("missing_days") or 0) and c.get("missing_first"):
            a = str(c.get("missing_first"))
            b = str(c.get("missing_last") or c.get("missing_first"))
        else:
            a = str(c.get("available_start") or c.get("daily_start") or self._earliest)
            b = str(c.get("daily_end") or self._daily_end)
        self._set_dates(a, b)

    def apply_preset(self, key: str) -> None:
        c = self._coverage
        end_s = str(c.get("daily_end") or self._daily_end)
        q_end = QDate.fromString(end_s, "yyyy-MM-dd")
        q_min = self.date_start.minimumDate()
        if key == "missing" and int(c.get("missing_days") or 0) and c.get("missing_first"):
            self._set_dates(str(c.get("missing_first")),
                            str(c.get("missing_last") or c.get("missing_first")))
            return
        if key == "1y" and q_end.isValid():
            qa = q_end.addYears(-1)
            self._set_dates(max(qa, q_min).toString("yyyy-MM-dd"), end_s)
            return
        if key == "3y" and q_end.isValid():
            qa = q_end.addYears(-3)
            self._set_dates(max(qa, q_min).toString("yyyy-MM-dd"), end_s)
            return
        if key == "all":
            self._set_dates(self._earliest, end_s)
            return
        self._apply_default_range()

    def _update_estimate(self) -> None:
        if not hasattr(self, "date_start"):
            return
        a = self.date_start.date()
        b = self.date_end.date()
        weekdays = _weekdays_between(a, b)
        span_days = a.daysTo(b) + 1 if b >= a else 0
        szse_chunks = int(math.ceil(span_days / 90.0)) if span_days else 0
        nav_chunks = int(math.ceil(span_days / 180.0)) if span_days else 0
        base = (f"估算（按工作日，实际交易日以数据为准）：上交所约 {weekdays} 个交易日逐日抓取；"
                f"深交所约 {szse_chunks} 个 90 天块")
        if self.chk_nav.isChecked():
            base += f"；净值约 {nav_chunks} 个 180 天块（并发 4）"
        base += "。耗时视网络/限流可能数分钟至数十分钟，支持中途停止与续传。"
        self.lbl_estimate.setText(base)

    def selected_range(self) -> tuple[str, str]:
        return (self.date_start.date().toString("yyyy-MM-dd"),
                self.date_end.date().toString("yyyy-MM-dd"))

    def include_nav(self) -> bool:
        return bool(self.chk_nav.isChecked())

    # ---------------- 运行态 ----------------
    def _set_running(self, running: bool) -> None:
        self._running = bool(running)
        for w in (self.date_start, self.date_end, self.chk_nav):
            w.setEnabled(not self._running)
        for b in self.preset_buttons.values():
            b.setEnabled(not self._running)
        self.btn_start.setVisible(not self._running)
        self.btn_stop.setVisible(self._running)
        self.btn_stop.setEnabled(self._running)

    def _on_start(self) -> None:
        if self._running:
            return
        start, end = self.selected_range()
        if start > end:
            self.lbl_status.setText("开始日期不能晚于结束日期")
            return
        self.lbl_result.setText("")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.lbl_status.setText("正在回补…")
        self._close_after_finish = False
        self._set_running(True)
        self.start_requested.emit(start, end, self.include_nav())

    def _on_stop(self) -> None:
        if not self._running:
            return
        self.btn_stop.setEnabled(False)
        self.lbl_status.setText("正在停止…（当前请求结束后停止，已提交分块保留）")
        self.stop_requested.emit()

    def _on_close(self) -> None:
        self.reject()

    def reject(self) -> None:
        if self._running:
            self._close_after_finish = True
            self._on_stop()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._running:
            event.ignore()
            self._close_after_finish = True
            self._on_stop()
            return
        super().closeEvent(event)

    def set_progress(self, done: int, total: int, msg: str) -> None:
        total = max(1, int(total or 1))
        self.progress.setRange(0, total)
        self.progress.setValue(max(0, min(total, int(done or 0))))
        self.lbl_status.setText(f"({int(done or 0)}/{total}) {msg}")

    def set_finished(self, res: dict) -> None:
        res = res or {}
        self._set_running(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        after = res.get("coverage_after")
        if isinstance(after, dict):
            self.set_coverage(after)
        if res.get("nothing_to_do"):
            self.lbl_status.setText("所选区间已全部覆盖，无需回补")
            self.lbl_result.setText("")
        else:
            errs = res.get("errors") or {}
            err_total = sum(len(v) for v in errs.values() if isinstance(v, list))
            summary = (
                f"回补完成：{res.get('start_date', '')} ~ {res.get('end_date', '')} · "
                f"交易日 {res.get('trading_dates', 0)}；"
                f"上交所 {res.get('sse_ok', 0)}/{res.get('sse_dates', 0)} 日；"
                f"深交所 {res.get('szse_ok', 0)}/{res.get('szse_chunks', 0)} 块；"
                f"净值 {res.get('nav_codes_ok', 0)} 只；"
                f"新增行 {int(res.get('share_rows_added', 0)) + int(res.get('nav_rows_added', 0))}；"
                f"用时 {res.get('elapsed_s', 0)}s。")
            before = res.get("coverage_before") or {}
            if isinstance(after, dict):
                summary += (
                    f"\n可回看：{before.get('available_count', 0)} → "
                    f"{after.get('available_count', 0)} 日"
                    f"（{after.get('available_start') or '—'} ~ {after.get('available_end') or '—'}）。")
            if err_total:
                summary += f"\n失败/缺失项 {err_total} 条（已提交分块保留，可再次开始续传）："
                bits = []
                for k, v in errs.items():
                    if isinstance(v, list) and v:
                        bits.append(f"{k} {len(v)}（{str(v[0])[:60]}）")
                summary += "；".join(bits[:3])
            self.lbl_status.setText("回补完成")
            self.lbl_result.setText(summary)
        if self._close_after_finish:
            self._close_after_finish = False
            QDialog.accept(self)

    def set_failed(self, reason: str) -> None:
        self._set_running(False)
        self.lbl_status.setText(
            f"回补未完成：{reason}（已提交的分块保留；再次点「开始回补」从缺口续传）")
        if self._close_after_finish:
            self._close_after_finish = False
            QDialog.reject(self)
