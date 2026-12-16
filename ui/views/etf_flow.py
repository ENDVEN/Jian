"""国家队跟踪（宽基 ETF 份额专题）· 页面（★2.30 / 按 design/2.30-etf-flow-ui 重设计）。

- 顶部只保留「国家队跟踪」+ 推测 pill + 状态 chips + 操作按钮（不再出现交易系统大标题）；
- 页签：概览 / 成分明细 / 数据来源；
- 概览：信号仪表（外置标题、环内仅分数）→ 四指标卡 → 满宽双榜 → 核心池速览前 6；
- 明细：QTableView + model + delegate（分组/折叠/搜索/分组筛选/内联微条）；
- 所有颜色来自 `ui.theme.theme_tokens()`，浅/深 token 均可读（全局深色 S2-3 后置）。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QScrollArea,
                             QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

from core.etf_flow_metrics import DEFAULT_RULE_VERSION
from core.etf_flow_state import EtfFlowFilterState
from core.preferences import preferences
from data.etf_flow_service import history_coverage, load_pool_overview_and_meta
from data.etf_flow_store import load_pool
from ui.dialogs.etf_flow_backfill import BackfillDialog
from ui.dialogs.etf_flow_history import HistoryDateDialog
from ui.dialogs.etf_flow_pool import PoolEditDialog
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import (CompCard, MetricCard, RankList,
                                       SignalGauge, build_etf_flow_qss,
                                       make_chip, qss_color, tone_color)
from ui.widgets.etf_flow_specs import visible_views
from ui.widgets.etf_flow_table import (DETAIL_COLUMNS, SNAPSHOT_COLUMNS,
                                       EtfFlowTableModel, EtfFlowTableView)
from ui.workers import (EtfFlowBackfillWorker, EtfFlowRangeBackfillWorker,
                        EtfFlowRefreshWorker)

__all__ = ["EtfFlowView", "UI_PREFS_KEY"]

UI_PREFS_KEY = "etf_flow_ui"
_SOURCE_ORDER = ("pool", "sse_share", "szse_share", "eastmoney_nav",
                 "sina_daily", "tencent_quote")
_STATUS_META = {
    "ok": ("正常", "positive"),
    "partial": ("部分", "warning"),
    "error": ("失败", "negative"),
    "skipped": ("跳过", "muted"),
}
_FLAG_LABELS = {
    "share_only": "份额异动 · 待量能确认",
    "turnover_low_conf": "振幅证据不足 · 低置信",
    "turnover_signal": "腾挪代理",
    "watch_gate": "疑似门槛",
    "normal_flow": "常规申赎",
    "no_directional_flow": "无方向性流动",
    "no_flow": "无当日净申购",
    "no_outflow": "无当日净赎回",
    "no_volume": "未放量",
    "no_20d_flow": "无20日净申购背景",
    "no_20d_outflow": "无20日净赎回背景",
    "no_flow_or_20d": "无当日与20日净申购",
    "no_amplitude": "振幅不足",
    "directional_flow": "份额方向性较强",
    "turnover_no_volume": "放量不足",
}


def _fmt_num(v, digits: int = 1, unit: str = "", signed: bool = False) -> str:
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    sign = "+" if (signed and x > 0) else ""
    return f"{sign}{x:,.{digits}f}{unit}"


def _fmt_pct(v, digits: int = 2) -> str:
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"{x:+.{digits}f}%"


class EtfFlowView(QWidget):
    def __init__(self, main_win=None):
        super().__init__()
        self.main_win = main_win
        self.setObjectName("EtfFlowPage")
        self.setStyleSheet(build_etf_flow_qss())
        self.state = EtfFlowFilterState.from_dict(preferences.get(UI_PREFS_KEY))
        self._pool: list[dict] = []
        self._overview: dict = {}
        self._receipts: dict = {}
        self._history_dates: list[str] = []
        self._trading_dates: list[str] = []
        self._calendar_dates: list[str] = []
        self._coverage: dict = {}
        self._as_of_date: str | None = None
        self._worker: EtfFlowRefreshWorker | None = None
        self._backfill_worker: EtfFlowBackfillWorker | None = None
        self._range_worker: EtfFlowRangeBackfillWorker | None = None
        self._range_dialog: BackfillDialog | None = None
        self._batch_dialog: BackfillDialog | None = None
        self._pending_backfill_date = ""
        self._backfill_prev_date: str | None = None
        self._detail_group = "all"
        self._detail_query = ""
        self._source_cards: list[QWidget] = []
        self._base_meta = f"规则 {DEFAULT_RULE_VERSION} · 0–100 · 七态 · 推测标签"
        self._build()
        self.refresh_page()

    # ---------------- UI ----------------
    def _build(self) -> None:
        t = theme_tokens()
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 8, 4)
        root.setSpacing(8)

        head = QHBoxLayout()
        hv = QVBoxLayout()
        hv.setSpacing(3)
        title_line = QHBoxLayout()
        title_line.setSpacing(8)
        title = QLabel("国家队跟踪")
        title.setObjectName("EtfTitle")
        title_line.addWidget(title)
        title_line.addWidget(make_chip("推测 · 非官方持仓", "spec"))
        title_line.addStretch(1)
        hv.addLayout(title_line)
        sub = QLabel("用宽基 ETF 的成交放量与真实份额净申购，推测「国家队」的承接强度；"
                     "不构成投资建议。")
        sub.setObjectName("EtfSub")
        sub.setWordWrap(True)
        hv.addWidget(sub)
        head.addLayout(hv, 1)

        right = QVBoxLayout()
        right.setSpacing(7)
        status = QHBoxLayout()
        status.setSpacing(6)
        status.addStretch(1)
        self.chip_date = make_chip("数据截至 —", "blue")
        self.chip_cov = make_chip("核心覆盖 —")
        self.chip_src = make_chip("来源更新 —")
        for c in (self.chip_date, self.chip_cov, self.chip_src):
            status.addWidget(c)
        right.addLayout(status)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.btn_history = QPushButton("历史")
        self.btn_history.setObjectName("EtfGhostBtn")
        self.btn_history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_history.setToolTip("选择历史日期回看当天数据（非交易日自动向前回退）")
        self.btn_history.clicked.connect(self.open_history_dialog)
        actions.addWidget(self.btn_history)
        self.btn_pool = QPushButton("编辑池")
        self.btn_pool.setObjectName("EtfGhostBtn")
        self.btn_pool.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pool.clicked.connect(self.edit_pool)
        actions.addWidget(self.btn_pool)
        self.btn_refresh = QPushButton("刷新数据")
        self.btn_refresh.setObjectName("EtfPrimaryBtn")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(self.start_refresh)
        actions.addWidget(self.btn_refresh)
        right.addLayout(actions)
        head.addLayout(right, 0)
        root.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("EtfTabs")
        self.tabs.setDocumentMode(True)
        builders = {
            "overview": self._build_overview_tab,
            "detail": self._build_detail_tab,
            "source": self._build_source_tab,
        }
        for spec in visible_views():
            fn = builders.get(spec.builder)
            if fn is not None:
                self.tabs.addTab(fn(), spec.title)
        self.lbl_tabs_meta = QLabel(self._base_meta)
        self.lbl_tabs_meta.setObjectName("EtfCardMeta")
        self.lbl_tabs_meta.setStyleSheet(f"color:{qss_color(t.faint)}; padding-right:6px;")
        self.tabs.setCornerWidget(self.lbl_tabs_meta, Qt.Corner.TopRightCorner)
        root.addWidget(self.tabs, 1)

    def _build_overview_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("EtfScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("EtfScrollBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(2, 2, 4, 4)
        lay.setSpacing(10)

        # Hero
        hero = QFrame()
        hero.setObjectName("EtfHero")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(16, 12, 18, 12)
        hl.setSpacing(18)
        gcol = QVBoxLayout()
        gcol.setSpacing(2)
        gcol.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lbl_gauge = QLabel("信号强度")
        self.lbl_gauge.setObjectName("EtfGaugeLabel")
        self.lbl_gauge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gcol.addWidget(self.lbl_gauge)
        self.gauge = SignalGauge()
        gcol.addWidget(self.gauge, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lbl_gauge_foot = QLabel(f"规则 {DEFAULT_RULE_VERSION} · 七态")
        self.lbl_gauge_foot.setObjectName("EtfGaugeFoot")
        self.lbl_gauge_foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gcol.addWidget(self.lbl_gauge_foot)
        hl.addLayout(gcol)
        hl.addSpacing(4)

        rv = QVBoxLayout()
        rv.setSpacing(5)
        vline = QHBoxLayout()
        vline.setSpacing(8)
        self.lbl_verdict = QLabel("数据不足")
        self.lbl_verdict.setObjectName("EtfVerdict")
        vline.addWidget(self.lbl_verdict)
        self.lbl_state = QLabel("方向不明")
        self.lbl_state.setObjectName("EtfStateChip")
        vline.addWidget(self.lbl_state)
        self.lbl_spec = make_chip("推测标签 · 非官方持仓", "normal")
        vline.addWidget(self.lbl_spec)
        vline.addStretch(1)
        rv.addLayout(vline)
        self.lbl_desc = QLabel("")
        self.lbl_desc.setObjectName("EtfDesc")
        self.lbl_desc.setWordWrap(True)
        rv.addWidget(self.lbl_desc)
        comp_row = QHBoxLayout()
        comp_row.setSpacing(8)
        self.comp_cards = {
            "V": CompCard(), "F": CompCard(), "P": CompCard(), "C": CompCard(),
        }
        for c in self.comp_cards.values():
            comp_row.addWidget(c, 1)
        rv.addLayout(comp_row)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self.lbl_cap = QLabel("")
        self.lbl_cap.setObjectName("EtfCapChip")
        meta_row.addWidget(self.lbl_cap)
        self.lbl_weight_note = QLabel("权重 30 / 40 / 20 / 10 · 分项贡献可解释")
        self.lbl_weight_note.setObjectName("EtfNote")
        meta_row.addWidget(self.lbl_weight_note)
        meta_row.addStretch(1)
        rv.addLayout(meta_row)
        hl.addLayout(rv, 1)
        lay.addWidget(hero)

        # 指标卡
        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        self.card_amount = MetricCard("合计成交额", "核心 20 只")
        self.card_ratio = MetricCard("放量倍数", "阈值 1.8×")
        self.card_active = MetricCard("主动净买入", "可选 · 最新日")
        self.card_pct = MetricCard("池内加权涨跌", "规模加权")
        for c in (self.card_amount, self.card_ratio, self.card_active, self.card_pct):
            mrow.addWidget(c, 1)
        lay.addLayout(mrow)

        # 双榜
        rrow = QHBoxLayout()
        rrow.setSpacing(10)
        self.rank_volume = RankList("放量排行榜", "成交额 / 前 20 日均额",
                                    legend="≥1.8× 热区")
        self.rank_volume.row_clicked.connect(self._jump_to_detail)
        self.rank_flow = RankList("资金流向排行榜", "份额净申购（亿元）· 正值 = 净申购")
        self.rank_flow.row_clicked.connect(self._jump_to_detail)
        rrow.addWidget(self.rank_volume, 1)
        rrow.addWidget(self.rank_flow, 1)
        lay.addLayout(rrow)

        # 核心池速览
        snap_card = QFrame()
        snap_card.setObjectName("EtfCard")
        sl = QVBoxLayout(snap_card)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        shead = QHBoxLayout()
        shead.setContentsMargins(14, 12, 14, 8)
        stitle = QLabel("核心池速览")
        stitle.setObjectName("EtfCardTitle")
        shead.addWidget(stitle)
        self.lbl_snap_meta = QLabel("按成交额前 6 · 共 20 只核心成分")
        self.lbl_snap_meta.setObjectName("EtfCardMeta")
        shead.addWidget(self.lbl_snap_meta)
        shead.addStretch(1)
        btn_all = QPushButton("查看全部明细 →")
        btn_all.setObjectName("EtfLinkBtn")
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_all.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        shead.addWidget(btn_all)
        sl.addLayout(shead)
        self.snapshot_model = EtfFlowTableModel(SNAPSHOT_COLUMNS, grouped=False)
        self.snapshot_table = EtfFlowTableView(self.snapshot_model, compact=True)
        sl.addWidget(self.snapshot_table)
        sfoot = QLabel("份额净申购 = Δ份额 × 净值；缺净值时退回收盘价并标注。"
                       "主动净买入仅最新交易日可得，作为可选确认项，不进主评分。")
        sfoot.setObjectName("EtfNote")
        sfoot.setWordWrap(True)
        sfoot.setContentsMargins(14, 4, 14, 10)
        sl.addWidget(sfoot)
        lay.addWidget(snap_card)

        self.lbl_notes = QLabel("")
        self.lbl_notes.setObjectName("EtfNote")
        self.lbl_notes.setWordWrap(True)
        lay.addWidget(self.lbl_notes)
        self.lbl_footer = QLabel("口径：上交所份额按交易日查询；深交所份额按 90 天分块，"
                                 "存在 T+1 发布时滞，概览使用共同可得日。"
                                 "所有判断由公开量价与份额数据推算，不构成投资建议。")
        self.lbl_footer.setObjectName("EtfNote")
        self.lbl_footer.setWordWrap(True)
        lay.addWidget(self.lbl_footer)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _build_detail_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(6)
        card = QFrame()
        card.setObjectName("EtfCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(14, 11, 14, 10)
        bar.setSpacing(8)
        title = QLabel("成分明细")
        title.setObjectName("EtfCardTitle")
        bar.addWidget(title)
        self.lbl_detail_count = QLabel("24 只")
        self.lbl_detail_count.setObjectName("EtfCardMeta")
        bar.addWidget(self.lbl_detail_count)
        bar.addWidget(make_chip("只读", "normal"))
        bar.addStretch(1)
        self.edit_search = QLineEdit()
        self.edit_search.setObjectName("EtfSearch")
        self.edit_search.setPlaceholderText("搜索代码 / 名称 / 指数")
        self.edit_search.setMinimumWidth(190)
        self.edit_search.setClearButtonEnabled(True)
        self.edit_search.textChanged.connect(self._on_search_changed)
        bar.addWidget(self.edit_search)
        seg_wrap = QFrame()
        seg_wrap.setObjectName("EtfSegWrap")
        seg_lay = QHBoxLayout(seg_wrap)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)
        self._seg_group = QButtonGroup(self)
        self._seg_group.setExclusive(True)
        self._seg_buttons: dict[str, QPushButton] = {}
        for key in ("all", "core", "extended", "user"):
            btn = QPushButton("全部")
            btn.setObjectName("EtfSegBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._seg_group.addButton(btn)
            self._seg_buttons[key] = btn
            seg_lay.addWidget(btn)
            btn.clicked.connect(lambda _checked=False, k=key: self._on_group_filter(k))
        self._seg_buttons["all"].setChecked(True)
        bar.addWidget(seg_wrap)
        cl.addLayout(bar)
        self.detail_model = EtfFlowTableModel(DETAIL_COLUMNS, grouped=True)
        self.detail_table = EtfFlowTableView(self.detail_model, compact=False)
        self.detail_table.setSizePolicy(QSizePolicy.Policy.Expanding,
                                        QSizePolicy.Policy.Expanding)
        cl.addWidget(self.detail_table, 1)
        foot_wrap = QWidget()
        fl = QHBoxLayout(foot_wrap)
        fl.setContentsMargins(14, 7, 14, 10)
        fl.setSpacing(10)
        lfoot = QLabel("缺失字段显示 —，不补 0；深交所份额未更新时标「旧」。")
        lfoot.setObjectName("EtfNote")
        fl.addWidget(lfoot)
        fl.addStretch(1)
        rfoot = QLabel("点击行可选中；点击分组行可折叠；搜索/分组筛选即时生效。")
        rfoot.setObjectName("EtfNote")
        fl.addWidget(rfoot)
        cl.addWidget(foot_wrap)
        lay.addWidget(card, 1)
        return w

    def _build_source_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        cov_card = QFrame()
        cov_card.setObjectName("EtfCard")
        ccl = QVBoxLayout(cov_card)
        ccl.setContentsMargins(14, 11, 14, 11)
        ccl.setSpacing(5)
        chead = QHBoxLayout()
        chead.setSpacing(8)
        ctitle = QLabel("历史数据覆盖")
        ctitle.setObjectName("EtfCardTitle")
        chead.addWidget(ctitle)
        self.lbl_cov_summary = QLabel("—")
        self.lbl_cov_summary.setObjectName("EtfCardMeta")
        chead.addWidget(self.lbl_cov_summary)
        chead.addStretch(1)
        self.btn_cov_backfill = QPushButton("批量回补历史…")
        self.btn_cov_backfill.setObjectName("EtfGhostBtn")
        self.btn_cov_backfill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cov_backfill.setToolTip("按区间批量回补长期缺失的历史份额/净值")
        self.btn_cov_backfill.clicked.connect(self.open_batch_backfill)
        chead.addWidget(self.btn_cov_backfill)
        ccl.addLayout(chead)
        self.lbl_cov_detail = QLabel("尚未统计")
        self.lbl_cov_detail.setObjectName("EtfNote")
        self.lbl_cov_detail.setWordWrap(True)
        ccl.addWidget(self.lbl_cov_detail)
        lay.addWidget(cov_card)

        self.source_host = QWidget()
        self.source_grid = QGridLayout(self.source_host)
        self.source_grid.setContentsMargins(0, 0, 0, 0)
        self.source_grid.setSpacing(10)
        lay.addWidget(self.source_host)
        callout = QFrame()
        callout.setObjectName("EtfCallout")
        cl = QVBoxLayout(callout)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(6)
        ctitle = QLabel("口径与诚实边界")
        ctitle.setObjectName("EtfCardTitle")
        cl.addWidget(ctitle)
        lines = [
            "<b>份额净申购（主口径）</b>：(期末份额 − 期初份额) × 净值；"
            "净值缺失时退回收盘价并在明细中标注。",
            "<b>主动净买入（可选确认）</b>：(外盘 − 内盘) × 100份 × 现价；"
            "仅最新交易日可得，无源显示 —，不进入主评分。",
            "<b>共同可得日</b>：上交所份额按交易日查询；深交所份额按 90 天分块，"
            "存在 T+1 发布时滞；若深交所尚未更新，概览使用双方共同可得日，不补 0、不混日期。",
            "<b>推测标签</b>：评分衡量“疑似国家队 / 宽基异动”的护盘承接强度，"
            "不是官方持仓，也不预测涨跌。",
        ]
        self.lbl_source_callout = QLabel("<br>".join(f"• {x}" for x in lines))
        self.lbl_source_callout.setObjectName("EtfDesc")
        self.lbl_source_callout.setWordWrap(True)
        self.lbl_source_callout.setTextFormat(Qt.TextFormat.RichText)
        cl.addWidget(self.lbl_source_callout)
        lay.addWidget(callout)
        lay.addStretch(1)
        return w

    # ---------------- 数据加载 / 渲染 ----------------
    def apply_theme(self) -> None:
        """主题切换预留：重建 token 化 QSS 并重绘（全局深色 S2-3 后续接入）。"""
        self.setStyleSheet(build_etf_flow_qss())
        self._set_tabs_meta(self._base_meta)
        self._render()

    def refresh_page(self) -> None:
        try:
            meta = load_pool_overview_and_meta(state=self.state,
                                               as_of_date=self._as_of_date)
        except Exception as exc:  # noqa: BLE001
            meta = {"pool": load_pool(), "overview": {"ok": False, "reason": str(exc)},
                    "receipts": {}, "history_dates": [], "trading_dates": [],
                    "calendar_dates": [], "coverage": {}}
        self._pool = list(meta.get("pool") or [])
        self._overview = dict(meta.get("overview") or {})
        self._receipts = dict(meta.get("receipts") or {})
        self._history_dates = list(meta.get("history_dates") or [])
        self._trading_dates = list(meta.get("trading_dates") or [])
        self._calendar_dates = list(meta.get("calendar_dates") or [])
        self._coverage = dict(meta.get("coverage") or {})
        if self._as_of_date:
            ov = self._overview
            if ov.get("ok") and ov.get("target_date"):
                # 回看日期以实际生效日为准（非交易日/无数据日已向前回退）
                self._as_of_date = str(ov.get("target_date"))
        self._render()

    def _update_history_button(self) -> None:
        if self._as_of_date:
            self.btn_history.setText(f"历史 · {self._as_of_date[5:]}")
            self.btn_history.setToolTip(
                f"当前回看 {self._as_of_date}；点击切换历史日期或回到最新")
        else:
            self.btn_history.setText("历史")
            self.btn_history.setToolTip("选择历史日期回看当天数据（非交易日自动向前回退）")

    def _render(self) -> None:
        t = theme_tokens()
        ov = self._overview
        sig = ov.get("signal") or {}
        sm = ov.get("summary") or {}
        target = str(ov.get("target_date") or "")
        self.chip_date.setText(f"数据截至 {target or '—'}")
        enabled_n = sum(1 for e in self._pool if e.get("enabled", True))
        cov = sm.get("coverage")
        core_total = int(sm.get("core_total") or 0)
        core_listed = int(sm.get("core_listed") or core_total)
        core_pool = int(sm.get("core_pool_total") or core_total)
        if core_total:
            if core_pool and core_listed < core_pool:
                self.chip_cov.setText(
                    f"核心覆盖 {sm.get('core_valid', 0)}/{core_listed} · 当时上市 {core_listed}/{core_pool}")
                self.chip_cov.setToolTip("历史回看按当时已上市核心成分计算覆盖与评分")
            else:
                self.chip_cov.setText(f"核心覆盖 {sm.get('core_valid', 0)}/{core_total}")
                self.chip_cov.setToolTip("")
        else:
            self.chip_cov.setText("核心覆盖 —")
            self.chip_cov.setToolTip("")
        updated = str(self._receipts.get("updated_at") or "")
        self.chip_src.setText(f"来源更新 {updated[:16]}" if updated else "来源更新 —")

        # Hero
        score = sig.get("score")
        tone = sig.get("tone") or "idle"
        state = str(sig.get("state") or "neutral")
        self.gauge.set_data(score, tone)
        self.lbl_verdict.setText(str(sig.get("verdict") or "数据不足"))
        self.lbl_verdict.setStyleSheet(f"color:{qss_color(tone_color(tone, t))};")
        state_text, state_soft, state_border, state_fg = {
            "entry_strong": ("明确进场", t.positive_soft, t.positive_border, t.positive),
            "exit_strong": ("明确离场", t.negative_soft, t.negative_border, t.negative),
            "entry_watch": ("疑似进场", t.watch_entry_soft, t.watch_entry_border, t.watch_entry),
            "exit_watch": ("疑似离场", t.watch_exit_soft, t.watch_exit_border, t.watch_exit),
            "turnover": ("疑似腾挪/做T", t.turnover_soft, t.turnover_border, t.turnover),
            "normal": ("常规申赎", t.normal_soft, t.normal_border, t.normal_flow),
            "neutral": ("中性", t.surface_alt, t.border, t.muted),
            # v2 兼容
            "entry": ("疑似进场", t.watch_entry_soft, t.watch_entry_border, t.watch_entry),
            "exit": ("疑似离场", t.watch_exit_soft, t.watch_exit_border, t.watch_exit),
        }.get(state, ("中性", t.surface_alt, t.border, t.muted))
        flags = list(sig.get("flags") or []) or list(sig.get("caps") or [])
        if "share_only" in flags and state in ("entry_watch", "exit_watch"):
            state_text = "份额异动"
        self.lbl_state.setText(state_text)
        self.lbl_state.setStyleSheet(
            f"background:{qss_color(state_soft)}; border:1px solid {qss_color(state_border)};"
            f" color:{qss_color(state_fg)};")
        desc = str(sig.get("desc") or ov.get("reason") or "尚未抓取数据")
        self.lbl_desc.setText(desc)
        comp = sig.get("components") or {}
        exit_states = {"exit_strong", "exit_watch", "exit", "normal_out"}
        if state in exit_states or (state == "normal" and sig.get("flow_direction") == "out"):
            comp_specs = (
                ("V", "V 放量", "30%", t.accent),
                ("F", "F 当日净赎回", "40%", t.negative),
                ("P", "P 广度背景", "20%", t.negative),
                ("C", "C 下跌确认", "10%", t.accent),
            )
        elif state == "turnover":
            comp_specs = (
                ("V", "V 放量", "30%", t.accent),
                ("F", "T 腾挪强度", "30%", t.accent),
                ("P", "A 日内振幅", "25%", t.heat),
                ("C", "Q 主动对冲", "15%", t.accent),
            )
        elif state == "neutral":
            comp_specs = (
                ("V", "V 放量", "30%", t.accent),
                ("F", "F 当日净申赎", "40%", t.muted),
                ("P", "P 广度背景", "20%", t.muted),
                ("C", "C 方向确认", "10%", t.muted),
            )
        else:
            comp_specs = (
                ("V", "V 放量", "30%", t.accent),
                ("F", "F 当日净申购", "40%", t.positive),
                ("P", "P 广度背景", "20%", t.positive),
                ("C", "C 逆势承接", "10%", t.accent),
            )
        for key, name, weight, color in comp_specs:
            val = float(comp.get(key, 0) or 0)
            self.comp_cards[key].set_data(
                name, val, weight,
                color if val > 0 else t.faint)
        self.lbl_weight_note.setText(
            "权重 " + " / ".join(w.rstrip("%") for _, _, w, _ in comp_specs)
            + " · 分项贡献可解释")
        labels: list[str] = []
        for code in flags:
            txt = _FLAG_LABELS.get(str(code))
            if txt and txt not in labels:
                labels.append(txt)
        self.lbl_cap.setText("提示：" + " / ".join(labels))
        self.lbl_cap.setVisible(bool(labels))

        # 指标卡
        total = sm.get("total_amount_yi")
        avg20 = sm.get("avg20_amount_yi")
        ratio = sm.get("volume_ratio")
        self.card_amount.set_data(
            _fmt_num(total, 1), "亿",
            f"20 日均 {_fmt_num(avg20, 0)} 亿" if avg20 is not None else "20 日均 —",
            bar_ratio=(min(1.0, (total or 0) / (avg20 * 2)) if avg20 else None),
            color=t.accent)
        self.card_ratio.set_data(
            f"{ratio:.2f}" if ratio is not None else "—", "×",
            "1.8× 以上为放量门槛",
            bar_ratio=(min(1.0, (ratio or 0) / 3.0) if ratio is not None else None),
            color=(t.heat if (ratio is not None and ratio >= 1.8) else t.accent))
        active = sm.get("active_net_buy_yi")
        self.card_active.set_data(
            _fmt_num(active, 1, signed=True), "亿",
            "外盘−内盘推算 · 不进主评分",
            bar_ratio=(min(1.0, abs(active) / 80.0) if active is not None else None),
            color=(t.positive if (active is not None and active > 0)
                   else (t.negative if (active is not None and active < 0) else t.muted)),
            tone=("pos" if (active is not None and active > 0)
                  else ("neg" if (active is not None and active < 0) else "muted")))
        wpct = sm.get("weighted_pct")
        self.card_pct.set_data(
            _fmt_pct(wpct, 2) if wpct is not None else "—", "",
            "按份额 × 收盘价加权",
            bar_ratio=(min(1.0, abs(wpct) / 5.0) if wpct is not None else None),
            color=(t.positive if (wpct is not None and wpct >= 0)
                   else (t.negative if wpct is not None else t.muted)),
            tone=("pos" if (wpct is not None and wpct >= 0)
                  else ("neg" if wpct is not None else "muted")))

        # 双榜
        self.rank_volume.set_rows(
            ov.get("rank_volume") or [],
            formatter=lambda v: f"{v:.2f}×", hot=1.8,
            empty_text="暂无放量数据（先刷新）")
        self.rank_flow.set_rows(
            ov.get("rank_flow") or [],
            formatter=lambda v: f"{v:+.2f}亿", diverging=True,
            empty_text="暂无份额净申购数据（先刷新）")

        items = ov.get("items") or []
        # 核心池速览前 6
        core = [it for it in items if it.get("group") == "core"
                and it.get("amount_yi") is not None]
        core.sort(key=lambda x: x.get("amount_yi") or 0, reverse=True)
        self.snapshot_model.set_items(core[:6])
        core_total = sum(1 for it in items if it.get("group") == "core")
        self.card_amount.lbl_hint.setText(f"核心 {core_total} 只")
        self.lbl_snap_meta.setText(f"按成交额前 6 · 共 {core_total} 只核心成分")
        self.snapshot_table._after_reset()

        # 明细
        self.detail_model.set_items(items)
        self._refresh_group_labels()
        self._update_detail_count()
        self._render_sources(ov)
        self._render_source_coverage()
        notes = ov.get("notes") or []
        self.lbl_notes.setText("　".join(str(n) for n in notes))
        self.lbl_notes.setVisible(bool(notes))
        self._update_history_button()

    def _refresh_group_labels(self) -> None:
        counts = self.detail_model.group_counts()
        labels = {"all": f"全部 {counts['all']}", "core": f"核心 {counts['core']}",
                  "extended": f"扩展 {counts['extended']}", "user": f"自选 {counts['user']}"}
        for key, btn in self._seg_buttons.items():
            btn.setText(labels[key])
            btn.setVisible(True)

    def _update_detail_count(self) -> None:
        shown = self.detail_model.data_row_count()
        total = len(self.detail_model.items())
        self.lbl_detail_count.setText(
            f"{shown} 只" if shown == total and self._detail_group == "all"
            and not self._detail_query else f"显示 {shown} / {total} 只")

    def _on_search_changed(self, text: str) -> None:
        self._detail_query = str(text or "")
        self.detail_model.set_filter(self._detail_group, self._detail_query)
        self._update_detail_count()

    def _on_group_filter(self, key: str) -> None:
        self._detail_group = key
        self.detail_model.set_filter(self._detail_group, self._detail_query)
        self._update_detail_count()

    def _render_source_coverage(self) -> None:
        c = self._coverage or {}
        daily_s = str(c.get("daily_start") or "—")
        daily_e = str(c.get("daily_end") or "—")
        share_s = str(c.get("share_start") or "—")
        share_e = str(c.get("share_end") or "—")
        avail_s = str(c.get("available_start") or "—")
        avail_e = str(c.get("available_end") or "—")
        avail_n = int(c.get("available_count") or 0)
        missing = int(c.get("missing_days") or 0)
        first = str(c.get("missing_first") or "")
        last = str(c.get("missing_last") or "")
        self.lbl_cov_summary.setText(
            f"日线 {daily_s} ~ {daily_e} · 份额 {share_s} ~ {share_e}")
        parts = [f"可回看 {avail_n} 个交易日（{avail_s} ~ {avail_e}）"]
        if missing:
            rng = f"（{first} ~ {last}）" if first and last else ""
            parts.append(f"待回补 {missing} 个交易日{rng}；可按区间批量回补并按块续传")
        else:
            parts.append("最早可回补日至今已覆盖；无需批量回补")
        self.lbl_cov_detail.setText("；".join(parts))

    def _render_sources(self, ov: dict) -> None:
        t = theme_tokens()
        # 清空旧卡片
        while self.source_grid.count():
            item = self.source_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._source_cards = []
        receipts = self._receipts or {}
        rows = []
        for key in _SOURCE_ORDER:
            r = receipts.get(key)
            if isinstance(r, dict):
                rows.append(r)
        for idx, r in enumerate(rows):
            card = QFrame()
            card.setObjectName("EtfSourceCard")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(13, 11, 13, 11)
            lay.setSpacing(5)
            top = QHBoxLayout()
            name = QLabel(str(r.get("name") or "—"))
            name.setObjectName("EtfCardTitle")
            top.addWidget(name)
            top.addStretch(1)
            status = str(r.get("status") or "")
            s_txt, s_tone = _STATUS_META.get(status, (status or "—", "muted"))
            s_color = getattr(t, s_tone) if s_tone in ("positive", "warning", "negative", "muted") else t.muted
            s_soft = {"positive": t.positive_soft, "warning": t.warning_soft,
                      "negative": t.negative_soft}.get(s_tone, t.surface_alt)
            s_border = {"positive": t.positive_border, "warning": t.warning_border,
                        "negative": t.negative_border}.get(s_tone, t.border)
            pill = QLabel(s_txt)
            pill.setStyleSheet(
                f"background:{qss_color(s_soft)}; border:1px solid {qss_color(s_border)};"
                f" color:{qss_color(s_color)}; border-radius:9px; padding:2px 7px;"
                " font-size:10.5px; font-weight:600;")
            top.addWidget(pill)
            lay.addLayout(top)
            detail = str(r.get("error") or r.get("note") or "")
            meta = QLabel(
                f"数据截至 <b>{r.get('data_date') or '—'}</b><br>"
                f"{r.get('rows', '—')}　·　{detail}")
            meta.setObjectName("EtfDesc")
            meta.setStyleSheet(f"color:{qss_color(t.muted)}; font-size:11px;")
            meta.setWordWrap(True)
            meta.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(meta)
            self.source_grid.addWidget(card, idx // 3, idx % 3)
            self._source_cards.append(card)
        if not rows:
            empty = QLabel("尚未刷新；点击右上角「刷新数据」抓取。")
            empty.setObjectName("EtfEmpty")
            self.source_grid.addWidget(empty, 0, 0)
            self._source_cards.append(empty)
        for col in range(3):
            self.source_grid.setColumnStretch(col, 1)

    # ---------------- 交互 ----------------
    def _jump_to_detail(self, symbol: str) -> None:
        self.tabs.setCurrentIndex(1)
        # 若当前筛选把该标的隐藏，先重置筛选再定位
        if self._detail_group != "all" or self._detail_query:
            self._detail_group = "all"
            self._detail_query = ""
            self.edit_search.blockSignals(True)
            self.edit_search.clear()
            self.edit_search.blockSignals(False)
            self._seg_buttons["all"].setChecked(True)
            self.detail_model.set_filter("all", "")
            self._update_detail_count()
        self.detail_table.select_symbol(symbol)

    def edit_pool(self) -> None:
        dlg = PoolEditDialog(self._pool or load_pool(), parent=self)
        if dlg.exec():
            self._pool = dlg.saved_entries()
            self.refresh_page()
            if self._as_of_date:
                self._set_tabs_meta("池已更新；历史回看已按当前池重算")
            else:
                self._set_tabs_meta("池已更新；新增标的如无缓存请点「刷新数据」")

    def open_history_dialog(self) -> None:
        if (self._backfill_worker is not None and self._backfill_worker.isRunning()):
            return
        dlg = HistoryDateDialog(
            self, self._history_dates, current=self._as_of_date,
            trading_dates=self._trading_dates,
            calendar_dates=self._calendar_dates)
        accepted = dlg.exec()
        if dlg.wants_batch():
            self.open_batch_backfill()
            return
        if accepted:
            new_date = dlg.selected_date()
            if dlg.needs_backfill() and new_date:
                self.start_backfill(new_date)
                return
            if new_date != self._as_of_date:
                self._as_of_date = new_date
                self.refresh_page()
            self._update_history_button()

    # ---------------- 批量回补历史（区间） ----------------
    def open_batch_backfill(self) -> None:
        if self._range_worker is not None and self._range_worker.isRunning():
            return
        try:
            cov = history_coverage(pool=self._pool or load_pool())
        except Exception:  # noqa: BLE001
            cov = dict(self._coverage or {})
        dlg = BackfillDialog(cov, parent=self)
        dlg.start_requested.connect(
            lambda a, b, inc: self.start_range_backfill(a, b, inc, dialog=dlg))
        dlg.stop_requested.connect(lambda: self.cancel_range_backfill(False))
        self._batch_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._batch_dialog = None

    def start_range_backfill(self, start_date: str, end_date: str,
                             include_nav: bool = True,
                             dialog: BackfillDialog | None = None) -> None:
        if self._range_worker is not None and self._range_worker.isRunning():
            if dialog is not None:
                dialog.set_failed("已有批量回补在运行")
            return
        if ((self._worker is not None and self._worker.isRunning())
                or (self._backfill_worker is not None
                    and self._backfill_worker.isRunning())):
            if dialog is not None:
                dialog.set_failed("当前有刷新/历史回补任务在运行，请稍后再试")
            return
        self._range_dialog = dialog
        self._set_range_busy(True)
        self._set_tabs_meta(f"正在批量回补历史 {start_date} ~ {end_date}…")
        self._range_worker = EtfFlowRangeBackfillWorker(
            pool=self._pool or load_pool(),
            start_date=start_date,
            end_date=end_date,
            include_nav=bool(include_nav),
            parent=self,
        )
        self._range_worker.progress.connect(self._on_range_progress)
        self._range_worker.finished.connect(self._on_range_finished)
        self._range_worker.failed.connect(self._on_range_failed)
        self._range_worker.start()

    def _on_range_progress(self, done: int, total: int, msg: str) -> None:
        dlg = self._range_dialog
        if dlg is not None:
            try:
                dlg.set_progress(done, total, msg)
            except Exception:  # noqa: BLE001
                pass
        self._set_tabs_meta(f"批量回补 {done}/{total} · {msg}")

    def _on_range_finished(self, res: dict) -> None:
        self._range_worker = None
        dlg = self._range_dialog
        self._range_dialog = None
        self._set_range_busy(False)
        self.refresh_page()
        after = (res or {}).get("coverage_after") or {}
        self._set_tabs_meta(
            f"批量回补完成：{res.get('start_date', '')}~{res.get('end_date', '')} · "
            f"可回看 {after.get('available_count', 0)} 日")
        if dlg is not None:
            try:
                dlg.set_finished(res)
            except Exception:  # noqa: BLE001
                pass

    def _on_range_failed(self, reason: str) -> None:
        self._range_worker = None
        dlg = self._range_dialog
        self._range_dialog = None
        self._set_range_busy(False)
        self.refresh_page()
        self._set_tabs_meta(f"批量回补未完成：{reason}")
        if dlg is not None:
            try:
                dlg.set_failed(reason)
            except Exception:  # noqa: BLE001
                pass

    def _set_range_busy(self, busy: bool) -> None:
        self._set_history_busy(bool(busy))
        btn = getattr(self, "btn_cov_backfill", None)
        if btn is not None:
            btn.setEnabled(not busy)

    def cancel_range_backfill(self, wait: bool = False) -> None:
        w = self._range_worker
        if w is not None and w.isRunning():
            w.cancel()
            if wait:
                w.wait(3000)
                self._range_worker = None

    # ---------------- 历史回补（C） ----------------
    def _set_history_busy(self, busy: bool) -> None:
        for btn in (self.btn_history, self.btn_pool, self.btn_refresh):
            btn.setEnabled(not busy)

    def start_backfill(self, target_date: str) -> None:
        if not target_date:
            return
        if (self._worker is not None and self._worker.isRunning()):
            return
        if (self._backfill_worker is not None and self._backfill_worker.isRunning()):
            return
        if (self._range_worker is not None and self._range_worker.isRunning()):
            return
        self._pending_backfill_date = str(target_date)
        self._backfill_prev_date = self._as_of_date
        self._set_history_busy(True)
        self.btn_history.setText("回补中…")
        self._set_tabs_meta(f"正在回补历史 {target_date}…")
        self._backfill_worker = EtfFlowBackfillWorker(
            pool=self._pool or load_pool(),
            target_date=target_date,
            lookback=45,
            parent=self,
        )
        self._backfill_worker.progress.connect(self._on_backfill_progress)
        self._backfill_worker.finished.connect(self._on_backfill_finished)
        self._backfill_worker.failed.connect(self._on_backfill_failed)
        self._backfill_worker.start()

    def _on_backfill_progress(self, done: int, total: int, msg: str) -> None:
        self._set_tabs_meta(f"回补历史 {done}/{total} · {msg}")

    def _on_backfill_finished(self, res: dict) -> None:
        self._backfill_worker = None
        target = self._pending_backfill_date
        prev = self._backfill_prev_date
        self._pending_backfill_date = ""
        self._backfill_prev_date = None
        self._set_history_busy(False)
        if res.get("ok") and target:
            self._as_of_date = target
            self.refresh_page()
            self._set_tabs_meta(
                f"已回补历史：{res.get('start_date', '')}~{res.get('end_date', '')} · "
                f"份额 {res.get('share_ok', 0)}/{res.get('codes', 0)} 只")
        else:
            self._as_of_date = prev
            self.refresh_page()
            self._set_tabs_meta("历史回补未取得份额数据，请查看来源或稍后重试")
        self._update_history_button()

    def _on_backfill_failed(self, reason: str) -> None:
        self._backfill_worker = None
        self._pending_backfill_date = ""
        self._backfill_prev_date = None
        self._set_history_busy(False)
        self._update_history_button()
        self._set_tabs_meta(f"历史回补失败：{reason}")

    def _set_tabs_meta(self, text: str) -> None:
        t = theme_tokens()
        self.lbl_tabs_meta.setText(text)
        self.lbl_tabs_meta.setStyleSheet(f"color:{qss_color(t.faint)}; padding-right:6px;")

    def start_refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        if self._backfill_worker is not None and self._backfill_worker.isRunning():
            return
        if self._range_worker is not None and self._range_worker.isRunning():
            return
        # 用户决定：刷新直接退出历史回看并拉最新
        if self._as_of_date is not None:
            self._as_of_date = None
            self.refresh_page()
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("刷新中…")
        self._set_tabs_meta("正在刷新数据…")
        self._worker = EtfFlowRefreshWorker(
            pool=self._pool or load_pool(),
            lookback=self.state.lookback_days,
            parent=self,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        self._set_tabs_meta(f"刷新中 {done}/{total} · {msg}")

    def _on_finished(self, res: dict) -> None:
        self._worker = None
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("刷新数据")
        self.refresh_page()
        self._set_tabs_meta(
            f"已刷新：份额 {res.get('share_ok', 0)}/{res.get('codes', 0)} 只 · "
            f"净值 {res.get('nav_ok', 0)} 只 · 行情 {res.get('quotes', 0)} 只")

    def _on_failed(self, reason: str) -> None:
        self._worker = None
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("刷新数据")
        self._set_tabs_meta(f"刷新失败：{reason}")

    def cancel_refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(3000)

    def cancel_backfill(self) -> None:
        if self._backfill_worker is not None and self._backfill_worker.isRunning():
            self._backfill_worker.cancel()
            self._backfill_worker.wait(3000)
            self._backfill_worker = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self.cancel_refresh()
        self.cancel_backfill()
        self.cancel_range_backfill(True)
        super().closeEvent(event)

    def shutdown(self) -> None:
        self.cancel_refresh()
        self.cancel_backfill()
        self.cancel_range_backfill(True)
