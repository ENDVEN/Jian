# ui/dialogs/library_transfer.py
"""函数总库导出/导入窗口（V3 Porcelain & Cobalt + V2 居中窗口）。

只做选择、范围、密码和预览，不读文件、不写库；文件 IO 在 `data/library_io.py`，
密码算法在 `data/library_crypto.py`。
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFrame,
                             QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QSizeGrip, QStackedWidget, QVBoxLayout,
                             QWidget)

from data.library_crypto import MIN_PASSWORD_CHARS
from data.library_transfer import BundleReport, ImportPlan

_QSS = """
QDialog { background: transparent; }
QFrame#TransferWindow {
    background:#FDFDF9; border:1px solid #DDE2EA; border-radius:16px;
}
QFrame#WinHead {
    background:#FFFFFF; border-top-left-radius:16px; border-top-right-radius:16px;
}
QLabel#Kicker { color:#2856D8; font-size:10px; font-weight:700; letter-spacing:1.4px; }
QLabel#WinTitle { color:#18202D; font-size:25px; font-weight:700; }
QLabel#WinSub { color:#697281; font-size:11px; }
QPushButton#Close { border:0; background:transparent; color:#8C96A2; font-size:20px;
    width:30px; height:30px; border-radius:7px; }
QPushButton#Close:hover { background:#F0F2F4; color:#263547; }
QPushButton#StepBtn {
    border:0; background:transparent; color:#9AA3AE; text-align:left;
    padding:0 15px 11px 0; font-size:10px;
}
QPushButton#StepBtn:checked { color:#2856D8; font-weight:700; }
QPushButton#StepBtn:disabled { color:#B6BEC8; }
QFrame#WinBody { background:#FDFDF9; }
QScrollArea { border:0; background:transparent; }
QWidget#MainCol { background:transparent; }
QFrame#Summary { background:#F7F8FA; border-left:1px solid #E1E3E6; }
QLabel#Section { color:#8F99A6; font-size:9px; font-weight:700; letter-spacing:1.4px; }
QPushButton#ScopeCard {
    background:#FFFFFF; border:1px solid #E1E3E6; border-radius:9px;
    text-align:left; min-height:94px;
}
QPushButton#ScopeCard:hover { border-color:#B8C9ED; }
QPushButton#ScopeCard:checked { background:#EDF2FF; border-color:#2856D8; }
QPushButton#ScopeCard:disabled { opacity:.45; }
QCheckBox { color:#354153; font-size:11px; spacing:7px; }
QCheckBox::indicator { width:15px; height:15px; }
QFrame#ContentLine { border-top:1px solid #ECEEED; }
QLabel#Muted { color:#909BA8; font-size:9px; }
QFrame#PlanList { border:1px solid #E1E3E6; border-radius:8px; background:#FFFFFF; }
QFrame#PlanRow { border-bottom:1px solid #ECEEED; background:#FFFFFF; }
QLabel#PlanName { color:#273445; font-size:10.5px; font-weight:600; }
QLabel#PlanMeta { color:#919CA9; font-size:8.8px; }
QLabel#KindBadge { color:#9F763B; background:#FBF5E8; border:1px solid #EADCC5;
    border-radius:8px; padding:2px 6px; font-size:8px; }
QFrame#SecureCard { border:1px solid #E1E3E6; border-radius:9px; background:#FFFFFF; }
QLabel#SecurityTitle { color:#273445; font-size:11px; font-weight:600; }
QLabel#SecurityHint { color:#919CA9; font-size:9px; }
QLineEdit#PassField { border:1px solid #E1E3E6; border-radius:6px; padding:7px 8px;
    background:#FAFBFD; color:#273445; font-size:10px; }
QLineEdit#PassField:focus { border-color:#9EB5EA; }
QLabel#Warn { color:#9A6B32; background:#FBF6EC; border:1px solid #EADCC6;
    border-radius:6px; padding:8px; font-size:9px; }
