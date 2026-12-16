# ui/widgets/download_bar.py
"""主窗口底部的**下载状态条** (v1.43 · §7-B11) —— 后台下载时的唯一全局可见出口。

【为什么放在主窗口而不是各页面】
  下载是**跨页面**的长任务（几十分钟），而页面级回执有三个天生缺陷：
  ① 用户切走页面就看不见了；② 页面销毁时进度跟着没了；③ 每个页面各画一条 = 三套进度真源。
  ⇒ 真源在 `ui/download_hub.py`，本条只是它的一个**投影**（同 §11.5-11 单一状态源）。

【形态对齐样板】（v1.43 收口 · `design/1.43-bg-download/index.html`）
  `⬇ 任务名 [进度条 flex:1] 223/5849 · 正在处理 000622  约剩 31 分钟  ⚠  · 排队 1  [详情][中断]`
  · **整条是一张浮动卡片**（白底 + 1px 描边 + 圆角 10 + 柔和阴影，四周留出边距）——
    用户实测反馈："直接写在页面里"太丑，要"加一个方框来美化和隔离一下" ⇒ 与内容区
    （白卡 + 描边）同一套视觉语言，而不是一条贴边的色带；
  · 进度条**弹性**（样板 `flex:1`，不是钉死宽度）；
  · 图标**三态变色**：进行中=蓝 ⬇ / 完成=绿 ✅ / 中断·失败=橙 ⚠；
  · 有失败时给一个 `⚠` 短标记（原因进 tooltip，正文不长篇）；
  · 单行标签只放**短状态** + 水平 `Ignored` ⇒ 绝不撑大窗口最小宽度（§11.5-73）。
  文案不自己拼：任务名 / 进度 / 预计剩余 / 完成回执全部来自 `DownloadJob`。
"""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel,
                             QProgressBar, QPushButton, QSizePolicy, QVBoxLayout,
                             QWidget)

from ui.download_jobs import STATUS_CANCELLED, STATUS_DONE, STATUS_QUEUED, STATUS_RUNNING   # ★1.59：真源直连
from ui.widgets.custom_widgets import (FLAT_QSS,          # ★v6.70 §9-F③ 样式唯一出口
                                        SYNC_ACTION_LABEL)

_BAR_QSS = ("QWidget#DownloadBar { background:transparent; }"
            "QFrame#BarCard { background:#FFFFFF; border:1px solid #DCE3EC;"
            " border-radius:10px; }"
            "QLabel#BarName { font-size:12.5px; font-weight:bold; color:#1F2430; }"
            "QLabel#BarTxt { font-size:12px; color:#8A94A6; }"
            "QLabel#BarEta { font-size:12px; font-weight:bold; color:#1F2430; }"
            "QLabel#BarQueue { font-size:11.5px; color:#8A94A6; }"
            "QLabel#BarWarn { font-size:12px; font-weight:bold; color:#E65100; }"
            "QProgressBar#BarProg { border:none; border-radius:3px; background:#EDF1F6; }"
            "QProgressBar#BarProg::chunk { background:#1976D2; border-radius:3px; }")
_STOP_QSS = ("QPushButton { color:#E65100; background:transparent; border:none; "
             "padding:0 10px; font-weight:bold; border-radius:6px; }"
             "QPushButton:hover { background:#FFF3E0; }")
# 三态图标 + 颜色（与样板 `.bar.done .ico / .bar.err .ico` 同源：绿=成功、橙=中断/失败）
_ICONS = {
    STATUS_RUNNING: ("⬇", "#1976D2"),
    STATUS_QUEUED: ("⬇", "#8A94A6"),
    STATUS_DONE: ("✅", "#2E7D32"),
    STATUS_CANCELLED: ("⚠", "#E65100"),
}


