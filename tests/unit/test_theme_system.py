"""主题系统单测（★THEME-DARK T1–T4）：注册表 / 可扩展主题 / 旧配色翻译。

纯 Python（不装 Qt）：`ui.theme` 的 token、注册表、QSS/颜色翻译规则都在这一层验证。
"""
from __future__ import annotations

import unittest
from dataclasses import replace

from ui.theme import (AUTO_THEME, DARK, LEGACY_ROLE_MAP, LIGHT, THEME_SPECS,
                      THEMES, ThemeSpec, available_themes, contrast_ratio,
                      current_theme_name, register_theme, resolve_theme_name,
                      set_theme, theme_color, theme_qss, unregister_theme)


class TestThemeRegistry(unittest.TestCase):
    def tearDown(self):
        set_theme("light")

    def test_builtin_specs_and_auto_resolution(self):
        self.assertEqual(set(THEMES), {"light", "dark"})
        self.assertEqual(THEME_SPECS["light"].kind, "light")
        self.assertEqual(THEME_SPECS["dark"].kind, "dark")
        self.assertFalse(THEME_SPECS["light"].legacy_translate)
        self.assertTrue(THEME_SPECS["dark"].legacy_translate)
        self.assertEqual(resolve_theme_name("auto", system_dark=False), "light")
        self.assertEqual(resolve_theme_name("auto", system_dark=True), "dark")
        self.assertEqual(resolve_theme_name("dark"), "dark")
        self.assertEqual(resolve_theme_name("unknown-theme"), "light")

    def test_register_custom_theme_and_options(self):
        custom = replace(DARK, name="midnight", accent="#7DD3FC", positive="#34D399")
        spec = ThemeSpec(
            id="midnight", display_name="赛博午夜", kind="dark", tokens=custom,
            description="测试主题", legacy_translate=True, order=5,
            legacy_overrides=(("#AABBCC", "positive"),),
        )
        register_theme(spec)
        try:
            self.assertIn("midnight", THEMES)
            self.assertEqual([s.id for s in available_themes()][0], "midnight")
            self.assertEqual(THEMES["midnight"].name, "midnight")

            # 设置项动态选项自动出现自定义主题（后续特色主题接口）
            from ui import settings_registry as reg
            item = reg.find("appearance.theme")
            self.assertIsNotNone(item)
            opts = dict(reg.item_choices(item))
            self.assertIn("midnight", opts)
            self.assertIn("赛博午夜", opts["midnight"])
            self.assertIn(AUTO_THEME, opts)

            set_theme("midnight")
            self.assertEqual(current_theme_name(), "midnight")
            self.assertEqual(theme_color("#1976D2"), "#7DD3FC")
            self.assertEqual(theme_color("#AABBCC"), "#34D399")  # 单条覆盖生效
            self.assertEqual(theme_qss("color:#1976D2;"), "color:#7DD3FC;")
        finally:
            unregister_theme("midnight")
        self.assertEqual(set(THEMES), {"light", "dark"})
        self.assertEqual(current_theme_name(), "light")

    def test_register_validation_and_builtin_protection(self):
        with self.assertRaises(ValueError):
            register_theme(ThemeSpec(id="auto", display_name="x", kind="light", tokens=LIGHT))
        with self.assertRaises(ValueError):
            register_theme(ThemeSpec(id="light", display_name="x", kind="light", tokens=LIGHT))
        with self.assertRaises(ValueError):
            register_theme(ThemeSpec(id="light", display_name="x", kind="light",
                                     tokens=LIGHT), replace=True)
        with self.assertRaises(ValueError):
            unregister_theme("dark")
        self.assertFalse(unregister_theme("no_such_theme"))


class TestThemeTranslation(unittest.TestCase):
    def tearDown(self):
        set_theme("light")

    def test_light_theme_is_identity(self):
        qss = "QWidget { background:#FFFFFF; color:#1976D2; border:1px solid #E4E9F0; }"
        self.assertEqual(theme_qss(qss), qss)
        self.assertEqual(theme_color("#1976D2"), "#1976D2")
        self.assertEqual(theme_color("white"), "white")

    def test_dark_translates_legacy_colors_to_tokens(self):
        set_theme("dark")
        self.assertEqual(theme_color("#FFFFFF"), DARK.surface)
        self.assertEqual(theme_color("#FFF"), DARK.surface)
        self.assertEqual(theme_color("white"), DARK.surface)
        self.assertEqual(theme_color("#1976D2"), DARK.accent)
        self.assertEqual(theme_color("#E4E9F0"), DARK.border)
        self.assertEqual(theme_color("#2E7D32"), DARK.positive)
        self.assertEqual(theme_color("#C62828"), DARK.negative)
        self.assertEqual(theme_color("#E65100"), DARK.warning)
        self.assertEqual(theme_color("#8A94A6"), DARK.faint)
        out = theme_qss("QLabel { color:#1976D2; background: white;"
                        " border:1px solid #E4E9F0; }")
        self.assertIn(DARK.accent, out)
        self.assertIn(DARK.surface, out)
        self.assertIn(DARK.border, out)

    def test_tokenized_qss_and_unknown_colors_untouched(self):
        set_theme("dark")
        # 已是当前主题 token 值的颜色不再二次翻译
        self.assertEqual(theme_color(DARK.accent), DARK.accent)
        self.assertEqual(theme_color(DARK.border), DARK.border)
        # 浅色 token 值 → 当前主题同名字段（覆盖浅色下构建的 token 化 QSS）
        self.assertEqual(theme_color(LIGHT.text), DARK.text)
        self.assertEqual(theme_color(LIGHT.accent), DARK.accent)
        self.assertEqual(theme_color(LIGHT.surface_alt), DARK.surface_alt)
        # 用户数据颜色/未收录色保持原样
        self.assertEqual(theme_color("#FF0000"), "#FF0000")
        self.assertEqual(theme_color("#123456"), "#123456")
        self.assertEqual(theme_qss("color:#123456;"), "color:#123456;")
        self.assertIn("rgba(", theme_qss("background:rgba(1,2,3,.5);"))
        self.assertIn("rgba(1,2,3,.5)", theme_qss("background:rgba(1,2,3,.5);"))

    def test_legacy_map_roles_exist_and_dark_readability(self):
        token_fields = set(LIGHT.as_dict())
        self.assertTrue(LEGACY_ROLE_MAP)
        for legacy, role in LEGACY_ROLE_MAP.items():
            self.assertIn(role, token_fields, f"{legacy} -> {role}")
        # 映射到深色的关键文字色在深色卡片上仍可读
        pairs = {
            "#1976D2": DARK.accent, "#E65100": DARK.warning,
            "#2E7D32": DARK.positive, "#C62828": DARK.negative,
            "#8A94A6": DARK.faint, "#5B6472": DARK.muted,
        }
        for legacy, expected in pairs.items():
            self.assertEqual(theme_color(legacy, "dark"), expected)
            ratio = contrast_ratio(expected, DARK.surface)
            self.assertGreaterEqual(ratio, 4.5, f"{legacy}/{expected}={ratio:.2f}")


if __name__ == "__main__":
    unittest.main()
