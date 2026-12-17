# ui/views/data_manager.py
"""
🗄 数据管理 (v5.8 · §7-A3；v5.10 UX 加固；v5.11 勾选重设计)

把过去"只能写、看不见、删不掉"的数据湖，变成：
  可清点（按分区列出条目 / 行数 / 日期范围 / 体积）
  可更新到最新（增量补齐，合并去重后落盘）/ 可重新全量下载
  可按需删除（单条 / 批量 / 清空分区，均二次确认 + 高危需键入确认）
  可批量预下载（交给 ui/dialogs/bulk_download.py）

【按钮层级设计 · 防呆原则】(v5.10)
  日常高频操作排在同一行、视觉连续：更新到最新 → 重新全量下载 → 删除选中；
  "清空该分区"属于大面积不可逆破坏，**刻意孤立**到左侧分区栏底部的低调链接，
  点击后必须键入「清空」二字才执行 —— 做得越费事，误操作率越低。

【文案原则】面向用户一律说人话：
  "增量更新" = 用户语言「更新到最新」（只下载缺失的最新几天）；
  "强制全量重拉" = 「重新全量下载」（丢弃本地从 2010 重拉，慢，日常不需要）。
  绝不把内部术语直接丢给用户。

【架构纪律】本页只做展示与 QThread 调度：
  真实的文件读写在 data/market_db.py，真实的网络与合并在 data/sync_service.py。
  这里绝不发网络请求、绝不直接 os.remove —— 与 §10-3 保持一致。
"""
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QFrame, QSplitter, QListWidget, QListWidgetItem,
                             QTableWidget, QTableWidgetItem, QHeaderView, QPushButton,
                             QLineEdit, QMessageBox, QInputDialog)
from PyQt6.QtGui import QColor, QFont
from ui.widgets.custom_widgets import (FLAT_QSS_WIDE,      # ★v6.70 §9-F③ 样式唯一出口
                                        ui_painter_font)    # ★v1.46 §10-15 开源字体栈

from config import settings
from data.fundamentals import latest_report_date
from data.market_db import get_lake
from data.quality import OHLCV_ZONES
from data.repair import RepairPolicy, build_repair_plan
from data.scan_store import kline_zone_dir
from data.sync_service import (MarketSyncService, ZONE_ETF, ZONE_FIN_REPORT,
                               ZONE_FUTURES, ZONE_KLINE, ZONE_KLINE_RAW,
                               ZONE_INDEX, ZONE_VALUATION)
from ui.dialogs.bulk_download import BulkDownloadDialog
from ui.dialogs.repair_preview import RepairPreviewDialog
from ui.workers import (FundamentalsWorker, QualityAuditWorker,
                        ReadinessWorker, RepairWorker, ScanWorker)
from ui.theme import qcolor as theme_qcolor

# 分区按“资产/用途”分组：同一类数据排在一起，不再把基金混进股票、把宏观混进财报。
# 左栏会渲染组标题；组内顺序 = 日常使用频率（股票日线 → 基金 → 指数/分钟 → 基本面 → 另类）。
ZONE_GROUPS = (
    ("股票行情", ("kline_daily", "kline_daily_raw")),
    ("场内基金", ("etf_daily",)),
    ("期货", ("futures_daily",)),
    ("指数与分钟", ("index_daily", "kline_min")),
    ("基本面", ("fin_report", "valuation", "macro_eco")),
    ("另类数据", ("sentiment", "hot_topic")),
)
ZONE_ORDER = [zone for _group, zones in ZONE_GROUPS for zone in zones]
ZONE_LABELS = {
    "kline_daily": "股票日线 (前复权)",
    "kline_daily_raw": "股票日线 (不复权)",
    "etf_daily": "场内基金日线",
    "futures_daily": "期货日线（主连/合约 · 无复权）",
    "index_daily": "大盘/行业指数",
    "kline_min": "股票分钟线",
    "fin_report": "财务报表",
    "valuation": "每日估值",
    "macro_eco": "宏观经济",
    "sentiment": "市场情绪",
    "hot_topic": "热门题材",
}
# 当前具备"联网同步"能力的区（v6.13 起含"不复权日线"；★2.12 起含场内基金）
SYNCABLE = (ZONE_KLINE, ZONE_KLINE_RAW, ZONE_ETF, ZONE_FUTURES, ZONE_INDEX)
# 数据湖分区 → catalog 数据集名（只映射已注册的；未注册的如实显示“未记录”）。
ZONE_DATASET = {
    "kline_daily": "bar_daily",
    "etf_daily": "etf_daily",
    "futures_daily": "futures_daily",
    "fin_report": "fin_report",
    "valuation": "valuation_daily",
}

_COLUMNS = ["☑", "标的", "行数", "起始", "结束", "大小", "更新时间"]
_COL_CHECK, _COL_NAME = 0, 1

_CARD_QSS = "QFrame { background: white; border: 1px solid #E7EAF0; border-radius: 10px; }"
# 顶部操作条按钮（刷新 / 全选 / 清空 / 同步 / 重下）：样式 = custom_widgets.FLAT_QSS_WIDE


def _fmt_bytes(num) -> str:
    """人类可读的体积"""
    try:
        value = float(num)
    except (TypeError, ValueError):
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"