QFrame#Review { border:1px solid #E1E3E6; border-radius:8px; background:#FFFFFF; }
QLabel#ReviewLabel { color:#909BA8; font-size:10px; }
QLabel#ReviewValue { color:#273445; font-size:10px; font-weight:600; }
QLabel#SummaryBig { color:#18202D; font-size:24px; font-weight:700; }
QLabel#SummaryRow { color:#8F99A6; font-size:9.5px; }
QFrame#Footer { background:#FDFDF9; border-top:1px solid #E1E3E6; }
QPushButton#PrimaryBtn { background:#2856D8; border:1px solid #2856D8; color:#FFFFFF;
    border-radius:8px; padding:9px 16px; font-size:11px; font-weight:600; }
QPushButton#PrimaryBtn:hover { background:#3D6CE7; }
QPushButton#PrimaryBtn:disabled { opacity:.4; }
QPushButton#GhostBtn { background:transparent; border:1px solid #E1E3E6; color:#354153;
    border-radius:8px; padding:9px 14px; font-size:11px; }
QPushButton#GhostBtn:hover { border-color:#B8C3D4; }
QPushButton#PlanSelect { border:0; background:transparent; color:#2856D8;
    font-size:9px; padding:2px 4px; }
QLabel#Error { color:#A5453D; font-size:10px; }
"""


class _WindowDialog(QDialog):
    """无边框但保留确定关闭路径的居中窗口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self.setMinimumSize(760, 600)
        self._drag_offset = None
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(16, 16, 16, 16)
        self.window = QFrame()
        self.window.setObjectName('TransferWindow')
        self._outer.addWidget(self.window)
        self.setStyleSheet(_QSS)

    def install_drag(self, header: QWidget) -> None:
        """无边框窗口的拖拽入口：只从标题区拖动，按钮仍正常点击。"""
        self._drag_header = header
        header.setCursor(Qt.CursorShape.SizeAllCursor)
        for widget in [header] + header.findChildren(QWidget):
            if isinstance(widget, QPushButton):
                continue
            widget.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.MouseButtonPress and \
                getattr(event, 'button', lambda: None)() == Qt.MouseButton.LeftButton:
            self._drag_offset = (event.globalPosition().toPoint()
                                 - self.frameGeometry().topLeft())
            return True
        if event.type() == QEvent.Type.MouseMove and self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            return True
        if event.type() == QEvent.Type.MouseButtonRelease:
            self._drag_offset = None
            return True
        return super().eventFilter(obj, event)

    def add_size_grip(self, footer: QWidget) -> None:
        grip = QSizeGrip(footer)
        grip.setFixedSize(16, 16)
        grip.setToolTip('拖动右下角调整窗口大小')
        footer.layout().addWidget(grip, 0, Qt.AlignmentFlag.AlignBottom)
        self._size_grip = grip

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.window().frameGeometry()
            self.move(geo.center().x() - self.width() // 2,
                      geo.center().y() - self.height() // 2)


class ScopeCard(QPushButton):
    def __init__(self, symbol: str, title: str, desc: str, parent=None):
        super().__init__(parent)
        self.setObjectName('ScopeCard')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 10, 11, 9)
        lay.setSpacing(3)
        s = QLabel(symbol)
        s.setStyleSheet('font-family:Georgia,serif; font-size:17px; color:#8B96A4;')
        s.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(s)
        t = QLabel(title)
        t.setStyleSheet('font-size:11px; font-weight:600; color:#273445;')
        t.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(t)
        d = QLabel(desc)
        d.setStyleSheet('font-size:9px; color:#8C97A4;')
        d.setWordWrap(True)
        d.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(d)
        self._count = QLabel('')
        self._count.setStyleSheet('font-size:9px; color:#8C97A4;')
        self._count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self._count)

    def set_count(self, text: str):
        self._count.setText(str(text))


