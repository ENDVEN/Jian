"""主题运行时（★THEME-DARK T1–T4）：把 `ui.theme` 的令牌落到 Qt 应用。

职责（只有这一处改全局外观，页面不各写一套）：
  1. **QSS 边界翻译**：给 `QWidget.setStyleSheet` 装上薄钩子 —— 页面/QSS 常量照旧写「浅色版」，
     进入控件前统一经 `ui.theme.theme_qss()` 翻译成当前主题颜色（浅色主题恒等 ⇒ 旧外观零变化）；
     同时记住原始 QSS，切换主题时对全部存活控件一键重刷（含已打开弹窗/菜单）。
  2. **应用调色板 / pyqtgraph**：调用 `styles.apply_app_palette()` 与
     `chart_style.apply_theme_palette()` 同步调色板与图表默认前后景。
  3. **主题切换入口**：`init_theme(app)`（启动时）/ `apply_theme(app[, name])`（设置页切换或外部调用）。
     支持 `light` / `dark` / `auto`（跟随系统深浅色，并监听系统切换）。
  4. **扩展监听**：`register_theme_listener(cb)` 供图表等非 QSS 组件在主题切换后刷新；
     自定义主题通过 `ui.theme.register_theme()` 注册后，设置页与全站外观自动跟随。
"""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from core.preferences import preferences
from ui import theme

logger = logging.getLogger(__name__)

__all__ = [
    "install_theme_hooks", "init_theme", "apply_theme", "current_preference",
    "system_dark", "register_theme_listener", "unregister_theme_listener",
    "reapply_widget_styles",
]

_HOOK_INSTALLED = False
_ORIG_SET_STYLESHEET = None
_ORIG_LABEL_SET_TEXT = None
_ORIG_SET_TOOLTIP = None
_SYSTEM_LISTENER_CONNECTED = False
_SCHEME_HANDLER = None
_LISTENERS: list = []
_APPLYING = False

THEME_PREF_KEY = "theme"


def install_theme_hooks() -> None:
    """安装 QSS/富文本翻译钩子（幂等；可在无 QApplication 时提前装，建窗后全部生效）。

    覆盖范围：
      · `QWidget.setStyleSheet`：全部局部 QSS（直写颜色串的旧控件）；
      · `QLabel.setText`：富文本 HTML（`<span style="color:#...">` 这类 QSS 管不到的文字）；
      · `QWidget.setToolTip`：富文本 tooltip。
    浅色主题下三者都是恒等变换（旧行为逐字符不变），各自记住原始文本供主题切换时重刷。
    """
    global _HOOK_INSTALLED, _ORIG_SET_STYLESHEET
    global _ORIG_LABEL_SET_TEXT, _ORIG_SET_TOOLTIP
    if _HOOK_INSTALLED:
        return
    _ORIG_SET_STYLESHEET = QWidget.setStyleSheet
    _ORIG_LABEL_SET_TEXT = QLabel.setText
    _ORIG_SET_TOOLTIP = QWidget.setToolTip

    def _patched_set_style_sheet(self, sheet):  # noqa: ANN001
        raw = "" if sheet is None else str(sheet)
        try:
            setattr(self, "_jian_raw_qss", raw)
        except Exception:  # noqa: BLE001 —— 极端 C++ 包装对象不可挂属性时忽略
            pass
        return _ORIG_SET_STYLESHEET(self, theme.theme_qss(raw) if raw else raw)

    def _patched_label_set_text(self, text):  # noqa: ANN001
        raw = "" if text is None else str(text)
        try:
            setattr(self, "_jian_raw_text", raw)
        except Exception:  # noqa: BLE001
            pass
        return _ORIG_LABEL_SET_TEXT(self, theme.theme_qss(raw) if raw else raw)

    def _patched_set_tooltip(self, tip):  # noqa: ANN001
        raw = "" if tip is None else str(tip)
        try:
            setattr(self, "_jian_raw_tip", raw)
        except Exception:  # noqa: BLE001
            pass
        return _ORIG_SET_TOOLTIP(self, theme.theme_qss(raw) if raw else raw)

    QWidget.setStyleSheet = _patched_set_style_sheet
    QLabel.setText = _patched_label_set_text
    QWidget.setToolTip = _patched_set_tooltip
    _HOOK_INSTALLED = True


