"""主题 token 单测：浅/深两套齐全，关键文字对比度达标（★2.30 / THEME-DARK T0）。"""
from __future__ import annotations

import unittest

from ui.theme import (DARK, LIGHT, THEMES, contrast_ratio, current_theme_name,
                      set_theme, theme_tokens)


class TestThemeTokens(unittest.TestCase):
    def tearDown(self):
        set_theme("light")

    def test_light_and_dark_share_all_fields(self):
        self.assertEqual(set(LIGHT.as_dict()), set(DARK.as_dict()))
        self.assertEqual(set(THEMES), {"light", "dark"})
        self.assertEqual(theme_tokens().name, "light")
        self.assertEqual(theme_tokens("dark").name, "dark")
        with self.assertRaises(ValueError):
            set_theme("sepia")

    def test_key_contrast_ratios_light(self):
        pairs = [
            ("text", "surface"), ("text_secondary", "surface"),
            ("muted", "surface"), ("faint", "surface"),
            ("accent", "surface"), ("positive", "surface"),
            ("negative", "surface"), ("heat_text", "surface"),
            ("watch_entry", "surface"), ("watch_exit", "surface"),
            ("normal_flow", "surface"), ("turnover", "surface"),
        ]
        for fg, bg in pairs:
            ratio = contrast_ratio(getattr(LIGHT, fg), getattr(LIGHT, bg))
            self.assertGreaterEqual(ratio, 4.5, f"light {fg}/{bg}={ratio:.2f}")

    def test_key_contrast_ratios_dark(self):
        pairs = [
            ("text", "surface"), ("text_secondary", "surface"),
            ("muted", "surface"), ("faint", "surface"),
            ("accent", "surface"), ("positive", "surface"),
            ("negative", "surface"), ("heat_text", "surface"),
            ("watch_entry", "surface"), ("watch_exit", "surface"),
            ("normal_flow", "surface"), ("turnover", "surface"),
        ]
        for fg, bg in pairs:
            ratio = contrast_ratio(getattr(DARK, fg), getattr(DARK, bg))
            self.assertGreaterEqual(ratio, 4.5, f"dark {fg}/{bg}={ratio:.2f}")

    def test_heat_fill_is_separate_from_text_token(self):
        self.assertNotEqual(LIGHT.heat, LIGHT.heat_text)
        self.assertGreaterEqual(contrast_ratio(LIGHT.heat_text, LIGHT.surface), 4.5)
        self.assertEqual(current_theme_name(), "light")

    def test_on_accent_contrast_light_and_dark(self):
        for tokens in (LIGHT, DARK):
            ratio = contrast_ratio(tokens.on_accent, tokens.accent)
            self.assertGreaterEqual(ratio, 4.5, f"{tokens.name} on_accent/accent={ratio:.2f}")


if __name__ == "__main__":
    unittest.main()
