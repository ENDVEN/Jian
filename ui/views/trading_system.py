"""交易系统（一级页面）· 可排序子分类容器（★2.30 / ETF-FLOW-TOPIC）。

- 侧边栏一级「交易系统」与交易流水/深度复盘/市场回测同级；
- 子分类当前只有「国家队跟踪」，后续继续注册更多子分类；
- 子分类顺序支持拖拽（QTabWidget movable）+ 「管理排序」弹窗（上移/下移/恢复默认），
  持久化到 preferences['trading_system_ui']['order']。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QTabWidget,
                             QVBoxLayout, QWidget)

from core.preferences import preferences
from ui.theme import theme_tokens
from ui.views.etf_flow import EtfFlowView
from ui.views.index_valuation import IndexValuationView
from ui.widgets.etf_flow_parts import qss_color

__all__ = ["TradingSystemView", "PREF_KEY"]

PREF_KEY = "trading_system_ui"


def _build_qss() -> str:
    t = theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QTabWidget::pane {{ border: none; background: transparent; top: -1px; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {c['muted']}; font-size: 13px;
               font-weight: 600; padding: 10px 14px 11px; border: none;
               border-bottom: 2px solid transparent; margin-right: 2px; }}
QTabBar::tab:hover {{ color: {c['text']}; }}
QTabBar::tab:selected {{ color: {c['accent']}; border-bottom: 2px solid {c['accent']}; }}
QPushButton#TsGhost {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 5px 10px;
    font-size: 11.5px; font-weight: 600; }}
QPushButton#TsGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QLabel#TsHint {{ font-size: 11.5px; color: {c['faint']}; }}
QDialog#TsOrderDlg {{ background: {c['bg']}; }}
QListWidget {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 4px; }}
"""


def _default_specs(main_win):
    return [
        ("etf_flow", "国家队跟踪", lambda: EtfFlowView(main_win)),
        ("index_valuation", "指数估值", lambda: IndexValuationView(main_win)),
    ]


