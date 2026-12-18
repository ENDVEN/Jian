"""指数估值（★2.43 / INDEX-VALUATION）· 交易系统子分类主列表。

高度还原 `design/2.43-index-valuation/index.html`：
- 页头：标题 + 中性副标题 + 数据截至/覆盖/来源 chips + 更新数据 + 口径说明；
- 8 分类胶囊（精选/自选/规模/行业/策略/主题/境外/组合，带数量）；
- 搜索框 + 卡片式主表（9 列） + 图例/口径脚注；
- 行点击进入**详情占位窗口**（用户拍板：主列表先拍板，详情页内容后续单独建设）；
- 自选/组合：估值由本地个股自算聚合（PE TTM/PB LF/ROE；分位自启用日积累），缺失显示「—」。
"""
from __future__ import annotations

import logging
import os

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from core.index_valuation import color_anchor_for_sort, default_sort_for_category
from data import index_registry
from data.index_valuation_service import IndexValuationService, registry_totals
from ui.theme import theme_tokens
from ui.views.index_detail import IndexDetailPage
from ui.workers import IndexValuationRefreshWorker
from ui.widgets.index_val_parts import (
    IndexHelpDialog, IndexPlaceholderPage, IndexSearchLineEdit, PillButton,
    StatusChip, Swatch, band_color, build_index_valuation_qss, re_polish,
)
from ui.widgets.index_val_table import IndexValuationTableModel, IndexValTableView

logger = logging.getLogger(__name__)

__all__ = ["IndexValuationView"]

_ANCHOR_LABEL = {"pe_pct": "PE分位", "pb_pct": "PB分位", "xilv_pct": "股息率分位"}


