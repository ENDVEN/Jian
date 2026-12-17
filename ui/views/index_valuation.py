"""指数估值（★2.43 / INDEX-VALUATION）· 交易系统子分类主列表。

高度还原 `design/2.43-index-valuation/index.html`：
- 页头：标题 + 中性副标题 + 数据截至/覆盖/来源 chips + 更新数据 + 口径说明；
- 8 分类胶囊（精选/自选/规模/行业/策略/主题/境外/组合，带数量）；
- 搜索框 + 卡片式主表（9 列） + 图例/口径脚注；
- 行点击进入**详情占位窗口**（用户拍板：主列表先拍板，详情页内容后续单独建设）；
- 自选/组合按用户拍板：当前仅展示列表与今年收益，估值接口后续单独建设。
"""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QSizePolicy, QStackedWidget,
                             QVBoxLayout, QWidget)

from core.index_valuation import color_anchor_for_sort, default_sort_for_category
from data import index_registry
from data.index_valuation_service import IndexValuationService, registry_totals
from ui.theme import theme_tokens
from ui.workers import IndexValuationRefreshWorker
from ui.widgets.index_val_parts import (
    IndexHelpDialog, IndexPlaceholderPage, IndexSearchLineEdit, PillButton,
    StatusChip, Swatch, band_color, build_index_valuation_qss,
)
from ui.widgets.index_val_table import IndexValuationTableModel, IndexValTableView

logger = logging.getLogger(__name__)

__all__ = ["IndexValuationView"]

_ANCHOR_LABEL = {"pe_pct": "PE分位", "pb_pct": "PB分位", "xilv_pct": "股息率分位"}


