"""指数估值 · 指数详情页（★2.46 / INDEX-VALUATION S2）。

对齐 `design/2.45-index-valuation-detail/index.html`：
- 返回条（← 返回指数估值 + 返回状态提示 + ⇩ 导出图片 PNG）；
- 头卡（主指标等级/分位/中性说明/数据日期/来源/主指标 chip）；
- 指数行情卡（4 格：最新收盘/当日涨跌/当日涨跌幅/数据日期 + 日线收盘走势 近1/3/10年）；
- 6 标签：估值走势 / ROE / 指数业绩 / 估值信息 / 阶段涨幅 / 成分股行业穿透；
- 成分股行业穿透：申万/中证/Wind 三套行业 + 环图 + 成分股表（双击加自选/看K线）；
  关联基金：热门/全部/场内（ETF/LOF）/场外（12h 动态缓存；场内双击同确认窗，场外不提供操作）；
  不做盈利预测/相关性/分时。
数据：打开先读本地缓存/历史（`data.index_valuation_detail` 门面）；缺失时后台按需补全
（历史底稿 / 10Y 国债收益率 / 成分股），单项失败不阻断、不弹框、不填 0。
"""
from __future__ import annotations

import logging
import os
import re

from PyQt6.QtCore import QRect, Qt, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout,
                             QLabel, QPushButton, QScrollArea, QSizePolicy,
                             QVBoxLayout, QWidget)

from core.index_valuation_detail import (
    QUOTE_RANGES, fmt_num, fmt_signed, header_payload, quote_payload,
    tone_of,
)
from data.asset_codes import normalize_code
from data.index_valuation_detail import IndexValuationDetailService
from data.watchlist_store import WatchlistStore
from ui.dialogs.security_actions import ask_security_action
from ui.widgets.custom_widgets import SegmentedControl
from ui.widgets.index_detail_charts import IndexQuoteChart
from ui.widgets.index_detail_data_panes import (
    IndexConstituentsPane, IndexInfoPane, IndexStagePane,
)
from ui.widgets.index_detail_metric_panes import (
    IndexPerformancePane, IndexRoePane, IndexValuationPane,
)
from ui.widgets.index_detail_parts import (
    IndexHeroCard, IndexQuoteTile, build_index_detail_qss,
)
from ui.widgets.index_val_parts import re_polish
from ui.workers import IndexValuationDetailWorker

logger = logging.getLogger(__name__)

__all__ = ["IndexDetailPage", "DETAIL_TABS"]

DETAIL_TABS = (
    ("valuation", "估值走势"), ("roe", "ROE"), ("performance", "指数业绩"),
    ("info", "估值信息"), ("stage", "阶段涨幅"), ("constituents", "成分股行业穿透"),
)


