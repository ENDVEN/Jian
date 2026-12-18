# ui/main_window.py
import json
import logging
import os
from collections.abc import Mapping
from datetime import datetime
from PyQt6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout,
                             QVBoxLayout, QPushButton, QFrame, QStackedWidget,
                             QDialog, QMessageBox, QFileDialog, QLabel,
                             QApplication, QLayout, QSizeGrip)
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtCore import QEvent, QEventLoop, Qt, QThread, QTimer, QUrl

from config import settings
from core.analyzer import TradeAnalyzer
from core.engine import DataEngine
from core.preferences import preferences      # ★1.61 §7-B16：浮窗界面态（hub_ui）
from core.updater import UpdateCheckerThread
# P7：函数配方互送用的纯函数（把各种形态的"函数段"统一成页面各自要的形状）
from data.formula_store import (get_formula_store, segments_as_texts,
                                segments_as_tuples)

from ui.download_hub import DownloadHub
from ui.widgets.download_bar import DownloadBar
from ui.widgets.download_queue_panel import (DOWNLOAD_PANEL_GAP_BOTTOM,
                                             DOWNLOAD_PANEL_GAP_RIGHT,
                                             DownloadQueuePanel)
from ui.views.dashboard import DashboardView
from ui.views.records import RecordsView
from ui.views.review import ReviewView
from ui.views.trading_desk import TradingDeskView
from ui.views.backtest_module import BacktestModule
from ui.views.trading_system import TradingSystemView  # ★2.30 / ETF-FLOW-TOPIC：交易系统（一级）
from ui.views.portfolio_view import PortfolioView   # ★1.85 / §7-B17 P0：组合页（一级）
from ui.views.data_manager import DataManagerView
from ui.views.formula_hub import FormulaHubView   # ★1.61 / §7-B16：函数总库（左轨第 6 项）
from ui.widgets.formula_hub_panel import (HUB_PANEL_GAP_RIGHT, HUB_PANEL_MIN_H,
                                          HUB_PANEL_TOP, FormulaHubPanel)
from ui.widgets.hub_float_list import FN_KIND   # ★H7：浮窗列表里"函数行"的类型标记
from data.hub_assets import asset_texts

# 【高内聚、低耦合的体现】：从各自独立的文件中按需引入模块
from ui.dialogs.list_manager import ListManagerDialog
from ui.dialogs.manual_entry import ManualEntryDialog
from ui.dialogs.import_futures import FuturesImportDialog
from ui.views.settings_view import SettingsView      # ★v6.73 / §7-B13 S2-0：设置页（S2 双栏）
from PyQt6.QtGui import QFontMetrics                 # ★1.71 / §11.5-130：导航前缀宽度对齐（实测字宽）
from ui.widgets.styles import apply_ui_font           # ★1.69 / §10-15：界面字体唯一出口

logger = logging.getLogger(__name__)

# ★2.11 退出治理：没有 cancel() 且超时未退的 QThread 只摘 parent、不销毁，
#   由模块级列表持有到进程退出，杜绝 "QThread: Destroyed while thread is still running"。
_SHUTDOWN_ORPHAN_THREADS: list[QThread] = []

# ★1.61 / §7-B16 护栏6：函数总库浮窗的界面态偏好键（唯一真源 = `core.preferences.DEFAULTS`）。
#   内容 = {"offset": [dx, dy], "open": bool, "asset_id": str}；**只存界面态，不存函数内容**。
HUB_UI_KEY = 'hub_ui'

# ★2.03 / ARCH-PERF P0-1：**页面路由表与惰性工厂**
#   构造期只建首屏（overview）；其余页首次切到/首次被访问才建。
#   顺序 = 旧版 `content_area.addWidget(...)` 的顺序（保持索引语义不变）。
_PAGE_ORDER = ("overview", "records", "review", "market", "backtest",
               "trading_system", "portfolio", "hub", "data", "settings")

_PAGE_FACTORIES = {
    "overview": lambda win: DashboardView(win),
    "records": lambda win: RecordsView(win),
    "review": lambda win: ReviewView(win),
    # ⚠ 属性/键仍叫 market（导航第 4 页的历史名字），实现是 P8 行情工作台
    "market": lambda win: TradingDeskView(win),
    "backtest": lambda win: BacktestModule(win),
    # ★2.30 / ETF-FLOW-TOPIC：交易系统（一级大类；子分类可排序）
    "trading_system": lambda win: TradingSystemView(win),
    "portfolio": lambda win: PortfolioView(win),
    "hub": lambda win: FormulaHubView(win),
    "data": lambda win: DataManagerView(win),
    "settings": lambda win: SettingsView(win),
}

# 页面 → 人话名（`_page_label` 用；只在页面**已建**时查，不因取名而建页）
_PAGE_LABELS = {
    "overview": "资金与表现", "records": "交易流水", "review": "深度复盘",
    "market": "市场行情", "backtest": "市场回测", "trading_system": "交易系统",
    "portfolio": "组合", "hub": "ƒ 函数库", "data": "数据管理", "settings": "设置",
}


class _PageMap(Mapping):
    """只读路由表：**遍历只出键**，取值才建页（★2.03 / ARCH-PERF P0-1）。

    为什么不用普通 dict：`dict.values()/items()` 会在构造期把页面全建回来，惰性建页
    就白做了。这里 `__iter__` 只出键、`__getitem__` 才 `_ensure_page()`。
    ⚠ `items()` / `values()` 仍是标准 Mapping 语义（会建页），只给"确实要全部"的调用方。
    """

    def __init__(self, win):
        self._win = win

    def __getitem__(self, key):
        key = str(key)
        if key not in _PAGE_ORDER:
            raise KeyError(key)
        return self._win._ensure_page(key)

    def __iter__(self):
        return iter(_PAGE_ORDER)

    def __len__(self):
        return len(_PAGE_ORDER)

    def __contains__(self, key):
        return str(key) in _PAGE_ORDER

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default


class JianMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        
        self.setWindowTitle(settings.APP_NAME)
        # ★2.25：全局自定义标题栏 —— 不再使用系统默认的彩色窗口栏。
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.resize(settings.MAIN_WINDOW_WIDTH, settings.MAIN_WINDOW_HEIGHT)
        self._drag_offset = None
        
        # ★1.69 / §10-15：这里**删掉**了 `font-family: -apple-system, sans-serif` ——
        #   `-apple-system` 是 **macOS 专有名**，Windows 上不存在 ⇒ Qt 静默回落"通用无衬线"
        #   （实测 = 微软雅黑 UI），且 QSS 把**整棵子树**钉死在那一层 ⇒ `styles.UI_FONT_STACK`
        #   根本没机会生效（而启动日志当时还报"命中开源字体"，见 `ui_font_status` 旧版缺陷）。
        #   字体改由 `apply_ui_font(self)` 在构造末尾**钉一次**（唯一出口），QSS 只管颜色。
        self.setStyleSheet("""
            QMainWindow { background-color: #FAFAFA; }
            QFrame#AppTitleBar { background-color: #FBFBF7; border-bottom: 1px solid #E1E3E6; }
            QLabel#BrandMark { background-color: #2856D8; color: #FFFFFF; border-radius: 7px;
                                font-family: Georgia, serif; font-size: 15px; font-weight: bold; }
            QLabel#BrandName { color: #1D2A3D; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
            QLabel#BrandSub { color: #98A2AE; font-size: 7px; letter-spacing: 1px; }
            QPushButton#WinBtn, QPushButton#WinBtnClose { border: none; background: transparent;
                                 color: #8D99A6; width: 30px; height: 25px;
                                 border-radius: 4px; font-size: 13px; }
            QPushButton#WinBtn:hover { background-color: #ECEEF3; color: #36465A; }
            QPushButton#WinBtnClose:hover { background-color: #E9564F; color: #FFFFFF; }
            QFrame#Sidebar { background-color: #FFFFFF; border-right: 1px solid #E0E0E0; }
            QPushButton.NavBtn { background-color: transparent; color: #424242; text-align: left; padding: 15px 20px; border-radius: 8px; font-size: 15px; font-weight: bold; border: none; margin: 2px 10px;}
            QPushButton.NavBtn:hover { background-color: #F5F5F5; }
            QPushButton.NavBtn:checked { background-color: #E3F2FD; color: #1976D2; }
        """)
        
        self.engine = DataEngine()

        # ★v1.43 / §7-B11：**后台下载队列**归主窗口（与 engine 同级）。
        # 【为什么不能在弹窗里】旧版 `SyncWorker(parent=弹窗)` ⇒ 线程随弹窗生灭，
        #   所以"下载中关窗"只能硬等 15 秒，用户被要求守在旁边。
        #   任务归属搬到这一层后：弹窗只收集参数，下载与界面解绑，切页/关窗都不影响它。
        # ⚠ 必须在各页面**构造之前**建好（页面构造期就可能取 `main_win.downloads`）。
        self.downloads = DownloadHub(self)
        # ★v6.70 / §9-F①：关窗重入闸门（退出等待现在会转事件循环，不再有“物理上不可能重入”）
        self._exiting = False
        # ★1.61 / §7-B16 护栏6：函数总库浮窗的**位置偏移**（拖出来的，记进 `hub_ui`）。
        #   必须在**任何 `resizeEvent` 之前**就位 —— 重摆浮窗的路径会读它。
        self._hub_offset = (0, 0)
        self._startup_check_worker = None
        self._index_valuation_auto_worker = None
        self._self_calc_maintenance_worker = None
        self._prefetch_day = ""
        
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        outer_layout = QVBoxLayout(central_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        self._build_titlebar(outer_layout)
        body = QWidget()
        main_layout = QHBoxLayout(body)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        outer_layout.addWidget(body, 1)
        self._size_grip = QSizeGrip(central_widget)
        self._size_grip.setFixedSize(16, 16)
        self._size_grip.setToolTip("拖动右下角调整窗口大小")
        self._size_grip.raise_()
        
        # --- 左侧导航栏构建 ---
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(200)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 20, 0, 20)
        
        self.btn_overview = QPushButton("📊 资金与表现")
        self.btn_records = QPushButton("📝 交易流水")
        self.btn_review = QPushButton("💡 深度复盘")
        self.btn_market = QPushButton("📈 市场行情")
        self.btn_backtest = QPushButton("📐 市场回测")
        # ★2.30 / ETF-FLOW-TOPIC：**🧭 交易系统**（一级大类，与交易流水/深度复盘/市场回测同级）
        self.btn_trading_system = QPushButton("🧭 交易系统")
        # ★1.85 / §7-B17：**🧺 组合**（一级页面 —— 用户 2026-10-25："与市场回测/行情同级"）
        self.btn_portfolio = QPushButton("🧺 组合")
        # ★1.61 / §7-B16：「ƒ 函数库」插队（用户拍板的落位 = 回测与数据管理之间）——
        #   它是函数资产的"中立的家"；设置页"最下方固定"的口径不受影响（仍加在 addStretch 之后）。
        self.btn_hub = QPushButton("ƒ 函数库")
        # ★1.71 / §11.5-130：把前缀补足到其它导航项（emoji）的宽度 —— 否则"函数库"三个字比别行的
        #   中文**左起约 13px**，整列看着"歪"（用户 2026-10-12 实测："这个函数库对齐，歪着难受"）。
        #   宽度按**实测字宽**算（字体栈已由 §10-15 钉死 ⇒ 可复现），不写死空格数。
        self.btn_hub.setText(self._nav_label_with_icon_pad("ƒ", "函数库"))
        self.btn_data = QPushButton("🗄 数据管理")
        
        for btn in [self.btn_overview, self.btn_records, self.btn_review, self.btn_market,
                    self.btn_backtest, self.btn_trading_system, self.btn_portfolio,
                    self.btn_hub, self.btn_data]:
            btn.setProperty("class", "NavBtn")
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            sidebar_layout.addWidget(btn)
        self.btn_overview.setChecked(True)

        # ★v6.73 / §7-B13 S2-0：`⚙ 设置` **固定在最下方**（用户定的位置）——
        #   ⚠ 必须加在 `addStretch()` **之后**：无论上方功能怎么增减，它都停在底部、不上移。
        self.btn_settings = QPushButton("⚙ 设置")
        self.btn_settings.setProperty("class", "NavBtn")
        self.btn_settings.setCheckable(True)
        self.btn_settings.setAutoExclusive(True)
        self.btn_settings.setToolTip("系统项 / 登录 / 个性化 —— 唯一入口")
        sidebar_layout.addStretch()
        sidebar_layout.addWidget(self.btn_settings)
        
        # --- 右侧主内容栈：**惰性建页**（★2.03 / ARCH-PERF P0-1）---
        #   构造期只建首屏（overview，与旧版 currentIndex=0 一致）；其余 8 页首次切到
        #   或被访问时才建 —— 冷启动省 1.5~2.0s。对外仍是 `win.page_xxx`（property，
        #   语义不变）；`_PAGES` 是只读映射：`list(_PAGES)` 只出键、不建页。
        self.content_area = QStackedWidget()
        self.content_area.setContentsMargins(20, 20, 20, 20)
        self._built_pages = {}
        self._page_building = set()
        self._PAGES = _PageMap(self)
        self._ensure_page("overview")
        
        main_layout.addWidget(sidebar)
        # --- 右侧 = 内容栈 + 底部下载条（下载条只在有任务时出现，平时零高度）---
        self.download_bar = DownloadBar(self.downloads, self)
        self.download_bar.sig_detail.connect(self.show_download_queue)
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)
        right_lay.addWidget(self.content_area, 1)
        right_lay.addWidget(self.download_bar)
        main_layout.addWidget(right)
        # 下载队列浮层的宿主（样板把它钉在内容区右下角，见 `_place_download_panel`）
        self._right_panel = right
        self.downloads.jobs_changed.connect(self._place_download_panel)

        # --- 导航角标：下载中在「🗄 数据管理」上亮一个小圆点 ---
        # 【为什么要它】下载条在底部，用户在行情页看图时视线扫不到 ⇒
        #   "有没有活在跑"必须一眼可瞥；点角标 = 切到数据管理页并展开队列面板。
        self.nav_badge = QLabel(self.btn_data)
        self.nav_badge.setObjectName("NavBadge")
        # 样板：9px 橙点 + 3px 浅橙光晕，贴在导航项**右侧竖居中**
        self.nav_badge.setFixedSize(15, 15)
        self.nav_badge.setStyleSheet(
            "QLabel#NavBadge { background:#FB8C00; border:3px solid #FFF3E0;"
            " border-radius:7px; }")
        self.nav_badge.setToolTip("有数据任务在后台下载 —— 点击打开下载队列")
        self.nav_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_badge.hide()
        # 角标是按钮的子件 ⇒ 子件的事件**不会**冒泡到父件的过滤器，两个都要装
        self.btn_data.installEventFilter(self)     # Resize ⇒ 重摆角标
        self.nav_badge.installEventFilter(self)    # 点击 ⇒ 切页 + 开队列面板
        self.downloads.activity_changed.connect(self._on_download_activity)
        
        # ★1.85（P0-0）：一律按**键**切页（旧版写死下标 ⇒ 插页必错位）
        self.btn_overview.clicked.connect(lambda: self.switch_to("overview"))
        self.btn_records.clicked.connect(lambda: self.switch_to("records"))
        self.btn_review.clicked.connect(lambda: self.switch_to("review"))
        self.btn_market.clicked.connect(lambda: self.switch_to("market"))
        self.btn_backtest.clicked.connect(lambda: self.switch_to("backtest"))
        self.btn_trading_system.clicked.connect(lambda: self.switch_to("trading_system"))
        self.btn_portfolio.clicked.connect(lambda: self.switch_to("portfolio"))
        self.btn_hub.clicked.connect(lambda: self.switch_to("hub"))
        # ★1.61 / §7-B16：统一浮窗的「📚 本页方案」区跟着**当前页 / 当前子页签**走
        #   （回测子页签的接线在**建页时**做 —— 惰性建页后它第一次可能还没存在）
        self.content_area.currentChanged.connect(self._on_page_changed)
        self.btn_data.clicked.connect(lambda: self.switch_to("data"))
        self.btn_settings.clicked.connect(lambda: self.switch_to("settings"))

        # ★2.03：首屏数据已由 `_ensure_page("overview")` 里的 `render_all_data()` 填好
        self.check_for_updates()
        # ★1.61 / §7-B16 护栏6：按偏好还原总库浮窗（偏移 / 上次选中 / 是否开着）。
        #   ⚠ 放在**最后**：它只碰浮窗自己，不该插进页面构造与数据渲染之间。
        self._load_hub_ui_state()

        # ★1.69 / §10-15：界面字体**只在这一处钉一次**（唯一出口）——
        #   它 `setFont` 到整棵子树（Qt 字体向下继承），页面里只写 `font-size` 的 QSS
        #   会自动跟着换成开源栈；放在**所有页面构造之后**最稳（后建的控件才继承得到）。
        apply_ui_font(self)
        # ★1.69 / §10-16：把窗口尺寸夹进屏幕可用区域（否则 125% 缩放屏上窗口比屏幕还宽）
        self._clamp_to_screen()

        # ★2.05 / DATA-PLATFORM P1：首次安装本地无日线时，后台先拉当天快照。
        #   ★DATA-PACK DP2：空数据湖首次启动先弹「离线数据包 / 在线下载 / 以后再说」二选一；
        #   只检查文件是否存在，不阻塞首屏；详情/回滚见 DATA-PLATFORM §7。
        self._pack_prompt_shown = False
        QTimer.singleShot(1500, self._maybe_startup_pack_or_daily)
        # 收盘后 15:10 起每 5 分钟检查一次；只触发一次，不重复打接口。
        self._prefetch_timer = QTimer(self)
        self._prefetch_timer.setInterval(5 * 60 * 1000)
        self._prefetch_timer.timeout.connect(self._maybe_prefetch_after_close)
        self._prefetch_timer.start()

    def _build_titlebar(self, outer_layout) -> None:
        """自定义窗口标题栏：只有品牌 + 原生窗口操作，不占页面内容行。"""
        bar = QFrame()
        bar.setObjectName("AppTitleBar")
        bar.setFixedHeight(42)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(8)

        mark = QLabel("J")
        mark.setObjectName("BrandMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(26, 26)
        mark.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        brand = QWidget()
        brand_lay = QVBoxLayout(brand)
        brand_lay.setContentsMargins(0, 0, 0, 0)
        brand_lay.setSpacing(0)
        name = QLabel("JIAN")
        name.setObjectName("BrandName")
        sub = QLabel("RESEARCH SYSTEM")
        sub.setObjectName("BrandSub")
        brand_lay.addWidget(name)
        brand_lay.addWidget(sub)

        lay.addWidget(mark)
        lay.addWidget(brand)
        lay.addStretch(1)

        self._win_min = QPushButton("−")
        self._win_max = QPushButton("□")
        self._win_close = QPushButton("×")
        for btn, tip in ((self._win_min, "最小化"), (self._win_max, "最大化"),
                         (self._win_close, "关闭")):
            btn.setObjectName("WinBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            lay.addWidget(btn)
        self._win_close.setObjectName("WinBtnClose")
        self._win_min.clicked.connect(self.showMinimized)
        self._win_max.clicked.connect(self._toggle_maximized)
        self._win_close.clicked.connect(self.close)
        self._titlebar = bar
        self._brand_widgets = (bar, mark, brand, name, sub)
        for widget in self._brand_widgets:
            widget.installEventFilter(self)
        outer_layout.addWidget(bar)

    def _toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
            self._win_max.setText("□")
            self._win_max.setToolTip("最大化")
        else:
            self.showMaximized()
            self._win_max.setText("❐")
            self._win_max.setToolTip("还原")

    def _maybe_prefetch_after_close(self) -> None:
        """收盘后自动补当天；不等待、不重复、不绕过用户预算。"""
        if os.environ.get("JIAN_AUTO_DAILY", "1") == "0" or self._exiting:
            return
        now = datetime.now()
        if now.time() < now.replace(hour=15, minute=10, second=0,
                                    microsecond=0).time():
            return
        # ★2.44 阶段 A：指数估值打开即用+自动日更（按服务自身 17:00 定稿/重试判据触发）
        self._maybe_auto_index_valuation()
        self._maybe_auto_self_calc_maintenance()
        today = now.date().isoformat()
        if self._prefetch_day == today:
            return
        self._prefetch_day = today
        self._maybe_auto_daily_snapshot()

    def _maybe_startup_pack_or_daily(self) -> None:
        """首次启动：空数据湖先给「离线数据包 / 在线下载 / 以后再说」二选一。"""
        if os.environ.get("JIAN_AUTO_DAILY", "1") == "0" or self._exiting:
            return
        if self._maybe_prompt_offline_pack():
            return
        self._maybe_auto_daily_snapshot()
        self._maybe_auto_index_valuation()
        self._maybe_auto_self_calc_maintenance()

    @staticmethod
    def _self_calc_maintenance_disabled() -> bool:
        return (os.environ.get("JIAN_AUTO_DAILY", "1") == "0"
                or os.environ.get("JIAN_AUTO_SELF_CALC", "1") == "0")

    def _maybe_auto_self_calc_maintenance(self) -> None:
        """自算数据日常维护（分红/财报/raw/成分 + 自算记录）。

        · 独立后台线程；与下载队列/指数估值刷新互斥（任一在跑则跳过，避免抢额度/写冲突）；
        · 受 `JIAN_AUTO_DAILY=0` 与 `JIAN_AUTO_SELF_CALC=0` 控制；自动执行单次有上限；
        · 失败不弹框，只写日志，旧缓存保留；手动补数入口见脚本与指数估值页说明。
        """
        if self._self_calc_maintenance_disabled() or self._exiting:
            return
        w = getattr(self, "_self_calc_maintenance_worker", None)
        if w is not None and w.isRunning():
            return
        iw = getattr(self, "_index_valuation_auto_worker", None)
        if iw is not None and iw.isRunning():
            return
        try:
            if self.downloads.is_busy() or self.downloads.has_unfinished():
                return
            from data.self_calc_maintenance import SelfCalcMaintenanceService
            svc = SelfCalcMaintenanceService()
            if not svc.auto_due():
                return
            from ui.workers import SelfCalcMaintenanceWorker
            worker = SelfCalcMaintenanceWorker(svc, auto=True, parent=self)
            worker.finished.connect(self._on_self_calc_maintenance_done)
            worker.failed.connect(self._on_self_calc_maintenance_failed)
            worker.progress.connect(self._on_self_calc_maintenance_progress)
            self._self_calc_maintenance_worker = worker
            worker.start()
        except Exception as e:  # noqa: BLE001 —— 后台维护失败不打断 UI
            logger.warning("自算后台维护启动失败（忽略）：%s", e)

    def _on_self_calc_maintenance_progress(self, text: str) -> None:
        logger.debug("自算维护进度：%s", text)

    def _on_self_calc_maintenance_done(self, res) -> None:
        w = self._self_calc_maintenance_worker
        if w is not None and w.isRunning():
            w.wait(500)
        self._self_calc_maintenance_worker = None
        if isinstance(res, dict):
            logger.info("自算后台维护完成：%s", json.dumps(
                {k: res.get(k) for k in ("ok", "targets", "elapsed_s")},
                ensure_ascii=False))
        ts = self._built_pages.get("trading_system")
        page = getattr(ts, "index_valuation_view", None) if ts is not None else None
        if page is not None and not getattr(page, "is_refreshing", lambda: False)():
            try:
                page._suppress_auto = True
                page.refresh_page()
            except Exception as e:  # noqa: BLE001
                logger.warning("自算维护后刷新指数估值页失败（忽略）：%s", e)
            finally:
                try:
                    page._suppress_auto = False
                except Exception:  # noqa: BLE001
                    pass

    def _on_self_calc_maintenance_failed(self, reason: str) -> None:
        w = self._self_calc_maintenance_worker
        if w is not None and w.isRunning():
            w.wait(500)
        self._self_calc_maintenance_worker = None
        logger.warning("自算后台维护失败（旧缓存保留）：%s", reason)

    def _maybe_auto_index_valuation(self) -> None:
        """★2.44 阶段 A：指数估值后台自动更新（不阻塞首屏；失败保留旧缓存）。

        · 交易系统页已构建 ⇒ 交给指数估值页自己的判据/worker（它会把状态条/来源 chip 刷新）；
        · 尚未构建交易系统页 ⇒ 主窗口用服务判据在后台跑一次，页面以后打开直接读新缓存；
        · 仍受 `JIAN_AUTO_DAILY=0`（测试默认关）与 `JIAN_AUTO_INDEX_VALUATION=0` 控制。
        """
        if os.environ.get("JIAN_AUTO_DAILY", "1") == "0" or self._exiting:
            return
        if os.environ.get("JIAN_AUTO_INDEX_VALUATION", "1") == "0":
            return
        ts = self._built_pages.get("trading_system")
        page = getattr(ts, "index_valuation_view", None) if ts is not None else None
        if page is not None:
            fn = getattr(page, "maybe_auto_refresh", None)
            if callable(fn):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001 —— 自动更新异常不打断 UI
                    logger.warning("指数估值自动更新触发失败（忽略）：%s", e)
            return
        worker = getattr(self, "_index_valuation_auto_worker", None)
        if worker is not None and worker.isRunning():
            return
        try:
            from data.index_valuation_service import IndexValuationService
            svc = IndexValuationService()
            if not svc.auto_refresh_due():
                return
            from ui.workers import IndexValuationRefreshWorker
            w = IndexValuationRefreshWorker(svc, self)
            w.finished.connect(self._on_index_valuation_auto_done)
            w.failed.connect(self._on_index_valuation_auto_done)
            self._index_valuation_auto_worker = w
            w.start()
        except Exception as e:  # noqa: BLE001 —— 启动兜底绝不阻断 UI
            logger.warning("指数估值后台自动更新启动失败（忽略）：%s", e)

    def _on_index_valuation_auto_done(self, *_a) -> None:
        self._index_valuation_auto_worker = None
        ts = self._built_pages.get("trading_system")
        page = getattr(ts, "index_valuation_view", None) if ts is not None else None
        if page is not None and not getattr(page, "is_refreshing", lambda: False)():
            try:
                page._suppress_auto = True
                page.refresh_page()
            except Exception as e:  # noqa: BLE001
                logger.warning("指数估值页刷新失败（忽略）：%s", e)
            finally:
                try:
                    page._suppress_auto = False
                except Exception:  # noqa: BLE001
                    pass

    def _maybe_prompt_offline_pack(self) -> bool:
        """空数据湖且用户未选择过「以后再说」时弹引导；返回 True = 已处理（不再自动快照）。"""
        if self._pack_prompt_shown or os.environ.get("JIAN_PACK_PROMPT", "1") == "0":
            return False
        try:
            from data import data_pack as dp
            from data.pack_adapters import PackRoots
            roots = PackRoots.default()
            if not dp.lake_is_empty(roots) or self.downloads.is_busy():
                return False
            if dp.installed_status(roots).get("empty_prompt_dismissed"):
                return False
            from ui.dialogs.offline_pack import FirstRunPackDialog
            self._pack_prompt_shown = True
            dlg = FirstRunPackDialog(self)
            dlg.exec()
            choice = str(dlg.choice or "")
            if choice:
                dp.mark_empty_prompt_dismissed(roots, True)
            if choice == "online":
                self._maybe_auto_daily_snapshot()
                fn = getattr(self, "_maybe_auto_index_valuation", None)
                if callable(fn):
                    fn()
            elif choice == "import":
                self.switch_to("data")
                self.page_data._open_pack_dialog()
            logger.info("首次启动离线数据包引导：choice=%s", choice or "closed")
            return True
        except Exception as e:  # noqa: BLE001 —— 引导失败绝不阻断启动
            logger.warning("首次启动离线数据包引导失败（忽略）: %s", e)
            return False

    def _maybe_auto_daily_snapshot(self) -> None:
        """启动时只读检查本地日线；空则快照，过期则按缺口大小走快照/backfill。

        - `JIAN_AUTO_DAILY=0` 关闭（测试默认关闭，见 smoke 脚本）；
        - 名单为空 / 队列忙 ⇒ 跳过，不抢用户任务；
        - 不阻塞首屏：有旧数据时先在后台跑 `StartupCheckWorker`（只读 footer）。
        """
        if os.environ.get("JIAN_AUTO_DAILY", "1") == "0" or self._exiting:
            return
        try:
            from data.market_db import get_lake
            from data.scan_store import kline_zone_dir
            from data.sync_service import ZONE_KLINE
            lake = get_lake()
            symbols = self.engine.list_stock_symbols()
            if len(symbols) < 500 or self.downloads.is_busy():
                return
            if not lake.list_zone(ZONE_KLINE):
                self._submit_startup_snapshot(symbols, "首次日快照")
                return
            from ui.workers import StartupCheckWorker
            worker = StartupCheckWorker(symbols, kline_zone_dir(ZONE_KLINE),
                                        parent=self)
            self._startup_check_worker = worker
            worker.finished.connect(self._on_startup_check)
            worker.start()
        except Exception as e:  # noqa: BLE001 —— 启动兜底绝不阻断 UI
            logger.warning("启动日线检查失败（忽略）: %s", e)

    def _on_startup_check(self, result) -> None:
        if not result or self._exiting or self.downloads.is_busy():
            return
        action = str(result.get("action") or "none")
        if action == "snapshot":
            symbols = self.engine.list_stock_symbols()
            if len(symbols) >= 500:
                self._submit_startup_snapshot(symbols, "启动补日快照")
        elif action == "backfill":
            stale = list(result.get("symbols") or [])
            if stale:
                self.downloads.submit_backfill(
                    stale, label=f"后台补全历史（启动检查 {len(stale)} 只）")
        logger.info("启动数据检查：action=%s reason=%s",
                    action, result.get("reason") or "")

    def _submit_startup_snapshot(self, symbols, label: str) -> None:
        if self.downloads.is_busy():
            return
        self.downloads.submit(f"{label}（{len(symbols)} 只）", symbols,
                             origin="startup")
        logger.info("%s：已投递日快照任务（%d 只）", label, len(symbols))

    # ==========================================
    # 窗口尺寸策略（v1.69 · §10-16）
    # ==========================================
    # 【为什么必须由窗口兜底】本项目是"一窗装 8 页"的形态，而 `QStackedWidget` 的最小宽度
    #   在 Qt 语义里 = **所有页里最宽的那页**（与当前显示哪页无关）⇒ 单页版式会把**整窗**顶宽。
    #   实测（2026-10-11，屏 2048x1280 + 125% 缩放）：市场回测页摘要条最小 1391 DIP
    #   ⇒ 内容区 1447 + 左栏 200 ⇒ 整窗最小 **1653 DIP**；而该屏可用宽只有 **1638 DIP**
    #   ⇒ 窗口比屏幕还宽：右侧内容被挤出屏外，Qt 再强制压缩布局（弹窗文字被压成一列、
    #   分组框边框错位）。根因、证据与判据见 §10-16。
    # 【做法】① 解开"布局最小宽 ⇒ 窗口最小宽"的传递（`SetNoConstraint`）；
    #   ② 最小尺寸改用"人肉可缩下限"并夹到屏幕内；③ 初始尺寸 = 设计尺寸 ∩ 可用区域。
    # ⚠ 不去强行缩窄某页版式 —— 回测页摘要条是设计锁定的**单行常驻**（§10-14），
    #    "窄屏下摘要条怎么收缩"是另一轮决策，不在本条范围。
    _MIN_WINDOW_W = 1180      # 人肉可缩下限（再窄就没法读了）
    _MIN_WINDOW_H = 700

    def _clamp_to_screen(self) -> None:
        """把窗口夹进屏幕：初始尺寸 = 设计尺寸 ∩ 可用区域，且最小尺寸不超屏幕。"""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        lay = self.layout()
        if lay is not None:
            # 关键一步：不解除这一条，Qt 会把"内容区最小宽"写成窗口最小宽 ⇒ 窄屏必然越界
            lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        w = min(settings.MAIN_WINDOW_WIDTH, avail.width())
        h = min(settings.MAIN_WINDOW_HEIGHT, avail.height())
        self.setMinimumSize(min(self._MIN_WINDOW_W, avail.width()),
                            min(self._MIN_WINDOW_H, avail.height()))
        self.resize(w, h)
        # ★S2-3a 修复：全局缩放后窗口管理器可能把**无框窗**放到屏幕外（任务栏有图标却看不见）。
        # 这里显式把窗口中心钉进可用区 —— 正常缩放下只是"居中"，不再依赖系统记住位置。
        self.move(avail.x() + max(0, (avail.width() - w) // 2),
                  avail.y() + max(0, (avail.height() - h) // 2))

    # ==========================================
    # 页面切换 + 函数配方互送（P7 · §7-B3 P7）
    # ==========================================
    # 【为什么互送要放在主窗口】两个页面**不应该互相 import**（否则耦合、也容易循环引用）。
    # 主窗口本来就是"组件装配与事件分发"的地方（§3），由它当唯一的传话筒最干净：
    #   行情页 ──send_formula_to_backtest──▶ 主窗口 ──▶ 回测页.load_formula_from_external()
    #   回测页 ──send_formula_to_market────▶ 主窗口 ──▶ 行情页.receive_formula()
    # ★1.85（P0-0）：**按身份路由**，不再按下标 —— 插页不会错位（§11.5-130 同族）。
    #   旧版 `_PAGE_INDEX = {"market": 3, …}` 一旦插入新页，数据管理/设置就**静默错页**。
    # ★2.03 / ARCH-PERF P0-1：路由表改为 `_PageMap`（实例在 `__init__` 注入）——
    #   **遍历只出键、取值才建页**；别写回普通 dict（会一次建回 9 页）。

    def _build_page(self, key: str):
        """真正构造一页并挂进内容栈（只由 `_ensure_page` 调用）。"""
        page = _PAGE_FACTORIES[key](self)
        self._built_pages[key] = page
        self.content_area.addWidget(page)
        if key == "backtest":
            # 子页签接线必须在**建页时**做：惰性建页后构造期它可能还不存在
            page.tabs.currentChanged.connect(self._on_page_changed)
        if key in ("overview", "records", "review"):
            # 数据页首次建好 ⇒ 立刻有内容（否则切过去是空白，像坏了）
            self.render_all_data()
        return page

    def page_if_built(self, key: str):
        """**已建**页面（不触发构造）；没建返回 None —— 给"只想看一眼"的调用方用。

        ⚠ 与属性访问的区别要记牢：`win.page_market` **会建页**，`page_if_built('market')` 不会。
        """
        return self._built_pages.get(str(key))

    def _ensure_page(self, key: str):
        """取页面；没建过就建（同一页只建一次）。"""
        key = str(key)
        if key not in _PAGE_ORDER:
            raise KeyError(key)
        page = self._built_pages.get(key)
        if page is not None:
            return page
        if key in self._page_building:
            raise RuntimeError(f"页面构造出现循环依赖：{key}")
        self._page_building.add(key)
        try:
            return self._build_page(key)
        finally:
            self._page_building.discard(key)

    # --- 对外保持 `win.page_xxx` 的旧写法（property ⇒ 首次访问即建页）---
    @property
    def page_overview(self):
        return self._ensure_page("overview")

    @property
    def page_records(self):
        return self._ensure_page("records")

    @property
    def page_review(self):
        return self._ensure_page("review")

    @property
    def page_market(self):
        return self._ensure_page("market")

    @property
    def page_backtest(self):
        return self._ensure_page("backtest")

    @property
    def page_trading_system(self):
        return self._ensure_page("trading_system")

    @property
    def page_portfolio(self):
        return self._ensure_page("portfolio")

    @property
    def page_hub(self):
        return self._ensure_page("hub")

    @property
    def page_data(self):
        return self._ensure_page("data")

    @property
    def page_settings(self):
        return self._ensure_page("settings")

    def switch_to(self, key: str) -> None:
        """按名字切页（互送后直接把用户带到目标页）—— ★1.85：**按控件身份**，不按下标。"""
        try:
            w = self._PAGES[str(key)]        # 取值即建页（首次切到该页）
        except KeyError:
            return
        self.content_area.setCurrentWidget(w)

    # ==========================================
    # 后台下载（v1.43 · §7-B11）：队列属主窗口，界面只是它的三个视图
    # ==========================================
    # 下载条（底部）/ 导航角标（左侧）/ 队列面板（非模态）全部订阅同一个 hub，
    # **任何一处都不存任务数据** —— 否则就是"三套进度各自为政"（§11.5-11）。
    _download_panel = None

    def show_download_queue(self) -> None:
        """打开（或置顶）下载队列**浮层**。懒建：不开下载就不多一块界面。

        ⚠ 形态按样板：**主窗口内的浮层**（不是 `QDialog`）—— 它天生不抢焦点、
          不进任务栏、不能被拖到主窗口外面，也不会盖住整个界面。
        """
        if self._download_panel is None:
            self._download_panel = DownloadQueuePanel(self.downloads, self._right_panel)
        self._download_panel.refresh()
        self._place_download_panel()
        self._download_panel.show()
        self._download_panel.raise_()

    def _place_download_panel(self) -> None:
        """把浮层钉在**内容区右下角**（样板 `right:18 / bottom:52`，正好落在下载条上方）。

        主窗口缩放、或队列增删导致面板高度变化时都要重算（`jobs_changed` 已挂）。
        """
        panel = getattr(self, '_download_panel', None)
        host = getattr(self, '_right_panel', None)
        if panel is None or host is None:
            return
        panel.adjustSize()
        x = max(0, host.width() - panel.width() - DOWNLOAD_PANEL_GAP_RIGHT)
        y = max(0, host.height() - panel.height() - DOWNLOAD_PANEL_GAP_BOTTOM)
        panel.move(x, y)

    def resizeEvent(self, event):  # noqa: N802 —— Qt 命名
        super().resizeEvent(event)
        grip = getattr(self, "_size_grip", None)
        if grip is not None:
            grip.move(max(0, self.centralWidget().width() - 18),
                      max(0, self.centralWidget().height() - 18))
            grip.raise_()
        self._place_download_panel()
        self._place_hub_panel()          # ★1.61 §7-B16：浮窗跟着窗口走（含用户拖动偏移）

    # ==========================================
    # ƒ 函数总库（★1.61 / §7-B16）：**页面内**悬浮列表 + 载入路由
    # ==========================================
    # 【形态与纪律】照 download_queue_panel 的浮层范式（非模态、不持线程、位置主窗口算）；
    #   "载入到本页"只回填函数区（红线②：配置区一字不动）。
    # ★H7 改口径（用户实测）：**页面内悬浮** —— 宿主 = 打开它的那个页面（切页随页收起），
    #   不再是"跨页全局悬浮"（用户："全局没有意义，我只需要它在对应页面悬浮"）。
    #   ⇒ `hub_ui` 只留**位置偏移 + 上次选中**；"开合记忆"随全局形态一起退役：页面内的浮窗
    #     不会跨页活到下次启动，开机自动弹一块浮层只会在仪表盘上白占地方。
    _formula_hub_panel = None
    _hub_host = None                 # 浮窗当前挂在哪个页面（页面内悬浮的宿主）

    def _nav_label_with_icon_pad(self, icon: str, text: str) -> str:
        """`icon + text` ⇒ 让 `text` 与"emoji + text"那类导航项的中文**左起对齐**（§11.5-130）。

        【为什么】其余导航项前缀是 emoji（实测约 18px），而 `ƒ` 只有约 5px ⇒ 中文左起差 ~13px。
          宽度按实测算（不写空格数）：字体栈由 §10-15 钉死，同一台机器可复现。
        """
        fm = QFontMetrics(self.font())
        want = fm.horizontalAdvance("📊 ")          # 其它项的前缀实测宽（emoji + 一个空格）
        space = max(1, fm.horizontalAdvance(" "))
        pad = max(1, round((want - fm.horizontalAdvance(icon)) / space))
        return f"{icon}{' ' * pad}{text}"

    def _hub_ui(self) -> dict:
        """读浮窗界面态 —— **坏数据逐字段回落**（§9-D：绝不因为一个坏键把浮窗搞没）。"""
        raw = preferences.get(HUB_UI_KEY)
        data = dict(raw) if isinstance(raw, dict) else {}
        offset = data.get('offset')
        if not (isinstance(offset, (list, tuple)) and len(offset) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        for v in offset)):
            offset = [0, 0]
        return {'offset': [int(offset[0]), int(offset[1])],
                'asset_id': str(data.get('asset_id') or '')}

    def _save_hub_ui(self, **changes) -> None:
        """写浮窗界面态（只改传进来的字段，其余保持）—— 落点唯一，别处不许直接写这个键。"""
        data = self._hub_ui()
        data.update(changes)
        preferences.set(HUB_UI_KEY, data)

    def _bt_tab_name(self, tab) -> str:
        """回测模块**子页签**的人话短名 —— **按控件身份**取，绝不按下标（★1.71 / §11.5-130）。

        【踩过的坑 · 用户 2026-10-12 实测】本处原写死一张 `_BT_TAB_LABELS` 元组并按
          `tabs.currentIndex()` 取；而子页签顺序是 **M1 · 参数研究 · M2 · M3 · 运行历史**
          （`backtest_module` 装配序）⇒ 整列**错位一位**：参数研究显示"全市场筛选"、
          M2 显示"广度统计"、M3 与运行历史**越界回落"回测"**。
          同一张下标表还被 `current_formula_draft` / `current_plan_api` 用来路由 ⇒
          **在 M3 上浮窗以为"本页没有方案库"，方案根本存不了**（用户："没法在 m2/m3 存方案"）。
        ⇒ 判据改成"**这个页签控件是谁**"：将来谁插入/重排页签都不会再错位（顺序无关）。
        """
        view = self._built_pages.get('backtest')
        if view is None:
            return '回测'
        for widget, label in ((getattr(view, 'backtest_single', None), '单股回测'),
                              (getattr(view, 'page_sweep', None), '参数研究'),
                              (getattr(view, 'page_scan', None), '全市场筛选'),
                              (getattr(view, 'page_breadth', None), '广度统计'),
                              (getattr(view, 'page_history', None), '运行历史')):
            if widget is not None and tab is widget:
                return label
        return '回测'

    def _page_label(self, page=None) -> str:
        """当前页的人话名（浮窗标题旁那枚上下文胶囊）。

        ⚠ 并成一个列表之后，"这些方案属于哪一页"就只剩这枚胶囊能说清 —— 在 M1 打开却以为
          在看 M2 的方案 = 静默错配（§11.5-11 同族）。
        """
        page = page if page is not None else self.content_area.currentWidget()
        bt = self._built_pages.get('backtest')
        if bt is not None and page is bt:
            return self._bt_tab_name(bt.tabs.currentWidget())
        # ★2.03：只查**已建**页面 —— 不能为了取名把 9 页全建回来（惰性建页的命门）
        for key, label in _PAGE_LABELS.items():
            if key == 'backtest':
                continue
            if page is self._built_pages.get(key):
                return label
        return ''

    def show_formula_hub_panel(self, keep: str = None) -> None:
        """打开（或置顶）函数总库浮窗 —— 懒建 + **挂到当前页**（页面内悬浮）。

        :param keep: 要预选中的行（资产 id 或方案 id）；None = 保持当前选中项。
        """
        page = self.content_area.currentWidget()
        if page is None:
            return
        if self._formula_hub_panel is None:
            self._formula_hub_panel = FormulaHubPanel(page)
            self._formula_hub_panel.sig_load.connect(self.load_into_current)
            self._formula_hub_panel.sig_open_hub.connect(self._open_hub_page)
            self._formula_hub_panel.sig_dragged.connect(self._on_hub_dragged)
            self._formula_hub_panel.sig_drag_finished.connect(self._on_hub_drag_finished)
            self._formula_hub_panel.sig_closed.connect(self._on_hub_closed)
            # 两个取口："当前页是谁 / 当前页有哪些方案"只有主窗口知道（浮窗自己不找页面）
            self._formula_hub_panel.draft_provider = self.current_formula_draft
            self._formula_hub_panel.plan_provider = self.current_plan_api
        panel = self._formula_hub_panel
        if panel.parent() is not page:
            # ★H7：换宿主（Qt 的 `setParent` 会把子件从旧宿主摘走 ⇒ 旧页面里不会留残影）
            panel.setParent(page)
        self._hub_host = page
        panel.set_context(self._page_label(page))
        keep = keep if keep is not None else panel.selected_id()
        panel.refresh(keep=keep)
        self._place_hub_panel()
        panel.show()
        panel.raise_()

    def _sync_content_margins(self) -> None:
        """★2.43：顶部直接是页签的页面（交易系统 / 市场回测）去掉内容区上边距，让页签贴顶。

        之前统一用 `content_area.setContentsMargins(20, 20, 20, 20)` ⇒ 页签上方空白 20px，
        视觉上离标题栏太远；其余页面保持原 20px 边距不动（不波及其它页版式）。
        """
        page = self.content_area.currentWidget()
        top_tab = any(
            page is not None and page is self._built_pages.get(key)
            for key in ("backtest", "trading_system")
        )
        self.content_area.setContentsMargins(20, 0 if top_tab else 20, 20, 20)

    def _on_page_changed(self, *_a) -> None:
        """页面 / 子页签变了 ⇒ 页面内悬浮的浮窗跟着走：
        **同一页换子页签**（M1↔M2↔M3）= 上下文变了 ⇒ 就地刷新（方案与标题胶囊一起换）；
        **换到别的页** = 它已不属于当前页 ⇒ 收起（用户下次点「ƒ 库」会把它挂到新页上）。
        """
        try:
            self._sync_content_margins()
        except Exception:  # noqa: BLE001 —— 版式微调失败不该阻断页面切换逻辑
            pass
        panel = getattr(self, '_formula_hub_panel', None)
        if panel is None:
            return
        page = self.content_area.currentWidget()
        if panel.parent() is page:
            panel.set_context(self._page_label(page))
            panel.refresh(keep=panel.selected_id())
        else:
            panel.hide()

    def _place_hub_panel(self) -> None:
        """浮窗钉在**宿主页右上角**（下载浮层在右下，两者互不重叠），再叠加用户拖动偏移。

        ⚠ 夹回宿主页内：窗口缩小 / 用户拖太远 ⇒ 不许"飞到看不见的地方"
          （那样浮窗看起来像是丢了，用户只能重启）；并按宿主高度封顶（页面矮 ⇒ 列表自己滚）。
        """
        panel = getattr(self, '_formula_hub_panel', None)
        host = getattr(self, '_hub_host', None)
        if panel is None or host is None:
            return
        panel.setMaximumHeight(max(HUB_PANEL_MIN_H, host.height() - 2 * HUB_PANEL_TOP))
        panel.adjustSize()
        dx, dy = self._hub_offset
        x = host.width() - panel.width() - HUB_PANEL_GAP_RIGHT + dx
        y = HUB_PANEL_TOP + dy
        x = min(max(0, x), max(0, host.width() - panel.width()))
        y = min(max(0, y), max(0, host.height() - panel.height()))
        panel.move(x, y)

    def _on_hub_dragged(self, dx: int, dy: int) -> None:
        """标题栏拖动：把位移累加进偏移并重摆（**拖动过程不写盘**，松手才落）。"""
        ox, oy = self._hub_offset
        self._hub_offset = (ox + dx, oy + dy)
        self._place_hub_panel()

    def _on_hub_drag_finished(self) -> None:
        self._save_hub_ui(offset=[int(self._hub_offset[0]), int(self._hub_offset[1])])

    def _on_hub_closed(self) -> None:
        """**用户主动点 ✕** ⇒ 记住上次选中的那条（下次打开接着看它）。"""
        panel = getattr(self, '_formula_hub_panel', None)
        self._save_hub_ui(asset_id=(panel.selected_id() if panel is not None else ''))

    def _load_hub_ui_state(self) -> None:
        """开机把浮窗**位置偏移**读进来。

        ⚠ 不再"自动弹开"（旧版 `hub_ui.open` 的语义已随全局悬浮一起退役）：页面内的浮窗
          活不到下次启动，而在仪表盘上自动弹一块函数浮层纯属噪音 —— 要看就点「ƒ 库」。
        """
        ui = self._hub_ui()
        self._hub_offset = (ui['offset'][0], ui['offset'][1])

    def _open_hub_page(self) -> None:
        """浮窗「✏ 去总库编辑」：切到 A 页并选中浮窗当前选中的**函数**（编辑落点唯一）。

        ⚠ 选中的是本页方案时**不带 id 过去**：方案不是资产，`reveal_asset` 找不到它，
          带过去只会把 A 页的选中态清空（看起来像"点了没反应"）。
        """
        panel = getattr(self, '_formula_hub_panel', None)
        asset_id = ''
        if panel is not None and panel.selected_kind() == FN_KIND:
            asset_id = panel.selected_id()
        self.switch_to('hub')
        if asset_id:
            self.page_hub.reveal_asset(asset_id)

    def load_into_current(self, asset: dict) -> int:
        """浮窗「⤓ 载入到本页」：把资产回填到**当前页**的函数区。

        ⚠ 红线②：只回填函数段与参数 —— 条件/风控/门控/成交/阈值/范围等配置**一字不动**。
        :return: 实际载入的段数（0 = 当前页没有函数区；负值不出现）
        """
        texts = asset_texts(asset)
        params = str(asset.get('params_text') or '')
        cur = self.content_area.currentWidget()
        n = 0
        # ★2.03：只认**已建**页面 —— 用 property 比较会把没建的页顺手建出来（惰性建页失效）
        market = self._built_pages.get('market')
        backtest = self._built_pages.get('backtest')
        if market is not None and cur is market:
            pairs = segments_as_tuples({"segments": asset.get("segments")})
            n = market.receive_formula(pairs, params, source_label="函数总库")
        elif backtest is not None and cur is backtest:
            # ★1.71 / §11.5-130：**按身份**分派 —— 旧版按下标 ⇒ 在参数研究里点「载入到本页」
            #   会**悄悄载进看不见的 M2**（idx 1 实际是参数研究），用户完全察觉不到。
            view = backtest
            tab = view.tabs.currentWidget()
            if tab is getattr(view, 'backtest_single', None):
                n = view.backtest_single.load_formula_from_external(texts, params)
            elif tab is getattr(view, 'page_scan', None):
                n = view.page_scan.load_formula_from_hub(texts, params)
            elif tab is getattr(view, 'page_breadth', None):
                n = view.page_breadth.load_formula_from_hub(texts, params)
        if n:
            get_formula_store().touch(asset.get('id'))   # 载入即 used_at（列表的"最近使用"据此排）
            self._hub_say(f'⤓ 已载入「{asset.get("name")}」到本页（{n} 段）—— '
                          '配置区一字未动；跑图 / 跑回测 / 跑扫描在页面上完成')
            panel = getattr(self, '_formula_hub_panel', None)
            if panel is not None:
                panel.refresh(keep=asset.get('id'))      # used_at 变了 ⇒ 列表"最近使用"跟着重排
        else:
            self._hub_say('⚠ 当前页没有可载入的函数区 —— 请切到行情 / 单股回测 / 全市场筛选 / 广度统计 页')
        return n

    def _hub_say(self, text: str) -> None:
        """把一句话写到浮窗的回执行（浮窗没建出来就静默 —— 例如 A 页「送 ↗」走的是另一条路）。

        ⚠ 载入**必须有可见回执**：用户实测"点了半天页面纹丝不动"里，有一半是**没有任何反馈**
          （浮窗既不说话、页面也不变）—— 于是分不清"没成功"还是"没反应"。
        """
        panel = getattr(self, '_formula_hub_panel', None)
        if panel is not None:
            panel.say(text)

    # ==========================================
    # ★1.61 / §7-B16：「统一浮窗」的两个取口（**当前页提供，浮窗不自己找页面**）
    #   浮窗是"跨页"的（从哪页开都一样），所以"当前页是谁"这件事只有主窗口知道。
    #   页面侧一律**只读**（各页的 `current_formula_draft()` 不改任何状态）。
    # ==========================================
    def current_formula_draft(self) -> dict | None:
        """当前页"正在编辑的函数"草稿（浮窗「💾 保存当前函数」用）；无函数区 = None。

        :return: `{'name_hint', 'segments': [{text,target}], 'params_text', 'source'}`
        """
        cur = self.content_area.currentWidget()
        market = self._built_pages.get('market')
        backtest = self._built_pages.get('backtest')
        if market is not None and cur is market:
            return market._formula.current_formula_draft() or None
        if backtest is not None and cur is backtest:
            # ★1.71 / §11.5-130：**按页签控件身份**分派（旧版按下标 ⇒ 错位一位，见 `_bt_tab_name`）。
            view = backtest
            tab = view.tabs.currentWidget()
            if tab is getattr(view, 'backtest_single', None):
                return view.backtest_single.current_formula_draft()
            if tab is getattr(view, 'page_scan', None):
                return view.page_scan.current_formula_draft()
            if tab is getattr(view, 'page_breadth', None):
                return view.page_breadth.current_formula_draft()
            # 参数研究 / 运行历史：没有自己的函数编辑区 ⇒ 如实给 None（浮窗会说"本页没有函数"）
        return None

    def current_plan_api(self) -> dict | None:
        """当前页的「方案 / 策略库」三件事（浮窗「📚 本页方案」区用）；无 = None。

        :return: `{'kind','noun','hint','plans','plan_label','load','save','delete'}`
                 —— 全是**可调用对象**（页面/桥接的实现，浮窗只负责画与转发）。
        """
        cur = self.content_area.currentWidget()
        view = self._built_pages.get('backtest')     # ★2.03：不许为比较而建页
        if view is None or cur is not view:
            return None
        tab = view.tabs.currentWidget()          # ★1.71 / §11.5-130：按**身份**分派，不按下标
        if tab is getattr(view, 'backtest_single', None):
            br = view.backtest_single.strategy
            return {'kind': 'M1', 'noun': '策略',
                    'hint': '策略 = 函数 + 买卖条件 + 风控 + 区间；每条的结果在「🗂 运行历史」里',
                    'plans': br.plans, 'plan_label': br.plan_label,
                    'load': br.load_plan, 'save': br.save, 'delete': br.delete_plan}
        if tab is getattr(view, 'page_scan', None) or tab is getattr(view, 'page_breadth', None):
            # M2 / M3 **共用一份方案池**（同一份 `scan_strategies`）⇒ 在哪页存都看得见
            page = view.page_scan if tab is view.page_scan else view.page_breadth
            br = page._strategy
            return {'kind': 'M2M3', 'noun': '筛选方案',
                    'hint': '筛选方案 = 函数 + 粗筛阈值 + 统计范围 + 复权口径（全市场筛选与广度统计共用一份池）',
                    'plans': br.plans, 'plan_label': br.plan_label,
                    'load': br.load_plan, 'save': br.save, 'delete': br.delete_plan}
        if tab is getattr(view, 'page_sweep', None):
            # ★1.71：参数研究此前**没有**这套取口（主窗口错位 + 页面未提供）⇒ 用户"在参数研究里
            #   存不了方案"。本页的方案 = **研究快照**（已存在的 §R5b 能力），这里只是把同一个
            #   存/载/删**暴露给浮窗**（存删实现仍是页面那一份，不另写）。
            page = view.page_sweep
            return {'kind': 'SWEEP', 'noun': '研究快照',
                    'hint': '研究快照 = 策略 + 参数网格 + 样本内/样本外区间（回看只读，不会重跑）',
                    'plans': page.plans, 'plan_label': page.plan_label,
                    'load': page.load_plan, 'save': page.save, 'delete': page.delete_plan}
        return None                              # 运行历史：没有可存的"方案"概念

    def send_asset_to_page(self, asset: dict, target: str) -> int:
        """总库「送 ↗」：切到目标页并载入（**只回填，绝不运行** —— 红线①）。"""
        texts = asset_texts(asset)
        params = str(asset.get('params_text') or '')
        n = 0
        if target == 'market':
            self.switch_to('market')
            pairs = segments_as_tuples({"segments": asset.get("segments")})
            n = self.page_market.receive_formula(pairs, params, source_label="函数总库")
        elif target == 'backtest':
            self.switch_to('backtest')
            # ★1.71 / §11.5-130：**按控件切页签**（旧版 `setCurrentIndex(1)` 指 M2 —— 现在 index 1
            #   是参数研究 ⇒ 「送 ↗ 到全市场筛选」会切错页、把函数塞进看不见的那一页）
            self.page_backtest.tabs.setCurrentWidget(self.page_backtest.backtest_single)
            n = self.page_backtest.backtest_single.load_formula_from_external(texts, params)
        elif target == 'scan':
            self.switch_to('backtest')
            self.page_backtest.tabs.setCurrentWidget(self.page_backtest.page_scan)
            n = self.page_backtest.page_scan.load_formula_from_hub(texts, params)
        if n:
            get_formula_store().touch(asset.get('id'))
        return n

    def _on_download_activity(self, busy: bool) -> None:
        self.nav_badge.setVisible(bool(busy))
        self._place_badge()

    def _place_badge(self) -> None:
        """角标贴在「数据管理」按钮**右侧竖居中**（样板位置）；按钮尺寸变了就得跟着重摆。"""
        btn = self.btn_data
        self.nav_badge.move(btn.width() - self.nav_badge.width() - 8,
                            max(0, (btn.height() - self.nav_badge.height()) // 2))
        self.nav_badge.raise_()

    def eventFilter(self, obj, event):  # noqa: N802
        """标题栏拖拽/双击最大化 + 导航角标事件。"""
        if obj in getattr(self, "_brand_widgets", ()):
            if (event.type() == QEvent.Type.MouseButtonPress
                    and event.button() == Qt.MouseButton.LeftButton):
                self._drag_offset = (event.globalPosition().toPoint()
                                     - self.frameGeometry().topLeft())
                return True
            if (event.type() == QEvent.Type.MouseMove
                    and self._drag_offset is not None and not self.isMaximized()):
                self.move(event.globalPosition().toPoint() - self._drag_offset)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_offset = None
                return True
            if event.type() == QEvent.Type.MouseButtonDblClick:
                self._toggle_maximized()
                return True
        btn_data = getattr(self, "btn_data", None)
        nav_badge = getattr(self, "nav_badge", None)
        if obj is btn_data and event.type() == QEvent.Type.Resize:
            self._place_badge()
        elif obj is nav_badge and event.type() == QEvent.Type.MouseButtonPress:
            self.switch_to("data")
            btn_data.setChecked(True)
            self.show_download_queue()
            return True                           # 吞掉：点角标不该只切页不开面板
        return super().eventFilter(obj, event)

    def closeEvent(self, event):  # noqa: N802
        """退出守卫：队列非空时确认一次，然后**等线程真结束**再走。

        ⚠ 【为什么必须等】QThread 运行中被销毁 = 崩溃。旧弹窗为这件事写过
          "中断 + wait(15s)"（`bulk_download._try_stop_worker`）；任务搬到 hub 后，
          同样的约束落在主窗口上（hub 是 worker 的 parent）。
        ⚠ 【为什么要 `_exiting` 闸门（★v6.70 / §9-F①）】等待从“一次 `wait(15s)` 阻塞”
          改成“分片 + `processEvents`”后，关闭期间事件循环仍在转 ⇒ 用户再点一次 X 会
          **重入本函数**（旧形态下不可能）。重入直接忽略 —— 否则会弹第二个确认框、
          再套一层等待（而第二层里 `QApplication.processEvents()` 就是无限套娃的入口）。
        """
        if self._exiting:
            event.ignore()                # 已经在关了，忽略重入的关闭请求
            return
        self._exiting = True
        try:
            if self.downloads.has_unfinished():
                n = self.downloads.pending_count()
                reply = QMessageBox.question(
                    self, "下载仍在进行",
                    f"还有 {n} 个下载任务在跑。\n\n"
                    "退出会中断它们（已下载的部分会保留，下次重跑同范围会自动跳过）。\n"
                    "确定现在退出吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if reply != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
            # ★v6.70 / §9-F①：先等队列（它会刷“正在停止…”），再扫其余页面级 worker。
            #   顺序不能反：`_shutdown_background_threads` 对每个在跑线程是一次性
            #   `wait(3000)` 的静默阻塞，排在前面就等于“先闷三秒再说话”——
            #   而下载 worker 本来就是 hub 的孩子，hub 先停干净后它已不在跑，后排自然跳过。
            self._wait_downloads_to_stop()
            data_page = self._built_pages.get("data")
            if data_page is not None and hasattr(data_page, "shutdown"):
                data_page.shutdown()          # 先清 pending，再统一取消/等待
            ts_page = self._built_pages.get("trading_system")
            if ts_page is not None and hasattr(ts_page, "shutdown"):
                ts_page.shutdown()            # 取消/等待 ETF 份额刷新线程
            self._shutdown_background_threads(on_wait=self._paint_stopping)
            super().closeEvent(event)
        finally:
            self._exiting = False         # “不退出”那条路要能把闸门放下（下次还能正常关）

    def _paint_stopping(self, waited_ms: int = 0) -> None:
        """把「正在停止…」画出来并转一拍事件循环（§9-F①：退出等待不再是静默阻塞）。

        ★v6.70 加固（二次修改）：`processEvents` 显式**挡掉用户输入**
        （`ExcludeUserInputEvents`）—— 分片等待期间转循环，若还收鼠标/键盘事件，用户能在
        "正在退出"的窗口上点出新动作（新任务入口虽被 `hub._closing` 关掉，别的按钮不收：
        例如页面「更新到最新」会把页面置成"进行中"却永远等不到回包）。
        **退出路径上只许看、不许动**；重画与排队的信号照常投递（回执要能刷出来）。
        """
        self.download_bar.show_stopping(waited_ms)
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _wait_downloads_to_stop(self) -> None:
        """★v6.70 / §9-F①：分片等后台下载停手，**并让“正在停止…”真画出来**。

        【还的是什么债】旧版直接 `hub.shutdown()` = 主线程一次 `wait(15000)`：
        期间界面完全不动，用户无法区分“正在收尾”与“程序死了”。
        现在 hub 每片醒一次回调 `_tick`，刷回执 + 转一拍事件循环。
        重入安全靠两层：本函数只从 `closeEvent`（已带 `_exiting` 闸门）进来，
        且 `hub._closing` 已置位 ⇒ 转循环期间新任务会被 `submit()` 直接拒收。
        """
        if not self.downloads.shutdown(on_tick=self._paint_stopping):
            # 超时：hub 已把这只线程摘 parent + 握住引用（不会带着它在跑的线程去销毁）。
            #   对用户只说一句人话，并给出路 —— 下次重跑同范围会从断点续上。
            self.download_bar.lbl_name.setToolTip(
                "还有一只请求没回来，已让它脱离窗口生命周期（不影响下次续传）")

    def _shutdown_background_threads(self, timeout_ms: int = 3000, on_wait=None) -> None:
        """★v6.69：关窗前**取消并等停**所有在跑的 QThread（行业分页 / 估值快照 / 扫描体…）。

        【为什么必须做】用户实测日志里出现过
          `QThread: Destroyed while thread '' is still running`
        —— 那是**页面销毁时后台 worker 还在跑**（行业分页一批 3 页 × 0.5s 间隔 ≈ 2~3 秒，
        刚好落在"点完扫描就关窗"的时间窗里）。Qt 对"运行中的 QThread 被销毁"是**硬崩级**
        （与 §11.5-95 那次偶发 fastfail 同源），所以这里统一收口：
        `cancel()`（各 worker 自己实现，页与页之间生效）+ `wait()`（等它真退出）。
        ★2.11：所有长任务构造点都必须传 parent，才能进 `findChildren`；超时且没有
        cancel() 的线程摘 parent 并持有引用，绝不带着运行线程去销毁。
        """
        for thread in list(self.findChildren(QThread)):
            if not thread.isRunning():
                continue
            cancel = getattr(thread, 'cancel', None)
            if callable(cancel):
                try:
                    cancel()
                except Exception as e:  # noqa: BLE001 —— 取消失败不该拦住关窗
                    logger.warning(f"取消后台线程失败({type(thread).__name__}): {e}")
            if on_wait is not None:
                on_wait()                 # ★v6.70 §9-F①：等之前先把“正在停止…”画出来
            wait_ms = int(getattr(thread, 'cancel_wait_ms', timeout_ms) or timeout_ms)
            if thread.wait(wait_ms):
                continue
            # ★2.11：没有 cancel() 的 worker 不能等在 3s 后带着运行线程被销毁。
            #   摘掉 parent 并持有引用，跟 DownloadHub.shutdown 超时路径同一手法。
            if not callable(cancel):
                thread.setParent(None)
                _SHUTDOWN_ORPHAN_THREADS.append(thread)
                logger.warning("后台线程超时未退，已脱离窗口生命周期：%s",
                               type(thread).__name__)
            else:
                logger.warning("后台线程取消后仍在运行：%s", type(thread).__name__)

    def send_formula_to_backtest(self, segments, params_text: str = "") -> int:
        """行情页 → 回测页：把函数送进①函数段编辑区并切页，返回段数（0 = 内容为空）。

        ⚠ **目标窗格不随行**：回测页没有副图概念，只带函数文本与参数。
        需要连窗格一起保留时请用「💾 存为配方」（配方里存了 target，行情页载入即还原）。
        """
        texts = segments_as_texts({"segments": segments})
        if not texts:
            return 0
        self.page_backtest.backtest_single.load_formula_from_external(texts, params_text)
        self.switch_to("backtest")
        return len(texts)

    def send_formula_to_market(self, segments, params_text: str = "") -> int:
        """回测页 → 行情页：每段默认落「主图」（回测侧没有窗格信息），切页并立即渲染。"""
        pairs = segments_as_tuples({"segments": segments})
        if not pairs:
            return 0
        self.page_market.receive_formula(pairs, params_text, source_label="回测页")
        self.switch_to("market")
        return len(pairs)

    def check_for_updates(self):
        self.updater_thread = UpdateCheckerThread()
        self.updater_thread.update_available.connect(self.show_update_dialog)
        self.updater_thread.start()

    def show_update_dialog(self, version: str, notes: str, download_url: str):
        msg = f"当前版本: {settings.APP_VERSION}\n最新版本: {version}\n\n更新说明:\n{notes}\n\n是否立即前往浏览器下载新版本？"
        reply = QMessageBox.question(self, "✨ 发现新版本", msg, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes and download_url:
            QDesktopServices.openUrl(QUrl(download_url))

    def render_all_data(self):
        """把交易数据刷进**已建**的数据页（★2.03：未建的页不因刷新而被建回来）。

        页面首次建好时 `_build_page` 会再调一次 ⇒ 切过去就有内容；
        数据变更时这里只动已经在内存里的页，惰性建页不会被"刷新"打回原形。
        """
        pages = self._built_pages
        if self.engine.df.empty:
            if 'overview' in pages:
                pages['overview'].clear_view()
            if 'records' in pages:
                pages['records'].clear_view()
            if 'review' in pages:
                pages['review'].refresh_review_filters()
            return

        analyzer = TradeAnalyzer(self.engine.df)
        raw_report = analyzer.generate_raw_report()

        if raw_report:
            if 'overview' in pages:
                pages['overview'].update_view(raw_report, analyzer.df)
            if 'records' in pages:
                pages['records'].refresh_records_filters()
            if 'review' in pages:
                pages['review'].refresh_review_filters()
                pages['review'].update_review_view()

    # ==========================================
    # 数据流与弹窗调度器 (完全解耦调用)
    # ==========================================
    
    def _show_import_result(self, stats: dict, source_label: str, gaps: list = None):
        """
        统一的导入防呆反馈：既报告新增/拦截量，
        也把"疑似漏月"这类影响数据完整性的情况明确告知用户。
        """
        msg = (f"操作完成！\n\n📄 共解析到{source_label}：{stats['total']} 笔\n"
               f"✅ 成功新增入库：{stats['inserted']} 笔")
        if stats['ignored'] > 0:
            msg += f"\n🛡️ 拦截重复数据：{stats['ignored']} 笔 (已跳过)"
        QMessageBox.information(self, "导入结果", msg)

        if gaps:
            self._warn_coverage_gaps(gaps)

    def _warn_coverage_gaps(self, gaps: list):
        """
        漏月告警：资金链条接不上，说明中间可能存在未导入的月份。

        【绝不阻断】数据照常入库、照常可用，漏月只是提示而非错误；
        用户可以选择"稍后处理"，也可以把该月登记为"确无交易"以免重复打扰。
        """
        for gap in gaps:
            month = gap.get('missing_month') or gap['month']
            box = QMessageBox(self)
            box.setWindowTitle("⚠️ 检测到导入断层")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(
                f"账户【{gap['account']}】的 {gap['month']} 月报显示：\n"
                f"　　上月结存 ￥{gap['prev_balance']:,.2f}\n\n"
                f"该数值与已导入月份的资金期末值都对不上，"
                f"说明中间很可能漏导了 {month} 的交割单。\n\n"
                f"漏导会让更早月份建立的仓位被误判为「遗留单」，"
                f"进而缺少开仓价与持仓时长。建议补齐后再继续。"
            )
            btn_fix = box.addButton("立即补导", QMessageBox.ButtonRole.AcceptRole)
            btn_skip = box.addButton(f"{month} 确无交易，不再提醒",
                                     QMessageBox.ButtonRole.DestructiveRole)
            btn_later = box.addButton("稍后处理", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_later)
            box.exec()

            if box.clickedButton() is btn_skip:
                self.engine.confirm_coverage_gap(gap['account'], month)
            elif box.clickedButton() is btn_fix:
                self.open_futures_import()   # 递归补导，处理完即返回
                return

    def open_futures_import(self):
        dialog = FuturesImportDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and getattr(dialog, 'parsed_result', None):
            # 解析已在子线程完成，这里只在主线程做轻量落库，线程安全
            pkg = self.engine.commit_cfmmc(dialog.parsed_result)
            self.render_all_data()
            self._show_import_result(pkg['stats'], "闭环交易", pkg.get('gaps'))

    def open_manual_entry(self):
        # v1.2.1：归属账户只列出真实存在的账户（来自已导入数据），不预置虚构账户
        df = self.engine.df
        accounts = (sorted({str(a) for a in df['account'].dropna().unique()})
                    if not df.empty else [])
        dialog = ManualEntryDialog(self.engine.strategies, accounts, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and getattr(dialog, 'new_trades', None):
            self.engine.add_trades(dialog.new_trades)
            self.render_all_data()
            
    def export_data(self):
        if self.engine.df.empty:
            QMessageBox.warning(self, "提示", "当前没有任何数据可以导出！")
            return

        default_name = f"Jian_Backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        file_path, _ = QFileDialog.getSaveFileName(self, "导出数据备份", default_name, "CSV 数据表 (*.csv)")
        
        if file_path:
            try:
                export_df = self.engine.df.copy()
                if 'internal_id' in export_df.columns:
                    export_df = export_df.drop(columns=['internal_id'])

                # v1.2：导出时补算净额，让 CSV 与界面口径保持一致
                if {'net_profit', 'commission'}.issubset(export_df.columns):
                    export_df['net_amount'] = export_df['net_profit'] - export_df['commission']

                cols_order = ['trade_id', 'account', 'symbol', 'direction', 'trade_time',
                              'exit_fill_time', 'entry_fill_time', 'time_source',
                              'entry_price', 'exit_price', 'multiplier', 'is_orphan',
                              'lots', 'net_profit', 'commission', 'net_amount',
                              'strategy_tag', 'entry_reason', 'reflection', 'screenshot_paths']
                export_cols = [c for c in cols_order if c in export_df.columns]
                export_df = export_df[export_cols]
                
                export_df.to_csv(file_path, index=False, encoding='utf-8-sig')
                QMessageBox.information(self, "导出成功", f"恭喜！所有复盘数据已成功导出至：\n\n{file_path}")
            except Exception as e:
                QMessageBox.critical(self, "导出失败", f"文件保存时发生错误：\n{str(e)}")

    def manage_accounts(self):
        if self.engine.df.empty: return
        accounts = self.engine.df['account'].dropna().unique().tolist()
        dialog = ListManagerDialog("管理账户", accounts, self._delete_account_action, self)
        dialog.exec()

    def _delete_account_action(self, acc_name):
        reply = QMessageBox.question(self, "危险", f"确定清空【{acc_name}】？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            if self.engine.clear_account(acc_name):
                self.render_all_data()
            return True
        return False

    def manage_strategies(self):
        strats = [s for s in self.engine.strategies if s != settings.DEFAULT_STRATEGY]
        if not strats: return
        dialog = ListManagerDialog("管理策略", strats, self._delete_strategy_action, self)
        dialog.exec()

    def _delete_strategy_action(self, st_name):
        reply = QMessageBox.question(self, "删除", f"确定删除策略【{st_name}】？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            if self.engine.delete_strategy(st_name):
                self.render_all_data()
            return True
        return False