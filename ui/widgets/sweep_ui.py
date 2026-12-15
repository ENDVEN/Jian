"""参数研究的轻量 UI 编排件（2026-12-09；2026-12-16 区间详情重做接线）。

把“区间详情弹窗 / 池化模式显隐 / 候选表 Top 5”从页面薄壳移出，避免
`ui/views/param_sweep.py` 再次越过拆件行数上限。这里不碰统计与回测口径。
"""
from __future__ import annotations

_PREFS_KEY = "sweep_ui"


def polish_result_widgets(page) -> None:
    """统一 KPI/候选表的可读性尺寸，页面装配处只调用一次。"""
    for w in getattr(page, "kpi", {}).values():
        w.setMinimumHeight(56)
    table = getattr(page, "table", None)
    if table is not None:
        table.verticalHeader().setDefaultSectionSize(29)
        table.setStyleSheet(
            "QTableWidget { font-size: 10.5px; gridline-color: #F0F2F5; }"
            "QTableWidget::item { padding: 3px 6px; }")


def build_range_dialog(page):
    """建新区间详情弹窗，并把兼容属性挂到 page（timeline / lbl_recut / btn_fetch_index）。"""
    from ui.widgets.sweep_range_dialog import RangeDetailDialog
    dlg = RangeDetailDialog(page, parent=page)
    page.timeline = dlg.chart
    page.lbl_recut = dlg.recut_label
    page.btn_fetch_index = dlg.btn_fetch_index
    dlg.interval_applied.connect(page._apply_range_interval)
    return dlg


class SweepUiMixin:
    """宿主 = ParamSweepView；只做显示层切换。"""

    def _show_range_detail(self) -> None:
        self._range_dialog.open_from_page()

    def _apply_range_interval(self, is_start: str, is_end: str,
                              oos_start: str, oos_end: str) -> None:
        """区间详情「应用区间」→ 写回左栏表单（唯一状态源仍是左栏时间窗口）。"""
        self.form.select_custom()
        self.form.set_dates(is_start, is_end, oos_start, oos_end)
        self.form.set_interval_receipt(
            f"已从区间详情应用：{is_start}~{is_end} 调 → {oos_start}~{oos_end} 验")

    def _open_formula_hub(self) -> None:
        win = getattr(self.main_win, "window", None)
        target = self.main_win.window() if callable(win) else self.main_win
        if hasattr(target, "show_formula_hub_panel"):
            target.show_formula_hub_panel()

    def _persist_collapse(self, collapsed: bool) -> None:
        try:
            from core.preferences import preferences
            state = dict(preferences.get(_PREFS_KEY) or {})
            state["panel_collapsed"] = bool(collapsed)
            preferences.set(_PREFS_KEY, state)
        except Exception:  # noqa: BLE001 —— 偏好写入失败不影响使用
            pass

    def _on_pool_mode_changed(self, is_pool: bool) -> None:
        self._is_pool_mode = bool(is_pool)
        card = getattr(self, "_pool_card", None)
        if card is not None:
            card.setVisible(bool(is_pool))

    def _toggle_table_rows(self) -> None:
        self._show_all_rows = not bool(getattr(self, "_show_all_rows", False))
        self._apply_table_rows()

    def _toggle_table_metrics(self) -> None:
        self._show_all_metrics = not bool(getattr(self, "_show_all_metrics", False))
        table = getattr(self, "table", None)
        if table is None:
            return
        for col in (3, 4, 7, 8):
            table.setColumnHidden(col, not self._show_all_metrics)
        btn = getattr(self, "btn_metrics", None)
        if btn is not None:
            btn.setText("收起指标" if self._show_all_metrics else "更多指标")

    def _apply_table_rows(self) -> None:
        table = getattr(self, "table", None)
        if table is None:
            return
        show_all = bool(getattr(self, "_show_all_rows", False))
        for row in range(table.rowCount()):
            table.setRowHidden(row, not show_all and row >= 5)
        btn = getattr(self, "btn_more", None)
        if btn is not None:
            btn.setVisible(table.rowCount() > 5)
            btn.setText("收起" if show_all else "查看全部")