class _PaneSwitcher(QWidget):
    """标签页容器：只显示当前页（隐藏页不占布局高度，脚注紧跟当前内容）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._widgets: list[QWidget] = []
        self._current = -1

    def addWidget(self, widget: QWidget) -> None:
        self._widgets.append(widget)
        widget.setVisible(False)
        self._lay.addWidget(widget)

    def count(self) -> int:
        return len(self._widgets)

    def currentIndex(self) -> int:  # noqa: N802
        return self._current

    def currentWidget(self) -> QWidget | None:  # noqa: N802
        if 0 <= self._current < len(self._widgets):
            return self._widgets[self._current]
        return None

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        index = int(index)
        if not (0 <= index < len(self._widgets)):
            return
        self._current = index
        for i, w in enumerate(self._widgets):
            w.setVisible(i == index)
        self.updateGeometry()

    def setCurrentWidget(self, widget: QWidget) -> None:  # noqa: N802
        if widget in self._widgets:
            self.setCurrentIndex(self._widgets.index(widget))


class IndexDetailPage(QWidget):
    back_requested = pyqtSignal()

    def __init__(self, parent=None, service=None, *, auto_fetch: bool | None = None):
        super().__init__(parent)
        self._service = service or IndexValuationDetailService()
        if auto_fetch is None:
            auto_fetch = (os.environ.get("JIAN_AUTO_DAILY", "1") != "0"
                          and os.environ.get("JIAN_AUTO_INDEX_VALUATION", "1") != "0")
        self._auto_fetch = bool(auto_fetch)
        self._row: dict = {}
        self._history = None
        self._constituents: dict = {}
        self._funds: dict = {}
        self._quote_payload: dict = {}
        self._quote_range = "1y"
        self._tab = "valuation"
        self._worker: IndexValuationDetailWorker | None = None
        self._fetching = False
        self._last_fetch_result: dict = {}
        self.last_export_path = ""
        self._theme_applied_name = ""

        self.setObjectName("IdxDetailPage")
        self.setStyleSheet(build_index_detail_qss())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("IdxDetailScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body.setObjectName("IdxDetailBody")
        self._body_lay = QVBoxLayout(self.body)
        self._body_lay.setContentsMargins(4, 4, 8, 10)
        self._body_lay.setSpacing(12)
        self.scroll.setWidget(self.body)
        outer.addWidget(self.scroll)
        self._build_body()

    # ---------------- Build ----------------
    def _build_body(self) -> None:
        # 返回条 + 导出
        top = QHBoxLayout()
        top.setSpacing(10)
        self.btn_back = QPushButton("← 返回指数估值")
        self.btn_back.setObjectName("IdxOutlineBtn")
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_requested.emit)
        top.addWidget(self.btn_back)
        top.addStretch(1)
        hint = QLabel("同页 QStackedWidget 切换；返回后保留列表分类 / 搜索 / 排序状态")
        hint.setObjectName("IdxHint")
        top.addWidget(hint)
        self.btn_export = QPushButton("⇩ 导出图片")
        self.btn_export.setObjectName("IdxOutlineBtn")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.setToolTip("导出当前详情页为 PNG 图片（不提供 CSV）")
        self.btn_export.clicked.connect(self.export_png)
        top.addWidget(self.btn_export)
        self._body_lay.addLayout(top)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("IdxStatusBar")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setVisible(False)
        self._body_lay.addWidget(self.lbl_status)

        self.hero = IndexHeroCard()
        self._body_lay.addWidget(self.hero)

        # 指数行情卡
        quote_card = QFrame()
        quote_card.setObjectName("IdxDetailCard")
        qlay = QVBoxLayout(quote_card)
        qlay.setContentsMargins(16, 14, 16, 12)
        qlay.setSpacing(8)
        qhead = QHBoxLayout()
        qt = QLabel("指数行情")
        qt.setObjectName("IdxCardTitle")
        qhead.addWidget(qt)
        qhead.addStretch(1)
        qhint = QLabel("只做日线收盘 · 不做分时（用户拍板）")
        qhint.setObjectName("IdxHint")
        qhead.addWidget(qhint)
        qlay.addLayout(qhead)
        grid = QHBoxLayout()
        grid.setSpacing(10)
        self.tile_close = IndexQuoteTile()
        self.tile_change = IndexQuoteTile()
        self.tile_pct = IndexQuoteTile()
        self.tile_date = IndexQuoteTile()
        for tile in (self.tile_close, self.tile_change, self.tile_pct, self.tile_date):
            grid.addWidget(tile, 1)
        qlay.addLayout(grid)
        qrow = QHBoxLayout()
        qrow.setSpacing(8)
        qtitle = QLabel("日线收盘走势")
        qtitle.setObjectName("IdxCardSubTitle")
        qrow.addWidget(qtitle)
        qsub = QLabel("右轴灰线，区间涨跌按本软件约定（绿涨红跌）")
        qsub.setObjectName("IdxHint")
        qrow.addWidget(qsub)
        qrow.addStretch(1)
        self.seg_quote_range = SegmentedControl(QUOTE_RANGES, current="1y")
        self.seg_quote_range.setSizePolicy(QSizePolicy.Policy.Maximum,
                                           QSizePolicy.Policy.Fixed)
        self.seg_quote_range.sigChanged.connect(self._on_quote_range_changed)
        qrow.addWidget(self.seg_quote_range)
        qlay.addLayout(qrow)
        self.quote_chart = IndexQuoteChart()
        qlay.addWidget(self.quote_chart)
        self._body_lay.addWidget(quote_card)

        # 6 个主标签
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(7)
        self.tab_buttons: dict[str, QPushButton] = {}
        for key, label in DETAIL_TABS:
            btn = QPushButton(label)
            btn.setObjectName("IdxDtab")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.show_tab(k))
            tabs_row.addWidget(btn)
            self.tab_buttons[key] = btn
        tabs_row.addStretch(1)
        self._body_lay.addLayout(tabs_row)

        self.stack = _PaneSwitcher()
        self.valuation_pane = IndexValuationPane()
        self.roe_pane = IndexRoePane()
        self.performance_pane = IndexPerformancePane()
        self.info_pane = IndexInfoPane()
        self.stage_pane = IndexStagePane()
        self.constituents_pane = IndexConstituentsPane()
        self.constituents_pane.security_activated.connect(
            self._on_constituent_activated)
        self.constituents_pane.fund_activated.connect(self._on_fund_activated)
        self._panes = {
            "valuation": self.valuation_pane, "roe": self.roe_pane,
            "performance": self.performance_pane, "info": self.info_pane,
            "stage": self.stage_pane, "constituents": self.constituents_pane,
        }
        self._tab_order = [k for k, _ in DETAIL_TABS]
        for key in self._tab_order:
            self.stack.addWidget(self._panes[key])
        self.stack.setCurrentIndex(0)
        self._body_lay.addWidget(self.stack)

        self.lbl_foot = QLabel("")
        self.lbl_foot.setObjectName("IdxChartNote")
        self.lbl_foot.setWordWrap(True)
        self._body_lay.addWidget(self.lbl_foot)
        self._body_lay.addStretch(1)
        self._set_tab_visual("valuation")
        self.stack.setCurrentIndex(0)

    # ---------------- Public API ----------------
    def current_tab(self) -> str:
        return self._tab

    def show_tab(self, key: str) -> None:
        key = str(key or "")
        if key not in self._panes:
            return
        self._tab = key
        self._set_tab_visual(key)
        self.stack.setCurrentWidget(self._panes[key])
        self.stack.updateGeometry()
        try:
            self._body_lay.activate()
        except Exception:  # noqa: BLE001
            pass

    def _set_tab_visual(self, key: str) -> None:
        for k, btn in self.tab_buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            re_polish(btn)

    def show_row(self, row: dict | None) -> None:
        self._row = dict(row or {})
        self._tab = "valuation"
        self._set_tab_visual("valuation")
        self.stack.setCurrentWidget(self._panes["valuation"])
        self._quote_range = "1y"
        self.seg_quote_range.set_current("1y")
        self._history = None
        self._constituents = {}
        self._funds = {}
        self._last_fetch_result = {}
        self._set_status("")
        self._reload_cache()
        self._render_all()
        try:
            self.scroll.verticalScrollBar().setValue(0)
        except Exception:  # noqa: BLE001
            pass
        if self._auto_fetch:
            self._maybe_start_fetch()

    # ---------------- 数据加载 / 后台补全 ----------------
    def _code(self) -> str:
        return str(self._row.get("code") or "").strip()

    def _reload_cache(self) -> None:
        code = self._code()
        if not code:
            self._history = None
            self._constituents = {}
            return
        try:
            self._history = self._service.load_history(code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取指数详情历史失败 [%s]: %s", code, exc)
            self._history = None
        try:
            self._constituents = self._service.load_constituents(code, refresh=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取指数成分股缓存失败 [%s]: %s", code, exc)
            self._constituents = {}
        try:
            self._funds = self._service.load_funds(code, refresh=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取关联基金缓存失败 [%s]: %s", code, exc)
            self._funds = {}

    def _needs_refresh_keys(self) -> list[str]:
        if not self._code():
            return []
        try:
            needs = self._service.needs_refresh(self._code())
        except Exception:  # noqa: BLE001
            return []
        labels = []
        if needs.get("history"):
            labels.append("历史底稿")
        if needs.get("bond"):
            labels.append("10 年国债收益率")
        if needs.get("constituents"):
            labels.append("成分股")
        if needs.get("funds"):
            labels.append("关联基金")
        return labels

    def _maybe_start_fetch(self) -> bool:
        keys = self._needs_refresh_keys()
        if not keys:
            return False
        return self.start_fetch(keys=keys)

    def start_fetch(self, force: bool = False, keys: list[str] | None = None) -> bool:
        if self._worker is not None and self._worker.isRunning():
            return False
        if not self._code():
            return False
        self._fetching = True
        what = "、".join(keys) if keys else "历史底稿 / 10年国债收益率 / 成分股 / 关联基金"
        self._set_status(f"正在补全详情数据（{what}）…（先展示本地缓存，可继续浏览）", "info")
        self.constituents_pane.set_data(self._constituents, loading=True)
        if keys is None or "关联基金" in keys or not self._funds:
            self.constituents_pane.set_funds(self._funds, loading=True)
        worker = IndexValuationDetailWorker(self._service, self._code(), force=force,
                                            parent=self)
        worker.finished.connect(self._on_fetch_done)
        worker.failed.connect(self._on_fetch_failed)
        self._worker = worker
        worker.start()
        return True

    def is_fetching(self) -> bool:
        return bool(self._fetching or (self._worker is not None
                                       and self._worker.isRunning()))

    def _on_fetch_done(self, result: dict) -> None:
        self._worker = None
        self._fetching = False
        res = dict(result or {})
        self._last_fetch_result = res
        self._reload_cache()
        self._refresh_views()
        errors = [str(x) for x in (res.get("errors") or []) if str(x).strip()]
        fetched = any(bool(res.get(k)) for k in
                      ("history_fetched", "bond_fetched", "constituents_fetched",
                       "funds_fetched"))
        if errors:
            self._set_status("部分数据获取失败：" + "；".join(errors[:3])
                             + "；当前展示本地缓存（更晚可重试）。", "warn")
        elif fetched:
            parts = []
            if res.get("history_fetched"):
                parts.append("历史底稿")
            if res.get("bond_fetched"):
                parts.append("10 年国债收益率")
            if res.get("constituents_fetched"):
                parts.append("成分股")
            if res.get("funds_fetched"):
                parts.append("关联基金")
            self._set_status("已补全详情数据（" + " / ".join(parts) + "）。", "info")
        else:
            self._set_status("")

    def _on_fetch_failed(self, reason: str) -> None:
        self._worker = None
        self._fetching = False
        self._refresh_views()
        self._set_status(f"详情数据补全失败：{reason}；当前展示本地缓存。", "warn")

    # ---------------- 渲染 ----------------
    def _set_status(self, text: str, tone: str = "info") -> None:
        text = str(text or "").strip()
        if not text:
            self.lbl_status.setText("")
            self.lbl_status.setVisible(False)
            return
        self.lbl_status.setProperty("tone", tone)
        re_polish(self.lbl_status)
        self.lbl_status.setText(text)
        self.lbl_status.setVisible(True)

    def _render_all(self) -> None:
        row = self._row
        hist = self._history
        header = header_payload(row, hist)
        self.hero.set_data(header)
        self.render_quote()
        for key in self._tab_order:
            pane = self._panes[key]
            if key == "constituents":
                pane.set_data(self._constituents, loading=self._fetching)
                pane.set_funds(self._funds, loading=self._fetching)
            else:
                pane.set_context(row, hist)
        self._render_foot()
        self._set_quote_chart()

    def _refresh_views(self) -> None:
        """后台补全完成后的刷新：保留各标签当前指标/区间/展开状态。"""
        row = self._row
        hist = self._history
        self.hero.set_data(header_payload(row, hist))
        self.render_quote()
        for key in self._tab_order:
            pane = self._panes[key]
            if key == "constituents":
                pane.set_data(self._constituents, loading=self._fetching)
                pane.set_funds(self._funds, loading=self._fetching)
            else:
                fn = getattr(pane, "refresh_context", None)
                if callable(fn):
                    fn(row, hist)
        self._render_foot()
        self._set_quote_chart()

    def _render_foot(self) -> None:
        self.lbl_foot.setText(
            "数据来源：参考站公开接口（估值历史 / 成分股 / 关联基金动态缓存）+ 中国 10 年期国债收益率；"
            "已人工确认切换自算主源的指数，头卡主值取本地自算（外部源每日校验/兜底），估值走势仍保留历史底稿"
            "（akshare，用于风险溢价）。成分股双击可加入自选或查看K线图；关联基金场内 ETF/LOF "
            "双击可加入自选或查看K线图；本页仅作研究参考，不构成任何投资建议；估值等级统一按"
            "主指标（荐PB→PB、荐股息→股息率、否则 PE）；涨跌色沿用本软件约定（绿涨红跌）。")

    # ---------------- 成分股双击：加入自选 / 查看K线图 ----------------
    def _main_window_ref(self):
        p = self.parentWidget()
        while p is not None:
            mw = getattr(p, "main_win", None)
            if mw is not None:
                return mw
            if callable(getattr(p, "switch_to", None)) and hasattr(p, "page_market"):
                return p
            p = p.parentWidget()
        return None

    def _sync_market_watchlist(self) -> None:
        mw = self._main_window_ref()
        if mw is None:
            return
        try:
            peek = getattr(mw, "page_if_built", None)
            page = peek("market") if callable(peek) else None
            if page is None:
                return
            wl = getattr(page, "watchlist", None)
            if wl is not None and callable(getattr(wl, "load", None)):
                wl.load()
            refresh = getattr(page, "_refresh_watchlist", None)
            if callable(refresh):
                refresh()
        except Exception as exc:  # noqa: BLE001 —— 刷新失败不阻断本次加入
            logger.debug("同步行情页自选失败：%s", exc)

    def jump_to_kline(self, code: str, name: str = "") -> bool:
        """跳转到行情工作台并载入标的 K 线；无主窗口/失败返回 False（不弹框）。"""
        mw = self._main_window_ref()
        if mw is None:
            return False
        try:
            page = getattr(mw, "page_market", None)
            loader = getattr(page, "load_symbol", None)
            if not callable(loader):
                return False
            loader(code, name)
            switch = getattr(mw, "switch_to", None)
            if callable(switch):
                switch("market")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("跳转K线图失败 [%s]: %s", code, exc)
            return False

    @staticmethod
    def _security_six_code(raw: str) -> str:
        text = str(raw or "").strip().upper()
        if "." in text:
            base, _sep, suffix = text.partition(".")
            if suffix in ("SH", "SZ", "BJ") and len(base) == 6 and base.isdigit():
                return base
        return normalize_code(text) or text

    def _handle_security_action(self, code: str, name: str, kind: str = "stock") -> None:
        code = str(code or "").strip()
        name = str(name or "").strip() or code
        if not code:
            return
        try:
            store = WatchlistStore()
            in_watch = store.contains(code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取自选股失败：%s", exc)
            store = None
            in_watch = False
        action = ask_security_action(self.window(), name, code,
                                     in_watchlist=in_watch, kind=kind)
        if action == "watch":
            if store is None:
                self._set_status("加入自选失败：自选股存储不可用", "error")
                return
            try:
                added = store.add(code, name)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"加入自选失败：{exc}", "error")
                return
            self._sync_market_watchlist()
            self._set_status(f"已加入自选：{name}（{code}）" if added
                             else f"已在自选：{name}（{code}）", "info")
        elif action == "kline":
            if not self.jump_to_kline(code, name):
                self._set_status("未找到主窗口，无法跳转K线图", "warn")

    def _on_constituent_activated(self, stock: dict) -> None:
        stock = dict(stock or {})
        raw_code = str(stock.get("code") or "").strip()
        code = self._security_six_code(raw_code)
        name = str(stock.get("name") or "").strip() or code
        self._handle_security_action(code, name, kind="stock")

    def _on_fund_activated(self, fund: dict) -> None:
        fund = dict(fund or {})
        if not fund.get("exchange"):
            return
        raw_code = str(fund.get("fund_code") or "").strip()
        code = normalize_code(raw_code) or self._security_six_code(raw_code)
        name = str(fund.get("fund_name") or "").strip() or code
        self._handle_security_action(code, name, kind="fund")

    def render_quote(self) -> None:
        payload = quote_payload(self._history, self._quote_range)
        self._quote_payload = payload
        if not payload.get("ok"):
            self.tile_close.set_data("最新收盘", "—", "日线收盘 · 非实时", "flat")
            self.tile_change.set_data("当日涨跌", "—", "较前一交易日", "flat")
            self.tile_pct.set_data("当日涨跌幅", "—", "绿涨红跌（本软件约定）", "flat")
            self.tile_date.set_data("数据日期", "—", "来源：参考站接口/本地缓存", "flat",
                                    small=True)
            return
        tone = tone_of(payload.get("change_pct"))
        self.tile_close.set_data(
            "最新收盘", fmt_num(payload.get("latest_close"), 2),
            "日线收盘 · 非实时", tone)
        self.tile_change.set_data(
            "当日涨跌", fmt_signed(payload.get("change"), 2, ""),
            "较前一交易日", tone)
        self.tile_pct.set_data(
            "当日涨跌幅", fmt_signed(payload.get("change_pct")),
            "绿涨红跌（本软件约定）", tone)
        self.tile_date.set_data(
            "数据日期", str(payload.get("latest_date") or "—"),
            "来源：参考站接口/本地缓存", "flat", small=True)

    def _set_quote_chart(self) -> None:
        payload = self._quote_payload or {}
        self.quote_chart.set_data(payload.get("series") if payload.get("ok") else [])

    def _on_quote_range_changed(self, key: str) -> None:
        self._quote_range = str(key or "1y")
        self.render_quote()
        self._set_quote_chart()

    # ---------------- 导出 PNG ----------------
    def clear_hover(self) -> None:
        self.quote_chart.clear_hover()
        for pane in self._panes.values():
            chart = getattr(pane, "chart", None)
            if chart is not None and hasattr(chart, "clear_hover"):
                chart.clear_hover()

    def _export_filename(self) -> str:
        row = self._row or {}
        name = str(row.get("name") or "指数")
        code = str(row.get("code") or "")
        date = ""
        try:
            q = quote_payload(self._history, "1y")
            date = str(q.get("latest_date") or "")
        except Exception:  # noqa: BLE001
            date = ""
        if not date:
            date = str(row.get("update_time") or "")[:10] or "未知日期"
        raw = f"{name}_{code}_{date}.png"
        safe = re.sub(r'[<>:"/\\|?*\s]+', "_", raw).strip("._")
        return safe if safe.lower().endswith(".png") else safe + ".png"

    def export_png(self) -> str:
        """导出当前详情页（头卡 + 行情 + 当前激活标签完整内容）为 PNG；失败返回空串。"""
        default_path = os.path.join(os.path.expanduser("~"), self._export_filename())
        path, _flt = QFileDialog.getSaveFileName(
            self, "导出指数详情图片", default_path, "PNG 图片 (*.png)")
        path = str(path or "").strip()
        if not path:
            self.last_export_path = ""
            return ""
        if not path.lower().endswith(".png"):
            path += ".png"
        try:
            self.clear_hover()
            QApplication.processEvents()
            self._body_lay.activate()
            QApplication.processEvents()
            foot_bottom = int(self.lbl_foot.geometry().bottom()) + 12
            w = int(self.body.width())
            h = max(120, min(int(self.body.height()), foot_bottom))
            pix = self.body.grab(QRect(0, 0, w, h))
            ok = pix.save(path, "PNG")
            if not ok:
                raise RuntimeError("图片保存失败")
            self.last_export_path = path
            self._set_status(f"已导出图片：{path}", "info")
            return path
        except Exception as exc:  # noqa: BLE001
            logger.warning("导出指数详情图片失败：%s", exc)
            self._set_status(f"导出图片失败：{exc}", "error")
            self.last_export_path = ""
            return ""

    # ---------------- 主题 / 生命周期 ----------------
    def apply_theme(self) -> None:
        from ui.theme import theme_tokens  # noqa: PLC0415
        name = str(theme_tokens().name or "")
        if self._theme_applied_name == name and self._row:
            self.update()
            return
        self._theme_applied_name = name
        self.setStyleSheet(build_index_detail_qss())
        self.hero.refresh_theme()
        for pane in self._panes.values():
            fn = getattr(pane, "refresh_theme", None)
            if callable(fn):
                fn()
        self.render_quote()
        self._set_quote_chart()
        self.quote_chart.update()
        self._render_foot()
        re_polish(self.lbl_status)
        self.update()

    def shutdown(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.quit()
            worker.wait(1500)
        self._worker = None
        for pane in self._panes.values():
            dlg = getattr(pane, "_fullscreen_dlg", None)
            if dlg is not None:
                try:
                    dlg.close()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    pane._fullscreen_dlg = None
                except Exception:  # noqa: BLE001
                    pass
