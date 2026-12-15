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
from ui.views.etf_flow import EtfFlowView

__all__ = ["TradingSystemView", "PREF_KEY"]

PREF_KEY = "trading_system_ui"

_TAB_QSS = """
QTabWidget::pane { border: none; background: transparent; top: -1px; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: #8A94A6; font-size: 14px;
               font-weight: bold; padding: 10px 22px; border: none;
               border-bottom: 2px solid transparent; margin-right: 4px; }
QTabBar::tab:hover { color: #1976D2; }
QTabBar::tab:selected { color: #1976D2; border-bottom: 2px solid #1976D2; }
QLabel#TsTitle { font-size: 18px; font-weight: 700; color: #1F2A3A; }
QLabel#TsSub { font-size: 12px; color: #7D8795; }
QPushButton#TsGhost { background: #FFFFFF; color: #334052; border: 1px solid #D9E0EA;
    border-radius: 8px; padding: 6px 11px; font-size: 12px; font-weight: 600; }
QPushButton#TsGhost:hover { border-color: #A9C7EA; color: #1976D2; }
QDialog#TsOrderDlg { background: #F7F9FC; }
QListWidget { background: #FFFFFF; border: 1px solid #E7EAF0; border-radius: 8px;
    padding: 4px; }
"""


def _default_specs(main_win):
    return [
        ("etf_flow", "国家队跟踪", lambda: EtfFlowView(main_win)),
    ]


class _OrderDialog(QDialog):
    def __init__(self, items: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setObjectName("TsOrderDlg")
        self.setWindowTitle("管理交易系统子分类")
        self.setMinimumSize(380, 360)
        self.setStyleSheet(_TAB_QSS)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        hint = QLabel("拖动条目或使用上移/下移调整子分类顺序；确定后立即生效并记住。")
        hint.setStyleSheet("font-size:11.5px;color:#7D8795;")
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
        self.setStyleSheet(_TAB_QSS)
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
        root.setSpacing(6)
        head = QHBoxLayout()
        hv = QVBoxLayout()
        hv.setSpacing(1)
        title = QLabel("交易系统")
        title.setObjectName("TsTitle")
        hv.addWidget(title)
        sub = QLabel("可扩展的交易系统工作台；子分类顺序可拖拽或管理弹窗调整。")
        sub.setObjectName("TsSub")
        hv.addWidget(sub)
        head.addLayout(hv, 1)
        self.btn_manage = QPushButton("管理排序")
        self.btn_manage.setObjectName("TsGhost")
        self.btn_manage.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage.setToolTip("调整交易系统子分类先后顺序（也支持拖拽页签）")
        self.btn_manage.clicked.connect(self.manage_order)
        head.addWidget(self.btn_manage, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.tabBar().tabMoved.connect(self._on_tab_moved)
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
        if w is not None and hasattr(w, "refresh_page") and idx >= 0:
            try:
                w.refresh_page()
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
        if w is not None and hasattr(w, "refresh_page"):
            try:
                w.refresh_page()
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