class DownloadBar(QWidget):
    """一行：`⬇ 任务名 ▮▮▮▮ 223/5849 · 000622  约剩 31 分钟  ⚠ · 排队 2  [详情] [中断]`"""

    sig_detail = pyqtSignal()          # 打开队列面板（面板由主窗口持有）

    def __init__(self, hub, parent=None):
        super().__init__(parent)
        self._hub = hub
        self.setObjectName("DownloadBar")
        self.setStyleSheet(_BAR_QSS)
        # ★ 整条 = **浮动卡片**：外层只负责"留出边距"，卡片本体（描边/圆角）在内层。
        #   外层隐藏 ⇒ 整块消失，不留一条常驻"皮"（§11.5-81④）。
        # ⚠ 不再给卡片挂 QGraphicsDropShadowEffect：Qt 6.11.2 下 QProgressBar.setValue()
        #   会同步触发 repaint，叠加 QGraphicsDropShadowEffect 的源 pixmap 渲染路径，
        #   曾在高频进度刷新时原生栈溢出（WER: Qt6Widgets.dll c00000fd，
        #   QWidgetPrivate::paintSiblingsRecursive）；改用描边卡片，视觉保持同一形态。
        self.setFixedHeight(50)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 6, 12, 8)
        outer.setSpacing(0)
        card = QFrame(self)
        card.setObjectName("BarCard")
        card.setFixedHeight(36)
        outer.addWidget(card)

        lay = QHBoxLayout(card)
        lay.setContentsMargins(12, 0, 10, 0)
        lay.setSpacing(8)
        self.lbl_ico = QLabel("⬇")
        self.lbl_ico.setStyleSheet("font-size:13px; font-weight:bold; color:#1976D2;")
        self.lbl_name = QLabel(SYNC_ACTION_LABEL)
        self.lbl_name.setObjectName("BarName")
        self.bar = QProgressBar()
        self.bar.setObjectName("BarProg")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(6)
        self.bar.setMinimumWidth(120)          # ★ 弹性（样板 flex:1），**不钉死宽度**
        self.lbl_txt = QLabel("")
        self.lbl_txt.setObjectName("BarTxt")
        # ★ 可缩不可撑：长文本一律进 tooltip，别让单行 QLabel 顶大窗口最小宽度（§11.5-73）
        self.lbl_txt.setSizePolicy(QSizePolicy.Policy.Ignored,
                                   QSizePolicy.Policy.Preferred)
        self.lbl_eta = QLabel("")
        self.lbl_eta.setObjectName("BarEta")
        self.lbl_warn = QLabel("⚠")
        self.lbl_warn.setObjectName("BarWarn")
        self.lbl_warn.hide()
        self.lbl_queue = QLabel("")
        self.lbl_queue.setObjectName("BarQueue")

        self.btn_detail = QPushButton("详情")
        self.btn_detail.setStyleSheet(FLAT_QSS)
        self.btn_detail.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_detail.clicked.connect(self.sig_detail.emit)
        self.btn_stop = QPushButton("中断")
        self.btn_stop.setStyleSheet(_STOP_QSS)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setToolTip("停止当前任务（已下载的部分会保留，下次自动跳过）")
        self.btn_stop.clicked.connect(self._stop)
        self.btn_close = QPushButton("✕")
        self.btn_close.setStyleSheet(FLAT_QSS)
        self.btn_close.setFixedWidth(28)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setToolTip("收起这条回执（不会停止下载；要停请点「中断」）")
        self.btn_close.clicked.connect(self.dismiss)

        # 进度条与文本按样板 1:2 分配富余宽度（其余控件保持自然宽度）
        for widget in (self.lbl_ico, self.lbl_name):
            lay.addWidget(widget)
        lay.addWidget(self.bar, 1)
        lay.addWidget(self.lbl_txt, 2)
        for widget in (self.lbl_eta, self.lbl_warn, self.lbl_queue,
                       self.btn_detail, self.btn_stop, self.btn_close):
            lay.addWidget(widget)

        self._shown_id: int | None = None      # 当前显示的是哪条任务（收起判据）
        self._dismissed_id: int | None = None  # 用户✕掉的那条（不再重复弹出来）
        # 高频进度（一次日快照可达 5000+ 次）下只做真正变化的 Qt 调用：
        # 旧版每次刷新都重设 stylesheet / setValue / show()，会触发大量同步重绘。
        self._last_color = "#1976D2"
        self._last_tip: str | None = None
        self.hide()
        hub.jobs_changed.connect(self.refresh)
        hub.job_progress.connect(lambda *_: self.refresh())
        hub.job_finished.connect(lambda *_: self.refresh())
        hub.activity_changed.connect(lambda *_: self.refresh())

    # ==========================================
    def _stop(self) -> None:
        """中断**当前这一条**任务。

        ⚠ 这里**不能**用 `cancel(None)`：那是"停当前 + 清空排队"，会把用户还排着的任务
          一起静默取消；而按钮文案/tooltip 说的是"停止当前任务"（§11.5-82）。
          要全停请到队列面板点「全部中断」。
        """
        job = self._hub.current
        if job is not None:
            self._hub.cancel(job.id)
        self.refresh()

    def dismiss(self) -> None:
        """用户✕掉当前这条（主要是“已经看到完成了”的回执）⇒ 不再重复弹出来。"""
        self._dismissed_id = self._shown_id
        self.hide()

    @staticmethod
    def _sync_visible(widget: QWidget, flag: bool) -> None:
        """只在显隐状态真变化时调 setVisible（避免高频无谓布局/重绘）。"""
        if widget.isHidden() != (not flag):
            widget.setVisible(flag)

    def refresh(self) -> None:
        """投影 hub 的状态。真源全在 hub，这里不存任何任务数据。"""
        hub = self._hub
        job = hub.current or hub.next_queued()
        if job is None:
            job = hub.last_finished()          # 全跑完了 ⇒ 留一条可点的回执
            if job is None or job.id == self._dismissed_id:
                self.hide()
                return
        self._shown_id = job.id
        running = job.status == STATUS_RUNNING
        queued = max(0, hub.pending_count() - (1 if running else 0))
        icon, color = _ICONS.get(job.status if job.status in _ICONS else STATUS_QUEUED,
                                 _ICONS[STATUS_QUEUED])
        if self.lbl_ico.text() != icon:
            self.lbl_ico.setText(icon)
        if color != self._last_color:
            self.lbl_ico.setStyleSheet(f"font-size:13px; font-weight:bold; color:{color};")
            self._last_color = color
        if self.lbl_name.text() != job.label:
            self.lbl_name.setText(job.label)
        # ★ 进度条只在百分比真变化时 setValue；QProgressBar.setValue() 会同步 repaint()。
        #   同时恢复 range（show_stopping 会把进度条切到 busy 0,0，回来时必须是 0..100）。
        pct = int(job.percent)
        if self.bar.minimum() != 0 or self.bar.maximum() != 100:
            self.bar.setRange(0, 100)
        if self.bar.value() != pct:
            self.bar.setValue(pct)
        ptx = job.progress_text()
        if self.lbl_txt.text() != ptx:
            self.lbl_txt.setText(ptx)
        _eta_txt = job.eta_text()
        _tip = (f"#{job.id} {job.label}\n{ptx}\n"
                + ((f"预计：{_eta_txt}" if _eta_txt else "") if running
                   else job.receipt_text()))
        if _tip != self._last_tip:
            self.lbl_txt.setToolTip(_tip)
            self._last_tip = _tip
        _stopping = bool(getattr(job, "cancel_requested", False))
        _eta = "" if _stopping else _eta_txt
        if self.lbl_eta.text() != _eta:
            self.lbl_eta.setText(_eta)
        hint = job.hint_text
        fail = len(job.failures)
        warn = bool(hint or fail)
        self._sync_visible(self.lbl_warn, warn)
        warn_tip = hint or (f"{fail} 只未下载成功 —— 点「详情」看清单与可重试项")
        if self.lbl_warn.toolTip() != warn_tip:
            self.lbl_warn.setToolTip(warn_tip)
        queue_txt = f"· 排队 {queued}" if queued and running else ""
        if self.lbl_queue.text() != queue_txt:
            self.lbl_queue.setText(queue_txt)
        live = running or job.status == STATUS_QUEUED or queued > 0
        self._sync_visible(self.btn_stop, live)
        stop_txt = "正在停止" if _stopping else "中断"
        if self.btn_stop.text() != stop_txt:
            self.btn_stop.setText(stop_txt)
        stop_enabled = bool(live and not _stopping)
        if self.btn_stop.isEnabled() != stop_enabled:
            self.btn_stop.setEnabled(stop_enabled)
        # ✕ 只在"回执态"给：任务在跑时它按了也收不起来（下一次投影会立刻把条弹回来，
        #   因为运行中的任务不走 `_dismissed_id` 分支）⇒ 给了等于骗用户。
        #   要收起请到队列面板；要停请按「中断」。
        self._sync_visible(self.btn_close, not live)
        if self.isHidden():
            self.show()

    def show_stopping(self, waited_ms: int = 0) -> None:
        """★v6.70 / §9-F①：退出守卫期间的「正在停止…」（取代“整屏冻住、一句话都不说”）。

        【为什么需要它】旧版 `hub.shutdown()` 是一次 `wait(15000)` 阻塞主线程 ⇒
        用户只能猜“程序是不是死了”。现在主窗口分片等，每片调本方法把“已等多久”刷出来。
        ⚠ 与 `refresh()` 同纪律：**不存任何任务数据**，只写文案；进度条走 busy 条纹
        （不知道还要多久就别画假进度 —— §10-4 诚实）。由调用方转一圈事件循环才会真重画。
        """
        self.lbl_ico.setText("⏳")
        self.lbl_ico.setStyleSheet("font-size:13px; font-weight:bold; color:#E65100;")
        self._last_color = None                 # 归还 refresh 时必须重刷颜色/进度条
        self._last_tip = None
        self.lbl_name.setText("正在停止后台下载…")
        self.lbl_name.setToolTip("已请求中断，正在等当前这一只把这次网络请求跑完（不硬杀线程）")
        self.lbl_txt.setText(f"已等待 {waited_ms / 1000.0:.1f} 秒")
        self.lbl_eta.setText("")
        self.lbl_queue.setText("")
        self.lbl_warn.setVisible(False)
        self.btn_stop.setVisible(False)      # 已经在停了，再给「中断」只会让人以为没反应
        self.btn_close.setVisible(False)     # 同理：这条回执不该被 ✕ 掉（它说的是退出本身）
        self.bar.setRange(0, 0)              # busy 模式
        self.show()