class DataManagerView(QWidget):
    """数据湖管理页：左分区 / 右明细 / 底部操作"""

    def __init__(self, main_win):
        super().__init__()
        self.main_win = main_win
        self.lake = get_lake()
        self.service = MarketSyncService()

        self._items: list[dict] = []      # 当前分区的清单
        self._current_zone = ZONE_KLINE
        self._checked: set[str] = set()   # 当前已勾选的标的名（跨过滤搜索保留勾选）
        self._scan_worker = None
        self._scan_pending_zone = None
        self._readiness_worker = None
        self._readiness_job = 0
        self._quality_worker = None
        self._quality_job = 0
        self._last_quality_report = None
        self._repair_worker = None
        self._repair_zone = ""
        self._fund_worker = None
        self._pack_dialog = None          # 离线数据包弹窗（懒建，复用）
        self._pack_export_dialog = None   # 导出离线数据包弹窗（懒建，复用）
        # ★v1.43 / §7-B11：批量下载不再在本页开线程 —— 任务归主窗口的队列，
        #   本页只是它的一个发起方 + 一个"跑完刷新清单"的订阅者。
        self._bulk_dialog = None          # 非模态 ⇒ 复用同一个实例，不堆窗口
        self._pending_rescan = False      # 后台任务完成时本页不在前台 ⇒ 切回来补刷
        main_win.downloads.job_finished.connect(self._on_hub_finished)

        self._setup_ui()
        self._refresh_zones()
        self._scan_current_zone()

    # ==========================================
    # UI
    # ==========================================
    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 6, 0)
        root.setSpacing(10)

        # ---------- 顶部 ----------
        head = QHBoxLayout()
        title = QLabel("🗄 数据管理")
        title.setStyleSheet("font-size: 22px; font-weight: bold; color: #212121;")
        head.addWidget(title)
        head.addSpacing(10)
        self.lbl_root = QLabel("")
        self.lbl_root.setStyleSheet("font-size: 12px; color: #8A94A6;")
        head.addWidget(self.lbl_root)
        head.addStretch()

        self.btn_rescan = QPushButton("🔄 重新扫描")
        self.btn_rescan.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_rescan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rescan.clicked.connect(self._rescan)
        head.addWidget(self.btn_rescan)

        self.btn_quality = QPushButton("🩺 质量体检")
        self.btn_quality.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_quality.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quality.setToolTip("只读本地 parquet，检查非正价、重复日期、OHLC 矛盾和坏文件。")
        self.btn_quality.clicked.connect(self._audit_current_zone)
        head.addWidget(self.btn_quality)

        self.btn_repair = QPushButton("🛠 修复预演…")
        self.btn_repair.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_repair.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_repair.setEnabled(False)
        self.btn_repair.setToolTip("先做质量体检；这里只预览修复计划，不会写盘。")
        self.btn_repair.clicked.connect(self._open_repair_preview)
        head.addWidget(self.btn_repair)

        self.btn_pack = QPushButton("📦 离线数据包")
        self.btn_pack.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_pack.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pack.setToolTip(
            "导入预置历史数据包（.jianpack）：装好即用；默认缺则补、旧则更新，"
            "也可覆盖所选分区（先备份再替换）。")
        self.btn_pack.clicked.connect(self._open_pack_dialog)
        head.addWidget(self.btn_pack)

        self.btn_pack_export = QPushButton("📤 导出数据包")
        self.btn_pack_export.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_pack_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pack_export.setToolTip(
            "把本机公共数据导出为离线数据包（.jianpack）：可选资产、full/test 抽样、"
            "自动生成来源说明与 SHA256；可拷给另一台机器导入或上传 Releases。")
        self.btn_pack_export.clicked.connect(self._open_pack_export_dialog)
        head.addWidget(self.btn_pack_export)

        self.btn_bulk = QPushButton("⬇ 批量预下载…")
        self.btn_bulk.setStyleSheet(
            "QPushButton { background:#1976D2; color:white; font-weight:bold; "
            "padding:8px 18px; border:none; border-radius:8px; }"
            "QPushButton:hover { background:#1565C0; }")
        self.btn_bulk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bulk.clicked.connect(self._open_bulk)
        head.addWidget(self.btn_bulk)
        root.addLayout(head)

        # ---------- 主体：左分区 / 右明细 ----------
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # ---- 左：分区清单（底部放孤立的"清空分区"危险入口，刻意远离主操作）----
        left = QFrame()
        left.setStyleSheet(_CARD_QSS)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(10, 10, 10, 10)
        left_lay.setSpacing(6)
        left_lay.addWidget(self._minor("数据分区"))
        self.zone_list = QListWidget()
        self.zone_list.setStyleSheet(
            "QListWidget { border:none; background:transparent; font-size:13px; }"
            "QListWidget::item { padding:8px 10px; border-radius:6px; }"
            "QListWidget::item:selected { background:#E3F2FD; color:#1976D2; }")
        self.zone_list.currentRowChanged.connect(self._on_zone_changed)
        left_lay.addWidget(self.zone_list, 1)

        # 危险动作孤立放这里：低调小字链接，须键入确认
        self.btn_clear = QPushButton("清空当前分区…")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setStyleSheet(
            "QPushButton { color:#B0B8C4; background:transparent; border:none; "
            "padding:6px 4px; font-size:12px; font-weight:bold; text-align:left; }"
            "QPushButton:hover { color:#C62828; background:#FDECEA; border-radius:6px; }")
        self.btn_clear.setToolTip(
            "【高危·不可逆】删除当前分区下的全部缓存。\n"
            "日常完全用不到；确需清空时必须输入「清空」二字才会执行。")
        self.btn_clear.clicked.connect(self._clear_zone)
        left_lay.addWidget(self.btn_clear)
        splitter.addWidget(left)

        # ---- 右：明细 ----
        right = QFrame()
        right.setStyleSheet(_CARD_QSS)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(12, 10, 12, 10)
        right_lay.setSpacing(8)

        tools = QHBoxLayout()
        self.lbl_zone_title = QLabel("—")
        self.lbl_zone_title.setStyleSheet("font-size: 14px; font-weight: bold; color: #1F2430;")
        tools.addWidget(self.lbl_zone_title)
        # ★2.05 / DATA-PLATFORM P1：本地覆盖率（只读清单口径，不联网）
        self.lbl_coverage = QLabel("")
        self.lbl_coverage.setStyleSheet("font-size: 11.5px; color:#8A94A6;")
        tools.addWidget(self.lbl_coverage)
        # 数据集视图：显示当前分区在 catalog 中的覆盖/最新日期/来源。
        self.lbl_catalog = QLabel("数据目录 —")
        self.lbl_catalog.setStyleSheet("font-size: 11.5px; color:#8A94A6;")
        tools.addWidget(self.lbl_catalog)
        tools.addStretch()
        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("过滤代码…")
        self.txt_filter.setFixedWidth(160)
        self.txt_filter.setFixedHeight(28)
        self.txt_filter.setStyleSheet(
            "QLineEdit { padding:0 10px; border:1px solid #E0E4EC; border-radius:8px; "
            "background:white; font-size:12px; }")
        self.txt_filter.textChanged.connect(self._render_items)
        tools.addWidget(self.txt_filter)
        self.btn_select_all = QPushButton("全选")
        self.btn_select_all.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_select_all.clicked.connect(lambda: self._set_all_checked(True))
        tools.addWidget(self.btn_select_all)
        self.btn_select_none = QPushButton("取消")
        self.btn_select_none.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_select_none.clicked.connect(lambda: self._set_all_checked(False))
        tools.addWidget(self.btn_select_none)
        right_lay.addLayout(tools)

        self.table = QTableWidget()
        self.table.setColumnCount(len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.setAlternatingRowColors(True)
        # 【v5.11】勾选不依赖 Qt 原生 checkbox / 行选中：
        #   · setSelectionMode(NoSelection) —— 点击不再高亮整行（上一版蓝色底太难看了）；
        #   · 第 0 列自绘 ☐/☑ 字符，点击整格切换，见 _on_cell_clicked。
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet(
            "QTableWidget { background:white; alternate-background-color:#F7F9FC; "
            "border:none; gridline-color:#EEF1F6; }"
            "QTableWidget::item:focus { outline: none; }"
            "QHeaderView::section { background:#F4F6FA; color:#5B6472; font-weight:bold; "
            "border:none; padding:8px; }")
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(_COL_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(_COL_CHECK, 44)
        header.setSectionResizeMode(_COL_NAME, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.cellClicked.connect(self._on_cell_clicked)
        right_lay.addWidget(self.table, 1)

        # ---- 底部：日常操作行（更新/全量/删除 视觉连续，间隔控件归左）----
        ops = QHBoxLayout()
        ops.setSpacing(8)
        self.lbl_selected = QLabel("已选 0 项")
        self.lbl_selected.setStyleSheet("font-size: 12px; color: #5B6472;")
        ops.addWidget(self.lbl_selected)
        ops.addSpacing(10)
        # ★v6.74 S2-2（用户拍板 2026-09-27）：本页的「⚙ 下载设置…」入口**直接删除**（不预留给"跳设置页"）
        #   —— 参数本来就是**全局**的，需要时去左栏「⚙ 设置 → 下载与取数」改即可；
        #   少一个按钮 = 少一处"两套值漂移"的面（§9-D）。下载设置的入口**只保留下载列表面板那一处**。
        ops.addStretch()

        self.btn_fund = QPushButton("⬇ 抓取最新财报…")
        self.btn_fund.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_fund.setToolTip("按报告期批量抓取全市场财报；一次请求覆盖全市场，不逐只打接口。")
        self.btn_fund.clicked.connect(self._run_fundamentals)
        self.btn_fund.hide()
        ops.addWidget(self.btn_fund)

        self.btn_sync = QPushButton("🔄 更新到最新")
        self.btn_sync.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_sync.setToolTip(
            "只下载本地缺失的最新几天数据，速度很快，是日常更新方式。\n"
            "已是最新的标的自动跳过；休市/未开盘时按「已是最新」处理，不算失败。")
        self.btn_sync.clicked.connect(lambda: self._sync_selected(force_full=False))
        ops.addWidget(self.btn_sync)

        self.btn_force = QPushButton("⟳ 重新全量下载")
        self.btn_force.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_force.setToolTip(
            "丢弃本地已有数据，从 2010-01-01 起整段重新下载，耗时较长，日常不需要。\n"
            "仅在怀疑数据被「前复权修正」搞坏、或本地数据异常时才用 —— "
            "增量更新永远修不回历史价格。")
        self.btn_force.clicked.connect(lambda: self._sync_selected(force_full=True))
        ops.addWidget(self.btn_force)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color:#E3E7EF;")
        sep.setFixedHeight(20)
        ops.addWidget(sep)

        self.btn_delete = QPushButton("🗑 删除选中")
        self.btn_delete.setStyleSheet(
            "QPushButton { color:#C62828; background:transparent; border:none; padding:0 10px; "
            "font-weight:bold; border-radius:6px; } QPushButton:hover { background:#FDECEA; }"
            "QPushButton:disabled { color:#B4BECB; }")
        self.btn_delete.setToolTip("删除勾选的缓存文件（删除前会二次确认，且再次用到会重新下载）")
        self.btn_delete.clicked.connect(self._delete_selected)
        ops.addWidget(self.btn_delete)
        right_lay.addLayout(ops)

        splitter.addWidget(right)
        splitter.setSizes([235, 900])
        root.addWidget(splitter, 1)

        self.lbl_status = QLabel("就绪")
        self.lbl_status.setStyleSheet("font-size: 12px; color: #1976D2;")
        root.addWidget(self.lbl_status)

    @staticmethod
    def _minor(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size: 12px; font-weight: bold; color: #5B6472;")
        return lbl

    # ==========================================
    # 分区清单
    # ==========================================
    def _refresh_zones(self):
        stats = self.lake.zone_stats()
        self.zone_list.blockSignals(True)
        self.zone_list.clear()
        self._zone_rows = {}
        row = 0
        for group, zones in ZONE_GROUPS:
            head = QListWidgetItem(group)
            head.setFlags(Qt.ItemFlag.NoItemFlags)      # 组标题不可选，避免被当成分区
            head.setForeground(theme_qcolor("#8A94A6"))
            _f = head.font()
            _f.setBold(True)
            head.setFont(_f)
            head.setSizeHint(QSize(0, 24))
            self.zone_list.addItem(head)
            row += 1
            for zone in zones:
                info = stats.get(zone, {"count": 0, "bytes": 0})
                label = ZONE_LABELS.get(zone, zone)
                item = QListWidgetItem(
                    f"{label}  ({zone})\n{info['count']} 项 · {_fmt_bytes(info['bytes'])}")
                item.setData(Qt.ItemDataRole.UserRole, zone)
                self.zone_list.addItem(item)
                self._zone_rows[zone] = row
                row += 1
        self.zone_list.blockSignals(False)
        self.zone_list.setCurrentRow(self._zone_rows.get(self._current_zone, 0))
        total = sum(v["bytes"] for v in stats.values())
        self.lbl_root.setText(f"{self.lake.lake_root}　·　总占用 {_fmt_bytes(total)}")

    def _on_zone_changed(self, row: int):
        item = self.zone_list.item(row) if row >= 0 else None
        zone = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
        if zone not in ZONE_LABELS:
            return                                      # 组标题/空行：不触发扫描
        self._current_zone = zone
        self._quality_job += 1                          # 丢弃迟到的旧分区体检
        if self._quality_worker is not None and self._quality_worker.isRunning():
            self._quality_worker.cancel()
        self._last_quality_report = None
        if hasattr(self, "btn_repair"):
            self.btn_repair.setEnabled(False)
        self.lbl_catalog.setText("数据目录 —")
        self._scan_current_zone()

    def _rescan(self):
        self._refresh_zones()
        self._scan_current_zone()

    def _scan_current_zone(self, zone: str = None):
        zone = str(zone or self._current_zone)
        self.lbl_zone_title.setText(f"{ZONE_LABELS.get(zone, zone)}  ({zone})")
        self.lbl_status.setText("正在扫描…")
        # 分区切换不能并发启动多个 ScanWorker：旧线程还在扫大目录时先记 pending，
        # 等它 finished 后再启动最新分区。否则引用被覆盖，退出时可能残留 2 个线程。
        if self._scan_worker is not None and self._scan_worker.isRunning():
            self._scan_pending_zone = zone
            self._scan_worker.cancel()
            return
        worker = ScanWorker(zone, lake=self.lake, parent=self)
        self._scan_worker = worker
        worker.result.connect(self._on_scanned)
        worker.finished.connect(self._on_scan_finished)
        worker.start()

    def _on_scan_finished(self):
        """只允许一个扫描线程；旧线程结束后启动 pending 的最新分区。"""
        worker = self.sender()
        if worker is not self._scan_worker:
            return
        self._scan_worker = None
        pending = self._scan_pending_zone
        self._scan_pending_zone = None
        if pending:
            self._scan_current_zone(pending)

    def shutdown(self):
        """关窗前清掉待扫描分区，避免取消后的 finished 又启动新线程。"""
        self._scan_pending_zone = None
        if self._scan_worker is not None and self._scan_worker.isRunning():
            self._scan_worker.cancel()
        if getattr(self, "_pack_dialog", None) is not None:
            self._pack_dialog.shutdown()
        if getattr(self, "_pack_export_dialog", None) is not None:
            self._pack_export_dialog.shutdown()

    # ==========================================
    # 离线数据包（DATA-PACK DP2）
    # ==========================================
    def _open_pack_dialog(self):
        if self._pack_dialog is None:
            from data.pack_adapters import PackRoots
            from ui.dialogs.offline_pack import OfflinePackDialog
            self._pack_dialog = OfflinePackDialog(self.main_win,
                                                  roots=PackRoots.default())
            self._pack_dialog.imported.connect(self._on_pack_imported)
            self._pack_dialog.export_requested.connect(self._open_pack_export_dialog)
        self._pack_dialog._refresh_installed()
        self._pack_dialog.show()
        self._pack_dialog.raise_()
        self._pack_dialog.activateWindow()

    def _on_pack_imported(self, report: dict):
        rep = report or {}
        self._refresh_zones()
        self._rescan()
        self.lbl_status.setText(
            f"离线数据包导入完成：新增 {rep.get('new_files', 0)} · "
            f"更新 {rep.get('updated_files', 0)} · 跳过相同 {rep.get('skipped_same', 0)} · "
            f"保留本地 {rep.get('kept_local', 0)}")

    def _open_pack_export_dialog(self):
        if self._pack_export_dialog is None:
            from data.pack_adapters import PackRoots
            from ui.dialogs.offline_pack_export import OfflinePackExportDialog
            self._pack_export_dialog = OfflinePackExportDialog(
                self.main_win, roots=PackRoots.default())
            self._pack_export_dialog.exported.connect(self._on_pack_exported)
        self._pack_export_dialog.show()
        self._pack_export_dialog.raise_()
        self._pack_export_dialog.activateWindow()

    def _on_pack_exported(self, result: dict):
        rep = result or {}
        manifest = rep.get("manifest") or {}
        out = str(rep.get("out_path") or "")
        self.lbl_status.setText(
            f"离线数据包已导出：{Path(out).name or out} · "
            f"{manifest.get('pack_id')} {manifest.get('pack_version')} · "
            f"{len(manifest.get('assets') or {})} 个资产")

    def _on_scanned(self, zone: str, items: list):
        # 【竞态防护】快速切换分区时，迟到的旧扫描结果必须丢弃
        if zone != self._current_zone:
            return
        self._items = items or []
        # 重新扫描后旧的质量报告可能已失效；重新体检后才允许预演。
        self._last_quality_report = None
        if hasattr(self, "btn_repair"):
            self.btn_repair.setEnabled(False)
        # 勾选集合只保留仍存在于当前分区的标的
        self._checked &= {item["name"] for item in self._items}
        self._render_items()
        total_bytes = sum(i["bytes"] for i in self._items)
        self.lbl_status.setText(
            f"{len(self._items)} 项 · 合计 {_fmt_bytes(total_bytes)}"
            + ("" if self._current_zone in SYNCABLE else "　（该分区暂不支持联网同步）"))
        self._update_coverage(zone, self._items)
        self._update_catalog(zone)
        self._sync_ops_enabled()

    def _update_catalog(self, zone: str) -> None:
        """显示当前分区对应的 catalog 覆盖；未注册的数据集如实说“未记录”。"""
        dataset = ZONE_DATASET.get(zone)
        if not dataset:
            self.lbl_catalog.setText("数据目录 未记录")
            self.lbl_catalog.setToolTip(f"分区 {zone} 暂未登记 catalog 数据集。")
            return
        try:
            from data.catalog import Catalog
            summary = Catalog().summary(dataset)
        except Exception as e:  # noqa: BLE001
            self.lbl_catalog.setText("数据目录 读取失败")
            self.lbl_catalog.setToolTip(f"{type(e).__name__}: {e}")
            return
        if not summary.get("total"):
            self.lbl_catalog.setText(f"数据目录 {dataset} 未记录")
            self.lbl_catalog.setToolTip("catalog 还没有该数据集的元数据；扫描/下载后会自动写入。")
            return
        self.lbl_catalog.setText(
            f"数据目录 {summary.get('covered', 0)}/{summary.get('total', 0)}"
            f" · {summary.get('last_date') or '—'}")
        sources = "、".join(summary.get("sources") or []) or "—"
        self.lbl_catalog.setToolTip(
            f"数据集：{dataset}\n有记录：{summary.get('covered', 0)} / "
            f"{summary.get('total', 0)} 个标的\n最新：{summary.get('last_date') or '—'}\n"
            f"来源：{sources}\n（只读 catalog 元数据，不联网）")

    def _update_coverage(self, zone: str, items: list) -> None:
        """先给文件计数，再由后台体检补正式三态（只读 footer，不联网）。"""
        if zone == ZONE_FIN_REPORT:
            _latest = max((str(i.get("name") or "") for i in items), default="")
            self.lbl_coverage.setText(
                f"本地 {len(items)} 期 · 最新 {_latest or '—'}")
            return
        if zone == ZONE_VALUATION:
            _latest = max((str(i.get("name") or "") for i in items), default="")
            self.lbl_coverage.setText(
                f"本地 {len(items)} 个快照 · 最新 {_latest or '—'}")
            return
        if zone == ZONE_FUTURES:
            self.lbl_coverage.setText(
                f"本地 {len(items)} 个期货主连/合约 · 无复权")
            return
        if zone == ZONE_ETF:
            # 基金没有“行业/就绪度”这套股票口径；这里只报本地基金数 vs 基金名册。
            try:
                total = len(self.main_win.engine.list_fund_symbols())
            except Exception:                  # noqa: BLE001
                total = 0
            if total > 0:
                self.lbl_coverage.setText(
                    f"本地覆盖 {len(items)}/{total} 只 · 场内基金")
            else:
                self.lbl_coverage.setText(
                    f"本地 {len(items)} 只 · 场内基金（基金名册为空，先同步花名册）")
            return
        if zone != ZONE_KLINE:
            self.lbl_coverage.setText(f"本地 {len(items)} 只")
            return
        try:
            total = len(self.main_win.engine.list_stock_symbols())
        except Exception:  # noqa: BLE001
            total = len(items)
        if total <= 0:
            total = len(items)
        ready = sum(1 for i in items if int(i.get("rows") or 0) >= 250)
        if not items:
            self.lbl_coverage.setText(f"本地覆盖 0/{max(total, 0)}")
            return
        self.lbl_coverage.setText(
            f"本地覆盖 {len(items)}/{total} · 历史≥250根 {ready}（体检中…）")
        self._start_readiness(zone, items)

    def _start_readiness(self, zone: str, items: list) -> None:
        """正式覆盖率：复用 ReadinessWorker（footer 体检，不联网、不阻塞 UI）。"""
        names = [i.get("name") for i in items if i.get("name")]
        if not names:
            return
        if self._readiness_worker is not None and self._readiness_worker.isRunning():
            self._readiness_worker.cancel()
        self._readiness_job += 1
        job = self._readiness_job
        worker = ReadinessWorker(job, kline_zone_dir(zone), names,
                                 min_bars=250, parent=self)
        worker.finished.connect(
            lambda jid, rep: self._on_readiness(jid, zone, rep))
        worker.failed.connect(
            lambda jid, err: self._on_readiness_failed(jid, zone, err))
        self._readiness_worker = worker
        worker.start()

    def _on_readiness(self, job_id: int, zone: str, report) -> None:
        if job_id != self._readiness_job or zone != self._current_zone:
            return
        if report is None:
            self.lbl_coverage.setText("体检已取消")
            return
        self.lbl_coverage.setText(report.summary_line())
        self.lbl_coverage.setToolTip(
            "只读 parquet footer：就绪=行数≥250；历史不足=有文件但不够；"
            "未下载=本地无文件。catalog 为元数据汇总，不联网。")

    def _on_readiness_failed(self, job_id: int, zone: str, err: str) -> None:
        if job_id != self._readiness_job or zone != self._current_zone:
            return
        self.lbl_coverage.setText(f"体检失败：{err}")

    # ==========================================
    # 质量体检
    # ==========================================
    def _audit_current_zone(self) -> None:
        """只读 local parquet 的 OHLCV 质量体检；不修文件、不联网。"""
        zone = self._current_zone
        if zone not in OHLCV_ZONES:
            QMessageBox.information(
                self, "该分区暂不体检",
                "质量体检目前只针对日线类分区（股票/ETF/期货/指数）。")
            return
        if not self._items:
            QMessageBox.information(self, "分区为空", "当前分区没有可体检的文件。")
            return
        if self._quality_worker is not None and self._quality_worker.isRunning():
            self._quality_worker.cancel()
        self._last_quality_report = None
        self.btn_repair.setEnabled(False)
        self._quality_job += 1
        job = self._quality_job
        worker = QualityAuditWorker(zone, lake=self.lake, parent=self)
        worker.finished.connect(
            lambda z, rep, j=job: self._on_quality_done(j, z, rep))
        worker.failed.connect(
            lambda z, err, j=job: self._on_quality_failed(j, z, err))
        self._quality_worker = worker
        self.btn_quality.setEnabled(False)
        self.lbl_status.setText(f"正在质量体检 {zone}…（只读本地文件）")
        worker.start()

    def _on_quality_done(self, job_id: int, zone: str, report: dict) -> None:
        if job_id != self._quality_job or zone != self._current_zone:
            return
        self.btn_quality.setEnabled(self._current_zone in OHLCV_ZONES)
        if (report or {}).get("aborted"):
            self.lbl_status.setText("质量体检已取消")
            return
        report = report or {}
        self._last_quality_report = report
        scanned = int(report.get("scanned") or 0)
        bad = int(report.get("bad") or 0)
        self.btn_repair.setEnabled(bool(bad and zone in OHLCV_ZONES))
        bad_rows = int(report.get("bad_rows") or 0)
        counts = report.get("problem_counts") or {}
        top = "；".join(f"{k} × {v}" for k, v in
                        sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:4])
        if bad:
            text = f"质量体检：{scanned} 个文件 · {bad} 个有问题 · {bad_rows} 行异常"
            self.lbl_status.setText(text)
            examples = report.get("examples") or []
            sample = "\n".join(
                f"{e.get('symbol')}: {'；'.join(e.get('problems') or [])}"
                for e in examples[:8])
            self.lbl_status.setToolTip(top + ("\n" + sample if sample else ""))
        else:
            self.lbl_status.setText(
                f"质量体检：{scanned} 个文件全部通过（{report.get('rows', 0)} 行）")
            self.lbl_status.setToolTip("检查项：非正价、重复日期、OHLC 矛盾、空表/坏文件。")

    def _on_quality_failed(self, job_id: int, zone: str, err: str) -> None:
        if job_id != self._quality_job or zone != self._current_zone:
            return
        self.btn_quality.setEnabled(self._current_zone in OHLCV_ZONES)
        self._last_quality_report = None
        self.btn_repair.setEnabled(False)
        self.lbl_status.setText(f"质量体检失败：{err}")
        self.lbl_status.setToolTip(err)

    def _open_repair_preview(self) -> None:
        """只读预演：生成计划并打开弹窗；绝不调用 apply_plan。"""
        report = self._last_quality_report
        zone = self._current_zone
        if not report or zone not in OHLCV_ZONES:
            return
        plan = build_repair_plan(report, zone, policy=RepairPolicy())
        dialog = RepairPreviewDialog(report, plan, parent=self)
        dialog.start_requested.connect(lambda p=plan: self._start_repair(p))
        dialog.exec()

    def _start_repair(self, plan) -> None:
        """用户已在预演弹窗二次确认；这里只调度 Worker，不与下载抢同分区。"""
        if not plan.candidates:
            return
        if self._repair_worker is not None and self._repair_worker.isRunning():
            QMessageBox.information(self, "正在修复", "上一轮修复还没结束，请稍等。")
            return
        hub = self.main_win.downloads
        if not hub.begin_repair(plan.zone):
            QMessageBox.information(
                self, "暂不能修复",
                "当前分区还有下载任务在跑/排队，或已经在修复。\n"
                "请先等它完成或在下载条中断，再重新体检后预演。")
            return
        worker = RepairWorker(plan, lake=self.lake, parent=self)
        worker.progress.connect(self._on_repair_progress)
        worker.finished.connect(self._on_repair_finished)
        worker.failed.connect(self._on_repair_failed)
        self._repair_worker = worker
        self._repair_zone = plan.zone
        for btn in (self.btn_quality, self.btn_repair, self.btn_sync,
                    self.btn_force, self.btn_delete, self.btn_clear, self.btn_bulk):
            btn.setEnabled(False)
        self.lbl_status.setText(
            f"正在修复 {plan.zone}：{len(plan.candidates)} 个自动候选…")
        worker.start()

    def _on_repair_progress(self, done: int, total: int, symbol: str) -> None:
        self.lbl_status.setText(f"修复中 {done}/{total} · {symbol}（当前标的结束后才停）")

    def _on_repair_finished(self, results, cancelled: bool) -> None:
        zone = self._repair_zone
        self.main_win.downloads.end_repair(zone)
        self._repair_worker = None
        self._repair_zone = ""
        self._last_quality_report = None
        rows = list(results or [])
        ok = sum(1 for r in rows if r.status == "ok")
        blocked = sum(1 for r in rows if r.status == "blocked")
        failed = sum(1 for r in rows if r.status == "failed")
        self.btn_bulk.setEnabled(True)
        self.btn_quality.setEnabled(zone in OHLCV_ZONES)
        self.btn_repair.setEnabled(False)
        self._refresh_zones()
        self._scan_current_zone()
        self.lbl_status.setText(
            f"修复完成：成功 {ok} · 阻断 {blocked} · 失败 {failed}"
            + ("（已取消）" if cancelled else ""))
        QMessageBox.information(
            self, "修复完成",
            f"成功 {ok} 个，阻断 {blocked} 个，失败 {failed} 个。\n"
            f"备份目录：{Path(settings.USER_DATA_DIR) / 'repair_backups'}\n"
            "阻断项表示闸门拒绝或问题不适配，旧文件未改。")

    def _on_repair_failed(self, err: str) -> None:
        zone = self._repair_zone
        self.main_win.downloads.end_repair(zone)
        self._repair_worker = None
        self._repair_zone = ""
        self._last_quality_report = None
        self.btn_bulk.setEnabled(True)
        self.btn_quality.setEnabled(self._current_zone in OHLCV_ZONES)
        self.btn_repair.setEnabled(False)
        self.lbl_status.setText(f"修复失败：{err}")
        QMessageBox.warning(self, "修复失败", str(err))

    # ==========================================
    # 明细表
    # ==========================================
    def _visible_items(self) -> list[dict]:
        keyword = (self.txt_filter.text() or "").strip().lower()
        return [item for item in self._items
                if not keyword or keyword in str(item["name"]).lower()]

    def _render_items(self):
        """按当前过滤条件整表重建。

        【v5.10 修正】此前用"enumerate(self._items) + 跳过不匹配项"来定位行号，
        一旦开了过滤，行号会与 setRowCount 的真实行错位，单元格填错/漏填。
        现在直接对过滤后的可见列表按 0..n-1 顺序铺行，杜绝错位。
        """
        visible = self._visible_items()
        self.table.blockSignals(True)
        self.table.setRowCount(len(visible))

        for row, item in enumerate(visible):
            name = str(item["name"])

            # 【v5.11】自绘勾选符号：☐ 未选 / ☑ 已选。
            # 不用 Qt 原生 checkbox —— 原生指示器的命中区域/双重触发/行高亮都不可控。
            check = QTableWidgetItem("☑" if name in self._checked else "☐")
            check.setFlags(Qt.ItemFlag.ItemIsEnabled)   # 只读样式：禁止编辑/选中/原生勾选
            check.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            check.setForeground(theme_qcolor("#1976D2") if name in self._checked
                                else theme_qcolor("#C9CFD9"))
            check.setToolTip("点击本格切换勾选")
            self.table.setItem(row, _COL_CHECK, check)

            name_cell = QTableWidgetItem(name)
            name_cell.setFont(ui_painter_font(10, bold=True))
            self.table.setItem(row, _COL_NAME, name_cell)

            values = [
                f"{item['rows']:,}" if item["rows"] else "—",
                item["first_date"] or "—",
                item["last_date"] or "—",
                _fmt_bytes(item["bytes"]),
                item["modified"],
            ]
            for col, text in enumerate(values, start=2):
                cell = QTableWidgetItem(text)
                if col in (2, 3, 4):   # 行数 / 起始 / 结束 用弱化色
                    cell.setForeground(theme_qcolor("#5B6472"))
                self.table.setItem(row, col, cell)

        self.table.blockSignals(False)
        self._update_selected_count()

    def _checked_names(self) -> list[str]:
        """当前勾选且仍存在于本分区的标的名（勾选集合以 _checked 为唯一真相源）"""
        valid = {item["name"] for item in self._items}
        return sorted(self._checked & valid)

    def _filter_query_symbol(self) -> str:
        """过滤框里那个"看着像标的代码"的输入（否则空串）—— 中文名/多词/超长一律不算。

        ⚠ **必须判 `isascii()`**：Python 的 `str.isalnum()` 对**中文也为 True**（汉字算字母），
          只判 `isalnum()` 会把"平安"这种**按名称过滤**的输入也当成标的代码去下载
          （写这条时就被自己的断言抓过一次）。
        """
        q = self.txt_filter.text().strip()
        if not q or len(q) > 16 or not q.isascii() or any(ch.isspace() for ch in q):
            return ""
        return q if all(ch.isalnum() or ch in "._-" for ch in q) else ""

    def _sync_targets(self) -> list[str]:
        """**要同步的标的** = 勾选的那些；**一个都没勾**时回落"过滤框里的代码"。

        【为什么必须有这条回落（★v6.66 · 用户 2026-09-25 实测死局）】
          分区是**空的**（实证：`kline_daily_raw` 只有 1 项）⇒ 表里没有任何行可勾 ⇒
          「更新到最新 / 重新全量下载」永远灰着 ⇒ **用户没有任何办法把一只新标的下载进一个空分区**
          （截图里"搜索 300803 → 空表"就是这个局面：想补也补不了）。
          用户的心智本来就是"我在这个分区里输入代码，想把它下进来"，所以这里顺着它做。
        ⚠ 只对**同步类**动作用这条回落；删除仍只认勾选（免得误删一个并不在本地的名字）。
        """
        names = self._checked_names()
        if names:
            return names
        q = self._filter_query_symbol()
        return [q] if q and self._current_zone in SYNCABLE else []

    def _set_all_checked(self, checked: bool):
        """全选/取消当前可见项（配合过滤搜索的直觉）"""
        for item in self._visible_items():
            name = str(item["name"])
            if checked:
                self._checked.add(name)
            else:
                self._checked.discard(name)
        self._render_items()

    def _on_cell_clicked(self, row: int, column: int):
        """勾选列整格可点：☐ → ☑（唯一切换入口，杜绝双重触发）"""
        if column != _COL_CHECK:
            return
        mark = self.table.item(row, _COL_CHECK)
        name_cell = self.table.item(row, _COL_NAME)
        if mark is None or name_cell is None:
            return
        name = name_cell.text()
        if name in self._checked:
            self._checked.discard(name)
        else:
            self._checked.add(name)
        self._refresh_row_mark(row)
        self._update_selected_count()

    def _refresh_row_mark(self, row: int):
        """按当前勾选集合刷新某一行的 ☐/☑（只改一格，不重建整表）"""
        mark = self.table.item(row, _COL_CHECK)
        name_cell = self.table.item(row, _COL_NAME)
        if mark is None or name_cell is None:
            return
        checked = name_cell.text() in self._checked
        mark.setText("☑" if checked else "☐")
        mark.setForeground(theme_qcolor("#1976D2") if checked else theme_qcolor("#C9CFD9"))

    def _update_selected_count(self):
        count = len(self._checked_names())
        targets = self._sync_targets()
        extra = ""
        if count == 0 and targets:
            # 让用户看得见"现在按哪个标的下载"（否则按钮突然可点会显得莫名其妙）
            extra = f"　→ 下载对象：{targets[0]}（取自过滤框）"
        self.lbl_selected.setText(f"已选 {count} 项{extra}")
        _repairing = (self._repair_worker is not None
                      and self._repair_worker.isRunning())
        self.btn_delete.setEnabled(count > 0 and not _repairing)  # 删除仍只认勾选
        for btn in (self.btn_sync, self.btn_force):
            btn.setEnabled(bool(targets) and not _repairing)

    def _sync_ops_enabled(self):
        available = self._current_zone in SYNCABLE
        for btn in (self.btn_sync, self.btn_force):
            btn.setVisible(available)
        _fund_zone = self._current_zone in (ZONE_FIN_REPORT, ZONE_VALUATION)
        self.btn_fund.setVisible(_fund_zone)
        self.btn_fund.setText("⬇ 抓取最新财报…" if self._current_zone == ZONE_FIN_REPORT
                              else "⬇ 抓取当前估值")
        _repairing = (self._repair_worker is not None
                      and self._repair_worker.isRunning())
        self.btn_quality.setEnabled(
            self._current_zone in OHLCV_ZONES and bool(self._items)
            and not _repairing
            and not (self._quality_worker is not None
                     and self._quality_worker.isRunning()))
        self.btn_repair.setEnabled(
            bool(self._last_quality_report)
            and self._current_zone in OHLCV_ZONES and not _repairing)
        self.btn_fund.setToolTip(
            "按报告期批量抓取全市场财报；一次请求覆盖全市场，不逐只打接口。"
            if self._current_zone == ZONE_FIN_REPORT else
            "抓取当前 PE/PB/总市值快照，按今天存一份；不会伪造历史估值。")
        # 非空分区才允许"清空"；不可同步的分区（如财报）也能清
        self.btn_clear.setEnabled(bool(self._items))
        # ★v6.66：**空分区**时必须把出路写出来 —— 旧版这里什么都不说，用户看到的是
        #   "分区空的 + 按钮全灰 + 一条能走的路都没有"（实测：raw 分区搜索 300803 就是这局面）。
        if available and not self._items:
            _q = self._filter_query_symbol()
            self.lbl_status.setText(
                ("本分区当前为空"
                 + (f"（过滤框里的 {_q} 还没下载过）" if _q else "")
                 + " —— 右下角的下载按钮可以把它从云端取进来。"))
        elif _fund_zone and not self._items:
            self.lbl_status.setText(
                "本分区当前为空 —— 点「抓取最新财报…」或「抓取当前估值」建立第一份数据。")

    def _run_fundamentals(self):
        """按当前分区启动财报/估值抓取（网络在 data 层 worker 里）。"""
        zone = self._current_zone
        if self._fund_worker is not None and self._fund_worker.isRunning():
            QMessageBox.information(self, "正在抓取", "上一轮抓取还没结束，请稍等。")
            return
        if zone == ZONE_FIN_REPORT:
            default = latest_report_date().isoformat()
            text, ok = QInputDialog.getText(
                self, "抓取财报",
                "报告期（YYYY-MM-DD，默认最近已过披露截止日的报告期）：",
                text=default)
            if not ok:
                return
            raw = str(text or "").strip().replace("/", "-")
            try:
                if len(raw) == 8 and raw.isdigit():
                    key = datetime.strptime(raw, "%Y%m%d").strftime("%Y-%m-%d")
                else:
                    key = datetime.strptime(raw, "%Y-%m-%d").strftime("%Y-%m-%d")
            except ValueError:
                QMessageBox.warning(self, "报告期格式不对",
                                    "请输入 YYYY-MM-DD（如 2026-09-30）或 YYYYMMDD。")
                return
            worker = FundamentalsWorker("fin_report", report_date=key, parent=self)
            label = f"财报 {key}"
        elif zone == ZONE_VALUATION:
            try:
                symbols = list(self.main_win.engine.list_stock_symbols())
            except Exception:                  # noqa: BLE001
                symbols = []
            if not symbols:
                QMessageBox.information(self, "没有标的",
                                        "花名册为空，先同步花名册后再抓估值。")
                return
            key = datetime.now().strftime("%Y-%m-%d")
            worker = FundamentalsWorker("valuation", symbols=symbols, asof=key, parent=self)
            label = f"估值 {key}"
        else:
            return
        self._fund_worker = worker
        worker.finished_ok.connect(self._on_fundamentals_ok)
        worker.failed.connect(self._on_fundamentals_failed)
        self.btn_fund.setEnabled(False)
        self.lbl_status.setText(f"正在抓取{label}…（网络请求，可能需要十几秒）")
        worker.start()

    def _on_fundamentals_ok(self, rep: dict):
        self.btn_fund.setEnabled(True)
        self._refresh_zones()
        self._scan_current_zone()
        self.lbl_status.setText(str(rep.get("message") or "抓取完成"))

    def _on_fundamentals_failed(self, reason: str):
        self.btn_fund.setEnabled(True)
        self.lbl_status.setText(f"抓取失败：{reason}")
        QMessageBox.warning(self, "抓取失败", str(reason))

    # ==========================================
    # 删除（单条/批量）
    # ==========================================
    def _delete_selected(self):
        names = self._checked_names()
        if not names:
            return
        bytes_ = sum(i["bytes"] for i in self._items if i["name"] in set(names))
        reply = QMessageBox.question(
            self, "删除确认",
            f"即将从【{ZONE_LABELS.get(self._current_zone, self._current_zone)}】"
            f"删除 {len(names)} 项缓存，释放约 {_fmt_bytes(bytes_)}。\n\n"
            f"⚠️ 此操作不可撤销；删除后再次用到会重新联网下载。\n\n确定删除吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return

        failed = [n for n in names if not self.lake.delete_data(self._current_zone, n)]
        self._rescan()
        if failed:
            QMessageBox.warning(
                self, "部分删除失败",
                f"{len(failed)} 项未能删除。\n\n"
                f"常见原因：文件正被其它程序占用（Windows 句柄未释放）。\n"
                f"请稍后重试：{', '.join(failed[:10])}"
                f"{' …' if len(failed) > 10 else ''}")
        else:
            self.lbl_status.setText(f"已删除 {len(names)} 项")

    def _clear_zone(self):
        """清空当前分区 —— 危险入口已被孤立，仍要求键入「清空」确认，双重防呆"""
        zone = self._current_zone
        zone_label = ZONE_LABELS.get(zone, zone)
        count = len(self._items)
        if count == 0:
            QMessageBox.information(self, "提示", "该分区当前为空，无需清空。")
            return
        total_bytes = _fmt_bytes(sum(i["bytes"] for i in self._items))

        # 第一道闸：说明后果
        QMessageBox.warning(
            self, "高危操作",
            f"你即将清空【{zone_label}】分区的全部 {count} 项缓存（约 {total_bytes}）。\n\n"
            f"⚠️ 这会同时影响「市场行情」「市场回测」的本地命中，且不可恢复；\n"
            f"    若确实需要，下一步还要输入「清空」二字才会真正执行。")
        # 第二道闸：必须键入「清空」
        typed, ok = QInputDialog.getText(
            self, "最终确认",
            f"请输入「清空」二字，以确认清空【{zone_label}】分区：")
        if not ok or (typed or "").strip() != "清空":
            self.lbl_status.setText("已取消清空")
            return

        ok_count, total = self.lake.clear_zone(zone)
        self._rescan()
        self.lbl_status.setText(f"已清空 {ok_count}/{total} 项")
        if ok_count < total:
            QMessageBox.warning(self, "部分失败", f"{total - ok_count} 项未能删除（可能被占用），请稍后重试。")

    # ==========================================
    # 同步（更新到最新 / 重新全量下载）—— v1.43：提交给主窗口的后台下载队列
    # ==========================================
    def _sync_selected(self, force_full: bool):
        names = self._sync_targets()      # ★v6.66：空分区/搜索未命中时回落"过滤框里的代码"
        if not names:
            return
        if self._current_zone not in SYNCABLE:
            QMessageBox.information(self, "提示", "该分区暂不支持联网同步。")
            return
        action = "重新全量下载" if force_full else "更新到最新"
        if force_full and len(names) > 20:
            reply = QMessageBox.question(
                self, "确认",
                f"「{action}」会忽略本地已有数据、从 2010 年重新整段下载，"
                f"耗时较长，仅在怀疑数据异常时才需要。\n\n对勾选的 {len(names)} 只继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return

        # ★v1.43：**不再一次性禁用整页按钮**（旧版提交后会把 8 个按钮锁到几十分钟
        #   任务结束）—— 任务交给队列，进度看底部下载条，本页照常可用。
        zone_label = ZONE_LABELS.get(self._current_zone, self._current_zone)
        job_id = self.main_win.downloads.submit(
            f"{action} · {zone_label}", names, zone=self._current_zone,
            force_full=force_full, origin="data_manager")
        self.lbl_status.setText(
            f"已提交到后台（任务 #{job_id}，{len(names)} 只）—— "
            f"进度见底部下载条与「详情」，本页可以继续勾选与浏览。"
            if job_id else "没有可提交的任务（清单为空，或同样的任务已在队列里）。")

    def _on_hub_finished(self, job_id: int, stats: dict) -> None:
        """本页发起的后台任务跑完 ⇒ 刷新分区清单。

        ⚠ 后台完成**不再弹“部分失败”对话框** —— 那等于把用户当前正在做的事打断。
          原因与失败清单去底部条（橙色 ⚠）与队列面板里看（文案单一出口：
          `DownloadJob.receipt_text` + `sync_service.abort_reason_text`）。
        """
        job = self.main_win.downloads.get(job_id)
        if job is None or job.origin != "data_manager":
            return
        if self.isVisible():
            self._rescan()
        else:
            self._pending_rescan = True       # 切回本页时补刷（不丢更新）

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if self._pending_rescan:
            self._pending_rescan = False
            self._rescan()

    # ==========================================
    # 预下载
    # ==========================================
    def _open_bulk(self):
        """批量预下载：**非模态**弹窗（v1.43）。

        旧版靠 `QDialog` 的模态 `exec()` 打开 ⇒ 整个主界面被冻在弹窗后面；而且工作线程
        的 parent 就是弹窗，所以窗口不能关。现在弹窗只负责收参数，任务交给队列。
        """
        if self._bulk_dialog is None:
            # ⚠ parent 必须是**主窗口**而不是本页：非模态弹窗的意义就是"可以切到别的页
            #   继续看盘、下载照跑"，挂在页面上会随页面隐藏一起消失（§7-B11）。
            self._bulk_dialog = BulkDownloadDialog(self.main_win, self.main_win)
        self._bulk_dialog.show()                # 可一直开着，也可以直接关掉
        self._bulk_dialog.raise_()
        self._bulk_dialog.activateWindow()