class _OrderDialog(QDialog):
    def __init__(self, items: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setObjectName("TsOrderDlg")
        self.setWindowTitle("管理交易系统子分类")
        self.setMinimumSize(380, 360)
        self.setStyleSheet(_build_qss())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        hint = QLabel("拖动条目或使用上移/下移调整子分类顺序；确定后立即生效并记住。")
        hint.setObjectName("TsHint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        for sid, title in items:
            it = QListWidgetItem(title)
            it.setData(Qt.ItemDataRole.UserRole, sid)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_up = QPushButton("上移")
        self.btn_down = QPushButton("下移")
        self.btn_reset = QPushButton("恢复默认")
        for b in (self.btn_up, self.btn_down, self.btn_reset):
            b.setObjectName("TsGhost")
            row.addWidget(b)
        row.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("TsGhost")
        btn_ok = QPushButton("确定")
        btn_ok.setObjectName("TsGhost")
        row.addWidget(btn_cancel)
        row.addWidget(btn_ok)
        lay.addLayout(row)
        self.btn_up.clicked.connect(lambda: self._move(-1))
        self.btn_down.clicked.connect(lambda: self._move(1))
        self.btn_reset.clicked.connect(self._reset)
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self.accept)
        self._default_order = [sid for sid, _ in items]
        self._default_titles = {sid: title for sid, title in items}

    def _move(self, delta: int) -> None:
        row = self.list.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.list.count():
            return
        it = self.list.takeItem(row)
        self.list.insertItem(target, it)
        self.list.setCurrentRow(target)

    def _reset(self) -> None:
        self.list.clear()
        for sid in self._default_order:
            it = QListWidgetItem(self._default_titles.get(sid, sid))
            it.setData(Qt.ItemDataRole.UserRole, sid)
            self.list.addItem(it)

    def order(self) -> list[str]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            out.append(str(it.data(Qt.ItemDataRole.UserRole) or ""))
        return [x for x in out if x]


class TradingSystemView(QWidget):
    def __init__(self, main_win=None, subpages=None):
        super().__init__()
        self.main_win = main_win
        self.setStyleSheet(_build_qss())
        raw_specs = list(subpages) if subpages is not None else _default_specs(main_win)
        self._specs = [(str(sid), str(title), builder)
                       for sid, title, builder in raw_specs]
        self._titles = {sid: title for sid, title, _ in self._specs}
        self._pages: dict[str, QWidget] = {}
        for sid, _title, builder in self._specs:
            page = builder()
            self._pages[sid] = page
        self._default_order = [sid for sid, _, _ in self._specs]
        self._order = self._load_order()

        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 6, 0)
        root.setSpacing(4)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        # ★2.43：隐藏 QTabBar 贯穿顶部的基线（样式上像一圈隐约的方框，视觉出戏）
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.setMovable(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.tabBar().tabMoved.connect(self._on_tab_moved)
        # 子分类管理入口：移到页签栏右侧（子分类 >1 才显示），不再占页面头部
        self.btn_manage = QPushButton("管理排序")
        self.btn_manage.setObjectName("TsGhost")
        self.btn_manage.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage.setToolTip("调整交易系统子分类先后顺序（也支持拖拽页签）")
        self.btn_manage.clicked.connect(self.manage_order)
        self.tabs.setCornerWidget(self.btn_manage, Qt.Corner.TopRightCorner)
        root.addWidget(self.tabs, 1)
        self._rebuild_tabs(self._order)

    # ---------------- 排序 ----------------
    def _load_order(self) -> list[str]:
        raw = preferences.get(PREF_KEY)
        order = []
        if isinstance(raw, dict) and isinstance(raw.get("order"), list):
            for sid in raw["order"]:
                sid = str(sid)
                if sid in self._pages and sid not in order:
                    order.append(sid)
        for sid in self._default_order:
            if sid not in order:
                order.append(sid)
        return order

    def _save_order(self) -> None:
        try:
            preferences.set(PREF_KEY, {"order": list(self._order)})
        except Exception:  # noqa: BLE001
            pass

    def _rebuild_tabs(self, order: list[str]) -> None:
        current_id = self.current_subpage_id()
        self.tabs.blockSignals(True)
        while self.tabs.count():
            w = self.tabs.widget(0)
            self.tabs.removeTab(0)
            if w is not None:
                w.setParent(None)
        self._order = [sid for sid in order if sid in self._pages]
        for sid in self._default_order:
            if sid not in self._order:
                self._order.append(sid)
        for sid in self._order:
            w = self._pages[sid]
            self.tabs.addTab(w, self._titles.get(sid, sid))
            idx = self.tabs.count() - 1
            self.tabs.tabBar().setTabData(idx, sid)
        self.tabs.blockSignals(False)
        if current_id in self._order:
            self.tabs.setCurrentIndex(self._order.index(current_id))
        elif self._order:
            self.tabs.setCurrentIndex(0)
        self._update_chrome()

    def _update_chrome(self) -> None:
        """只有一个子分类时隐藏页签栏与管理排序，让「国家队跟踪」直接置顶。"""
        multi = self.tabs.count() > 1
        self.tabs.tabBar().setVisible(multi)
        self.btn_manage.setVisible(multi)

    def _current_id_from_tabs(self) -> list[str]:
        out = []
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            for sid, page in self._pages.items():
                if page is w:
                    out.append(sid)
                    break
        return out

    def _on_tab_moved(self, _from: int, _to: int) -> None:
        order = self._current_id_from_tabs()
        if order:
            self._order = order
            self._save_order()

    def _on_tab_changed(self, idx: int) -> None:
        w = self.tabs.widget(idx)
        if w is not None and idx >= 0:
            # ★构造页签时会发一次 currentChanged，子页在其 __init__ 里已 refresh_page() ——
            # 这里再调一次 = 同一批 parquet 全量读两遍（用户实测"点交易系统卡一下"）。
            if getattr(w, "_skip_next_tab_refresh", False):
                setattr(w, "_skip_next_tab_refresh", False)
                return
            # ★2026-12-19：切回已建页时优先走轻量 refresh_on_show（数据签名未变则跳过），
            # 避免每次从指数估值切回国家队跟踪都同步重算概览/结构/走势（~0.9-1.3s 卡顿）。
            fn = getattr(w, "refresh_on_show", None)
            if not callable(fn):
                fn = getattr(w, "refresh_page", None) if hasattr(w, "refresh_page") else None
            if callable(fn):
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass

    def set_order(self, order: list[str], persist: bool = True) -> None:
        self._rebuild_tabs([str(x) for x in order])
        if persist:
            self._save_order()

    def manage_order(self) -> None:
        items = [(sid, self._titles.get(sid, sid)) for sid in self._order]
        dlg = _OrderDialog(items, parent=self)
        dlg._default_order = list(self._default_order)
        dlg._default_titles = dict(self._titles)
        if dlg.exec():
            self.set_order(dlg.order())

    def current_subpage_id(self) -> str:
        w = self.tabs.currentWidget()
        for sid, page in self._pages.items():
            if page is w:
                return sid
        return ""

    def refresh_page(self) -> None:
        w = self.tabs.currentWidget()
        if w is not None:
            fn = getattr(w, "refresh_on_show", None)
            if not callable(fn):
                fn = getattr(w, "refresh_page", None) if hasattr(w, "refresh_page") else None
            if callable(fn):
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass

    def apply_theme(self) -> None:
        """主题切换预留：刷新容器与子页 token 化样式。"""
        self.setStyleSheet(_build_qss())
        for page in self._pages.values():
            fn = getattr(page, "apply_theme", None)
            if callable(fn):
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass

    def shutdown(self) -> None:
        for page in self._pages.values():
            fn = getattr(page, "shutdown", None)
            if callable(fn):
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass

    @property
    def etf_flow_view(self):
        return self._pages.get("etf_flow")

    @property
    def index_valuation_view(self):
        return self._pages.get("index_valuation")