class IndexValuationView(QWidget):
    def __init__(self, main_win=None, service=None, *, auto_load: bool = True,
                 detail_service=None):
        super().__init__()
        self.main_win = main_win
        self._service = service or IndexValuationService()
        self._snapshot: dict = {}
        self._counts: dict[str, int] = dict(index_registry.category_counts())
        self._category = "jx"
        self._worker: IndexValuationRefreshWorker | None = None
        self._refreshing = False
        self._refresh_auto = False
        self._suppress_auto = False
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
        self.detail = IndexDetailPage(self, service=detail_service,
                                      auto_fetch=self._auto_enabled())
        self.detail.back_requested.connect(self.show_list)
        self.stack.addWidget(self.detail)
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
        self.btn_refresh.setToolTip("强制刷新：从数据源抓取 6 类指数估值快照并缓存到本地数据湖"
                                    "（平时后台会自动更新，无需每次手动点）")
        self.btn_refresh.clicked.connect(lambda: self.start_refresh(auto=False))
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

        # ★2.44 阶段 A：非阻塞状态条（自动更新中/失败沿用缓存/陈旧提示；不弹模态框）
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("IdxStatusBar")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setVisible(False)
        root.addWidget(self.lbl_status)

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
    @staticmethod
    def _auto_enabled() -> bool:
        return (os.environ.get("JIAN_AUTO_DAILY", "1") != "0"
                and os.environ.get("JIAN_AUTO_INDEX_VALUATION", "1") != "0")

    def is_refreshing(self) -> bool:
        return bool(self._refreshing or (self._worker is not None
                                         and self._worker.isRunning()))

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
        # ★2.44 阶段 A：打开即用——先展示本地缓存/历史；过期/缺失时后台静默补最新
        if (self._auto_enabled() and not self._suppress_auto
                and not self.is_refreshing()):
            self.maybe_auto_refresh()

    def _set_status_bar(self, text: str, tone: str = "info") -> None:
        text = str(text or "").strip()
        if not text:
            self.lbl_status.setText("")
            self.lbl_status.setVisible(False)
            return
        self.lbl_status.setProperty("tone", tone)
        re_polish(self.lbl_status)
        self.lbl_status.setText(text)
        self.lbl_status.setVisible(True)

    @staticmethod
    def _source_display(raw: str) -> str:
        raw = str(raw or "").strip()
        if "参考站" in raw:
            return "参考站接口"
        return raw or "本地缓存"

    def _sync_chrome(self) -> None:
        snap = self._snapshot or {}
        ok = bool(snap.get("ok"))
        status = str(snap.get("status") or ("ok" if ok else "missing"))
        updated = str(snap.get("updated_at") or "")
        self.chip_date.set_text("数据截至", updated or "—")
        self.chip_count.set_text("指数", self._count_text())

        source_raw = str(snap.get("source") or "")
        source_label = self._source_display(source_raw) if (source_raw or ok) else "—"
        if self._refreshing:
            state_label = "更新中…"
        else:
            state_label = {
                "ok": "最新",
                "stale": "陈旧",
                "failed": "更新失败·沿用缓存" if ok else "更新失败",
                "missing": "未更新",
            }.get(status, "最新")
        self.chip_source.set_text("来源", f"{source_label} · {state_label}")

        last_ok = bool(snap.get("last_attempt_ok", True))
        lines = [
            f"数据源：{source_raw or '—'}",
            f"数据截至：{updated or '—'}",
            f"最近成功更新：{snap.get('last_success_at') or snap.get('fetched_at') or '—'}",
            f"最近尝试：{snap.get('last_attempt_at') or '—'}"
            + ("" if last_ok else "（失败，已沿用缓存）"),
        ]
        if snap.get("last_error"):
            lines.append(f"失败原因：{snap.get('last_error')}")
        val = str(snap.get("validation_status") or "")
        if val:
            lines.append("校验状态：" + ("外部源（待自算校验）" if val == "external_only" else val))
        if snap.get("history_last_date"):
            lines.append(f"本地历史：截至 {snap.get('history_last_date')}")
        try:
            overview = self._service.pilot_primary_overview()
        except Exception:  # noqa: BLE001
            overview = []
        for item in overview or []:
            code = str(item.get("code") or "")
            if not code:
                continue
            label = str(item.get("label") or "")
            if not label or (not item.get("self_days") and item.get("primary_source") == "external"
                             and not item.get("last_audit_at")):
                continue
            extra = f"连续达标 {int(item.get('trailing_validated_days') or 0)} 日"
            if item.get("self_last_date"):
                extra += f" · 自算截至 {item.get('self_last_date')}"
            if item.get("fallback"):
                extra += f" · 已回退：{str(item.get('fallback_reason') or '')[:40]}"
            lines.append(f"自算试点 {code}：{label}（{extra}）")
        try:
            mmeta = self._service.maintenance_meta() or {}
            if mmeta.get("last_attempt_at"):
                ok_txt = "成功" if mmeta.get("last_attempt_ok") else "失败（旧缓存保留）"
                lines.append(
                    f"自算数据维护：{mmeta.get('last_attempt_at')} · {ok_txt}"
                    f" · 目标 {int(mmeta.get('last_targets') or 0)} 只")
        except Exception:  # noqa: BLE001
            pass
        if self._refreshing:
            lines.append("正在后台更新…")
        self.chip_source.setToolTip("\n".join(lines))

        if self._refreshing:
            return
        if status == "failed":
            err = str(snap.get("last_error") or "未知错误")
            if ok:
                self._set_status_bar(
                    f"最近一次更新失败：{err}；已沿用本地缓存（数据截至 {updated or '—'}）。"
                    "后台会自动重试，也可点「更新数据」。", "error")
            else:
                self._set_status_bar(
                    f"更新失败：{err}；本地暂无缓存。可稍后点「更新数据」重试。", "error")
        elif status == "stale":
            self._set_status_bar(
                f"本地缓存可能不是最新：数据截至 {updated or '—'}；"
                "后台将在收盘后自动更新，也可点「更新数据」立即重试。", "warn")
        elif status == "missing":
            self._set_status_bar("")
        else:
            self._set_status_bar("")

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
            self.lbl_tb_right.setText("复用同一表结构；估值来自本地个股自算聚合（需不复权日线 + 季度财报 + 分红底稿）")
            self.lbl_foot_note.setText(
                "组合口径：组合来自本软件「组合」数据（portfolio_store）；PE/PB 为成员自算加权调和平均、"
                "ROE/股息率为加权平均，亏损/净资产为负成员在对应指标剔除并重新归一权重；现金不计入估值指标。"
                "股息率=近12月每股现金分红÷不复权收盘（常规走巨潮底稿，配置同花顺 API 时优先可选增强源）；"
                "分位需自算历史按日积累（≥20 个交易日后展示），不足显示「—」，不填 0、不与外部指数分位混算。")
            self.model.set_empty_text("暂无自建组合（在「组合」页面创建后显示）")
        elif key == "zx":
            self.lbl_tb_title.setText("我的自选")
            self.lbl_tb_note.setText(f"· {counts} 只（复用现有自选股列表）"
                                     + (f" · 筛选出 {visible} 只" if query else ""))
            self.lbl_tb_right.setText("复用现有自选列表；个股 PE/PB/ROE/股息率来自本地自算（分位自启用日积累）")
            self.lbl_foot_note.setText(
                "自选口径：复用现有自选股列表（已适配 ETF 搜索/加自选/当日涨跌）；个股 PE(TTM)/PB(LF)/ROE/股息率 "
                "来自本地自算（不复权收盘 + 季度财报 + 分红底稿），缺失显示「—」；分红底稿常规无需配置（巨潮资讯），"
                "配置同花顺 API 时优先同花顺；自算分位需按日积累，不足 20 个交易日显示「—」；"
                "ETF/LOF 暂不适用个股估值口径。")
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
                "分位着色 · 分位默认按本地历史重算，与快照差异超 5 个百分点回退快照 · "
                "涨跌沿用本软件约定（绿涨红跌，+/− 同步标注） · 自算主源需连续 ≥20 个交易日校验通过并人工确认，"
                "切换后外部源继续每日校验/兜底，校验异常自动回退外部；主源状态见悬停上方的来源 chip 与行提示 · 估值数据仅供内部研究，不构成投资建议。")
            self.model.set_empty_text(
                "本地暂无指数估值数据；后台会自动更新，也可点击右上角「更新数据」"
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

    def _open_portfolio_detail(self, row: dict) -> bool:
        """组合行 → 直接切到「组合」页并选中对应组合详情。"""
        win = self.main_win or self.window()
        switch = getattr(win, "switch_to", None)
        if not callable(switch):
            return False
        pid = str((row or {}).get("portfolio_id") or "")
        name = str((row or {}).get("name") or "")
        try:
            page = getattr(win, "page_portfolio", None)
            fn = getattr(page, "open_portfolio", None)
            ok = bool(fn(portfolio_id=pid, name=name)) if callable(fn) else False
            if ok:
                switch("portfolio")
            return ok
        except Exception as exc:  # noqa: BLE001
            logger.warning("跳转组合详情失败 [%s]: %s", name, exc)
            return False

    def _on_row_clicked(self, row: dict) -> None:
        row = row or {}
        kind = str(row.get("kind") or "index")
        if kind == "index":
            self.detail.show_row(row)
            self.stack.setCurrentWidget(self.detail)
            return
        if kind == "portfolio" and self._open_portfolio_detail(row):
            return
        self.placeholder.show_item(row)
        self.stack.setCurrentWidget(self.placeholder)

    def show_list(self) -> None:
        self.stack.setCurrentWidget(self._list_page)

    def open_help(self) -> None:
        if self._help_dialog is None:
            self._help_dialog = IndexHelpDialog(self)
        self._help_dialog.show()
        self._help_dialog.raise_()
        self._help_dialog.activateWindow()

    # ---------------- 刷新数据 ----------------
    def maybe_auto_refresh(self) -> bool:
        """按服务判据决定是否后台静默刷新（打开即用，不要求用户点按钮）。"""
        if not self._auto_enabled() or self.is_refreshing():
            return False
        # 主窗口在页面未构建时可能已发起一次自动刷新 ⇒ 不重复抓
        mw_worker = getattr(self.main_win, "_index_valuation_auto_worker", None)
        if mw_worker is not None and mw_worker.isRunning():
            return False
        try:
            due = bool(self._service.auto_refresh_due(self._snapshot))
        except Exception as exc:  # noqa: BLE001 —— 判据异常不阻断浏览
            logger.debug("指数估值自动更新判据异常：%s", exc)
            due = False
        if not due:
            return False
        self.start_refresh(auto=True)
        return True

    def start_refresh(self, auto: bool = False) -> None:
        if self.is_refreshing():
            return
        self._refresh_auto = bool(auto)
        self._refreshing = True
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("更新中…")
        self.btn_refresh.setToolTip("正在抓取 6 类指数估值快照…")
        self._sync_chrome()
        self._set_status_bar(
            "后台自动更新中…（先展示本地缓存，可继续浏览）" if auto
            else "正在更新指数估值数据…", "info")
        worker = IndexValuationRefreshWorker(self._service, self)
        worker.finished.connect(self._on_refresh_ok)
        worker.failed.connect(self._on_refresh_failed)
        self._worker = worker
        worker.start()

    def _restore_refresh_button(self) -> None:
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("⟳ 更新数据")
        self.btn_refresh.setToolTip(
            "强制刷新：从数据源抓取 6 类指数估值快照并缓存到本地数据湖"
            "（平时后台会自动更新，无需每次手动点）")

    def _on_refresh_ok(self, snap: dict) -> None:
        self._worker = None
        self._refreshing = False
        self._restore_refresh_button()
        if isinstance(snap, dict) and snap.get("ok"):
            self._snapshot = snap
        self._suppress_auto = True
        try:
            self.refresh_page()
        finally:
            self._suppress_auto = False

    def _on_refresh_failed(self, reason: str) -> None:
        auto = self._refresh_auto
        self._worker = None
        self._refreshing = False
        self._restore_refresh_button()
        self._suppress_auto = True
        try:
            self.refresh_page()       # 重新读元数据（失败已落盘）以同步状态标签/旧缓存
        finally:
            self._suppress_auto = False
        snap = self._snapshot or {}
        date = str(snap.get("updated_at") or "—")
        prefix = "后台自动更新失败" if auto else "更新失败"
        if snap.get("ok"):
            msg = f"{prefix}：{reason}；已沿用本地缓存（数据截至 {date}）。"
            msg += ("稍后会自动重试，也可点「更新数据」。" if auto
                    else "可稍后点「更新数据」重试。")
        else:
            msg = f"{prefix}：{reason}；本地暂无缓存。"
            msg += "可稍后点「更新数据」重试。"
        self._set_status_bar(msg, "error")

    # ---------------- 主题 / 生命周期 ----------------
    def apply_theme(self) -> None:
        self.setStyleSheet(build_index_valuation_qss())
        self.placeholder.apply_theme()
        self.detail.apply_theme()
        t = theme_tokens()
        for band, sw in self._legend_swatches.items():
            sw.set_color(band_color(band, t))
        self.chip_date.update()
        self.chip_count.update()
        self.chip_source.update()
        for pill in self._pills.values():
            pill.update()
        re_polish(self.lbl_status)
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
        self.detail.shutdown()