class IndexValuationView(QWidget):
    def __init__(self, main_win=None, service=None, *, auto_load: bool = True):
        super().__init__()
        self.main_win = main_win
        self._service = service or IndexValuationService()
        self._snapshot: dict = {}
        self._counts: dict[str, int] = dict(index_registry.category_counts())
        self._category = "jx"
        self._worker: IndexValuationRefreshWorker | None = None
        self._help_dialog: IndexHelpDialog | None = None
        self._pills: dict[str, PillButton] = {}
        self._legend_swatches: dict[str, Swatch] = {}
        self._skip_next_tab_refresh = False

        self.setObjectName("IdxPage")
        self.setStyleSheet(build_index_valuation_qss())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        self._list_page = self._build_list_page()
        self.stack.addWidget(self._list_page)
        self.placeholder = IndexPlaceholderPage(self)
        self.placeholder.back_requested.connect(self.show_list)
        self.stack.addWidget(self.placeholder)
        self.stack.setCurrentIndex(0)

        self._init_pills()
        if auto_load:
            self.refresh_page()
            self._skip_next_tab_refresh = True
        else:
            self._sync_chrome()

    # ---------------- Build UI ----------------
    def _build_list_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("IdxListPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(4, 4, 8, 4)
        root.setSpacing(10)

        # ---- 页头 ----
        head = QHBoxLayout()
        head.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(3)
        title = QLabel("指数估值")
        title.setObjectName("IdxTitle")
        left.addWidget(title)
        sub = QLabel("用指数的 PE / PB / 股息率 / ROE 历史分位，观察主要指数当前处于偏贵还是偏便宜的位置；"
                     "均为历史统计，不构成投资建议。")
        sub.setObjectName("IdxSub")
        sub.setWordWrap(True)
        left.addWidget(sub)
        head.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(7)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        chips.addStretch(1)
        self.chip_date = StatusChip("数据截至", "—", dot=True)
        self.chip_count = StatusChip("指数", self._count_text())
        self.chip_source = StatusChip("来源", "未更新")
        for chip in (self.chip_date, self.chip_count, self.chip_source):
            chips.addWidget(chip)
        right.addLayout(chips)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.btn_refresh = QPushButton("⟳ 更新数据")
        self.btn_refresh.setObjectName("IdxPrimaryBtn")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setToolTip("从数据源抓取 6 类指数估值快照并缓存到本地数据湖")
        self.btn_refresh.clicked.connect(self.start_refresh)
        actions.addWidget(self.btn_refresh)
        self.btn_help = QPushButton("? 口径说明")
        self.btn_help.setObjectName("IdxGhostBtn")
        self.btn_help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_help.setToolTip("查看分位档位、主指标/角标、动态着色与风险提示")
        self.btn_help.clicked.connect(self.open_help)
        actions.addWidget(self.btn_help)
        right.addLayout(actions)
        head.addLayout(right, 0)
        root.addLayout(head)

        # ---- 分类胶囊 + 搜索 ----
        row = QHBoxLayout()
        row.setSpacing(10)
        self._cats_row = QHBoxLayout()
        self._cats_row.setSpacing(7)
        row.addLayout(self._cats_row)
        row.addStretch(1)
        self.search = IndexSearchLineEdit()
        self.search.textChanged.connect(self._on_query_changed)
        row.addWidget(self.search)
        root.addLayout(row)

        # ---- 主表卡片 ----
        card = QFrame()
        card.setObjectName("IdxCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)

        toolbar = QWidget()
        toolbar.setObjectName("IdxToolbar")
        tb_lay = QHBoxLayout(toolbar)
        tb_lay.setContentsMargins(14, 9, 14, 9)
        tb_lay.setSpacing(6)
        self.lbl_tb_title = QLabel("全部指数")
        self.lbl_tb_title.setObjectName("IdxToolbarTitle")
        self.lbl_tb_note = QLabel("")
        self.lbl_tb_note.setObjectName("IdxToolbarNote")
        self.lbl_tb_right = QLabel("")
        self.lbl_tb_right.setObjectName("IdxToolbarRight")
        self.lbl_tb_right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tb_lay.addWidget(self.lbl_tb_title)
        tb_lay.addWidget(self.lbl_tb_note)
        tb_lay.addStretch(1)
        tb_lay.addWidget(self.lbl_tb_right)
        card_lay.addWidget(toolbar)
        card_lay.addWidget(self._hline())

        self.model = IndexValuationTableModel(self)
        self.table = IndexValTableView(self.model, self)
        self.table.row_clicked.connect(self._on_row_clicked)
        self.table.sort_changed.connect(lambda *_a: self._sync_toolbar())
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        card_lay.addWidget(self.table, 1)

        card_lay.addWidget(self._hline())
        footer = QWidget()
        foot_lay = QVBoxLayout(footer)
        foot_lay.setContentsMargins(14, 8, 14, 10)
        foot_lay.setSpacing(4)
        legend_line = QHBoxLayout()
        legend_line.setSpacing(10)
        lbl_leg_title = QLabel("估值分位（近10年）")
        lbl_leg_title.setObjectName("IdxLegendTitle")
        legend_line.addWidget(lbl_leg_title)
        for band, label_text in (
                ("extlow", "极低 ≤10%"), ("low", "较低 10–30%"), ("mid", "中性 30–70%"),
                ("high", "较高 70–90%"), ("exthigh", "极高 ≥90%")):
            sw = Swatch(band_color(band), 8)
            self._legend_swatches[band] = sw
            legend_line.addWidget(sw)
            lbl = QLabel(label_text)
            lbl.setObjectName("IdxLegendText")
            legend_line.addWidget(lbl)
        legend_line.addStretch(1)
        foot_lay.addLayout(legend_line)
        self.lbl_foot_note = QLabel("")
        self.lbl_foot_note.setObjectName("IdxFootNote")
        self.lbl_foot_note.setWordWrap(True)
        self.lbl_foot_note.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        foot_lay.addWidget(self.lbl_foot_note)
        card_lay.addWidget(footer)
        root.addWidget(card, 1)
        return page

    @staticmethod
    def _hline() -> QFrame:
        line = QFrame()
        line.setObjectName("IdxHLine")
        line.setFixedHeight(1)
        return line

    def _count_text(self) -> str:
        totals = registry_totals()
        return f"{totals['unique']} 只 · 分类 {totals['slots']} 项"

    # ---------------- 分类胶囊 ----------------
    def _init_pills(self) -> None:
        while self._cats_row.count():
            item = self._cats_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._pills = {}
        for key, label in index_registry.CATEGORY_ORDER:
            pill = PillButton(key, label, int(self._counts.get(key, 0)))
            pill.clicked.connect(self._on_category_clicked)
            self._cats_row.addWidget(pill)
            self._pills[key] = pill
        active = self._pills.get(self._category)
        if active is not None:
            active.set_active(True)

    def _refresh_pills(self) -> None:
        for key, pill in self._pills.items():
            pill.set_count(int(self._counts.get(key, 0)))
            pill.set_active(key == self._category)

    # ---------------- 数据刷新 / 渲染 ----------------
    def refresh_page(self) -> None:
        snap = self._service.load_snapshot()
        self._snapshot = snap or {}
        try:
            self._counts = self._service.category_counts(self._snapshot)
        except Exception:  # noqa: BLE001
            self._counts = dict(index_registry.category_counts())
        self._render_category(reset_sort=False)
        self._refresh_pills()
        self._sync_chrome()

    def _sync_chrome(self) -> None:
        snap = self._snapshot or {}
        ok = bool(snap.get("ok"))
        self.chip_date.set_text("数据截至", str(snap.get("updated_at") or "—"))
        self.chip_count.set_text("指数", self._count_text())
        self.chip_source.set_text("来源", "本地数据湖" if ok else "未更新")
        source = str(snap.get("source") or "")
        fetched = str(snap.get("fetched_at") or "")
        self.chip_source.setToolTip(
            f"数据源：{source or '—'}\n本地抓取时间：{fetched or '—'}\n"
            if ok else "尚无本地缓存；点击右上角「更新数据」抓取")

    def _render_category(self, *, reset_sort: bool = False) -> None:
        key = self._category
        rows = self._service.list_category(key, self._snapshot)
        self.model.set_category(key)
        if reset_sort:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.model.set_query("")
            sk, asc = default_sort_for_category(key)
            self.model.set_sort(sk, asc)
        elif self.model.category() != key:
            sk, asc = default_sort_for_category(key)
            self.model.set_sort(sk, asc)
        self.model.set_rows(rows, category=key)
        self.table.scrollToTop()
        self._sync_toolbar()

    def _sync_toolbar(self) -> None:
        key = self._category
        label = index_registry.CATEGORY_LABELS.get(key, key)
        counts = int(self._counts.get(key, 0))
        visible = len(self.model.data_rows())
        query = self.search.text().strip()
        if key == "zuhe":
            self.lbl_tb_title.setText("我的自建组合")
            self.lbl_tb_note.setText(f"· 共 {counts} 个" + (f" · 筛选出 {visible} 个" if query else ""))
            self.lbl_tb_right.setText("复用同一表结构；估值接口后续单独建设，当前仅展示组合与今年收益")
            self.lbl_foot_note.setText(
                "组合口径：组合来自本软件「组合」数据（portfolio_store）；按用户拍板，组合估值涉及个股 PE/PB "
                "本地自算与分位，和自选一并作为后续独立任务。当前仅展示组合名与今年收益，"
                "PE/PB/股息率/ROE/分位显示「—」，不填 0、不与外部指数分位混算。")
            self.model.set_empty_text("暂无自建组合（在「组合」页面创建后显示）")
        elif key == "zx":
            self.lbl_tb_title.setText("我的自选")
            self.lbl_tb_note.setText(f"· {counts} 只（复用现有自选股列表）"
                                     + (f" · 筛选出 {visible} 只" if query else ""))
            self.lbl_tb_right.setText("复用现有自选列表；估值接口与组合同步后续单独建设，当前仅展示自选与今年收益")
            self.lbl_foot_note.setText(
                "自选口径：复用现有自选股列表（已适配 ETF 搜索/加自选/当日涨跌）；按用户拍板，自选与组合"
                "估值口径相同，需个股 PE/PB 本地自算与分位能力，作为后续独立任务。当前只展示列表与今年收益，"
                "估值列显示「—」。")
            self.model.set_empty_text("暂无自选股（在行情工作台添加自选后显示）")
        else:
            self.lbl_tb_title.setText(f"{label}指数")
            note = f"· 共 {counts} 条"
            if query:
                note += f" · 筛选出 {visible} 条"
            self.lbl_tb_note.setText(note)
            anchor = color_anchor_for_sort(self.model.sort_key())
            anchor_label = _ANCHOR_LABEL.get(anchor or "", "无（ROE / 收益不参与估值着色）")
            spec = next((c for c in self.model.columns() if c.key == self.model.sort_key()), None)
            sort_label = spec.label if spec else self.model.sort_key()
            direction = "升序" if self.model.sort_asc() else "降序"
            self.lbl_tb_right.setText(
                f"分位着色跟随排序列：{anchor_label} · 当前按「{sort_label}」{direction}")
            self.lbl_foot_note.setText(
                "* 成立不足 10 年（按全部历史计算，悬停看起始日） · 荐PB / 荐股息沿用参考站归属 · "
                "估值等级按主指标（荐PB→PB、荐股息→股息率、否则PE） · 分位着色动态跟随当前排序列："
                "PE/PB 低分位绿、高分位红，股息率反向（越便宜越绿、越贵越红）；点击 ROE / 今年收益则清除"
                "分位着色 · 涨跌沿用本软件约定（绿涨红跌，+/− 同步标注） · 估值数据仅供内部研究，不构成投资建议。")
            self.model.set_empty_text(
                "尚未更新指数估值数据，请点击右上角「更新数据」"
                if not (self._snapshot or {}).get("ok") else "暂无指数")

    # ---------------- 交互 ----------------
    def _on_category_clicked(self, key: str) -> None:
        key = str(key or "")
        if key == self._category or key not in self._pills:
            return
        self._category = key
        self._refresh_pills()
        self._render_category(reset_sort=True)
        self.table.clearSelection()

    def _on_query_changed(self, text: str) -> None:
        self.model.set_query(text)
        self._sync_toolbar()

    def _on_row_clicked(self, row: dict) -> None:
        self.placeholder.show_item(row)
        self.stack.setCurrentIndex(1)

    def show_list(self) -> None:
        self.stack.setCurrentIndex(0)

    def open_help(self) -> None:
        if self._help_dialog is None:
            self._help_dialog = IndexHelpDialog(self)
        self._help_dialog.show()
        self._help_dialog.raise_()
        self._help_dialog.activateWindow()

    # ---------------- 刷新数据 ----------------
    def start_refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("更新中…")
        self.btn_refresh.setToolTip("正在抓取 6 类指数估值快照…")
        worker = IndexValuationRefreshWorker(self._service, self)
        worker.finished.connect(self._on_refresh_ok)
        worker.failed.connect(self._on_refresh_failed)
        self._worker = worker
        worker.start()

    def _restore_refresh_button(self) -> None:
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("⟳ 更新数据")
        self.btn_refresh.setToolTip("从数据源抓取 6 类指数估值快照并缓存到本地数据湖")

    def _on_refresh_ok(self, snap: dict) -> None:
        self._worker = None
        self._restore_refresh_button()
        if isinstance(snap, dict) and snap.get("ok"):
            self._snapshot = snap
        self.refresh_page()

    def _on_refresh_failed(self, reason: str) -> None:
        self._worker = None
        self._restore_refresh_button()
        try:
            QMessageBox.warning(
                self, "更新失败",
                f"指数估值数据更新失败：{reason}\n\n已保留本地缓存，可稍后重试。")
        except Exception:  # noqa: BLE001 —— 无 GUI 环境测试也不崩
            pass

    # ---------------- 主题 / 生命周期 ----------------
    def apply_theme(self) -> None:
        self.setStyleSheet(build_index_valuation_qss())
        self.placeholder.apply_theme()
        t = theme_tokens()
        for band, sw in self._legend_swatches.items():
            sw.set_color(band_color(band, t))
        self.chip_date.update()
        self.chip_count.update()
        self.chip_source.update()
        for pill in self._pills.values():
            pill.update()
        self.table.refresh_views()
        if self._help_dialog is not None:
            self._help_dialog.setStyleSheet(build_index_valuation_qss())
        self._sync_toolbar()
        self.update()

    def shutdown(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.quit()
            worker.wait(1500)