class LibraryExportDialog(_WindowDialog):
    """V3 视觉 + 居中窗口：范围、内容、方案勾选、密码、摘要。"""

    def __init__(self, parent, function_count: int, filtered_count: int,
                 selected_label: str, plans: list, filtered_plan_keys=None,
                 selected_plan_key: str = '', selected_kind: str = ''):
        super().__init__(parent)
        self.setWindowTitle('导出函数库')
        self.resize(980, 740)
        self._function_count = int(function_count or 0)
        self._filtered_count = int(filtered_count or 0)
        self._selected_kind = str(selected_kind or '')
        self._plans = list(plans or [])
        self._filtered_plan_keys = set(filtered_plan_keys or set())
        self._selected_plan_key = str(selected_plan_key or '')
        self._all_plan_keys = {(str(p.get('kind')), str(p.get('id'))) for p in self._plans}
        self._scope = 'all'
        self._step = 1
        self._plan_checks: list[tuple[QCheckBox, tuple[str, str]]] = []
        self._build(function_count, filtered_count, selected_label)
        self._sync()

    def _build(self, function_count: int, filtered_count: int, selected_label: str):
        root = QVBoxLayout(self.window)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QFrame()
        head.setObjectName('WinHead')
        hl = QHBoxLayout(head)
        hl.setContentsMargins(26, 22, 22, 16)
        left = QVBoxLayout()
        left.setSpacing(3)
        kicker = QLabel('EXPORT / LIBRARY')
        kicker.setObjectName('Kicker')
        left.addWidget(kicker)
        title = QLabel('导出函数库')
        title.setObjectName('WinTitle')
        left.addWidget(title)
        sub = QLabel('从当前上下文开始。先确认带走什么，再决定文件怎么保护；函数与方案分别校验。')
        sub.setObjectName('WinSub')
        sub.setWordWrap(True)
        left.addWidget(sub)
        hl.addLayout(left, 1)
        close = QPushButton('×')
        close.setObjectName('Close')
        close.clicked.connect(self.reject)
        hl.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(head)
        self.install_drag(head)

        nav = QHBoxLayout()
        nav.setContentsMargins(26, 12, 26, 0)
        nav.setSpacing(0)
        self._step_buttons = []
        for i, label in enumerate(('01  内容', '02  保护', '03  确认'), 1):
            button = QPushButton(label)
            button.setObjectName('StepBtn')
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, n=i: self._go_step(n))
            nav.addWidget(button)
            self._step_buttons.append(button)
        nav.addStretch(1)
        root.addLayout(nav)

        body = QFrame()
        body.setObjectName('WinBody')
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self._stack = QStackedWidget()
        self._stack.setObjectName('MainCol')
        self._stack.addWidget(self._scroll_page(
            self._page_content(function_count, filtered_count, selected_label)))
        self._stack.addWidget(self._scroll_page(self._page_protection()))
        self._stack.addWidget(self._scroll_page(self._page_review()))
        bl.addWidget(self._stack, 1)
        self._summary = self._build_summary()
        bl.addWidget(self._summary)
        root.addWidget(body, 1)

        footer = QFrame()
        footer.setObjectName('Footer')
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(26, 12, 24, 14)
        self._footnote = QLabel('函数与方案分别校验')
        self._footnote.setObjectName('Muted')
        fl.addWidget(self._footnote)
        fl.addStretch(1)
        self._back = QPushButton('上一步')
        self._back.setObjectName('GhostBtn')
        self._back.clicked.connect(self._back_step)
        fl.addWidget(self._back)
        self._next = QPushButton('下一步')
        self._next.setObjectName('PrimaryBtn')
        self._next.clicked.connect(self._next_step)
        fl.addWidget(self._next)
        self.add_size_grip(footer)
        root.addWidget(footer)

    @staticmethod
    def _scroll_page(widget: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def _page_content(self, function_count, filtered_count, selected_label):
        page = QWidget()
        page.setObjectName('MainCol')
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(8)

        def section(text):
            label = QLabel(text)
            label.setObjectName('Section')
            lay.addWidget(label)

        section('SCOPE / 从哪里开始')
        scope_row = QHBoxLayout()
        scope_row.setSpacing(7)
        self._scope_group = QButtonGroup(self)
        self._scope_group.setExclusive(True)
        self._scope_cards = {}
        for key, sym, title, desc in (
            ('all', '○', '全部', '函数和方案全部带走'),
            ('filtered', '▤', '当前筛选', '只带走当前列表结果'),
            ('selected', '◎', '当前选中', '只带走高亮的一条'),
        ):
            card = ScopeCard(sym, title, desc)
            card.clicked.connect(lambda _checked=False, k=key: self._choose_scope(k))
            self._scope_group.addButton(card)
            self._scope_cards[key] = card
            scope_row.addWidget(card, 1)
        self._scope_cards['all'].setChecked(True)
        self._scope_cards['all'].set_count(
            f'{function_count + len(self._plans)} 项')
        self._scope_cards['filtered'].set_count(
            f'{filtered_count + len(self._filtered_plan_keys)} 项')
        self._scope_cards['selected'].set_count(
            f'已选 · {selected_label}' if selected_label else '未选中')
        self._scope_cards['selected'].setEnabled(bool(selected_label))
        self._selected_label = selected_label
        lay.addLayout(scope_row)

        section('SECTIONS / 内容')
        self.cb_functions = QCheckBox(f'函数资产     {function_count} 条')
        self.cb_functions.setChecked(function_count > 0)
        self.cb_functions.setEnabled(function_count > 0)
        self.cb_functions.toggled.connect(self._sync)
        lay.addWidget(self.cb_functions)
        self.cb_plans = QCheckBox(f'方案         {len(self._plans)} 条')
        self.cb_plans.setChecked(bool(self._plans))
        self.cb_plans.setEnabled(bool(self._plans))
        self.cb_plans.toggled.connect(self._sync)
        lay.addWidget(self.cb_plans)

        plan_box = QFrame()
        plan_box.setObjectName('PlanList')
        self._plan_lay = QVBoxLayout(plan_box)
        self._plan_lay.setContentsMargins(0, 0, 0, 0)
        self._plan_lay.setSpacing(0)
        for plan in self._plans:
            self._add_plan_row(plan)
        self._plan_box = plan_box
        lay.addWidget(plan_box)
        hint = QLabel('函数范围与方案勾选互相独立；方案可逐条取消。导入时即使方案不可用，函数仍可单独导入。')
        hint.setObjectName('Muted')
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addStretch(1)
        return page

    def _add_plan_row(self, plan: dict):
        kind = '单股回测' if plan.get('kind') == 'backtest' else '筛选方案'
        key = (str(plan.get('kind')), str(plan.get('id')))
        row = QFrame()
        row.setObjectName('PlanRow')
        lay = QHBoxLayout(row)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        cb = QCheckBox()
        cb.setChecked(True)
        cb.toggled.connect(self._sync)
        lay.addWidget(cb)
        text = QVBoxLayout()
        text.setSpacing(1)
        name = QLabel(str(plan.get('name') or '未命名方案'))
        name.setObjectName('PlanName')
        text.addWidget(name)
        meta = QLabel(self._plan_meta(plan))
        meta.setObjectName('PlanMeta')
        text.addWidget(meta)
        lay.addLayout(text, 1)
        badge = QLabel(kind)
        badge.setObjectName('KindBadge')
        lay.addWidget(badge)
        self._plan_lay.addWidget(row)
        self._plan_checks.append((cb, key))

    @staticmethod
    def _plan_meta(plan: dict) -> str:
        payload = plan.get('payload') or {}
        if plan.get('kind') == 'backtest':
            segs = payload.get('segments') or []
            n = len((payload.get('condition_buy') or {}).get('conditions') or [])
            n += len((payload.get('condition_sell') or {}).get('conditions') or [])
            return f'单股回测 · {len(segs)} 段 · {n} 个条件'
        cfg = payload.get('config') or {}
        return f"筛选方案 · {len(str(cfg.get('formula') or ''))} 字条件 · {len(cfg.get('thresholds') or {})} 项阈值"

    def _page_protection(self):
        page = QWidget()
        page.setObjectName('MainCol')
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(8)
        label = QLabel('PROTECT / 文件保护')
        label.setObjectName('Section')
        lay.addWidget(label)
        secure = QFrame()
        secure.setObjectName('SecureCard')
        sl = QVBoxLayout(secure)
        sl.setContentsMargins(12, 11, 12, 11)
        top = QHBoxLayout()
        texts = QVBoxLayout()
        title = QLabel('密码保护')
        title.setObjectName('SecurityTitle')
        texts.addWidget(title)
        hint = QLabel('没有密码无法读取内容；密码不落在文件与日志里。')
        hint.setObjectName('SecurityHint')
        hint.setWordWrap(True)
        texts.addWidget(hint)
        top.addLayout(texts, 1)
        self.cb_encrypt = QCheckBox('启用')
        self.cb_encrypt.toggled.connect(self._sync)
        top.addWidget(self.cb_encrypt)
        sl.addLayout(top)
        fields = QHBoxLayout()
        self.ed_password = QLineEdit()
        self.ed_password.setObjectName('PassField')
        self.ed_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_password.setPlaceholderText(f'密码（至少 {MIN_PASSWORD_CHARS} 位）')
        self.ed_confirm = QLineEdit()
        self.ed_confirm.setObjectName('PassField')
        self.ed_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_confirm.setPlaceholderText('再次输入密码')
        fields.addWidget(self.ed_password)
        fields.addWidget(self.ed_confirm)
        sl.addLayout(fields)
        self._pass_fields = fields
        warn = QLabel('忘记密码无法恢复。加密不是 DRM：买家解密后仍可转卖。')
        warn.setObjectName('Warn')
        warn.setWordWrap(True)
        sl.addWidget(warn)
        lay.addWidget(secure)
        lay.addStretch(1)
        self._password_widgets = (self.ed_password, self.ed_confirm)
        self._toggle_password()
        return page

    def _toggle_password(self):
        on = bool(getattr(self, 'cb_encrypt', None) and self.cb_encrypt.isChecked())
        for widget in getattr(self, '_password_widgets', ()):
            widget.setVisible(on)
            widget.setEnabled(on)

    def _page_review(self):
        page = QWidget()
        page.setObjectName('MainCol')
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(8)
        label = QLabel('REVIEW / 确认')
        label.setObjectName('Section')
        lay.addWidget(label)
        review = QFrame()
        review.setObjectName('Review')
        rl = QVBoxLayout(review)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self._review = {}
        for key, name in (('functions', '函数'), ('plans', '方案'),
                          ('scope', '范围'), ('security', '保护')):
            row = QFrame()
            rowl = QHBoxLayout(row)
            rowl.setContentsMargins(11, 9, 11, 9)
            l = QLabel(name)
            l.setObjectName('ReviewLabel')
            rowl.addWidget(l)
            rowl.addStretch(1)
            v = QLabel('')
            v.setObjectName('ReviewValue')
            rowl.addWidget(v)
            self._review[key] = v
            rl.addWidget(row)
        lay.addWidget(review)
        fname = QLabel('jian_library_YYYYMMDD.jianlib.json')
        fname.setObjectName('Muted')
        lay.addWidget(fname)
        hint = QLabel('函数与方案在同一文件的两个独立 section 中；导入预览会分别显示是否可用。')
        hint.setObjectName('Muted')
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addStretch(1)
        return page

    def _build_summary(self):
        aside = QFrame()
        aside.setObjectName('Summary')
        aside.setFixedWidth(248)
        lay = QVBoxLayout(aside)
        lay.setContentsMargins(17, 17, 17, 14)
        lay.setSpacing(7)
        title = QLabel('EXPORT SUMMARY')
        title.setObjectName('Section')
        lay.addWidget(title)
        card = QFrame()
        card.setObjectName('Review')
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 11, 12, 11)
        cl.setSpacing(4)
        self._sum_f = QLabel('0')
        self._sum_f.setObjectName('SummaryBig')
        cl.addWidget(self._sum_f)
        cl.addWidget(self._muted('函数 · 不含运行结果'))
        self._sum_p = QLabel('0')
        self._sum_p.setObjectName('SummaryBig')
        cl.addWidget(self._sum_p)
        cl.addWidget(self._muted('方案 · 只带定义'))
        for key, name in (('scope', '范围'), ('security', '保护'), ('file', '文件')):
            row = QHBoxLayout()
            l = QLabel(name)
            l.setObjectName('SummaryRow')
            v = QLabel('')
            v.setObjectName('ReviewValue')
            row.addWidget(l)
            row.addStretch(1)
            row.addWidget(v)
            cl.addLayout(row)
            setattr(self, f'_sum_{key}', v)
        lay.addWidget(card)
        note = QLabel('函数与方案会保留两个独立 section；方案版本过高时只跳过方案，不连累函数。')
        note.setObjectName('Muted')
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        return aside

    @staticmethod
    def _muted(text):
        label = QLabel(text)
        label.setObjectName('Muted')
        return label

    def _choose_scope(self, scope: str):
        self._scope = scope
        for key, card in self._scope_cards.items():
            card.setChecked(key == scope)
        self._apply_scope_defaults()
        self._sync()

    def _apply_scope_defaults(self):
        if self._scope == 'selected':
            # 严格“当前选中”：选中的是方案就只带方案，选中的是函数就只带函数。
            self.cb_functions.setChecked(self._selected_kind == 'function')
            self.cb_plans.setChecked(self._selected_kind == 'plan' and bool(self._plans))
        elif self._scope == 'filtered':
            self.cb_functions.setChecked(self._filtered_count > 0)
            self.cb_plans.setChecked(bool(self._filtered_plan_keys))
        else:
            self.cb_functions.setChecked(self._function_count > 0)
            self.cb_plans.setChecked(bool(self._plans))
        if self._scope == 'all':
            wanted = self._all_plan_keys
        elif self._scope == 'filtered':
            wanted = self._filtered_plan_keys
        else:
            wanted = ({self._split_plan_key(self._selected_plan_key)}
                      if self._selected_plan_key else set())
        for cb, key in self._plan_checks:
            cb.setChecked(key in wanted)

    @staticmethod
    def _split_plan_key(key: str):
        parts = str(key).split(':', 2)
        return (parts[1], parts[2]) if len(parts) == 3 else ('', '')

    def _sync(self):
        if not hasattr(self, '_sum_f'):
            return
        if not self.cb_functions.isChecked():
            nf = 0
        elif self._scope == 'filtered':
            nf = self._filtered_count
        elif self._scope == 'selected':
            nf = 1 if self._selected_kind == 'function' else 0
        else:
            nf = self._function_count
        np = sum(1 for cb, _key in self._plan_checks if cb.isChecked()) if self.cb_plans.isChecked() else 0
        self._sum_f.setText(str(nf))
        self._sum_p.setText(str(np))
        self.cb_functions.setText(f'函数资产     {nf} 条')
        self.cb_plans.setText(f'方案         {np}/{len(self._plans)} 条')
        for cb, _key in self._plan_checks:
            cb.setEnabled(self.cb_plans.isChecked())
        self._sum_scope.setText('全部' if self._scope == 'all'
                                else '当前筛选' if self._scope == 'filtered' else '当前选中')
        self._sum_security.setText('密码保护' if self.cb_encrypt.isChecked() else '未加密')
        self._sum_file.setText('1 个 JSON')
        self._toggle_password()
        for button, n in zip(self._step_buttons, (1, 2, 3)):
            button.setChecked(n == self._step)
            button.setEnabled(n <= self._step)
        self._back.setVisible(self._step > 1)
        self._next.setText('导出文件' if self._step == 3 else '下一步')
        self._footnote.setText('函数与方案分别校验')
        if self._step == 3:
            self._review['functions'].setText(f'{nf} 条')
            self._review['plans'].setText(f'{np} 条')
            self._review['scope'].setText(self._sum_scope.text())
            self._review['security'].setText(self._sum_security.text())

    def _go_step(self, step: int):
        if step <= self._step:
            self._step = step
            self._stack.setCurrentIndex(step - 1)
            self._sync()

    def _back_step(self):
        if self._step > 1:
            self._go_step(self._step - 1)

    def _next_step(self):
        if self._step < 3:
            self._step += 1
            self._stack.setCurrentIndex(self._step - 1)
            self._sync()
            return
        if self.cb_encrypt.isChecked():
            p = self.ed_password.text()
            if len(p) < MIN_PASSWORD_CHARS:
                self._set_error(f'密码至少 {MIN_PASSWORD_CHARS} 位。')
                return
            if p != self.ed_confirm.text():
                self._set_error('两次输入的密码不一致。')
                return
        self.accept()

    def _set_error(self, text: str):
        if not hasattr(self, '_error'):
            self._error = QLabel('')
            self._error.setObjectName('Error')
            self._error.setWordWrap(True)
            self._next.parentWidget().layout().insertWidget(1, self._error)
        self._error.setText(text)

    def selection(self) -> tuple[bool, bool, str, list[tuple[str, str]], str]:
        plan_ids = [(kind, pid) for cb, (kind, pid) in self._plan_checks
                    if self.cb_plans.isChecked() and cb.isChecked()]
        return (self.cb_functions.isChecked(), self.cb_plans.isChecked(),
                self._scope, plan_ids,
                self.ed_password.text() if self.cb_encrypt.isChecked() else '')