def current_preference() -> str:
    """偏好里的主题值：light / dark / auto / 自定义主题 id（坏值回落 light）。"""
    try:
        raw = preferences.get(THEME_PREF_KEY)
    except Exception:  # noqa: BLE001
        raw = None
    name = str(raw or "light").strip().lower()
    if name == theme.AUTO_THEME:
        return theme.AUTO_THEME
    return name if name in theme.THEME_SPECS else "light"


def system_dark(app=None) -> bool:
    """系统当前是否深色（Qt 6.5+ StyleHints；取不到时退回 light）。"""
    app = app or QApplication.instance()
    if app is None:
        return False
    try:
        hints = app.styleHints()
        if hasattr(hints, "colorScheme"):
            return hints.colorScheme() == Qt.ColorScheme.Dark
    except Exception:  # noqa: BLE001
        pass
    return False


def _resolve(pref: str | None, app=None) -> str:
    raw = str(pref or "").strip().lower()
    if not raw:
        raw = current_preference()
    if raw == theme.AUTO_THEME:
        # 清掉之前显式覆盖过的 colorScheme，才能读到系统真实深浅色
        try:
            if app is not None and hasattr(app.styleHints(), "setColorScheme"):
                app.styleHints().setColorScheme(Qt.ColorScheme.Unknown)
        except Exception:  # noqa: BLE001
            pass
        return theme.resolve_theme_name(raw, system_dark=system_dark(app))
    return theme.resolve_theme_name(raw)


def _sync_native_scheme(app, pref: str) -> None:
    """同步原生标题栏/菜单深浅色；`auto` 时交还给系统（Unknown = 跟随系统）。"""
    if app is None:
        return
    try:
        if not hasattr(app.styleHints(), "setColorScheme"):
            return
        if str(pref or "").strip().lower() == theme.AUTO_THEME:
            app.styleHints().setColorScheme(Qt.ColorScheme.Unknown)
        else:
            app.styleHints().setColorScheme(
                Qt.ColorScheme.Dark if theme.is_dark_theme() else Qt.ColorScheme.Light)
    except Exception:  # noqa: BLE001
        pass


def _connect_system_listener(app) -> None:
    global _SYSTEM_LISTENER_CONNECTED, _SCHEME_HANDLER
    if app is None or _SYSTEM_LISTENER_CONNECTED:
        return
    try:
        hints = app.styleHints()
        if not hasattr(hints, "colorSchemeChanged"):
            return
    except Exception:  # noqa: BLE001
        return

    def _on_scheme_changed(*_args):  # noqa: ANN001
        if current_preference() != theme.AUTO_THEME:
            return
        try:
            apply_theme(QApplication.instance(), theme.AUTO_THEME)
        except Exception as exc:  # noqa: BLE001
            logger.warning("跟随系统主题切换失败: %s: %s", type(exc).__name__, exc)

    _SCHEME_HANDLER = _on_scheme_changed
    try:
        hints.colorSchemeChanged.connect(_on_scheme_changed)
        _SYSTEM_LISTENER_CONNECTED = True
    except Exception:  # noqa: BLE001
        pass


