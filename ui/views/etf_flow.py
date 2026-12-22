"""国家队跟踪（宽基 ETF 份额专题）· 页面（★2.30 / 按 design/2.30-etf-flow-ui 重设计）。

- 顶部只保留「国家队跟踪」+ 推测 pill + 状态 chips + 操作按钮（不再出现交易系统大标题）；
- 页签：概览 / 成分明细 / 数据来源；
- 概览：信号仪表（外置标题、环内仅分数）→ 四指标卡 → 满宽双榜 → 核心池速览前 6；
- 明细：QTableView + model + delegate（分组/折叠/搜索/分组筛选/内联微条）；
- 所有颜色来自 `ui.theme.theme_tokens()`，浅/深 token 均可读（全局深色 S2-3 后置）。
"""
from __future__ import annotations

from datetime import datetime
import logging
import os
import time

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QFrame,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMenu, QPushButton, QScrollArea,
                             QSizePolicy, QTableWidget, QTabWidget,
                             QVBoxLayout, QWidget)

from config import settings
from core.etf_flow_metrics import DEFAULT_RULE_VERSION, build_trend_groups
from core.etf_flow_state import EtfFlowFilterState
from core.index_valuation import BAND_LABELS
from core.index_valuation_detail import band_stats, percentile_rank
from core.preferences import preferences
from data.etf_flow_cost_service import (reset_round_boundaries,
                                       save_round_boundary_override,
                                       save_round_partition)
from data.etf_flow_service import history_coverage, load_pool_overview_and_meta
from data.etf_flow_store import load_pool, load_trend_groups
from data.market_db import get_lake
from data.rescue_monitor_service import BENCHMARK_NAME, invalidate_rescue_cache
from ui.dialogs.etf_flow_backfill import BackfillDialog
from ui.dialogs.etf_flow_history import HistoryDateDialog
from ui.dialogs.etf_flow_pool import PoolEditDialog
from ui.dialogs.etf_flow_round_editor import RoundBoundaryDialog
from ui.dialogs.etf_flow_trend_groups import TrendGroupEditDialog
from ui.theme import theme_tokens
from ui.widgets.etf_cost_parts import (CostDailyChart, CostGroupTable,
                                       CostKpiCard, DualCostCard,
                                       ExitDistributionBar, FactorConfCard,
                                       ReflowKpiCard, RoundTimelineWidget)
from ui.widgets.etf_flow_m2 import (M2SummaryCard, TrendLegendItem,
                                   TrendLineChart)
from ui.widgets.etf_flow_parts import (CompCard, DualTrackCard, MetricCard,
                                       MiniBar, RankList, SignalGauge,
                                       build_etf_flow_qss, make_chip,
                                       qss_color, tone_color)
from ui.widgets.etf_flow_specs import visible_views
from ui.widgets.etf_flow_table import (DETAIL_COLUMNS, SNAPSHOT_COLUMNS,
                                      EtfFlowTableModel, EtfFlowTableView)
from ui.widgets.etf_rescue_parts import (RescueChart, RescueEpisodeTable,
                                         RescueHeroCard, RescueNotesPanel)
from ui.widgets.index_detail_parts import LegendStrip
from ui.widgets.index_val_parts import band_color
from ui.workers import (CostPageLoadWorker, EtfFlowBackfillWorker,
                        EtfFlowRangeBackfillWorker, EtfFlowRefreshWorker,
                        RescuePageLoadWorker, RescueRefreshWorker)

__all__ = ["EtfFlowView", "UI_PREFS_KEY"]

logger = logging.getLogger(__name__)

UI_PREFS_KEY = "etf_flow_ui"
_SOURCE_ORDER = ("pool", "sse_share", "szse_share", "eastmoney_nav",
                 "sina_daily", "tencent_quote", "eastmoney_fflow")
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
    "share_pending": "份额待披露 · 交易所 T+1",
    "share_partial": "份额未齐 · 暂不评分",
    "share_missing": "份额数据不足",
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