class LibraryImportDialog(_WindowDialog):
    """双 section 预览；视觉与导出窗口同一套，不写盘。"""

    def __init__(self, parent, report: BundleReport, plan: ImportPlan):
        super().__init__(parent)
        self.setWindowTitle('导入函数库')
        self.resize(760, 620)
        root = QVBoxLayout(self.window)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QFrame()
        head.setObjectName('WinHead')
        hl = QHBoxLayout(head)
        hl.setContentsMargins(25, 21, 21, 15)
        left = QVBoxLayout()
        k = QLabel('IMPORT / LIBRARY')
        k.setObjectName('Kicker')
        left.addWidget(k)
        t = QLabel('导入函数库')
        t.setObjectName('WinTitle')
        left.addWidget(t)
        s = QLabel('先看两个 section 的校验结果；函数和方案互相独立。')
        s.setObjectName('WinSub')
        left.addWidget(s)
        hl.addLayout(left, 1)
        close = QPushButton('×')
        close.setObjectName('Close')
        close.clicked.connect(self.reject)
        hl.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(head)
        self.install_drag(head)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 16, 24, 14)
        lay.setSpacing(8)
        self.cb_functions, fbox = self._section_box(
            lay, '函数', report.section('functions'),
            plan.functions, plan.skipped_functions)
        self.cb_plans, pbox = self._section_box(
            lay, '方案', report.section('plans'),
            plan.plans, plan.skipped_plans)
        if plan.warnings:
            warn = QLabel('；'.join(plan.warnings[:4]))
            warn.setObjectName('Warn')
            warn.setWordWrap(True)
            lay.addWidget(warn)
        if report.error:
            err = QLabel(f'⚠ {report.error}')
            err.setObjectName('Error')
            err.setWordWrap(True)
            lay.addWidget(err)
        lay.addStretch(1)
        root.addWidget(body, 1)

        footer = QFrame()
        footer.setObjectName('Footer')
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(24, 12, 22, 14)
        self._footnote = QLabel('校验通过才会写库；写前自动备份')
        self._footnote.setObjectName('Muted')
        fl.addWidget(self._footnote)
        fl.addStretch(1)
        cancel = QPushButton('取消')
        cancel.setObjectName('GhostBtn')
        cancel.clicked.connect(self.reject)
        fl.addWidget(cancel)
        self._ok = QPushButton('确认导入')
        self._ok.setObjectName('PrimaryBtn')
        self._ok.clicked.connect(self._accept_if_any)
        fl.addWidget(self._ok)
        self.add_size_grip(footer)
        root.addWidget(footer)
        self._sync_enabled()

    def _section_box(self, lay, title, section, items, skipped):
        box = QFrame()
        box.setObjectName('Review')
        bl = QVBoxLayout(box)
        bl.setContentsMargins(12, 10, 12, 10)
        cb = QCheckBox(title)
        status = '可导入' if section.ok else '已跳过'
        if not section.present:
            status = '文件内没有这个 section'
        elif not section.compatible:
            status = '版本/结构不兼容'
        elif not section.checksum_ok:
            status = 'checksum 不一致'
        cb.setText(f'{title}：{len(items)} 条 · {status}'
                   + (f' · 已跳过 {skipped} 条' if skipped else ''))
        cb.setEnabled(bool(section.ok))
        cb.setChecked(bool(section.ok))
        cb.toggled.connect(self._sync_enabled)
        bl.addWidget(cb)
        if section.issues:
            detail = '；'.join(i.message for i in section.issues[:3])
            line = QLabel(detail)
            line.setObjectName('Error')
            line.setWordWrap(True)
            bl.addWidget(line)
        lay.addWidget(box)
        return cb, box

    def _accept_if_any(self):
        if self.selection() != (False, False):
            self.accept()

    def _sync_enabled(self):
        if hasattr(self, '_ok'):
            self._ok.setEnabled(self.selection() != (False, False))

    def selection(self) -> tuple[bool, bool]:
        return bool(self.cb_functions.isChecked()), bool(self.cb_plans.isChecked())