def init_theme(app=None, name: str | None = None) -> str:
    """启动期主题初始化：装钩子 + 读偏好/解析 auto + 设当前主题 + 同步 pyqtgraph。

    ⚠ 调色板由 `main.py` 在 `apply_app_palette(app)`（§10-17 断言顺序）里应用；
      这里只设主题态与 pyqtgraph，不重复改 palette。
    """
    install_theme_hooks()
    app = app or QApplication.instance()
    resolved = _resolve(name, app)
    theme.set_theme(resolved)
    _connect_system_listener(app)
    _sync_native_scheme(app, current_preference() if name is None else name)
    try:
        from ui.widgets import chart_style
        chart_style.apply_theme_palette()
        chart_style.apply_pyqtgraph_config()
    except Exception as exc:  # noqa: BLE001 —— 图表库未装也不该拦启动
        logger.warning("主题图表默认色同步失败: %s: %s", type(exc).__name__, exc)
    logger.info("主题已初始化: %s（偏好=%s）", resolved, current_preference())
    return resolved


def register_theme_listener(callback) -> None:
    """登记主题切换后的额外刷新回调（非 QSS 组件：自绘图表/自定义控件等）。"""
    if callable(callback) and callback not in _LISTENERS:
        _LISTENERS.append(callback)


def unregister_theme_listener(callback) -> None:
    if callback in _LISTENERS:
        _LISTENERS.remove(callback)


def reapply_widget_styles(app) -> int:
    """把当前主题重刷到全部存活控件（QSS/富文本重翻译 + token 化页面重建 + 重绘）。"""
    global _ORIG_SET_STYLESHEET
    if app is None:
        return 0
    if _ORIG_SET_STYLESHEET is None:
        install_theme_hooks()
    widgets = list(app.allWidgets())
    # 先让 token 化页面/容器自己重建 QSS（它们可能按主题动态拼样式）
    for w in widgets:
        fn = getattr(w, "apply_theme", None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
    count = 0
    for w in widgets:
        try:
            raw = getattr(w, "_jian_raw_qss", None)
            if raw:
                _ORIG_SET_STYLESHEET(w, theme.theme_qss(raw))
                count += 1
            raw_text = getattr(w, "_jian_raw_text", None)
            if raw_text is not None and _ORIG_LABEL_SET_TEXT is not None:
                _ORIG_LABEL_SET_TEXT(w, theme.theme_qss(raw_text))
            raw_tip = getattr(w, "_jian_raw_tip", None)
            if raw_tip is not None and _ORIG_SET_TOOLTIP is not None:
                _ORIG_SET_TOOLTIP(w, theme.theme_qss(raw_tip))
            w.update()
        except Exception:  # noqa: BLE001 —— 单个控件失败不影响其它控件
            continue
    return count


def apply_theme(app=None, name: str | None = None) -> str:
    """应用主题（即时生效）：设置页切换、跟随系统变化与外部调用共用同一入口。"""
    global _APPLYING
    if _APPLYING:
        return theme.current_theme_name()
    _APPLYING = True
    try:
        install_theme_hooks()
        app = app or QApplication.instance()
        pref = current_preference() if name is None else str(name)
        resolved = _resolve(pref, app)
        theme.set_theme(resolved)
        _connect_system_listener(app)
        _sync_native_scheme(app, pref)
        if app is not None:
            try:
                from ui.widgets.styles import apply_app_palette
                apply_app_palette(app)
            except Exception as exc:  # noqa: BLE001
                logger.warning("应用调色板失败: %s: %s", type(exc).__name__, exc)
        try:
            from ui.widgets import chart_style
            chart_style.apply_theme_palette()
            chart_style.apply_pyqtgraph_config()
        except Exception as exc:  # noqa: BLE001
            logger.warning("图表主题色同步失败: %s: %s", type(exc).__name__, exc)
        if app is not None:
            reapply_widget_styles(app)
            try:
                from ui.widgets import chart_style
                chart_style.refresh_charts_in_app(app)
            except Exception as exc:  # noqa: BLE001
                logger.warning("图表重刷失败: %s: %s", type(exc).__name__, exc)
        for cb in list(_LISTENERS):
            try:
                cb(resolved)
            except Exception:  # noqa: BLE001
                logger.warning("主题监听回调失败: %s", cb, exc_info=True)
        logger.info("主题已切换: %s", resolved)
        return resolved
    finally:
        _APPLYING = False
