# ui/widgets/sweep_ui.py
"""参数研究的轻量 UI 编排件（2026-12-09）。

把“区间详情弹窗 / 池化模式显隐 / 候选表 Top 5”从页面薄壳移出，避免
`ui/views/param_sweep.py` 再次越过拆件行数上限。这里不碰统计与回测口径。
"""
from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QVBoxLayout

from ui.widgets.sweep_regimes import build_timeline_card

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


def build_range_dialog(page) -> QDialog:
    """区间详情弹窗：保留原 timeline 对象，不占结果区。"""
    dlg = QDialog(page)
    dlg.setWindowTitle("区间详情")
    dlg.setMinimumSize(760, 360)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(build_timeline_card(page))
    return dlg


class SweepUiMixin:
    """宿主 = ParamSweepView；只做显示层切换。"""

    def _show_range_detail(self) -> None:
        self._range_dialog.exec()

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
