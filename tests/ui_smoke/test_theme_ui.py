"""主题运行时 UI 冒烟（★THEME-DARK T1–T4）：QSS/富文本翻译、设置页切换、可扩展主题。"""
from __future__ import annotations

import os
import tempfile
import unittest
from dataclasses import replace

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from config import settings
from core.preferences import DEFAULTS, preferences
from ui import theme
from ui.theme import DARK, LIGHT, THEME_SPECS, ThemeSpec, register_theme, unregister_theme
from ui.theme_runtime import (apply_theme, install_theme_hooks, reapply_widget_styles,
                              system_dark)


def _app():
    return QApplication.instance() or QApplication([])


class ThemeUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()
        install_theme_hooks()

    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_path = preferences.path
        self._old_data = dict(preferences._data)
        self._tmp = tempfile.mkdtemp(prefix="jian_theme_ui_")
        settings.USER_DATA_DIR = self._tmp
        preferences.path = os.path.join(self._tmp, "preferences.json")
        preferences._data = dict(DEFAULTS)
        apply_theme(self.app, "light")

    def tearDown(self):
        apply_theme(self.app, "light")
        try:
            unregister_theme("test_dark_plus")
        except Exception:  # noqa: BLE001
            pass
        theme.set_theme("light")
        settings.USER_DATA_DIR = self._old_dir
        preferences.path = self._old_path
        preferences._data = self._old_data

    def test_widget_qss_and_rich_text_switch_live(self):
        w = QWidget()
        w.setStyleSheet("QWidget { background:#FFFFFF; color:#1976D2;"
                        " border:1px solid #E4E9F0; }")
        lbl = QLabel()
        lbl.setStyleSheet("color:#8A94A6;")
        lbl.setText("<span style='color:#C62828'>跌</span>")
        self.assertIn("#1976D2", w.styleSheet())
        self.assertIn("#C62828", lbl.text())

        apply_theme(self.app, "dark")
        self.assertIn(DARK.accent, w.styleSheet())
        self.assertIn(DARK.surface, w.styleSheet())
        self.assertIn(DARK.border, w.styleSheet())
        self.assertIn(DARK.faint, lbl.styleSheet())
        self.assertIn(DARK.negative, lbl.text())
        pal = self.app.palette()
        self.assertEqual(pal.color(QPalette.ColorRole.Base).name().lower(),
                         DARK.surface.lower())
        self.assertEqual(pal.color(QPalette.ColorRole.Text).name().lower(),
                         DARK.text.lower())

        apply_theme(self.app, "light")
        self.assertIn("#1976D2", w.styleSheet())
        self.assertIn("#FFFFFF", w.styleSheet())
        self.assertIn("#C62828", lbl.text())
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Base).name().upper(),
                         "#FFFFFF")
        w.deleteLater()
        lbl.deleteLater()

    def test_settings_item_switches_theme_and_persists(self):
        from ui import settings_registry as reg
        from ui.views.settings_view import SettingsView

        item = reg.find("appearance.theme")
        self.assertIsNotNone(item)
        self.assertEqual(item.group, "appearance")
        self.assertEqual(item.kind, reg.KIND_ENUM)
        self.assertEqual(item.where, "theme")
        self.assertFalse(item.restart)
        choices = dict(reg.item_choices(item))
        self.assertIn("light", choices)
        self.assertIn("dark", choices)
        self.assertIn(theme.AUTO_THEME, choices)

        view = SettingsView()
        combo = view.control_of("appearance.theme")
        self.assertIsNotNone(combo)
        # 通过页面控件切到深色（真实交互路径：控件 → 注册表 → 偏好 + 即时换肤）
        idx_dark = combo.findData("dark")
        self.assertGreaterEqual(idx_dark, 0)
        combo.setCurrentIndex(idx_dark)
        self.assertEqual(theme.current_theme_name(), "dark")
        self.assertEqual(str(preferences.get("theme")), "dark")
        self.assertEqual(reg.get_value(item), "dark")
        # 再切回浅色
        idx_light = combo.findData("light")
        self.assertGreaterEqual(idx_light, 0)
        combo.setCurrentIndex(idx_light)
        self.assertEqual(theme.current_theme_name(), "light")
        self.assertEqual(str(preferences.get("theme")), "light")
        view.deleteLater()

    def test_future_theme_registers_and_applies(self):
        custom = replace(DARK, name="test_dark_plus", accent="#7DD3FC")
        register_theme(ThemeSpec(id="test_dark_plus", display_name="测试深色",
                                 kind="dark", tokens=custom, order=3))
        from ui import settings_registry as reg
        choices = dict(reg.item_choices(reg.find("appearance.theme")))
        self.assertIn("test_dark_plus", choices)
        w = QWidget()
        w.setStyleSheet("color:#1976D2;")
        apply_theme(self.app, "test_dark_plus")
        self.assertEqual(theme.current_theme_name(), "test_dark_plus")
        self.assertIn("#7DD3FC", w.styleSheet())
        self.assertGreater(reapply_widget_styles(self.app), 0)
        w.deleteLater()

    def test_auto_follows_system_scheme(self):
        resolved = apply_theme(self.app, theme.AUTO_THEME)
        self.assertEqual(resolved, "dark" if system_dark(self.app) else "light")
        self.assertEqual(theme.current_theme_name(), resolved)


if __name__ == "__main__":
    unittest.main()