def _ratio_pct(v, digits: int = 2, signed: bool = True) -> str:
    if v is None:
        return "—"
    try:
        x = float(v) * 100.0
    except (TypeError, ValueError):
        return "—"
    if signed:
        sign = "+" if x > 0 else ("−" if x < 0 else "")
        return f"{sign}{abs(x):.{digits}f}%"
    return f"{x:.{digits}f}%"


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
        self._structure: dict = {}
        self._trend: dict = {}
        self._trend_groups: list[dict] = load_trend_groups()
        self._trend_range: int = 120
        self._trend_hidden: set[str] = set()
        self._trend_view: dict = {}
        self._tab_index: dict[str, int] = {}
        self._as_of_date: str | None = None
        self._latest_view_date: str = ""
        self._latest_share_date: str = ""
        self._view_dates: list[str] = []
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
        self._cost_data: dict = {}
        self._cost_loaded = False
        self._cost_selected_round: int | None = None
        self._cost_expanded: set[str] = set()
        self._cost_benchmark_on = True
        self._rescue_data: dict = {}
        self._rescue_loaded = False
        self._rescue_benchmark_on = True
        self._rescue_episodes_on = True
        self._rescue_range = "5y"
        self._rescue_worker: RescueRefreshWorker | None = None
        # ★2.59 阶段 B：成本/救市首屏与切轮在后台线程计算，不阻塞 GUI
        self._cost_worker: CostPageLoadWorker | None = None
        self._cost_loading = False
        self._cost_req_token = 0
        self._cost_active_token = 0
        self._cost_pending: tuple | None = None
        self._rescue_load_worker: RescuePageLoadWorker | None = None
        self._rescue_loading = False
        self._rescue_req_token = 0
        self._rescue_active_token = 0
        self._rescue_pending = False
        self._rescue_auto_date = ""
        self._last_refresh_sig = None
        self._base_meta = f"规则 {DEFAULT_RULE_VERSION} · 0–100 · 七态 · 推测标签"
        self._skip_next_tab_refresh = True   # ★构造期已加载一次，页签首次选中不再重复全量算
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
        self.lbl_page_sub = sub
        self._page_sub_default = sub.text()
        hv.addWidget(sub)
        head.addLayout(hv, 1)

        right = QVBoxLayout()
        right.setSpacing(7)
        status = QHBoxLayout()
        status.setSpacing(6)
        status.addStretch(1)
        self.chip_date = make_chip("数据日期 —", "blue")
        self.chip_share = make_chip("份额 —", "normal")
        self.chip_cov = make_chip("核心覆盖 —")
        self.chip_src = make_chip("来源更新 —")
        for c in (self.chip_date, self.chip_share, self.chip_cov, self.chip_src):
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
            "rescue": self._build_rescue_tab,
            "trend": self._build_trend_tab,
            "cost": self._build_cost_tab,
            "structure": self._build_structure_tab,
            "detail": self._build_detail_tab,
            "source": self._build_source_tab,
        }
        for spec in visible_views():
            fn = builders.get(spec.builder)
            if fn is not None:
                self._tab_index[spec.builder] = self.tabs.count()
                self.tabs.addTab(fn(), spec.title)
        self.lbl_tabs_meta = QLabel(self._base_meta)
        self.lbl_tabs_meta.setObjectName("EtfCardMeta")
        self.lbl_tabs_meta.setStyleSheet(f"color:{qss_color(t.faint)}; padding-right:6px;")
        self.tabs.setCornerWidget(self.lbl_tabs_meta, Qt.Corner.TopRightCorner)
        self.tabs.currentChanged.connect(self._on_tab_changed)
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

        # 指标卡：统一数据日四指标（明线口径；份额/行情同一日）
        card_head = QHBoxLayout()
        card_head.setSpacing(8)
        self.lbl_cards_title = QLabel("核心指标 · 统一数据日")
        self.lbl_cards_title.setObjectName("EtfCardTitle")
        card_head.addWidget(self.lbl_cards_title)
        self.lbl_cards_meta = QLabel("")
        self.lbl_cards_meta.setObjectName("EtfCardMeta")
        card_head.addWidget(self.lbl_cards_meta)
        self.btn_share_confirmed = QPushButton("")
        self.btn_share_confirmed.setObjectName("EtfLinkBtn")
        self.btn_share_confirmed.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_share_confirmed.setToolTip("跳转到最近一个份额已确认的数据日（届时所有面板同样按该日对齐）")
        self.btn_share_confirmed.clicked.connect(self._goto_last_share_confirmed)
        self.btn_share_confirmed.setVisible(False)
        card_head.addWidget(self.btn_share_confirmed)
        card_head.addStretch(1)
        lay.addLayout(card_head)
        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        self.card_amount = MetricCard("合计成交额", "数据日 —")
        self.card_ratio = MetricCard("放量倍数", "数据日 — · 阈值 1.8×")
        self.card_active = MetricCard("主动净买入", "数据日 — · 外盘−内盘")
        self.card_pct = MetricCard("池内加权涨跌", "数据日 — · 规模加权")
        for c in (self.card_amount, self.card_ratio, self.card_active, self.card_pct):
            mrow.addWidget(c, 1)
        lay.addLayout(mrow)

        # 明暗对照：明线（二级盘面·行情日）vs 暗线（一级申赎·份额日）+ 判读
        self.dual_track = DualTrackCard()
        self.dual_track.setToolTip("同一数据日：左明线=二级市场盘面，右暗线=一级市场申赎；份额未披露/缺失显示待披露或 —")
        lay.addWidget(self.dual_track)

        # 三榜（互不混口径）：放量 / 资金申购（暗线，始终份额净申购）/ 明线资金（主动净买入或东财代理）
        rrow = QHBoxLayout()
        rrow.setSpacing(10)
        self.rank_volume = RankList("放量排行榜", "成交额 / 前 20 日均额",
                                    legend="≥1.8× 热区")
        self.rank_volume.row_clicked.connect(self._jump_to_detail)
        self.rank_flow = RankList("资金申购排行榜", "份额净申购（亿元）· 正值 = 净申购 · 暗线")
        self.rank_flow.row_clicked.connect(self._jump_to_detail)
        self.rank_market = RankList("明线资金排行榜", "主动净买入（亿元）· 外盘−内盘")
        self.rank_market.row_clicked.connect(self._jump_to_detail)
        rrow.addWidget(self.rank_volume, 1)
        rrow.addWidget(self.rank_flow, 1)
        rrow.addWidget(self.rank_market, 1)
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
        btn_all.clicked.connect(lambda: self._goto_tab("detail"))
        shead.addWidget(btn_all)
        sl.addLayout(shead)
        self.snapshot_model = EtfFlowTableModel(SNAPSHOT_COLUMNS, grouped=False)
        self.snapshot_table = EtfFlowTableView(self.snapshot_model, compact=True)
        sl.addWidget(self.snapshot_table)
        sfoot = QLabel("所有面板统一按同一数据日显示；份额未披露/未齐显示「待披露/未齐」，不借用前一交易日。"
                       "暗线：份额净申购 = Δ份额 × 净值（交易所 T+1）；"
                       "明线：主动净买入 =（外盘−内盘）× 100份 × 现价（最新快照或本地按日归档）；"
                       "历史日无外盘−内盘时，明线资金采用东财主力净流入（超大单+大单，订单拆分代理）并明确标注，"
                       "非外盘−内盘，不进主评分。三榜口径固定互不混用：放量榜（量价）、"
                       "资金申购排行榜（份额净申购，暗线）、明线资金排行榜（主动净买入，或用代理并标注）。")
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
                                 "存在 T+1 发布时滞；所有面板与四个指标均按同一数据日对齐。"
                                 "主动净买入/明线快照每次刷新按日归档本地（此后历史回看可用真实外盘−内盘）；"
                                 "更早历史日用手上东财主力资金净流入作代理并标注，代理与真实口径不混用。"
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
        lfoot = QLabel("缺失字段显示 —，不补 0；所有列按同一数据日对齐。")
        lfoot.setObjectName("EtfNote")
        self.lbl_detail_foot = lfoot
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
            "<b>统一数据日</b>：概览/指标卡/三榜/快照/明细全部按同一个数据日 D 显示；"
            "份额未披露（交易所通常 T+1）时显示「待披露」，不借用前一交易日的份额或评分。"
            "<b>三榜口径固定</b>：放量榜 = 成交额/前20日均额（量价）；"
            "资金申购排行榜 = 份额净申购（暗线，不随日期改成主动净买入）；"
            "明线资金排行榜 = 主动净买入（外盘−内盘；历史日无源时明确标「代理」）。",
            "<b>暗线 · 份额净申购（主口径）</b>：(期末份额 − 期初份额) × 净值；"
            "净值缺失时退回收盘价并在明细中标注；反映一级市场申赎（份额变化）。",
            "<b>明线 · 主动净买入（二级盘面）</b>：(外盘 − 内盘) × 100份 × 现价；"
            "最新交易日来自腾讯行情快照，每次刷新按日归档到本地，之后历史回看可用真实外盘−内盘；"
            "不进入主评分。",
            "<b>历史明线代理</b>：外盘−内盘无公开历史接口（同花顺资金流/高频接口仅端内不开放，"
            "腾讯仅当日、东财/新浪资金流为订单拆分口径）；因此东财历史资金流（主力=超大单+大单，"
            "近约 120 交易日）作为明线代理落本地，界面明确标注「代理·非外盘−内盘」；"
            "更早日期无代理时仅展示成交额/放量/涨跌/振幅等量价，不猜、不补 0。",
            "<b>份额异动</b>：未放量且盘面无主动买入确认时，更可能来自一级申购/套利，"
            "不等于二级市场扫货；评分衡量“疑似国家队 / 宽基异动”，不是官方持仓。",
        ]
        self.lbl_source_callout = QLabel("<br>".join(f"• {x}" for x in lines))
        self.lbl_source_callout.setObjectName("EtfDesc")
        self.lbl_source_callout.setWordWrap(True)
        self.lbl_source_callout.setTextFormat(Qt.TextFormat.RichText)
        cl.addWidget(self.lbl_source_callout)
        lay.addWidget(callout)
        lay.addStretch(1)
        return w

    # ---------------- M2：资金走势 / 资金结构 ----------------
    def _build_structure_tab(self) -> QWidget:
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

        row = QHBoxLayout()
        row.setSpacing(12)
        self.struct_card_amt = M2SummaryCard("20 日合计成交额")
        self.struct_card_net = M2SummaryCard("20 日净申购（主口径）")
        self.struct_card_ratio = M2SummaryCard("占成交额")
        self.struct_card_att = M2SummaryCard("资金态度")
        for card in (self.struct_card_amt, self.struct_card_net,
                     self.struct_card_ratio, self.struct_card_att):
            row.addWidget(card, 1)
        lay.addLayout(row)

        card = QFrame()
        card.setObjectName("EtfCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("近 20 日资金全景")
        title.setObjectName("EtfCardTitle")
        head.addWidget(title)
        self.lbl_struct_meta = QLabel("最近 20 个交易日累计 · 20 只核心宽基")
        self.lbl_struct_meta.setObjectName("EtfCardMeta")
        head.addWidget(self.lbl_struct_meta)
        head.addStretch(1)
        head.addWidget(make_chip("最新在上", "normal"))
        cl.addLayout(head)

        t = theme_tokens()
        legend = QHBoxLayout()
        legend.setSpacing(14)
        for text, color in (
            ("● 净申购（绿）", t.positive),
            ("● 净赎回（红）", t.negative),
            ("■ 条形 = 成交额相对大小", t.accent_border),
            ("▣ 占比 ≥ 20% 高亮", t.accent_soft),
        ):
            lbl = QLabel(text)
            lbl.setObjectName("EtfNote")
            if text.startswith(("●", "■", "▣")):
                lbl.setStyleSheet(f"color:{qss_color(color)}; font-weight:600;")
            legend.addWidget(lbl)
        legend.addStretch(1)
        cl.addLayout(legend)

        self.struct_table = QTableWidget(0, 4)
        self.struct_table.setObjectName("EtfM2Table")
        self.struct_table.setHorizontalHeaderLabels(
            ["日期", "合计成交额", "净申购", "占比"])
        self.struct_table.verticalHeader().setVisible(False)
        self.struct_table.setShowGrid(False)
        self.struct_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.struct_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.struct_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.struct_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.struct_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.struct_table.setSizePolicy(QSizePolicy.Policy.Expanding,
                                        QSizePolicy.Policy.Fixed)
        hh = self.struct_table.horizontalHeader()
        hh.setFixedHeight(34)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.struct_table.setColumnWidth(0, 164)
        self.struct_table.setColumnWidth(2, 280)
        self.struct_table.setColumnWidth(3, 122)
        for col, align in (
            (0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            (1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            (2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            (3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
        ):
            item = self.struct_table.horizontalHeaderItem(col)
            if item is not None:
                item.setTextAlignment(int(align))
        cl.addWidget(self.struct_table)
        self.lbl_struct_empty = QLabel("暂无足够的份额历史数据，无法生成 20 日资金全景")
        self.lbl_struct_empty.setObjectName("EtfEmpty")
        self.lbl_struct_empty.setVisible(False)
        cl.addWidget(self.lbl_struct_empty)
        self.lbl_struct_note = QLabel(
            "口径：成交额取日 K 汇总；资金取份额净申购 =（期末份额−期初份额）×净值"
            "（缺净值用收盘价并标注 close_fallback）。主动净买入 =（外盘−内盘）×100 份 × 现价，"
            "仅最新交易日可得，不进入 20 日历史表。颜色约定：绿=净申购、红=净赎回。")
        self.lbl_struct_note.setObjectName("EtfNote")
        self.lbl_struct_note.setWordWrap(True)
        cl.addWidget(self.lbl_struct_note)
        lay.addWidget(card)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _build_trend_tab(self) -> QWidget:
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

        row = QHBoxLayout()
        row.setSpacing(12)
        self.trend_card_net = M2SummaryCard("区间累计净申购")
        self.trend_card_amt = M2SummaryCard("区间合计成交额")
        self.trend_card_share = M2SummaryCard("核心池份额变化")
        for card in (self.trend_card_net, self.trend_card_amt, self.trend_card_share):
            row.addWidget(card, 1)
        lay.addLayout(row)

        card = QFrame()
        card.setObjectName("EtfCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("多组归一化份额走势")
        title.setObjectName("EtfCardTitle")
        title_box.addWidget(title)
        sub = QLabel("基期=100 · 分组构成可编辑 · 图例点选隐藏 · 悬停看读数")
        sub.setObjectName("EtfCardMeta")
        title_box.addWidget(sub)
        head.addLayout(title_box)
        head.addStretch(1)
        self.chip_trend_range = make_chip("—", "normal")
        self.chip_trend_base = make_chip("基期 —", "normal")
        head.addWidget(self.chip_trend_range)
        head.addWidget(self.chip_trend_base)
        cl.addLayout(head)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        seg_wrap = QFrame()
        seg_wrap.setObjectName("EtfSegWrap")
        seg_lay = QHBoxLayout(seg_wrap)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)
        self._trend_range_group = QButtonGroup(self)
        self._trend_range_group.setExclusive(True)
        self._trend_range_buttons: dict[str, QPushButton] = {}
        for key, label in (("60", "近 60 日"), ("120", "近 120 日"), ("all", "全部")):
            btn = QPushButton(label)
            btn.setObjectName("EtfSegBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._trend_range_group.addButton(btn)
            self._trend_range_buttons[key] = btn
            seg_lay.addWidget(btn)
            btn.clicked.connect(lambda _checked=False, k=key: self._on_trend_range(k))
        self._trend_range_buttons["120"].setChecked(True)
        controls.addWidget(seg_wrap)
        self.btn_trend_groups = QPushButton("编辑分组…")
        self.btn_trend_groups.setObjectName("EtfGhostBtn")
        self.btn_trend_groups.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_trend_groups.setToolTip("编辑资金走势分组构成（可增删分组、改名、切换成分）")
        self.btn_trend_groups.clicked.connect(self._edit_trend_groups)
        controls.addWidget(self.btn_trend_groups)
        controls.addStretch(1)
        cl.addLayout(controls)

        gsum = QHBoxLayout()
        gsum.setSpacing(8)
        self.lbl_trend_groups = QLabel("—")
        self.lbl_trend_groups.setObjectName("EtfCardMeta")
        self.lbl_trend_groups.setWordWrap(True)
        gsum.addWidget(self.lbl_trend_groups, 1)
        gsum.addWidget(make_chip("分组可增删改 / 成分可选", "normal"))
        cl.addLayout(gsum)

        self.trend_legend_wrap = QWidget()
        self.trend_legend_lay = QHBoxLayout(self.trend_legend_wrap)
        self.trend_legend_lay.setContentsMargins(0, 2, 0, 2)
        self.trend_legend_lay.setSpacing(14)
        cl.addWidget(self.trend_legend_wrap)

        self.lbl_trend_readout = QLabel("移动鼠标查看各曲线读数")
        self.lbl_trend_readout.setObjectName("EtfM2Readout")
        self.lbl_trend_readout.setWordWrap(True)
        cl.addWidget(self.lbl_trend_readout)

        self.trend_chart = TrendLineChart()
        self.trend_chart.hovered.connect(self._on_trend_hover)
        cl.addWidget(self.trend_chart)

        note = QLabel(
            "口径：份额取交易所份额合计；基期 = 所选区间首日，切换区间后基期随之变化并在上方 chips 常驻显示。"
            "分组构成、分组名称可编辑并支持新建/删除分组；保存到 etf_flow_trend_groups.json，"
            "图表按配置重算（预留后续变更缺口）。")
        note.setObjectName("EtfNote")
        note.setWordWrap(True)
        cl.addWidget(note)
        lay.addWidget(card)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _build_cost_tab(self) -> QWidget:
        t = theme_tokens()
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

        self.lbl_cost_loading = QLabel("正在后台计算成本跟踪数据…")
        self.lbl_cost_loading.setObjectName("EtfNote")
        self.lbl_cost_loading.setWordWrap(True)
        self.lbl_cost_loading.setVisible(False)
        lay.addWidget(self.lbl_cost_loading)

        # ---- 轮次条 ----
        round_card = QFrame()
        round_card.setObjectName("EtfCostRoundCard")
        rl = QVBoxLayout(round_card)
        rl.setContentsMargins(14, 11, 14, 11)
        rl.setSpacing(6)
        rtop = QHBoxLayout()
        rtop.setSpacing(8)
        kicker = QLabel("轮次")
        kicker.setObjectName("EtfCostRoundKicker")
        rtop.addWidget(kicker)
        self.btn_cost_prev = QPushButton("‹")
        self.btn_cost_prev.setObjectName("EtfCostArrowBtn")
        self.btn_cost_prev.setFixedSize(30, 30)
        self.btn_cost_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cost_prev.setToolTip("上一轮")
        self.btn_cost_prev.clicked.connect(self._cost_prev_round)
        rtop.addWidget(self.btn_cost_prev)
        self.btn_cost_round = QPushButton("第 — 轮")
        self.btn_cost_round.setObjectName("EtfCostRoundBtn")
        self.btn_cost_round.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cost_round.setToolTip("选择轮次（全池统一波次）")
        self.btn_cost_round.clicked.connect(self._open_cost_round_menu)
        rtop.addWidget(self.btn_cost_round)
        self.lbl_cost_round_status = QLabel("进行中")
        self.lbl_cost_round_status.setObjectName("EtfCostRoundStatus")
        rtop.addWidget(self.lbl_cost_round_status)
        self.lbl_cost_round_date = QLabel("—")
        self.lbl_cost_round_date.setObjectName("EtfCostRoundDate")
        rtop.addWidget(self.lbl_cost_round_date)
        self.btn_cost_next = QPushButton("›")
        self.btn_cost_next.setObjectName("EtfCostArrowBtn")
        self.btn_cost_next.setFixedSize(30, 30)
        self.btn_cost_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cost_next.setToolTip("下一轮")
        self.btn_cost_next.clicked.connect(self._cost_next_round)
        rtop.addWidget(self.btn_cost_next)
        rtop.addSpacing(4)
        self.chip_cost_segment = make_chip("自动分段 v1 · 边界置信度 —", "blue")
        rtop.addWidget(self.chip_cost_segment)
        rtop.addStretch(1)
        self.btn_cost_adjust = QPushButton("调整轮次")
        self.btn_cost_adjust.setObjectName("EtfGhostBtn")
        self.btn_cost_adjust.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cost_adjust.setToolTip("调整轮次边界（只改轮次，不改池/成员/原始数据）")
        self.btn_cost_adjust.clicked.connect(self._open_cost_round_dialog)
        rtop.addWidget(self.btn_cost_adjust)
        rl.addLayout(rtop)
        tl_scroll = QScrollArea()
        tl_scroll.setObjectName("EtfScroll")
        tl_scroll.setWidgetResizable(False)
        tl_scroll.setFrameShape(QFrame.Shape.NoFrame)
        tl_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        tl_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tl_scroll.setFixedHeight(52)
        self.cost_round_timeline = RoundTimelineWidget()
        self.cost_round_timeline.roundClicked.connect(self._on_cost_round_selected)
        tl_scroll.setWidget(self.cost_round_timeline)
        rl.addWidget(tl_scroll)
        lay.addWidget(round_card)

        # ---- 日线窗口（点击轮次自动聚焦；滚轮缩放/拖动平移/双击聚焦）----
        chart_card = QFrame()
        chart_card.setObjectName("EtfCard")
        ccl = QVBoxLayout(chart_card)
        ccl.setContentsMargins(14, 10, 14, 10)
        ccl.setSpacing(5)
        ccl.setSpacing(7)
        ch_top = QHBoxLayout()
        ch_top.setSpacing(10)
        self.lbl_cost_chart_snap = QLabel("")
        self.lbl_cost_chart_snap.setObjectName("EtfCostSnap")
        self.lbl_cost_chart_snap.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_cost_chart_snap.setWordWrap(True)
        ch_top.addWidget(self.lbl_cost_chart_snap, 1)
        self.btn_cost_benchmark = QCheckBox("叠加中证全指")
        self.btn_cost_benchmark.setObjectName("EtfCostToggle")
        self.btn_cost_benchmark.setChecked(True)
        self.btn_cost_benchmark.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cost_benchmark.setToolTip("在日线图叠加中证全指收盘点位（右轴），可随时取消勾选")
        self.btn_cost_benchmark.toggled.connect(self._toggle_cost_benchmark)
        ch_top.addWidget(self.btn_cost_benchmark, 0, Qt.AlignmentFlag.AlignVCenter)
        ccl.addLayout(ch_top)
        self.cost_legend = LegendStrip()
        ccl.addWidget(self.cost_legend)
        self.cost_daily_chart = CostDailyChart()
        ccl.addWidget(self.cost_daily_chart)
        self.lbl_cost_chart_note = QLabel("")
        self.lbl_cost_chart_note.setObjectName("EtfNote")
        self.lbl_cost_chart_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_cost_chart_note.setWordWrap(True)
        ccl.addWidget(self.lbl_cost_chart_note)
        lay.addWidget(chart_card)

        # ---- 第一排 KPI ----
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.cost_kpi_inflow = CostKpiCard("本轮累计净流入", "份额净申购 · 亿元")
        self.cost_kpi_value = CostKpiCard("当前价值", "按最新 NAV/点位估算")
        self.cost_kpi_pnl = CostKpiCard("测算浮盈亏", "当前价值 − 累计净流入")
        self.cost_kpi_dev = CostKpiCard("成本偏离", "浮盈亏 ÷ 累计净流入")
        for w in (self.cost_kpi_inflow, self.cost_kpi_value,
                  self.cost_kpi_pnl, self.cost_kpi_dev):
            row1.addWidget(w, 1)
        lay.addLayout(row1)

        # ---- 第二排 KPI ----
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.cost_dual_card = DualCostCard()
        self.cost_conf_card = FactorConfCard()
        self.cost_prior_card = CostKpiCard("上一轮净流出", "上一轮出货阶段")
        self.cost_reflow_card = ReflowKpiCard()
        for w in (self.cost_dual_card, self.cost_conf_card,
                  self.cost_prior_card, self.cost_reflow_card):
            row2.addWidget(w, 1)
        lay.addLayout(row2)

        # ---- 历史出金行为 + 本轮观察 ----
        beh_row = QHBoxLayout()
        beh_row.setSpacing(10)
        left_card = QFrame()
        left_card.setObjectName("EtfCard")
        lcl = QVBoxLayout(left_card)
        lcl.setContentsMargins(15, 12, 15, 11)
        lcl.setSpacing(6)
        lhead = QHBoxLayout()
        lv = QVBoxLayout()
        lv.setSpacing(1)
        lt = QLabel("历史出金获利区间")
        lt.setObjectName("EtfCostBehaviorTitle")
        lv.addWidget(lt)
        ls = QLabel("已完成轮次 · 出货阶段赎回价 vs 建仓阶段申购价")
        ls.setObjectName("EtfCostBehaviorSub")
        lv.addWidget(ls)
        lhead.addLayout(lv, 1)
        lcl.addLayout(lhead)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(16)
        self._exit_stat_labels: dict[str, QLabel] = {}
        for key, lab in (("median", "等权中位"), ("range", "P25 ~ P75"),
                         ("weighted", "金额加权"), ("sample", "样本轮数")):
            box = QVBoxLayout()
            box.setSpacing(0)
            lb_l = QLabel(lab)
            lb_l.setObjectName("EtfCostStatLabel")
            box.addWidget(lb_l)
            lb_v = QLabel("—")
            lb_v.setObjectName("EtfCostStatVal")
            box.addWidget(lb_v)
            stats_row.addLayout(box)
            self._exit_stat_labels[key] = lb_v
        stats_row.addStretch(1)
        lcl.addLayout(stats_row)
        self.cost_exit_bar = ExitDistributionBar()
        lcl.addWidget(self.cost_exit_bar)
        leg = QHBoxLayout()
        leg.setSpacing(12)
        self.lbl_exit_legend_band = QLabel("▮ P25~P75")
        self.lbl_exit_legend_median = QLabel("▍ 中位 —")
        self.lbl_exit_legend_current = QLabel("● 当前浮盈 —")
        for lb in (self.lbl_exit_legend_band, self.lbl_exit_legend_median,
                   self.lbl_exit_legend_current):
            lb.setObjectName("EtfNote")
            leg.addWidget(lb)
        leg.addStretch(1)
        self.lbl_exit_sample_note = QLabel("样本轮数有限 · 仅行为参照")
        self.lbl_exit_sample_note.setObjectName("EtfNote")
        leg.addWidget(self.lbl_exit_sample_note)
        lcl.addLayout(leg)
        self.lbl_exit_disclaimer = QLabel(
            "出货回撤 ≥30% 记为完成轮次 · 出金获利=出货阶段赎回均价÷建仓阶段申购均价−1 · 非投资建议")
        self.lbl_exit_disclaimer.setObjectName("EtfCostDisclaimer")
        lcl.addWidget(self.lbl_exit_disclaimer)
        beh_row.addWidget(left_card, 11)

        right_card = QFrame()
        right_card.setObjectName("EtfCard")
        rcl = QVBoxLayout(right_card)
        rcl.setContentsMargins(15, 12, 15, 11)
        rcl.setSpacing(6)
        rhead = QHBoxLayout()
        rt = QLabel("本轮观察")
        rt.setObjectName("EtfCostBehaviorTitle")
        rhead.addWidget(rt)
        rhead.addStretch(1)
        self.chip_cost_zone = make_chip("—", "normal")
        rhead.addWidget(self.chip_cost_zone)
        rcl.addLayout(rhead)
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self.chip_cost_observe_1 = make_chip("浮盈分位 —", "normal")
        self.chip_cost_observe_2 = make_chip("置信度 —", "blue")
        chips_row.addWidget(self.chip_cost_observe_1)
        chips_row.addWidget(self.chip_cost_observe_2)
        chips_row.addStretch(1)
        rcl.addLayout(chips_row)
        self.lbl_cost_obs_1 = QLabel("—")
        self.lbl_cost_obs_2 = QLabel("—")
        for lb in (self.lbl_cost_obs_1, self.lbl_cost_obs_2):
            lb.setObjectName("EtfCostObsText")
            lb.setWordWrap(True)
            rcl.addWidget(lb)
        rcl.addStretch(1)
        self.lbl_cost_disclaimer = QLabel("份额口径推算 · 非官方持仓 · 非投资建议")
        self.lbl_cost_disclaimer.setObjectName("EtfCostDisclaimer")
        rcl.addWidget(self.lbl_cost_disclaimer)
        beh_row.addWidget(right_card, 9)
        lay.addLayout(beh_row)

        # ---- 指数组明细表 ----
        table_card = QFrame()
        table_card.setObjectName("EtfCard")
        tcl = QVBoxLayout(table_card)
        tcl.setContentsMargins(0, 0, 0, 0)
        tcl.setSpacing(0)
        thead = QHBoxLayout()
        thead.setContentsMargins(16, 12, 16, 6)
        thead.setSpacing(8)
        tv = QVBoxLayout()
        tv.setSpacing(2)
        th = QHBoxLayout()
        th.setSpacing(8)
        ttitle = QLabel("指数组成本明细")
        ttitle.setObjectName("EtfCardTitle")
        th.addWidget(ttitle)
        th.addWidget(make_chip("只读 · 不可编辑成员", "normal"))
        th.addStretch(1)
        tv.addLayout(th)
        tsub = QLabel("按当前池归组 · 点击行展开成员（只读）")
        tsub.setObjectName("EtfCardMeta")
        tv.addWidget(tsub)
        thead.addLayout(tv, 1)
        self.lbl_cost_table_meta = QLabel("—")
        self.lbl_cost_table_meta.setObjectName("EtfCardMeta")
        thead.addWidget(self.lbl_cost_table_meta, 0, Qt.AlignmentFlag.AlignTop)
        tcl.addLayout(thead)
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(16, 0, 16, 8)
        toolbar.setSpacing(12)
        legend_lbl = QLabel("绿=正 / 红=负 · 点击行展开成员")
        legend_lbl.setObjectName("EtfNote")
        toolbar.addWidget(legend_lbl, 1)
        self.lbl_cost_meta_right = QLabel("成本单位为指数点 · 每只 ETF 成本为 NAV / VWAP 价格")
        self.lbl_cost_meta_right.setObjectName("EtfNote")
        toolbar.addWidget(self.lbl_cost_meta_right)
        tcl.addLayout(toolbar)
        self.cost_table = CostGroupTable()
        tcl.addWidget(self.cost_table)
        self.lbl_cost_foot = QLabel(
            "口径：份额净申购推算，非官方持仓；拆分日自动调整；NAV 一级 / VWAP 二级；"
            "核心=高置信日，区间含观察日；回流=本轮净流入÷|上轮出货净流出|；不构成投资建议。")
        self.lbl_cost_foot.setObjectName("EtfNote")
        self.lbl_cost_foot.setWordWrap(True)
        self.lbl_cost_foot.setContentsMargins(16, 8, 16, 12)
        tcl.addWidget(self.lbl_cost_foot)
        lay.addWidget(table_card)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _build_rescue_tab(self) -> QWidget:
        t = theme_tokens()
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

        self.lbl_rescue_loading = QLabel("正在后台加载救市监测数据…")
        self.lbl_rescue_loading.setObjectName("EtfNote")
        self.lbl_rescue_loading.setWordWrap(True)
        self.lbl_rescue_loading.setVisible(False)
        lay.addWidget(self.lbl_rescue_loading)

        # ---- Hero ----
        self.rescue_hero = RescueHeroCard()
        lay.addWidget(self.rescue_hero)

        # ---- 主图卡片 ----
        chart_card = QFrame()
        chart_card.setObjectName("EtfCard")
        ccl = QVBoxLayout(chart_card)
        ccl.setContentsMargins(14, 10, 14, 10)
        ccl.setSpacing(7)
        ch_top = QHBoxLayout()
        ch_top.setSpacing(10)
        self.lbl_rescue_snap = QLabel("")
        self.lbl_rescue_snap.setObjectName("EtfRescueSnap")
        self.lbl_rescue_snap.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_rescue_snap.setWordWrap(True)
        ch_top.addWidget(self.lbl_rescue_snap, 1)
        self.btn_rescue_benchmark = QCheckBox("叠加中证全指")
        self.btn_rescue_benchmark.setObjectName("EtfCostToggle")
        self.btn_rescue_benchmark.setChecked(True)
        self.btn_rescue_benchmark.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rescue_benchmark.setToolTip("在主图叠加中证全指收盘点位（右轴），可随时取消勾选")
        self.btn_rescue_benchmark.toggled.connect(self._toggle_rescue_benchmark)
        ch_top.addWidget(self.btn_rescue_benchmark, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_rescue_episodes = QCheckBox("压力区段")
        self.btn_rescue_episodes.setObjectName("EtfCostToggle")
        self.btn_rescue_episodes.setChecked(True)
        self.btn_rescue_episodes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rescue_episodes.setToolTip("在图中标出自动识别的 ≤240% 压力区段（浅阴影）")
        self.btn_rescue_episodes.toggled.connect(self._toggle_rescue_episodes)
        ch_top.addWidget(self.btn_rescue_episodes, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_rescue_refresh = QPushButton("刷新两融数据")
        self.btn_rescue_refresh.setObjectName("EtfLinkBtn")
        self.btn_rescue_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rescue_refresh.setToolTip(
            "仅刷新救市监测的两融账户统计（增量抓取并与本地历史拼接，不影响其他页签数据）")
        self.btn_rescue_refresh.clicked.connect(self.start_rescue_refresh)
        ch_top.addWidget(self.btn_rescue_refresh, 0, Qt.AlignmentFlag.AlignVCenter)
        ccl.addLayout(ch_top)

        leg_row = QHBoxLayout()
        leg_row.setSpacing(10)
        self.rescue_legend = LegendStrip()
        leg_row.addWidget(self.rescue_legend, 1)
        self.rescue_range_group = QButtonGroup(self)
        self.rescue_range_group.setExclusive(True)
        self._rescue_range_btns: dict[str, QPushButton] = {}
        seg_wrap = QFrame()
        seg_wrap.setObjectName("EtfSegWrap")
        sl = QHBoxLayout(seg_wrap)
        sl.setContentsMargins(2, 2, 2, 2)
        sl.setSpacing(0)
        for key, label in (("1y", "近1年"), ("3y", "近3年"), ("5y", "近5年"),
                           ("10y", "近10年"), ("all", "全部")):
            b = QPushButton(label)
            b.setObjectName("EtfSegBtn")
            b.setCheckable(True)
            b.setChecked(key == "5y")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_rescue_range(k))
            self.rescue_range_group.addButton(b)
            sl.addWidget(b)
            self._rescue_range_btns[key] = b
        leg_row.addWidget(seg_wrap, 0, Qt.AlignmentFlag.AlignVCenter)
        ccl.addLayout(leg_row)
        self.rescue_chart = RescueChart()
        ccl.addWidget(self.rescue_chart)
        self.lbl_rescue_chart_note = QLabel("")
        self.lbl_rescue_chart_note.setObjectName("EtfNote")
        self.lbl_rescue_chart_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_rescue_chart_note.setWordWrap(True)
        ccl.addWidget(self.lbl_rescue_chart_note)
        lay.addWidget(chart_card)

        # ---- 下方两卡：自动压力区段 + 口径说明 ----
        lower = QHBoxLayout()
        lower.setSpacing(12)
        left_card = QFrame()
        left_card.setObjectName("EtfCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        lh = QHBoxLayout()
        lh.setContentsMargins(14, 12, 14, 6)
        lh.setSpacing(10)
        lv = QVBoxLayout()
        lv.setSpacing(3)
        self.lbl_rescue_ep_title = QLabel("历史压力区段")
        self.lbl_rescue_ep_title.setObjectName("EtfCardTitle")
        lv.addWidget(self.lbl_rescue_ep_title)
        self.lbl_rescue_ep_sub = QLabel("")
        self.lbl_rescue_ep_sub.setObjectName("EtfNote")
        self.lbl_rescue_ep_sub.setWordWrap(True)
        lv.addWidget(self.lbl_rescue_ep_sub)
        lh.addLayout(lv, 1)
        self.lbl_rescue_ep_meta = QLabel("近 6 段")
        self.lbl_rescue_ep_meta.setObjectName("EtfCardMeta")
        lh.addWidget(self.lbl_rescue_ep_meta, 0, Qt.AlignmentFlag.AlignTop)
        ll.addLayout(lh)
        self.rescue_table = RescueEpisodeTable()
        ll.addWidget(self.rescue_table)
        note_wrap = QVBoxLayout()
        note_wrap.setContentsMargins(14, 4, 14, 6)
        self.lbl_rescue_table_note = QLabel("")
        self.lbl_rescue_table_note.setObjectName("EtfNote")
        self.lbl_rescue_table_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_rescue_table_note.setWordWrap(True)
        note_wrap.addWidget(self.lbl_rescue_table_note)
        ll.addLayout(note_wrap)
        notes_wrap = QVBoxLayout()
        notes_wrap.setContentsMargins(14, 2, 14, 12)
        self.rescue_notes_panel = RescueNotesPanel()
        self.rescue_notes_panel.notesChanged.connect(self._on_rescue_notes_changed)
        notes_wrap.addWidget(self.rescue_notes_panel)
        ll.addLayout(notes_wrap)
        lower.addWidget(left_card, 145)

        right_card = QFrame()
        right_card.setObjectName("EtfCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)
        rt_title = QLabel("口径与说明")
        rt_title.setObjectName("EtfCardTitle")
        rl.addWidget(rt_title)
        rt_sub = QLabel("数据、定义与诚实边界")
        rt_sub.setObjectName("EtfNote")
        rl.addWidget(rt_sub)
        self.lbl_rescue_source = QLabel("")
        self.lbl_rescue_source.setObjectName("EtfRescueTd")
        self.lbl_rescue_source.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_rescue_source.setWordWrap(True)
        rl.addWidget(self.lbl_rescue_source)
        self.lbl_rescue_points = QLabel("")
        self.lbl_rescue_points.setObjectName("EtfRescueTd")
        self.lbl_rescue_points.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_rescue_points.setWordWrap(True)
        rl.addWidget(self.lbl_rescue_points)
        self.btn_rescue_details = QPushButton("▸ 查看机制与历史统计")
        self.btn_rescue_details.setObjectName("EtfLinkBtn")
        self.btn_rescue_details.setCheckable(True)
        self.btn_rescue_details.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rescue_details.toggled.connect(self._toggle_rescue_details)
        rl.addWidget(self.btn_rescue_details, 0, Qt.AlignmentFlag.AlignLeft)
        self.lbl_rescue_details = QLabel("")
        self.lbl_rescue_details.setObjectName("EtfNote")
        self.lbl_rescue_details.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_rescue_details.setWordWrap(True)
        self.lbl_rescue_details.setVisible(False)
        rl.addWidget(self.lbl_rescue_details)
        rl.addStretch(1)
        lower.addWidget(right_card, 85)
        lay.addLayout(lower)

        self.lbl_rescue_foot = QLabel(
            "只读展示 · 数据源：东方财富两融账户统计（T+1）· 历史阈值与区段为行为参照，不构成投资建议。")
        self.lbl_rescue_foot.setObjectName("EtfNote")
        self.lbl_rescue_foot.setWordWrap(True)
        lay.addWidget(self.lbl_rescue_foot)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _is_rescue_active(self) -> bool:
        idx = self._tab_index.get("rescue")
        return idx is not None and self.tabs.currentIndex() == idx

    def _is_cost_active(self) -> bool:
        idx = self._tab_index.get("cost")
        return idx is not None and self.tabs.currentIndex() == idx

    def _load_rescue_data(self, force: bool = False) -> None:
        """★2.59 阶段 B：救市本地数据在后台 Worker 计算，GUI 线程只做轻量加载态。

        - 首次进入显示「正在后台加载救市监测数据…」，完成后回主线程渲染；
        - 已有缓存时保留当前画面，不闪白；
        - 期间再次请求记 pending，旧结果按请求令牌丢弃后再算最新一次。
        """
        if not force and self._rescue_loaded:
            self._render_rescue()
            return
        if not force and self._rescue_loading:
            if self._is_rescue_active():
                self._set_tabs_meta("正在加载救市监测…")
            return
        self._rescue_req_token += 1
        token = self._rescue_req_token
        if self._rescue_load_worker is not None and self._rescue_load_worker.isRunning():
            self._rescue_pending = True
            if self._is_rescue_active():
                self._set_tabs_meta("正在加载救市监测…")
            return
        self._start_rescue_load_worker(token)

    def _start_rescue_load_worker(self, token: int) -> None:
        self._rescue_active_token = int(token)
        self._rescue_loading = True
        if self._is_rescue_active():
            self._set_tabs_meta("正在加载救市监测…")
        if hasattr(self, "lbl_rescue_loading"):
            self.lbl_rescue_loading.setVisible(not self._rescue_loaded)
        worker = RescuePageLoadWorker(as_of=self._as_of_date or "", parent=self)
        self._rescue_load_worker = worker
        worker.finished.connect(self._on_rescue_load_finished)
        worker.failed.connect(self._on_rescue_load_failed)
        worker.start()

    def _finish_rescue_load_worker(self) -> None:
        worker = self._rescue_load_worker
        self._rescue_load_worker = None
        if worker is not None:
            try:
                worker.deleteLater()
            except Exception:  # noqa: BLE001
                pass

    def _after_stale_rescue_worker(self) -> None:
        self._rescue_loading = False
        pending = self._rescue_pending
        self._rescue_pending = False
        if pending:
            self._start_rescue_load_worker(self._rescue_req_token)
            return
        if hasattr(self, "lbl_rescue_loading"):
            self.lbl_rescue_loading.setVisible(False)
        if self._is_rescue_active() and not self._rescue_loaded:
            self._load_rescue_data(force=True)

    def _on_rescue_load_finished(self, data) -> None:
        self._finish_rescue_load_worker()
        if self._rescue_active_token != self._rescue_req_token:
            self._after_stale_rescue_worker()
            return
        self._rescue_loading = False
        self._apply_rescue_page_data(data)

    def _on_rescue_load_failed(self, reason: str) -> None:
        self._finish_rescue_load_worker()
        if self._rescue_active_token != self._rescue_req_token:
            self._after_stale_rescue_worker()
            return
        logger.warning("救市监测后台加载失败：%s", reason)
        self._rescue_loading = False
        self._apply_rescue_page_data({
            "ok": False, "reason": str(reason), "series": [], "episodes": [],
            "table_episodes": [], "notes": [], "notes_error": "",
            "summary": {}, "benchmark": {}, "pool": {"count": 0}})

    def _apply_rescue_page_data(self, data) -> None:
        if hasattr(self, "lbl_rescue_loading"):
            self.lbl_rescue_loading.setVisible(False)
        self._rescue_data = dict(data or {})
        self._rescue_loaded = True
        self._render_rescue()
        if self._is_rescue_active():
            if self._rescue_data.get("ok"):
                date = self._rescue_data.get("data_date") or "—"
                self._set_tabs_meta(f"救市监测 · 截至 {date} · 只读")
            else:
                self._set_tabs_meta("救市监测 · 暂无两融缓存（可刷新两融数据）")

    @staticmethod
    def _rescue_range_start(latest: str, range_key: str) -> str:
        if not latest or range_key == "all":
            return "0000-00-00"
        years = {"1y": 1, "3y": 3, "5y": 5, "10y": 10}.get(str(range_key), 5)
        try:
            dt = datetime.strptime(str(latest)[:10], "%Y-%m-%d")
            return dt.replace(year=dt.year - years).strftime("%Y-%m-%d")
        except ValueError:
            try:
                dt = datetime.strptime(str(latest)[:10], "%Y-%m-%d")
                return dt.replace(year=dt.year - years, day=28).strftime("%Y-%m-%d")
            except Exception:  # noqa: BLE001
                return "0000-00-00"

    def _render_rescue(self) -> None:
        t = theme_tokens()
        d = self._rescue_data if isinstance(self._rescue_data, dict) else {}
        ok = bool(d.get("ok"))
        summary = d.get("summary") if isinstance(d.get("summary"), dict) else {}
        self.rescue_hero.set_data(summary if ok else {}, d.get("rules"))
        series = list(d.get("series") or [])
        episodes = list(d.get("episodes") or [])
        bench = d.get("benchmark") if isinstance(d.get("benchmark"), dict) else None
        # 图表开关状态（blockSignals 防止渲染期间误触发重绘）
        has_bench = bool(bench and bench.get("series"))
        old = self.btn_rescue_benchmark.blockSignals(True)
        self.btn_rescue_benchmark.setEnabled(bool(has_bench) and ok)
        self.btn_rescue_benchmark.setChecked(bool(self._rescue_benchmark_on and has_bench and ok))
        self.btn_rescue_benchmark.blockSignals(old)
        self.btn_rescue_benchmark.setToolTip(
            "在主图叠加中证全指收盘点位（右轴），可随时取消勾选" if has_bench
            else "本地暂无中证全指历史点位（需指数估值历史数据）")
        old = self.btn_rescue_episodes.blockSignals(True)
        self.btn_rescue_episodes.setEnabled(ok)
        self.btn_rescue_episodes.setChecked(bool(self._rescue_episodes_on and ok))
        self.btn_rescue_episodes.blockSignals(old)
        self.rescue_chart.set_range(self._rescue_range)
        self.rescue_chart.set_data(series, bench, episodes)
        self.rescue_chart.set_benchmark_enabled(
            bool(self._rescue_benchmark_on and has_bench and ok))
        self.rescue_chart.set_episodes_enabled(bool(self._rescue_episodes_on and ok))
        self._render_rescue_meta(d)
        # 自动压力区段表
        pool = d.get("pool") if isinstance(d.get("pool"), dict) else {}
        pool_count = int(pool.get("count") or 0)
        table_eps = list(d.get("table_episodes") or [])
        self.rescue_table.set_data(table_eps, pool_count=pool_count)
        self.lbl_rescue_ep_meta.setText(
            f"近 {len(table_eps)} 段" if table_eps else "暂无区段")
        self.lbl_rescue_ep_sub.setText(
            "按阈值自动识别（无需人工维护）；后 20 日净流入与成交额放大按当前宽基池"
            f"动态测算（当前 {pool_count} 只，池成员变更后自动重算）。")
        self.lbl_rescue_table_note.setText(
            "区段与量化列随数据及当前宽基池自动更新（池成员变更即重算）；"
            "<b>公开事件注记（可选，非系统维护清单）</b>：可在下方自行添加/编辑，"
            "系统自动区段不依赖注记完整性。")
        # 注记面板（独立于自动区段，损坏文件安全降级）
        self.rescue_notes_panel.set_notes(
            d.get("notes") or [], d.get("notes_error") or "",
            default_date=(d.get("data_date") or summary.get("date") or ""))
        # 右侧口径与说明
        src = d.get("source") if isinstance(d.get("source"), dict) else {}
        data_date = str(d.get("data_date") or summary.get("date") or "—")
        rows = int(src.get("rows") or 0)
        rows_ratio = int(src.get("rows_with_ratio") or 0)
        self.lbl_rescue_source.setText(
            "<b>数据</b><br>"
            "来源：东方财富数据中心 · 融资融券账户统计<br>"
            f"最新：{data_date}（通常 T+1）<br>"
            f"覆盖：2012-09-27 起 · {rows} 行 / 有效 {rows_ratio} 行")
        self.lbl_rescue_points.setText(
            "<b>要点</b><br>"
            "· 担保比例下行 → 两融强平压力上升；历史上 230~240% 附近常伴随汇金买入宽基 ETF、成交额放大。<br>"
            "· 账户平均口径，<b>不可</b>用「担保物总价值 ÷ 融资余额」重算；缺失保持缺失、不填补。<br>"
            "· 阈值与区段为历史观察参考，非规律、非投资建议。")
        # 折叠详情
        vals = [r.get("ratio") for r in series if r.get("ratio") is not None]
        min_item = None
        for r in series:
            if r.get("ratio") is not None and (min_item is None or r["ratio"] < min_item["ratio"]):
                min_item = r
        if vals:
            sv = sorted(float(v) for v in vals)
            median = (sv[len(sv) // 2] if len(sv) % 2
                      else (sv[len(sv) // 2 - 1] + sv[len(sv) // 2]) / 2.0)
        else:
            median = None
        if min_item is not None:
            self.lbl_rescue_details.setText(
                "机制链条：担保比例下行 → 部分账户接近平仓线 → 强平/下跌负反馈 → "
                "流动性风险 → 国家队入市（历史观察）。<br>"
                f"历史统计：最低 <b>{min_item['ratio']:.2f}%</b>（{min_item['date']}）、"
                f"中位 <b>{median:.2f}%</b>；≤230% 共 <b>{summary.get('days_le_deep', '—')} 天</b>、"
                f"≤240% 共 <b>{summary.get('days_le_trigger', '—')} 天</b>。<br>"
                "更新方式：抓取后长期保存在本地数据湖，后续只增量抓取最新数据并与历史拼接；"
                "刷新仅影响本页数据。<br>"
                f"当前宽基池：{pool_count} 只；区间窗口按当前池实时重算。")
        else:
            self.lbl_rescue_details.setText(
                "机制链条：担保比例下行 → 部分账户接近平仓线 → 强平/下跌负反馈 → "
                "流动性风险 → 国家队入市（历史观察）。<br>历史统计：暂无数据。")
        self.lbl_rescue_foot.setText(
            f"只读展示 · 数据源：东方财富两融账户统计（T+1）· "
            f"数据截至 {data_date} · 历史阈值与区段为行为参照，不构成投资建议。")

    def _render_rescue_meta(self, d: dict | None = None) -> None:
        t = theme_tokens()
        data = self._rescue_data if d is None else d
        data = data if isinstance(data, dict) else {}
        series = list(data.get("series") or [])
        latest = None
        for r in series:
            if r.get("ratio") is not None:
                latest = r
        latest_date = str((latest or {}).get("date") or data.get("data_date") or "—")
        if not series:
            self.lbl_rescue_snap.setText(
                f"<span style='color:{qss_color(t.accent)}'>●</span> 暂无两融数据（点击「刷新两融数据」）")
            self.rescue_legend.set_items([])
            self.lbl_rescue_chart_note.setText(
                "两融账户统计通常 T+1 更新；抓取后长期保存在本地数据湖，"
                "后续只增量抓取最新数据并与历史拼接。")
            return
        start = self._rescue_range_start(latest_date, self._rescue_range)
        rows = [r for r in series if r.get("date", "") >= start]
        if len(rows) < 2:
            rows = series
        vals = [float(r["ratio"]) for r in rows if r.get("ratio") is not None]
        avg = (sum(vals) / len(vals)) if vals else None
        lv = None
        for r in rows:
            if r.get("ratio") is not None:
                lv = float(r["ratio"])
        range_pct = (sum(1 for v in vals if v <= lv) / len(vals) * 100.0
                     if vals and lv is not None else None)
        parts = []
        parts.append(f"<span style='color:{qss_color(t.accent)}'>●</span> "
                     f"<span>{latest_date}（最新）</span>")
        ratio_txt = "—" if lv is None else f"{lv + 1e-9:.2f}%"
        parts.append(f"<b>平均维持担保比例 {ratio_txt}</b>")
        parts.append(f"区间分位 <b>{'—' if range_pct is None else f'{range_pct:.2f}%'}</b>")
        parts.append(f"区间均值 <b>{'—' if avg is None else f'{avg:.2f}%'}</b>")
        has_bench = self.rescue_chart.has_benchmark()
        bench_on = bool(self._rescue_benchmark_on and has_bench)
        if bench_on:
            bench = data.get("benchmark") if isinstance(data.get("benchmark"), dict) else {}
            closes = []
            for rec in bench.get("series") or []:
                if not isinstance(rec, dict):
                    continue
                dd = str(rec.get("date") or "")[:10]
                vv = rec.get("close")
                if dd and dd <= latest_date and vv is not None:
                    try:
                        closes.append((dd, float(vv)))
                    except (TypeError, ValueError):
                        pass
            if closes:
                closes.sort(key=lambda x: x[0])
                parts.append(f"{BENCHMARK_NAME} <b>{closes[-1][1]:,.2f}</b>")
        self.lbl_rescue_snap.setText(
            f"<span style='color:{qss_color(t.muted)}'> · </span>".join(parts))

        legend_items = [
            {"kind": "line", "color": t.accent,
             "text": "平均维持担保比例（%，左轴）", "text_color": t.accent, "bold": True},
        ]
        if bench_on:
            legend_items.append(
                {"kind": "line", "color": t.positive, "text": f"{BENCHMARK_NAME}（右轴，点位）",
                 "text_color": t.positive})
        legend_items.append({"kind": "sep"})
        for token_name, label in (("negative_soft", "≤230% 高压力"),
                                  ("heat_soft", "230~240% 压力敏感"),
                                  ("warning_soft", "240~260% 观察"),
                                  ("positive_soft", ">260% 缓冲")):
            legend_items.append({
                "kind": "block", "color": getattr(t, token_name),
                "text": label, "text_color": t.faint,
            })
        self.rescue_legend.set_items(legend_items)
        pool = data.get("pool") if isinstance(data.get("pool"), dict) else {}
        pool_count = int(pool.get("count") or 0)
        self.lbl_rescue_chart_note.setText(
            "色带为压力分档；<b>竖向阴影</b>为自动识别的 ≤240% 压力区段"
            "（合并 ≤10 交易日间隔、≥2 交易日成段，随数据更新）；"
            "悬停可查看担保比例、中证全指与融资余额；"
            f"后 20 日全池净流入/成交额放大按当前宽基池（{pool_count} 只）动态测算，"
            "池成员变更后自动重算。")

    def _toggle_rescue_benchmark(self, checked: bool) -> None:
        self._rescue_benchmark_on = bool(checked)
        has = self.rescue_chart.has_benchmark()
        self.rescue_chart.set_benchmark_enabled(bool(checked) and has)
        self._render_rescue_meta(self._rescue_data or {})

    def _toggle_rescue_episodes(self, checked: bool) -> None:
        self._rescue_episodes_on = bool(checked)
        self.rescue_chart.set_episodes_enabled(bool(checked))

    def _set_rescue_range(self, key: str) -> None:
        if key not in ("1y", "3y", "5y", "10y", "all"):
            return
        self._rescue_range = key
        for k, btn in getattr(self, "_rescue_range_btns", {}).items():
            btn.setChecked(k == key)
        self.rescue_chart.set_range(key)
        self._render_rescue_meta(self._rescue_data or {})

    def _toggle_rescue_details(self, checked: bool) -> None:
        self.lbl_rescue_details.setVisible(bool(checked))
        self.btn_rescue_details.setText(
            "▾ 收起机制与历史统计" if checked else "▸ 查看机制与历史统计")

    def _on_rescue_notes_changed(self) -> None:
        # 注记独立文件：重新读取（服务缓存 key 含注记 mtime），自动区段不受影响
        self._load_rescue_data(force=True)
        if self._is_rescue_active():
            self._set_tabs_meta("救市监测 · 公开事件注记已更新")

    def _maybe_auto_refresh_rescue(self) -> None:
        if os.environ.get("JIAN_RESCUE_AUTO_REFRESH", "1") == "0":
            return
        if self._rescue_worker is not None and self._rescue_worker.isRunning():
            return
        today = datetime.now().strftime("%Y-%m-%d")
        if self._rescue_auto_date == today:
            return
        self._rescue_auto_date = today
        self.start_rescue_refresh(auto=True)

    def start_rescue_refresh(self, auto: bool = False) -> None:
        if self._rescue_worker is not None and self._rescue_worker.isRunning():
            return
        if not auto:
            self.btn_rescue_refresh.setEnabled(False)
            self.btn_rescue_refresh.setText("刷新中…")
            if self._is_rescue_active():
                self._set_tabs_meta("正在增量刷新两融数据…")
        else:
            if self._is_rescue_active():
                self._set_tabs_meta("正在后台增量刷新两融数据…")
        self._rescue_worker = RescueRefreshWorker(parent=self)
        self._rescue_worker.finished.connect(self._on_rescue_refresh_finished)
        self._rescue_worker.failed.connect(self._on_rescue_refresh_failed)
        self._rescue_worker.start()

    def _restore_rescue_refresh_btn(self) -> None:
        if hasattr(self, "btn_rescue_refresh"):
            self.btn_rescue_refresh.setEnabled(True)
            self.btn_rescue_refresh.setText("刷新两融数据")

    def _on_rescue_refresh_finished(self, res: dict) -> None:
        worker = self._rescue_worker
        self._rescue_worker = None
        if worker is not None:
            worker.deleteLater()
        self._restore_rescue_refresh_btn()
        res = res if isinstance(res, dict) else {}
        if res.get("ok"):
            self._rescue_auto_date = datetime.now().strftime("%Y-%m-%d")
            invalidate_rescue_cache()
            self._load_rescue_data(force=True)
            if self._is_rescue_active():
                latest = res.get("latest_date") or "—"
                added = int(res.get("added") or 0)
                self._set_tabs_meta(
                    f"救市监测 · 两融已更新至 {latest}（{'新增 ' + str(added) + ' 行' if added else '已是最新'}）")
        else:
            if self._is_rescue_active():
                reason = res.get("reason") or "未知原因"
                self._set_tabs_meta(f"两融刷新失败：{reason}（保留本地缓存）")

    def _on_rescue_refresh_failed(self, reason: str) -> None:
        worker = self._rescue_worker
        self._rescue_worker = None
        if worker is not None:
            worker.deleteLater()
        self._restore_rescue_refresh_btn()
        if self._is_rescue_active():
            self._set_tabs_meta(f"两融刷新失败：{reason}（保留本地缓存）")

    def cancel_rescue_refresh(self) -> None:
        if self._rescue_worker is not None and self._rescue_worker.isRunning():
            self._rescue_worker.wait(3000)

    def _invalidate_cost_requests(self) -> None:
        """作废在途/排队的成本加载请求（数据或回看日期变化时调用）。"""
        self._cost_req_token += 1
        self._cost_pending = None

    def _invalidate_rescue_requests(self) -> None:
        """作废在途/排队的救市加载请求。"""
        self._rescue_req_token += 1
        self._rescue_pending = False

    def cancel_page_loads(self, wait: bool = True) -> None:
        """关闭/退出时停止成本/救市后台加载线程（等待结束避免 QThread 析构崩溃）。"""
        self._cost_req_token += 1
        self._rescue_req_token += 1
        self._cost_pending = None
        self._rescue_pending = False
        for attr in ("_cost_worker", "_rescue_load_worker"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.finished.disconnect()
                    w.failed.disconnect()
                except Exception:  # noqa: BLE001
                    pass
                if w.isRunning() and wait:
                    w.wait(6000)
                try:
                    w.deleteLater()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
        self._cost_loading = False
        self._rescue_loading = False

    def _on_tab_changed(self, idx: int) -> None:
        cost_idx = self._tab_index.get("cost")
        is_cost = cost_idx is not None and idx == cost_idx
        rescue_idx = self._tab_index.get("rescue")
        is_rescue = rescue_idx is not None and idx == rescue_idx
        # 救市/成本页只读：不显示「编辑池」入口（用户需到其他页签编辑池）
        if hasattr(self, "btn_pool"):
            self.btn_pool.setVisible(not (is_cost or is_rescue))
        if hasattr(self, "lbl_page_sub"):
            if is_rescue:
                sub_txt = "观察两融杠杆压力与历史压力区间；仅作研究参考，不构成投资建议。"
            elif is_cost:
                sub_txt = "全池 ETF 份额推算的成本区间与历史出金行为；成员只读，不构成投资建议。"
            else:
                sub_txt = self._page_sub_default
            self.lbl_page_sub.setText(sub_txt)
        if is_rescue:
            if not self._rescue_loaded:
                self._load_rescue_data()
            elif self._rescue_data.get("ok"):
                self._set_tabs_meta(
                    f"救市监测 · 截至 {self._rescue_data.get('data_date') or '—'} · 只读")
            self._maybe_auto_refresh_rescue()
        elif is_cost and not self._cost_loaded:
            self._load_cost_data()

    def _load_cost_data(self, round_index: int | None = None, force: bool = False) -> None:
        """★2.59 阶段 B：成本页首屏/切轮在后台 Worker 计算，不再同步阻塞 GUI 线程。

        - 首次进入显示轻量加载态；完成后回主线程渲染（结果仍缓存于服务层）；
        - 滑块/按钮快速切轮时只保留最新请求（旧结果按请求令牌丢弃）；
        - 已有数据时保留旧画面直到新结果返回，避免闪白。
        """
        if round_index is None and not force:
            if self._cost_loaded:
                self._render_cost()
                return
            if self._cost_loading:
                if self._is_cost_active():
                    self._set_tabs_meta("正在后台计算成本跟踪…")
                return
        want = round_index if round_index is not None else self._cost_selected_round
        self._cost_req_token += 1
        token = self._cost_req_token
        if self._cost_worker is not None and self._cost_worker.isRunning():
            self._cost_pending = (want, token)
            if self._is_cost_active():
                self._set_tabs_meta("正在后台计算成本跟踪…")
            return
        self._start_cost_load_worker(want, token)

    def _start_cost_load_worker(self, round_index, token: int) -> None:
        self._cost_active_token = int(token)
        self._cost_loading = True
        if self._is_cost_active():
            self._set_tabs_meta("正在切换轮次…" if self._cost_loaded
                                else "正在后台计算成本跟踪…")
        if hasattr(self, "lbl_cost_loading"):
            self.lbl_cost_loading.setVisible(not self._cost_loaded)
        if hasattr(self, "btn_cost_adjust"):
            self.btn_cost_adjust.setEnabled(False)
        worker = CostPageLoadWorker(pool=self._pool or None,
                                    as_of_date=self._as_of_date,
                                    round_index=round_index, parent=self)
        self._cost_worker = worker
        worker.finished.connect(self._on_cost_load_finished)
        worker.failed.connect(self._on_cost_load_failed)
        worker.start()

    def _finish_cost_load_worker(self) -> None:
        worker = self._cost_worker
        self._cost_worker = None
        if worker is not None:
            try:
                worker.deleteLater()
            except Exception:  # noqa: BLE001
                pass

    def _after_stale_cost_worker(self) -> None:
        self._cost_loading = False
        pending = self._cost_pending
        self._cost_pending = None
        if pending is not None:
            want, token = pending
            self._start_cost_load_worker(want, token)
            return
        if hasattr(self, "lbl_cost_loading"):
            self.lbl_cost_loading.setVisible(False)
        if self._is_cost_active() and not self._cost_loaded:
            self._load_cost_data(round_index=self._cost_selected_round, force=True)

    def _on_cost_load_finished(self, data) -> None:
        self._finish_cost_load_worker()
        if self._cost_active_token != self._cost_req_token:
            self._after_stale_cost_worker()
            return
        self._cost_loading = False
        self._apply_cost_page_data(data)

    def _on_cost_load_failed(self, reason: str) -> None:
        self._finish_cost_load_worker()
        if self._cost_active_token != self._cost_req_token:
            self._after_stale_cost_worker()
            return
        logger.warning("成本跟踪后台加载失败：%s", reason)
        self._cost_loading = False
        self._apply_cost_page_data({"ok": False, "reason": str(reason), "rounds": [],
                                    "cost": {}, "exit_behavior": {},
                                    "exit_position": {}})

    def _apply_cost_page_data(self, data) -> None:
        if hasattr(self, "lbl_cost_loading"):
            self.lbl_cost_loading.setVisible(False)
        self._cost_data = dict(data or {})
        self._cost_loaded = True
        if self._is_cost_active():
            if self._cost_data.get("ok"):
                self._set_tabs_meta(
                    f"成本跟踪 · {self._cost_data.get('rule_version') or '—'} · 只读")
            else:
                self._set_tabs_meta("成本跟踪 · 暂无数据")
        if self._cost_data.get("ok"):
            self._cost_selected_round = int(self._cost_data.get("selected_index") or 0)
        self._render_cost()

    def _on_cost_round_selected(self, round_index: int) -> None:
        try:
            idx = int(round_index)
        except (TypeError, ValueError):
            return
        self._cost_selected_round = idx
        self._load_cost_data(round_index=idx, force=True)

    def _open_cost_round_menu(self) -> None:
        rounds = (self._cost_data or {}).get("rounds") or []
        if not rounds:
            return
        menu = QMenu(self.btn_cost_round)
        for r in rounds:
            ridx = int(r.get("index") or 0)
            status = "已完成" if r.get("completed") else "进行中"
            act = menu.addAction(
                f"第 {ridx} 轮 · {status} · {str(r.get('start') or '')} → {str(r.get('end') or '')}"
                f" · 置信度 {r.get('boundary_confidence', '—')}")
            act.triggered.connect(lambda _=False, k=ridx: self._on_cost_round_selected(k))
        pos = self.btn_cost_round.mapToGlobal(self.btn_cost_round.rect().bottomLeft())
        menu.exec(pos)

    def _cost_round_order(self) -> list[int]:
        return [int(r.get("index") or 0) for r in (self._cost_data or {}).get("rounds") or []]

    def _cost_prev_round(self) -> None:
        order = self._cost_round_order()
        if not order:
            return
        cur = int(self._cost_selected_round or order[-1])
        try:
            pos = order.index(cur)
        except ValueError:
            pos = len(order) - 1
        if pos > 0:
            self._on_cost_round_selected(order[pos - 1])

    def _cost_next_round(self) -> None:
        order = self._cost_round_order()
        if not order:
            return
        cur = int(self._cost_selected_round or order[-1])
        try:
            pos = order.index(cur)
        except ValueError:
            pos = len(order) - 1
        if pos < len(order) - 1:
            self._on_cost_round_selected(order[pos + 1])

    def _open_cost_round_dialog(self) -> None:
        data = self._cost_data or {}
        if not data.get("ok"):
            return
        dlg = RoundBoundaryDialog(data, selected_index=self._cost_selected_round, parent=self)
        if dlg.exec() != int(dlg.DialogCode.Accepted):
            return
        res = dlg.result_data or {}
        if res.get("reset"):
            ok = reset_round_boundaries()
        elif res.get("rounds"):
            ok = bool(save_round_partition(
                res.get("rounds") or [],
                pool=self._pool or None,
                rule_version=str(data.get("rule_version") or "etf_cost_rules_v1"),
            ).get("ok"))
        else:
            ok = bool(save_round_boundary_override(
                int(res.get("round_index") or self._cost_selected_round or 0),
                str(res.get("start") or ""), str(res.get("end") or ""),
                pool=self._pool or None,
                rule_version=str(data.get("rule_version") or "etf_cost_rules_v1"),
            ).get("ok"))
        if not ok:
            self._set_tabs_meta("轮次边界保存失败")
            return
        self._cost_selected_round = int(res.get("round_index") or self._cost_selected_round or 0)
        self._load_cost_data(round_index=self._cost_selected_round, force=True)
        self._set_tabs_meta("轮次边界已更新")

    def _toggle_cost_benchmark(self, checked: bool) -> None:
        self._cost_benchmark_on = bool(checked)
        self.cost_daily_chart.set_benchmark_enabled(
            bool(checked) and self.cost_daily_chart.has_benchmark())
        self._render_cost_chart_meta()

    def _apply_cost_benchmark(self) -> None:
        d = self._cost_data or {}
        bench = d.get("benchmark") if isinstance(d.get("benchmark"), dict) else None
        self.cost_daily_chart.set_benchmark(bench, enabled=self._cost_benchmark_on)
        has = self.cost_daily_chart.has_benchmark()
        if hasattr(self, "btn_cost_benchmark"):
            self.btn_cost_benchmark.setEnabled(has)
            old = self.btn_cost_benchmark.blockSignals(True)
            self.btn_cost_benchmark.setChecked(bool(self._cost_benchmark_on and has))
            self.btn_cost_benchmark.blockSignals(old)
            self.btn_cost_benchmark.setToolTip(
                "在日线图叠加中证全指收盘点位（右轴），可随时取消勾选" if has
                else "本地暂无中证全指历史点位（需指数估值历史数据）")

    @staticmethod
    def _cost_round_band_payload(curve, start: str, end: str) -> dict | None:
        """选中轮次区间内全池累计净流入序列 → 分位统计/5 档色带边界。"""
        pts: list[tuple[str, float]] = []
        for rec in curve or []:
            if not isinstance(rec, dict):
                continue
            dd = str(rec.get("date") or "")[:10]
            vv = rec.get("cum_yi")
            if not dd or vv is None:
                continue
            if start and dd < start:
                continue
            if end and dd > end:
                continue
            try:
                pts.append((dd, float(vv)))
            except (TypeError, ValueError):
                continue
        if not pts:
            return None
        pts.sort(key=lambda x: x[0])
        dates = [d for d, _v in pts]
        vals = [v for _d, v in pts]
        stats = band_stats(vals)
        latest = vals[-1]
        pct = percentile_rank(latest, vals)
        p10, p30 = stats.get("p10"), stats.get("p30")
        p70, p90 = stats.get("p70"), stats.get("p90")
        band = "na"
        if None not in (p10, p30, p70, p90):
            if latest <= p10:
                band = "extlow"
            elif latest <= p30:
                band = "low"
            elif latest <= p70:
                band = "mid"
            elif latest <= p90:
                band = "high"
            else:
                band = "exthigh"
        return {
            "first_date": dates[0], "last_date": dates[-1], "latest_date": dates[-1],
            "latest": latest, "avg": stats.get("avg"), "pct": pct,
            "p10": p10, "p30": p30, "p70": p70, "p90": p90,
            "band": band, "n": len(dates),
        }

    def _render_cost_chart_meta(self, d: dict | None = None) -> None:
        t = theme_tokens()
        data = self._cost_data if d is None else d
        data = data if isinstance(data, dict) else {}
        if not data.get("ok"):
            self.lbl_cost_chart_snap.setText("")
            self.lbl_cost_chart_note.setText("")
            self.cost_legend.set_items([])
            self.cost_daily_chart.set_bands(None)
            return
        sel = dict(data.get("selected_round") or {})
        start = str(sel.get("start") or "")[:10]
        end = str(sel.get("end") or "")[:10]
        payload = self._cost_round_band_payload(data.get("curve") or [], start, end)
        self.cost_daily_chart.set_bands(payload)
        has_bench = self.cost_daily_chart.has_benchmark()
        bench_on = bool(self._cost_benchmark_on and has_bench)

        parts: list[str] = []
        if payload:
            end_label = "轮末" if sel.get("completed") else "最新"
            pct = payload.get("pct")
            avg = payload.get("avg")
            parts.append(
                f"<span style='color:{qss_color(t.positive)}'>●</span> "
                f"<span>{payload['last_date']}（{end_label}）</span>")
            parts.append(f"<b>累计净流入 {payload['latest']:+,.2f} 亿</b>")
            parts.append(f"区间分位 <b>{'—' if pct is None else f'{pct:.2f}%'}</b>")
            parts.append(f"区间均值 <b>{'—' if avg is None else f'{avg:+,.2f} 亿'}</b>")
        if bench_on:
            bench = data.get("benchmark") if isinstance(data.get("benchmark"), dict) else {}
            closes: list[tuple[str, float]] = []
            for rec in bench.get("series") or []:
                if not isinstance(rec, dict):
                    continue
                dd = str(rec.get("date") or "")[:10]
                vv = rec.get("close")
                if not dd or vv is None:
                    continue
                try:
                    fv = float(vv)
                except (TypeError, ValueError):
                    continue
                if fv > 0:
                    closes.append((dd, fv))
            if closes:
                closes.sort(key=lambda x: x[0])
                target = end or closes[-1][0]
                latest_b = None
                for dd, fv in closes:
                    if dd <= target:
                        latest_b = fv
                    else:
                        break
                if latest_b is not None:
                    parts.append(f"中证全指 <b>{latest_b:,.2f}</b>")
        self.lbl_cost_chart_snap.setText(
            f"<span style='color:{qss_color(t.muted)}'> · </span>".join(parts))

        legend_items = [
            {"kind": "line", "color": t.positive,
             "text": "全池累计净流入（亿元 · 左轴）", "text_color": t.positive, "bold": True},
        ]
        if bench_on:
            legend_items.append(
                {"kind": "line", "color": t.accent, "text": "中证全指（右轴）",
                 "text_color": t.accent})
        legend_items.extend([
            {"kind": "sep"},
            {"kind": "block", "color": t.border, "text": "分位色带", "text_color": t.faint},
        ])
        for band_key in ("extlow", "low", "mid", "high", "exthigh"):
            legend_items.append({
                "kind": "block", "color": band_color(band_key, t),
                "text": BAND_LABELS.get(band_key, band_key),
            })
        self.cost_legend.set_items(legend_items)

        if payload:
            pct_text = "—" if payload.get("pct") is None else f"{payload['pct']:.2f}%"
            note = (
                f"区间：{payload['first_date']} ~ {payload['last_date']}"
                f"（{payload['n']} 个交易日） · 色带按选中轮次内累计净流入的 "
                f"p10/p30/p70/p90 划分 5 档；当前累计净流入 "
                f"<b>{payload['latest']:+,.2f} 亿</b>，区间分位 "
                f"<b>{pct_text}</b>。"
                "叠加中证全指默认开启（右轴），可取消勾选；滚轮缩放、拖动平移、双击聚焦当前轮。")
            self.lbl_cost_chart_note.setText(note)
        else:
            self.lbl_cost_chart_note.setText(
                "选中轮次区间暂无可用的日线数据；滚轮缩放、拖动平移、双击聚焦当前轮。")

    def _render_cost(self) -> None:
        t = theme_tokens()
        d = self._cost_data or {}
        self._apply_cost_benchmark()
        if not d.get("ok"):
            self.lbl_cost_round_status.setText("—")
            self.lbl_cost_round_date.setText("—")
            self.chip_cost_segment.setText("自动分段 v1 · 边界置信度 —")
            self.chip_cost_segment.setToolTip("")
            self.cost_round_timeline.set_rounds([], 0)
            self.cost_daily_chart.set_data([], [], 0)
            self._render_cost_chart_meta(d)
            self.cost_kpi_inflow.set_data("本轮累计净流入", "—", "亿", "", "neutral")
            self.cost_kpi_value.set_data("当前价值", "—", "亿", "", "neutral")
            self.cost_kpi_pnl.set_data("测算浮盈亏", "—", "亿", "", "neutral")
            self.cost_kpi_dev.set_data("成本偏离", "—", "", "", "neutral")
            self.cost_dual_card.set_data("成本偏离 · 双口径", None, None, "")
            self.cost_conf_card.set_data("本轮置信度", None, {}, "低置信", "")
            self.cost_prior_card.set_data("上一轮净流出", "—", "亿", "", "neutral")
            self.cost_reflow_card.set_data("回流比例", None, "")
            self.lbl_cost_obs_1.setText(d.get("reason") or "暂无成本数据（先刷新数据）")
            self.lbl_cost_obs_2.setText("")
            self.cost_table.set_data({}, expanded=set())
            self.lbl_cost_table_meta.setText("0 组 / 0 只")
            return
        rounds = list(d.get("rounds") or [])
        sel = dict(d.get("selected_round") or {})
        cost = dict(d.get("cost") or {})
        beh = dict(d.get("exit_behavior") or {})
        pos = dict(d.get("exit_position") or {})
        sel_idx = int(sel.get("index") or d.get("selected_index") or 0)
        completed = bool(sel.get("completed"))
        order = self._cost_round_order()
        try:
            pos_i = order.index(sel_idx)
        except ValueError:
            pos_i = len(order) - 1
        self.btn_cost_prev.setEnabled(pos_i > 0)
        self.btn_cost_next.setEnabled(pos_i < len(order) - 1)
        self.btn_cost_round.setText(f"第 {sel_idx} 轮")
        self.lbl_cost_round_status.setText("已完成" if completed else "进行中")
        if completed:
            self.lbl_cost_round_status.setStyleSheet(
                f"background:{qss_color(t.surface_alt)}; border:1px solid {qss_color(t.border)};"
                f" color:{qss_color(t.muted)}; border-radius:5px; padding:2px 6px; font-size:10.5px; font-weight:700;")
        else:
            self.lbl_cost_round_status.setStyleSheet(
                f"background:{qss_color(t.accent_soft)}; border:1px solid {qss_color(t.accent_border)};"
                f" color:{qss_color(t.accent)}; border-radius:5px; padding:2px 6px; font-size:10.5px; font-weight:700;")
        self.lbl_cost_round_date.setText(f"{sel.get('start') or '—'} → {sel.get('end') or '—'}")
        manual = bool(d.get("manual_override_active") or sel.get("manual"))
        seg_txt = "手动边界 · 基于自动 v1" if manual else "自动分段 v1"
        self.chip_cost_segment.setText(
            f"{seg_txt} · 边界置信度 {sel.get('boundary_confidence', '—')}")
        bf = sel.get("boundary_factors") if isinstance(sel.get("boundary_factors"), dict) else {}
        if bf:
            self.chip_cost_segment.setToolTip(
                "边界置信度四因子（0-1）：流量强度 "
                f"{bf.get('flow_strength', '—')} · 广度 {bf.get('breadth', '—')} · "
                f"持续度 {bf.get('participation', '—')} · 数据质量 {bf.get('data_quality', '—')}")
        else:
            self.chip_cost_segment.setToolTip("")
        self.cost_round_timeline.set_rounds(rounds, sel_idx)
        self.cost_daily_chart.set_data(d.get("curve") or [], rounds, sel_idx)
        self._render_cost_chart_meta(d)

        groups = list(cost.get("groups") or [])
        etfs = list(cost.get("etfs") or [])
        net = cost.get("net_inflow_yi")
        try:
            net_val = float(net) if net is not None else None
        except (TypeError, ValueError):
            net_val = None
        is_net_out = net_val is not None and net_val <= 0
        cur_val = cost.get("current_value_nav_yi")
        pnl = cost.get("pnl_nav_yi")
        dev = cost.get("cost_dev_nav")
        dev_v = cost.get("cost_dev_vwap")
        n_etf = len(etfs)
        n_group = len(groups)
        self.cost_kpi_inflow.set_data(
            "本轮净流入",
            _fmt_num(net, 2, signed=True) if net is not None else "—", "亿",
            f"{n_etf} 只 · {n_group} 组",
            "positive" if (net or 0) >= 0 else "negative", hint="")
        if is_net_out:
            self.cost_kpi_value.set_data(
                "当前价值", "—", "", "本轮净流出 · 无持仓现值", "neutral", hint="")
        else:
            self.cost_kpi_value.set_data(
                "当前价值",
                _fmt_num(cur_val, 2) if cur_val is not None else "—", "亿",
                "按最新 NAV 估算" if cur_val is not None else "数据不足",
                "neutral", hint="")
        self.cost_kpi_pnl.set_data(
            "测算浮盈亏", _fmt_num(pnl, 2, signed=True) if pnl is not None else "—", "亿",
            "净流出轮次 · 相对现值差" if is_net_out else "份额口径推算",
            "positive" if (pnl or 0) >= 0 else "negative", hint="")
        if is_net_out:
            self.cost_kpi_dev.set_data(
                "成本偏离", "—", "", "本轮净流出 · 成本偏离不适用", "neutral", hint="")
        else:
            self.cost_kpi_dev.set_data(
                "成本偏离", _ratio_pct(dev, 2) if dev is not None else "—", "",
                "NAV 主口径" if dev is not None else "数据不足", 
                "positive" if (dev or 0) >= 0 else "negative", hint="")
        cover_nav = cost.get("nav_coverage_pct")
        if is_net_out:
            self.cost_dual_card.set_data(
                "成本偏离 · 双口径", None, None,
                "本轮净流出 · 双口径成本偏离不适用")
        else:
            self.cost_dual_card.set_data(
                "成本偏离 · 双口径", dev, dev_v,
                f"指数组点位见明细 · 成员可展开" if cover_nav is not None else "指数组点位见明细")
        self.cost_conf_card.set_data(
            "本轮置信度", cost.get("conf_score"), cost.get("conf_factors"),
            str(cost.get("conf_label") or "低置信"),
            f"轮次边界置信度 {sel.get('boundary_confidence', '—')}")
        self.cost_conf_card.setToolTip(
            "四因子：资金强度（本轮振幅/滚动AUM）、参与广度（指数组方向参与占比）、"
            "持续度（阶段同向交易日占比）、证据质量（有效证据覆盖+数据覆盖）；"
            "不再按每日局部证据简单平均。")
        prev_out = cost.get("previous_outflow_yi")
        self.cost_prior_card.set_data(
            "上一轮净流出", _fmt_num(prev_out, 2, signed=True) if prev_out is not None else "—", "亿",
            f"第 {cost.get('previous_round_index')} 轮出货"
            if cost.get("previous_round_index") else "首轮",
            "neutral" if prev_out is None else "negative", hint="")
        reflow_ratio = cost.get("reflux_ratio")
        if is_net_out:
            reflow_foot = "本轮净流出 · 回流比例不适用"
        elif reflow_ratio is None:
            reflow_foot = "首轮/上一轮无出货净流出 · 不适用"
        else:
            reflow_foot = (f"上轮 {_fmt_num(prev_out, 2, signed=True)} 亿"
                           if prev_out is not None else "上轮无出货净流出")
        self.cost_reflow_card.set_data("回流比例", reflow_ratio, reflow_foot)
        self.cost_prior_card.setToolTip("上一轮出货阶段净流出 = 上一轮累计高点→结束日累计回撤金额（不是全周期净额）")

        # 出金行为（三种一起展示：等权中位/P25~P75 + 金额加权 + 样本轮数）
        med = beh.get("median")
        p25 = beh.get("p25")
        p75 = beh.get("p75")
        weighted = beh.get("amount_weighted")
        sample_n = int(beh.get("usable_rounds") or 0)
        warn = bool(beh.get("sample_warn"))
        self._exit_stat_labels["median"].setText(_ratio_pct(med, 1) if med is not None else "—")
        self._exit_stat_labels["median"].setStyleSheet(
            f"color:{qss_color(t.positive if (med or 0) >= 0 else t.negative)};")
        self._exit_stat_labels["range"].setText(
            f"{_ratio_pct(p25, 1) if p25 is not None else '—'} ~ {_ratio_pct(p75, 1) if p75 is not None else '—'}")
        self._exit_stat_labels["weighted"].setText(
            _ratio_pct(weighted, 1) if weighted is not None else "—")
        self._exit_stat_labels["weighted"].setStyleSheet(
            f"color:{qss_color(t.positive if (weighted or 0) >= 0 else t.negative)};")
        self._exit_stat_labels["sample"].setText(
            f"{sample_n} 轮" + (" · 少" if warn else ""))
        self.cost_exit_bar.set_data(med, p25, p75, dev)
        self.lbl_exit_legend_median.setText(
            f"▍ 中位 {_ratio_pct(med, 1) if med is not None else '—'}")
        self.lbl_exit_legend_current.setText(
            f"● 当前轮浮盈 {_ratio_pct(dev, 2) if dev is not None else '—'}")
        self.lbl_exit_sample_note.setText(
            f"样本 {sample_n} 轮（首轮左截断）" + (" · 样本较少" if warn else "")
            + " · 仅作行为参照")
        self.lbl_exit_disclaimer.setText(
            "出货回撤 ≥30% 记为完成轮次 · 出金获利=出货阶段赎回均价÷建仓阶段申购均价−1 · 非投资建议")

        zone = str(pos.get("zone") or "—")
        zone_txt = zone
        self.chip_cost_zone.setText(zone_txt)
        pct = pos.get("percentile")
        if pct is not None:
            self.chip_cost_observe_1.setText(f"浮盈分位 {pct:.0f}%")
            self.chip_cost_observe_1.setVisible(True)
        else:
            self.chip_cost_observe_1.setVisible(False)
        self.chip_cost_observe_2.setText(
            f"置信度 {cost.get('conf_score', '—')} · {cost.get('conf_label', '低置信')}")
        self.lbl_cost_obs_1.setText(
            f"浮盈亏 {_fmt_num(pnl, 2, signed=True) if pnl is not None else '—'} 亿"
            f" · 当前浮盈 {_ratio_pct(dev, 2) if dev is not None else '—'}")
        self.lbl_cost_obs_2.setText(
            f"历史出金中位 {_ratio_pct(med, 1) if med is not None else '—'}；"
            f"当前处于分布 {pct:.0f}% 分位（样本 {sample_n} 轮）。" if pct is not None else
            f"历史出金中位 {_ratio_pct(med, 1) if med is not None else '—'}（样本 {sample_n} 轮）。")

        # 明细表
        self.cost_table.set_data(cost)
        all_members = len([e for e in etfs])
        self.lbl_cost_table_meta.setText(f"{n_group} 组 / {all_members} 只")
        split_n = len(d.get("split_events") or [])
        points = d.get("point_sources") or {}
        fallback_n = sum(1 for v in points.values()
                         if isinstance(v, dict) and v.get("source") == "group_nav_fallback")
        self.lbl_cost_table_meta.setToolTip(
            f"已自动识别调整拆分/折算事件 {split_n} 次；"
            f"指数点位历史源 {max(0, len(points) - fallback_n)} 组，"
            f"成员净值归一化 fallback {fallback_n} 组")
        self.btn_cost_adjust.setEnabled(True)

    def _goto_tab(self, key: str) -> None:
        idx = self._tab_index.get(key)
        if idx is not None:
            self.tabs.setCurrentIndex(idx)

    # ---------------- 数据加载 / 渲染 ----------------
    def apply_theme(self) -> None:
        """主题切换：重建 token 化 QSS 并重绘（救市页自绘/内联色同步刷新）。"""
        self.setStyleSheet(build_etf_flow_qss())
        self._set_tabs_meta(self._base_meta)
        self._render()
        if self._rescue_loaded:
            self._render_rescue()

    def _data_refresh_signature(self) -> tuple:
        """数据/池/回看日期签名（文件 mtime + 状态）；轻量，用于切换页签时判断是否需重算。"""
        pool = self._pool or []
        if not pool:
            try:
                pool = load_pool()
            except Exception:  # noqa: BLE001
                pool = []
        sig: list[float] = []
        for fn in ("etf_flow_pool.json", "etf_flow_sources.json", "etf_flow_quotes.json",
                   "etf_flow_quotes_history.json", "etf_flow_moneyflow.json",
                   "etf_flow_round_overrides.json", "etf_flow_trend_groups.json"):
            try:
                sig.append(float(os.path.getmtime(os.path.join(settings.USER_DATA_DIR, fn))))
            except OSError:
                sig.append(0.0)
        try:
            zones = getattr(get_lake(), "zones", {}) or {}
        except Exception:  # noqa: BLE001
            zones = {}
        ddir = str(zones.get("etf_daily") or "")
        sdir = str(zones.get("etf_share_daily") or "")
        for e in pool:
            if not isinstance(e, dict) or not e.get("enabled", True):
                continue
            code = str(e.get("symbol") or "").strip()
            if not code:
                continue
            for base in (ddir, sdir):
                if not base:
                    sig.append(0.0)
                    continue
                try:
                    sig.append(float(os.path.getmtime(os.path.join(base, f"{code}.parquet"))))
                except OSError:
                    sig.append(0.0)
        # ★2.57 救市监测依赖两融缓存与本地注记文件；两者变化也要触发浅刷新
        try:
            mdir = str(zones.get("margin_daily") or "")
            sig.append(float(os.path.getmtime(os.path.join(mdir, "A_SHARE.parquet")))
                       if mdir else 0.0)
        except OSError:
            sig.append(0.0)
        try:
            sig.append(float(os.path.getmtime(
                os.path.join(settings.USER_DATA_DIR, "rescue_event_notes.json"))))
        except OSError:
            sig.append(0.0)
        return (tuple(sig), str(self._as_of_date or ""),
                str(getattr(self.state, "signal_version", "")))

    def refresh_on_show(self) -> None:
        """交易系统子页切回时调用：数据未变则跳过全量重算（避免同步卡顿）。"""
        try:
            sig = self._data_refresh_signature()
        except Exception:  # noqa: BLE001
            sig = None
        if sig is not None and self._last_refresh_sig is not None and sig == self._last_refresh_sig:
            return
        self.refresh_page()

    def refresh_page(self) -> None:
        _t0 = time.perf_counter()
        try:
            meta = load_pool_overview_and_meta(state=self.state,
                                               as_of_date=self._as_of_date)
        except Exception as exc:  # noqa: BLE001
            meta = {"pool": load_pool(), "overview": {"ok": False, "reason": str(exc)},
                    "receipts": {}, "history_dates": [], "view_dates": [],
                    "latest_view_date": "", "latest_share_date": "",
                    "trading_dates": [], "calendar_dates": [], "coverage": {},
                    "structure": {}, "trend": {}}
        self._pool = list(meta.get("pool") or [])
        self._overview = dict(meta.get("overview") or {})
        self._receipts = dict(meta.get("receipts") or {})
        self._history_dates = list(meta.get("history_dates") or [])
        self._view_dates = list(meta.get("view_dates") or [])
        self._latest_view_date = str(meta.get("latest_view_date") or "")
        self._latest_share_date = str(meta.get("latest_share_date") or "")
        self._trading_dates = list(meta.get("trading_dates") or [])
        self._calendar_dates = list(meta.get("calendar_dates") or [])
        self._coverage = dict(meta.get("coverage") or {})
        self._structure = dict(meta.get("structure") or {})
        self._trend = dict(meta.get("trend") or {})
        if self._as_of_date:
            if self._latest_view_date and self._as_of_date >= self._latest_view_date:
                # 所选日期即最新数据日（如今天）→ 与「回到最新」等价，不进入历史回看
                self._as_of_date = None
            else:
                ov = self._overview
                if ov.get("ok") and ov.get("target_date"):
                    # 回看日期以实际生效日为准（无数据日已向前回退到最近可查看日）
                    self._as_of_date = str(ov.get("target_date"))
        try:
            self._last_refresh_sig = self._data_refresh_signature()
        except Exception:  # noqa: BLE001
            self._last_refresh_sig = None
        # ★2.59：刷新只重算当前页签；非当前的成本/救市页签标记失效，切过去再懒加载，
        # 避免在概览页刷新时同步重算两份重数据（行为结果不变，仅延后计算时机）。
        cost_active = self._is_cost_active()
        rescue_active = self._is_rescue_active()
        if self._cost_loaded and not cost_active:
            self._cost_loaded = False
            self._invalidate_cost_requests()
        if self._rescue_loaded and not rescue_active:
            self._rescue_loaded = False
            self._invalidate_rescue_requests()
        self._render()
        if cost_active and (self._cost_loaded or self._cost_loading):
            self._load_cost_data(round_index=self._cost_selected_round, force=True)
        if rescue_active and (self._rescue_loaded or self._rescue_loading):
            self._load_rescue_data(force=True)
        _cost = time.perf_counter() - _t0
        if _cost > 0.15:                      # 卡顿可观测：日志里直接看到每次刷新的真实耗时
            logger.info("国家队跟踪刷新耗时 %.2fs", _cost)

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
        market = ov.get("market") or {}
        flow_kind = str(market.get("flow_kind") or "none")
        is_history = bool(ov.get("is_history"))
        share_pending = bool(ov.get("share_pending", sm.get("share_pending")))
        share_partial = bool(ov.get("share_partial", sm.get("share_partial")))
        share_complete = bool(ov.get("share_complete", sm.get("share_complete")))
        self.chip_date.setText(f"数据日期 {target or '—'}" + (" · 历史" if is_history else " · 最新"))
        self.chip_date.setToolTip("所有面板统一按该日期显示；份额未披露/缺失显示待披露或 —，不借用其他日期")
        core_total_s = int(sm.get("core_total") or 0)
        if share_pending:
            self.chip_share.setText("份额 待披露")
            self.chip_share.setToolTip("交易所通常 T+1 披露；当日暗线（份额/信号）显示待披露")
        elif share_partial:
            self.chip_share.setText(f"份额 部分 {sm.get('core_valid', 0)}/{core_total_s}")
            self.chip_share.setToolTip("部分成分份额已披露；暂不评分，份额合计仅含已有成分")
        elif share_complete:
            self.chip_share.setText("份额 已确认")
            self.chip_share.setToolTip("当日份额已覆盖核心池，暗线评分可用")
        else:
            self.chip_share.setText("份额 数据不足")
            self.chip_share.setToolTip("缺少份额/前一份额，无法计算净申购")
        enabled_n = sum(1 for e in self._pool if e.get("enabled", True))
        cov = sm.get("coverage")
        core_total = core_total_s
        core_listed = int(sm.get("core_listed") or core_total)
        core_pool = int(sm.get("core_pool_total") or core_total)
        if core_total:
            if share_pending:
                self.chip_cov.setText(
                    f"核心 {core_total} 只 · 盘面覆盖 {market.get('core_valid', 0)}/{core_total}")
                self.chip_cov.setToolTip("份额待披露；明线盘面/量价按同一数据日计算")
            elif core_pool and core_listed < core_pool:
                self.chip_cov.setText(
                    f"核心覆盖 {sm.get('core_valid', 0)}/{core_listed} · 当时上市 {core_listed}/{core_pool}")
                self.chip_cov.setToolTip("历史回看按当时已上市核心成分计算覆盖与评分")
            elif not share_complete:
                self.chip_cov.setText(f"份额覆盖 {sm.get('core_valid', 0)}/{core_total} · 未齐")
                self.chip_cov.setToolTip("份额未齐时暂不评分")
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
            "pending": ("份额待披露", t.surface_alt, t.border, t.muted),
            "partial": ("份额未齐", t.warning_soft, t.warning_border, t.warning),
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
        if share_pending:
            sig_tip = f"数据日 {target} 份额尚未披露（交易所通常 T+1），暂不评分；明线盘面/量价均已按 {target} 对齐"
        elif share_partial:
            sig_tip = f"数据日 {target} 份额仅部分披露（{sm.get('core_valid', 0)}/{core_total}），暂不评分"
        elif share_complete:
            sig_tip = f"信号统一基于数据日 {target} 的份额与量价（不使用其他日期数据）"
        else:
            sig_tip = f"数据日 {target or '—'} 缺少可计算份额净申购的数据"
        self.lbl_verdict.setToolTip(sig_tip)
        self.lbl_desc.setToolTip(sig_tip)
        self.gauge.setToolTip(sig_tip)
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
        elif state in ("neutral", "pending", "partial"):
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

        # 指标卡：全部使用同一数据日 D（summary 已统一按 D 计算，不混日期）
        items = ov.get("items") or []
        core_n = core_total or sum(1 for it in items if it.get("group") == "core")
        short_date = target[5:10] if len(target) >= 10 else (target or "—")
        if share_pending:
            meta_txt = f"数据日 {target} · 份额待披露（仅明线盘面/量价）"
        elif share_partial:
            meta_txt = f"数据日 {target} · 份额部分披露（暂不评分）"
        elif is_history:
            meta_txt = f"数据日 {target} · 历史回看（全部同日期）"
        else:
            meta_txt = f"数据日 {target} · 全部同日期对齐"
        self.lbl_cards_title.setText(f"核心指标 · 数据日 {target or '—'}")
        self.lbl_cards_meta.setText(meta_txt)
        show_share_btn = bool(share_pending and self._latest_share_date
                              and self._latest_share_date != target)
        self.btn_share_confirmed.setText(
            f"查看最近份额确认日 {self._latest_share_date} →" if show_share_btn else "")
        self.btn_share_confirmed.setVisible(show_share_btn)
        total = sm.get("total_amount_yi")
        avg20 = sm.get("avg20_amount_yi")
        ratio = sm.get("volume_ratio")
        self.card_amount.lbl_hint.setText(f"数据日 {short_date} · 核心 {core_n} 只")
        self.card_amount.set_data(
            _fmt_num(total, 1), "亿",
            f"20 日均 {_fmt_num(avg20, 0)} 亿" if avg20 is not None else "20 日均 —",
            bar_ratio=(min(1.0, (total or 0) / (avg20 * 2)) if avg20 else None),
            color=t.accent)
        self.card_ratio.lbl_hint.setText(f"数据日 {short_date} · 阈值 1.8×")
        self.card_ratio.set_data(
            f"{ratio:.2f}" if ratio is not None else "—", "×",
            "1.8× 以上为放量门槛",
            bar_ratio=(min(1.0, (ratio or 0) / 3.0) if ratio is not None else None),
            color=(t.heat if (ratio is not None and ratio >= 1.8) else t.accent))
        active = sm.get("active_net_buy_yi")
        proxy = sm.get("em_main_net_yi")
        if flow_kind == "em_main_proxy":
            self.card_active.lbl_title.setText("主力净流入·代理")
            self.card_active.lbl_hint.setText(f"数据日 {short_date} · 代理口径")
            card_flow_val = proxy
            active_foot = "东财超大单+大单 · 订单拆分口径代理，非外盘−内盘"
        else:
            self.card_active.lbl_title.setText("主动净买入")
            self.card_active.lbl_hint.setText(f"数据日 {short_date} · 外盘−内盘")
            card_flow_val = active
            if flow_kind == "active":
                active_foot = "外盘−内盘推算 · 不进主评分"
            elif share_pending:
                active_foot = "该日行情快照无外盘/内盘 · 请刷新数据"
            else:
                active_foot = "该日无主动净买入/主力资金历史源"
        self.card_active.set_data(
            _fmt_num(card_flow_val, 1, signed=True), "亿",
            active_foot,
            bar_ratio=(min(1.0, abs(card_flow_val) / 80.0) if card_flow_val is not None else None),
            color=(t.positive if (card_flow_val is not None and card_flow_val > 0)
                   else (t.negative if (card_flow_val is not None and card_flow_val < 0) else t.muted)),
            tone=("pos" if (card_flow_val is not None and card_flow_val > 0)
                  else ("neg" if (card_flow_val is not None and card_flow_val < 0) else "muted")))
        wpct = sm.get("weighted_pct")
        self.card_pct.lbl_hint.setText(f"数据日 {short_date} · 规模加权")
        self.card_pct.set_data(
            _fmt_pct(wpct, 2) if wpct is not None else "—", "",
            "按最近披露份额 × 当日价格加权",
            bar_ratio=(min(1.0, abs(wpct) / 5.0) if wpct is not None else None),
            color=(t.positive if (wpct is not None and wpct >= 0)
                   else (t.negative if wpct is not None else t.muted)),
            tone=("pos" if (wpct is not None and wpct >= 0)
                  else ("neg" if wpct is not None else "muted")))

        # 明暗对照卡（同一数据日）：明线二级盘面 vs 暗线一级申赎 + 自动判读
        self._render_dual_track(ov, market, target)

        # 三榜（统一数据日 D；标题/口径固定，不随日期切换口径）
        self.rank_volume.setToolTip(f"数据日 {target or '—'}：成交额 ÷ 前 20 日均额（明线量价）")
        self.rank_flow.setToolTip(
            f"数据日 {target or '—'}：份额净申购（Δ份额×净值，暗线）；"
            "只展示份额口径，不会切换成主动净买入")
        flow_kind_rank = str(ov.get("rank_flow_kind") or "none")
        if flow_kind_rank == "share":
            self.rank_flow.set_header("资金申购排行榜", "份额净申购（亿元）· 正值 = 净申购 · 暗线")
            flow_empty = "暂无份额净申购数据（先刷新）"
        elif flow_kind_rank == "share_partial":
            self.rank_flow.set_header("资金申购排行榜", "份额仅部分披露 · 暂不排名 · 暗线")
            flow_empty = "份额未齐，暂不计算申购排行"
        elif flow_kind_rank == "share_pending":
            self.rank_flow.set_header("资金申购排行榜", "份额待披露（交易所 T+1）· 暗线")
            flow_empty = "份额待披露，暂无申购排行"
        else:
            self.rank_flow.set_header("资金申购排行榜", "份额数据不足 · 暗线")
            flow_empty = "份额数据不足，暂无申购排行"
        market_kind = str(ov.get("rank_market_kind") or "none")
        if market_kind == "active":
            self.rank_market.setToolTip(
                f"数据日 {target or '—'}：主动净买入（外盘−内盘推算，明线二级市场买盘）")
            self.rank_market.set_header("明线资金排行榜", "主动净买入（亿元）· 外盘−内盘")
            market_empty = "该日暂无主动净买入数据"
        elif market_kind == "em_main_proxy":
            self.rank_market.setToolTip(
                f"数据日 {target or '—'}：东财主力净流入（超大单+大单，订单拆分口径代理，"
                "不是外盘−内盘；仅当无真实外盘−内盘时作为历史明线代理）")
            self.rank_market.set_header(
                "明线资金排行榜", "主力净流入（代理）· 非外盘−内盘")
            market_empty = "该日暂无主力资金代理数据"
        else:
            self.rank_market.setToolTip(
                f"数据日 {target or '—'}：无主动净买入/主力资金历史源；明线仅展示量价")
            self.rank_market.set_header(
                "明线资金排行榜", "无主动净买入/主力资金历史源")
            market_empty = "该日暂无明线资金排行（仅有量价）"
        self.rank_volume.set_rows(
            ov.get("rank_volume") or [],
            formatter=lambda v: f"{v:.2f}×", hot=1.8,
            empty_text=("份额待披露；放量榜需行情/日线成交额（先刷新）"
                        if share_pending and total is None else "暂无放量数据（先刷新）"))
        self.rank_flow.set_rows(
            ov.get("rank_flow") or [],
            formatter=lambda v: f"{v:+.2f}亿", diverging=True,
            empty_text=flow_empty)
        self.rank_market.set_rows(
            ov.get("rank_market") or [],
            formatter=lambda v: f"{v:+.2f}亿", diverging=True,
            empty_text=market_empty)

        # 核心池速览前 6（同一数据日 D；有成交额/盘面/份额任一即可展示）
        core = [it for it in items if it.get("group") == "core"
                and (it.get("amount_yi") is not None or it.get("pct") is not None
                     or it.get("share_date") or it.get("active_net_buy_yi") is not None
                     or it.get("em_main_net_yi") is not None)]
        core.sort(key=lambda x: x.get("amount_yi") or 0, reverse=True)
        self.snapshot_model.set_items(core[:6])
        core_total = sum(1 for it in items if it.get("group") == "core")
        self.lbl_snap_meta.setText(
            f"数据日 {target or '—'} · 按成交额前 6 · 共 {core_total} 只核心成分")
        self.snapshot_table._after_reset()

        # 明细
        self.detail_model.set_items(items)
        self._refresh_group_labels()
        self._update_detail_count()
        if share_pending:
            self.lbl_detail_foot.setText(
                f"数据日 {target}：份额列显示「待披露」（交易所 T+1）；成交额/放量/涨跌/主动净买入同为 {target}。"
                "缺失字段显示 —，不补 0。")
        elif flow_kind == "em_main_proxy":
            self.lbl_detail_foot.setText(
                f"数据日 {target} 无外盘−内盘历史快照：主动净买入显示 —；"
                "「主力净流入·代」列为东财超大单+大单口径代理，非外盘−内盘。")
        elif is_history:
            self.lbl_detail_foot.setText(
                f"历史回看：所有列统一按 {target}；缺失字段显示 —，不补 0。")
        else:
            self.lbl_detail_foot.setText(
                f"所有列统一按数据日 {target or '—'}；缺失字段显示 —，不补 0。")
        self._render_sources(ov)
        self._render_source_coverage()
        notes = ov.get("notes") or []
        self.lbl_notes.setText("　".join(str(n) for n in notes))
        self.lbl_notes.setVisible(bool(notes))
        self._update_history_button()
        self._render_structure()
        self._render_trend()
        if self._cost_loaded:
            self._render_cost()

    def _render_dual_track(self, ov: dict, market: dict, target: str) -> None:
        """明暗对照卡（同一数据日 D）：左=明线二级盘面，右=暗线一级申赎，底部判读。"""
        sig = ov.get("signal") or {}
        sm = ov.get("summary") or {}
        mk = market or {}
        d = target or str(mk.get("date") or "")
        flow_kind = str(mk.get("flow_kind") or "none")
        flow_val = mk.get("flow_value_yi")
        share_pending = bool(ov.get("share_pending", sm.get("share_pending")))
        share_partial = bool(ov.get("share_partial", sm.get("share_partial")))
        share_complete = bool(ov.get("share_complete", sm.get("share_complete")))
        # ---- 明线（同一数据日 D）----
        line_parts: list[str] = []
        if mk.get("total_amount_yi") is not None:
            line_parts.append(f"成交额 {mk['total_amount_yi']:.1f} 亿")
        if mk.get("volume_ratio") is not None:
            line_parts.append(f"放量 {mk['volume_ratio']:.2f}×")
        if mk.get("weighted_pct") is not None:
            line_parts.append(f"加权涨跌 {_fmt_pct(mk['weighted_pct'])}")
        if mk.get("avg_amplitude_pct") is not None:
            line_parts.append(f"加权振幅 {mk['avg_amplitude_pct']:.2f}%")
        light: dict = {
            "date_text": f"数据日 {d}" if d else "数据日 —",
            "badge": "", "tone": "muted", "unit": "亿",
            "value_text": "—", "sub": "", "line": " · ".join(line_parts), "top": "",
        }
        rank = mk.get("rank_flow") or []
        if flow_kind == "active":
            tone = ("pos" if (flow_val is not None and flow_val > 0)
                    else ("neg" if (flow_val is not None and flow_val < 0) else "muted"))
            top = ""
            if rank:
                top = "主动净买入前三：" + " · ".join(
                    f"{r.get('name') or r.get('symbol')} {float(r.get('value') or 0):+.1f}亿"
                    for r in rank[:3])
            light.update({
                "badge": "外盘−内盘",
                "tone": tone,
                "value_text": _fmt_num(flow_val, 1, signed=True),
                "sub": (f"主动净买入（外盘−内盘推算）· 覆盖 "
                        f"{mk.get('active_net_buy_count', 0)}/{mk.get('core_total', 0)} 只"),
                "top": top,
            })
        elif flow_kind == "em_main_proxy":
            tone = ("pos" if (flow_val is not None and flow_val > 0)
                    else ("neg" if (flow_val is not None and flow_val < 0) else "muted"))
            top = ""
            if rank:
                top = "主力净流入(代理)前三：" + " · ".join(
                    f"{r.get('name') or r.get('symbol')} {float(r.get('value') or 0):+.1f}亿"
                    for r in rank[:3])
            light.update({
                "badge": "主力代理",
                "tone": tone,
                "value_text": _fmt_num(flow_val, 1, signed=True),
                "sub": "主力净流入（东财超大单+大单）· 订单拆分口径代理，非外盘−内盘",
                "top": top,
            })
        else:
            light.update({
                "badge": "仅量价",
                "sub": ("该日行情快照未含外盘/内盘（请刷新数据）"
                        if share_pending else "该日无主动净买入/主力资金历史源，仅展示量价"),
            })

        # ---- 暗线（同一数据日 D）----
        if share_pending:
            dark = {
                "date_text": f"数据日 {d}" if d else "数据日 —",
                "badge": "待披露", "tone": "muted", "unit": "亿",
                "value_text": "—",
                "sub": "份额/净值尚未披露（交易所通常 T+1）",
                "line": "待披露后自动评估信号；不借用前一交易日",
                "top": "",
            }
        elif not share_complete and not share_partial:
            dark = {
                "date_text": f"数据日 {d}" if d else "数据日 —",
                "badge": "数据不足", "tone": "muted", "unit": "亿",
                "value_text": "—",
                "sub": "缺少份额/前一份额，无法计算净申购",
                "line": "暂不评分", "top": "",
            }
        else:
            net = sm.get("net_subscription_yi")
            ratio = sm.get("net_subscription_ratio")
            tone_d = ("pos" if (net is not None and net > 0)
                      else ("neg" if (net is not None and net < 0) else "muted"))
            sub_parts = ["Δ份额×净值 · 交易所 T+1 披露"]
            if ratio is not None:
                sub_parts.append(f"占成交额 {_ratio_pct(ratio)}")
            line_d: list[str] = []
            if sm.get("volume_ratio") is not None:
                line_d.append(f"放量 {sm['volume_ratio']:.2f}×")
            if sm.get("net_subscription_20d_ratio") is not None:
                line_d.append(f"20日 {_ratio_pct(sm['net_subscription_20d_ratio'])}")
            if sm.get("breadth_flow") is not None:
                line_d.append(f"广度 {sm['breadth_flow'] * 100:.0f}%")
            if sig.get("verdict"):
                line_d.append(f"信号：{sig.get('verdict')}")
            top_d = ""
            if share_complete:
                rank_flow = ov.get("rank_flow") or []
                if rank_flow and str(ov.get("rank_flow_kind") or "") == "share":
                    top_d = "份额净申购前三：" + " · ".join(
                        f"{r.get('name') or r.get('symbol')} {float(r.get('value') or 0):+.1f}亿"
                        for r in rank_flow[:3])
            dark = {
                "date_text": f"数据日 {d}" if d else "数据日 —",
                "badge": ("历史" if ov.get("is_history") else "已确认") if share_complete
                         else f"部分 {sm.get('core_valid', 0)}/{sm.get('core_total', 0)}",
                "tone": tone_d,
                "unit": "亿",
                "value_text": _fmt_num(net, 1, signed=True),
                "sub": " · ".join(sub_parts),
                "line": " · ".join(line_d),
                "top": top_d,
            }
        cross = ov.get("cross") or {"tone": "muted", "title": "明暗对照", "desc": ""}
        self.dual_track.set_data(light, dark, cross)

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

    # ---------------- M2：渲染 ----------------
    def _render_structure(self) -> None:
        t = theme_tokens()
        data = self._structure or {}
        sm = data.get("summary") or {}
        daily = list(data.get("daily") or [])
        if not data.get("ok") or not daily:
            self.struct_card_amt.set_data("20 日合计成交额", "—", unit="亿",
                                          foot="暂无足够历史数据", tone="accent")
            self.struct_card_net.set_data("20 日净申购（主口径）", "—", unit="亿",
                                          foot="份额净申购 =（期末份额−期初份额）×净值")
            self.struct_card_ratio.set_data("占成交额", "—", foot="20 日净申购 ÷ 20 日成交额（中线=0）")
            self.struct_card_att.set_pill("资金态度", "● —", "neutral",
                                          foot="按 20 日占比分档")
            self.struct_table.setVisible(False)
            self.struct_table.setRowCount(0)
            self.lbl_struct_empty.setVisible(True)
            return
        self.struct_table.setVisible(True)
        self.lbl_struct_empty.setVisible(False)
        days = int(sm.get("days") or len(daily))
        target = str(data.get("target_date") or "")
        self.lbl_struct_meta.setText(f"最近 {days} 个交易日累计 · 截至 {target or '—'}")

        amount = sm.get("amount_yi")
        avg = sm.get("avg_daily_yi")
        self.struct_card_amt.set_data(
            "20 日合计成交额", _fmt_num(amount, 0), unit="亿",
            foot=f"日均 {_fmt_num(avg, 1)} 亿 · {days} 个交易日",
            tone="accent")
        net = sm.get("net_yi")
        net_tone = "positive" if (net is not None and float(net) >= 0) else (
            "negative" if net is not None else "neutral")
        self.struct_card_net.set_data(
            "20 日净申购（主口径）", _fmt_num(net, 1, signed=True), unit="亿",
            foot="份额净申购 =（期末份额−期初份额）×净值",
            tone=net_tone, arrow=("▲" if (net is not None and float(net) >= 0)
                                  else ("▼" if net is not None else "")),
            value_tone=net_tone)
        ratio = sm.get("ratio")
        ratio_pct = (float(ratio) * 100.0) if ratio is not None else None
        ratio_tone = "positive" if (ratio_pct is not None and ratio_pct >= 0) else (
            "negative" if ratio_pct is not None else "neutral")
        self.struct_card_ratio.set_data(
            "占成交额", _fmt_pct(ratio_pct, 2) if ratio_pct is not None else "—",
            foot="20 日净申购 ÷ 20 日成交额（中线=0）",
            tone=ratio_tone, arrow=("▲" if (ratio_pct is not None and ratio_pct >= 0)
                                    else ("▼" if ratio_pct is not None else "")),
            value_tone=ratio_tone, meter=ratio, meter_scale=0.40)
        att = str(sm.get("attitude") or "—")
        att_tone = str(sm.get("attitude_tone") or "neutral")
        arrow = {"positive": "▲", "negative": "▼"}.get(att_tone, "●")
        self.struct_card_att.set_pill(
            "资金态度", f"{arrow} {att}", att_tone,
            foot="按 20 日占比分档（≥+2% / ≤-5%）")
        self.struct_card_att.setToolTip(
            "按 20 日净申购 / 成交额分档：≥+2% 持续净申购；-1%~+2% 基本平衡；"
            "-5%~-1% 小幅净赎回；≤-5% 大幅净赎回")

        rows = list(reversed(daily))
        self.struct_table.setRowCount(len(rows))
        max_amt = max((abs(float(r.get("amount_yi") or 0)) for r in rows), default=1.0) or 1.0
        max_net = max((abs(float(r.get("net_yi") or 0)) for r in rows), default=1.0) or 1.0
        for idx, r in enumerate(rows):
            date = str(r.get("date") or "")
            # 日期 + 最新标签
            w0 = QWidget()
            h0 = QHBoxLayout(w0)
            h0.setContentsMargins(8, 0, 4, 0)
            h0.setSpacing(6)
            h0.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            lbl_date = QLabel(date)
            lbl_date.setObjectName("EtfM2Date")
            h0.addWidget(lbl_date)
            if idx == 0:
                lbl_new = QLabel("最新")
                lbl_new.setObjectName("EtfM2LatestTag")
                h0.addWidget(lbl_new)
            h0.addStretch(1)
            self.struct_table.setCellWidget(idx, 0, w0)

            # 合计成交额：条形 + 数值
            amt = r.get("amount_yi")
            w1 = QWidget()
            h1 = QHBoxLayout(w1)
            h1.setContentsMargins(4, 0, 8, 0)
            h1.setSpacing(10)
            bar_amt = MiniBar(width=120, height=8)
            if amt is not None:
                bar_amt.set_value(max(0.02, min(1.0, abs(float(amt)) / max_amt)),
                                  t.accent_border)
            else:
                bar_amt.set_value(0.0, t.track)
            h1.addWidget(bar_amt)
            h1.addStretch(1)
            lbl_amt = QLabel(f"{_fmt_num(amt, 1)} 亿" if amt is not None else "—")
            lbl_amt.setObjectName("EtfM2Amount")
            lbl_amt.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            h1.addWidget(lbl_amt)
            self.struct_table.setCellWidget(idx, 1, w1)

            # 净申购：箭头 + 数值 + 红绿强度条
            net_v = r.get("net_yi")
            tone = ("pos" if (net_v is not None and float(net_v) >= 0)
                    else ("neg" if net_v is not None else "muted"))
            color = {"pos": t.positive, "neg": t.negative, "muted": t.muted}[tone]
            w2 = QWidget()
            h2 = QHBoxLayout(w2)
            h2.setContentsMargins(4, 0, 8, 0)
            h2.setSpacing(6)
            h2.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            h2.addStretch(1)
            lbl_arrow = QLabel("▲" if tone == "pos" else ("▼" if tone == "neg" else ""))
            lbl_arrow.setObjectName("EtfM2NetArrow")
            lbl_arrow.setStyleSheet(f"color:{qss_color(color)};")
            lbl_arrow.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            h2.addWidget(lbl_arrow)
            lbl_net = QLabel(f"{_fmt_num(net_v, 1, signed=True)} 亿" if net_v is not None else "—")
            lbl_net.setObjectName("EtfM2NetVal")
            lbl_net.setMinimumWidth(94)
            lbl_net.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lbl_net.setStyleSheet(f"color:{qss_color(color)};")
            h2.addWidget(lbl_net)
            bar_net = MiniBar(width=58, height=7)
            if net_v is not None:
                bar_net.set_value(max(0.02, min(1.0, abs(float(net_v)) / max_net)), color)
            else:
                bar_net.set_value(0.0, t.track)
            h2.addWidget(bar_net)
            self.struct_table.setCellWidget(idx, 2, w2)

            # 占比：红绿 + 高亮胶囊
            ratio_v = r.get("ratio")
            pct = (float(ratio_v) * 100.0) if ratio_v is not None else None
            r_tone = ("pos" if (pct is not None and pct >= 0)
                      else ("neg" if pct is not None else "muted"))
            r_color = {"pos": t.positive, "neg": t.negative, "muted": t.muted}[r_tone]
            w3 = QWidget()
            h3 = QHBoxLayout(w3)
            h3.setContentsMargins(4, 0, 8, 0)
            h3.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            h3.addStretch(1)
            lbl_ratio = QLabel(_fmt_pct(pct, 2) if pct is not None else "—")
            lbl_ratio.setObjectName("EtfM2Ratio")
            lbl_ratio.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_ratio.setFixedHeight(26)
            lbl_ratio.setMinimumWidth(74)
            hot = pct is not None and abs(float(ratio_v)) >= 0.20
            bg = (t.positive_soft if r_tone == "pos" else t.negative_soft) if hot else "transparent"
            border = (t.positive_border if r_tone == "pos" else t.negative_border) if hot else "transparent"
            lbl_ratio.setStyleSheet(
                f"color:{qss_color(r_color)}; background:{qss_color(bg)};"
                f" border:1px solid {qss_color(border)}; border-radius:7px; padding:0 6px;")
            h3.addWidget(lbl_ratio)
            self.struct_table.setCellWidget(idx, 3, w3)
            self.struct_table.setRowHeight(idx, 38)
        self.struct_table.setFixedHeight(34 + len(rows) * 38 + 6)

    def _render_trend(self) -> None:
        t = theme_tokens()
        view = build_trend_groups(self._trend or {}, self._trend_groups,
                                  self._trend_range)
        self._trend_view = view
        core = view.get("core") or {}
        dates = list(view.get("dates") or [])
        days = int(core.get("days") or len(dates))
        net = core.get("net_yi")
        amt = core.get("amount_yi")
        chg = core.get("share_change_pct")
        net_tone = "positive" if (net is not None and float(net) >= 0) else (
            "negative" if net is not None else "neutral")
        self.trend_card_net.set_data(
            "区间累计净申购", _fmt_num(net, 1, signed=True), unit="亿",
            foot=f"核心池 · {days} 个交易日累计",
            tone=net_tone, arrow=("▲" if (net is not None and float(net) >= 0)
                                  else ("▼" if net is not None else "")),
            value_tone=net_tone)
        self.trend_card_amt.set_data(
            "区间合计成交额", _fmt_num(amt, 0), unit="亿",
            foot=f"日均 {_fmt_num((float(amt) / days) if (amt is not None and days) else None, 1)} 亿",
            tone="accent")
        chg_tone = "positive" if (chg is not None and float(chg) >= 0) else (
            "negative" if chg is not None else "neutral")
        self.trend_card_share.set_data(
            "核心池份额变化", _fmt_pct(chg, 1) if chg is not None else "—",
            foot=f"期初 {_fmt_num(core.get('shares_start'), 0)} 亿份 → "
                 f"期末 {_fmt_num(core.get('shares_end'), 0)} 亿份",
            tone=chg_tone, arrow=("▲" if (chg is not None and float(chg) >= 0)
                                  else ("▼" if chg is not None else "")),
            value_tone=chg_tone)

        self.chip_trend_range.setText(
            f"{dates[0]} ~ {dates[-1]}" if dates else "—")
        self.chip_trend_base.setText(f"基期 {dates[0]} = 100" if dates else "基期 —")
        chart_series: list[dict] = []
        view_series = list(view.get("series") or [])
        while self.trend_legend_lay.count():
            item = self.trend_legend_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        for s in view_series:
            key = str(s.get("key") or "")
            color = getattr(t, str(s.get("color_token") or "chart_1"), t.chart_1)
            chart_series.append({
                "key": key,
                "name": str(s.get("name") or key),
                "color": color,
                "dash": str(s.get("dash") or "solid"),
                "values": list(s.get("values") or []),
            })
            latest = s.get("latest")
            chg_pct = s.get("change_pct")
            latest_text = (f"{_fmt_num(latest, 1)}（{_fmt_pct(chg_pct, 1)}）"
                           if latest is not None else "—")
            leg = TrendLegendItem(
                key, str(s.get("name") or key), color,
                str(s.get("dash") or "solid"), latest_text,
                hidden=key in self._trend_hidden)
            leg.clicked.connect(self._toggle_trend_group)
            self.trend_legend_lay.addWidget(leg)
        self.trend_legend_lay.addStretch(1)
        self.trend_chart.set_data(dates, chart_series)
        self.trend_chart.set_hidden(self._trend_hidden)
        self.lbl_trend_readout.setText("移动鼠标查看各曲线读数")
        names = [str(g.get("name") or g.get("key") or "") for g in self._trend_groups]
        if names:
            self.lbl_trend_groups.setText(
                f"分组（{len(names)} 组）：" + " / ".join(names))
        else:
            self.lbl_trend_groups.setText("尚未定义分组，点击「编辑分组…」新建")

    def _on_trend_range(self, key: str) -> None:
        self._trend_range = 0 if key == "all" else int(key)
        self._render_trend()

    def _toggle_trend_group(self, key: str) -> None:
        if key in self._trend_hidden:
            self._trend_hidden.discard(key)
        else:
            self._trend_hidden.add(key)
        self._render_trend()

    def _on_trend_hover(self, date: str, items) -> None:
        if not date:
            self.lbl_trend_readout.setText("移动鼠标查看各曲线读数")
            return
        parts = [str(date)]
        for name, val, _color in (items or []):
            parts.append(f"{name} {val}")
        self.lbl_trend_readout.setText("　".join(parts))

    def _edit_trend_groups(self) -> None:
        pool = [{"symbol": p.get("code"), "name": p.get("name"),
                 "index": p.get("index")}
                for p in (self._trend.get("pool") or []) if p.get("code")]
        if not pool:
            pool = [dict(e) for e in (self._pool or []) if e.get("symbol")]
        dlg = TrendGroupEditDialog(self._trend_groups, pool, parent=self)
        if dlg.exec():
            self._trend_groups = dlg.saved_groups()
            valid_keys = {str(g.get("key") or "") for g in self._trend_groups}
            self._trend_hidden = {k for k in self._trend_hidden if k in valid_keys}
            self._render_trend()
            self._set_tabs_meta("资金走势分组已更新")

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
        self._goto_tab("detail")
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

    def _apply_history_date(self, new_date: str | None,
                            needs_backfill: bool = False) -> None:
        """应用历史弹窗选择：最新数据日（含今天）与「回到最新」等价；其余进入历史回看。"""
        if needs_backfill and new_date:
            self.start_backfill(new_date)
            return
        if not new_date or (self._latest_view_date and new_date >= self._latest_view_date):
            new_date = None
        if new_date != self._as_of_date:
            self._as_of_date = new_date
            self.refresh_page()
        self._update_history_button()

    def _goto_last_share_confirmed(self) -> None:
        if (self._latest_share_date
                and self._latest_share_date != str(self._overview.get("target_date") or "")):
            self._apply_history_date(self._latest_share_date)

    def open_history_dialog(self) -> None:
        if (self._backfill_worker is not None and self._backfill_worker.isRunning()):
            return
        dates = sorted(set(self._history_dates)
                       | ({self._latest_view_date} if self._latest_view_date else set()))
        dlg = HistoryDateDialog(
            self, dates, current=self._as_of_date,
            trading_dates=self._trading_dates,
            calendar_dates=self._calendar_dates,
            latest_view_date=self._latest_view_date)
        accepted = dlg.exec()
        if dlg.wants_batch():
            self.open_batch_backfill()
            return
        if accepted:
            self._apply_history_date(dlg.selected_date(), dlg.needs_backfill())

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
            if self._latest_view_date and target >= self._latest_view_date:
                self._as_of_date = None
            else:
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
        self.cancel_rescue_refresh()
        self.cancel_page_loads(True)
        super().closeEvent(event)

    def shutdown(self) -> None:
        self.cancel_refresh()
        self.cancel_backfill()
        self.cancel_range_backfill(True)
        self.cancel_rescue_refresh()
        self.cancel_page_loads(True)
