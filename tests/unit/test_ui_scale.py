# -*- coding: utf-8 -*-
"""S2-3a · 界面比例尺的纯逻辑测试（不依赖 Qt / 不写用户偏好）。"""
from __future__ import annotations

import unittest
from unittest import mock

from core import preferences as pref_mod
from core.preferences import UI_SCALE_DEFAULT, UI_SCALE_OPTIONS

WIDE = (3840, 2160)
FHD = (1920, 1080)


class UiScaleFactorTest(unittest.TestCase):
    def test_default_and_manual_values(self):
        self.assertEqual(UI_SCALE_DEFAULT, 'auto')
        self.assertEqual(UI_SCALE_OPTIONS, ('auto', '1.0', '1.25', '1.5', '2.0'))
        for raw, expect in (('1.0', 1.0), ('1.25', 1.25), ('1.5', 1.5), ('2.0', 2.0),
                            (3.0, 2.0), ('bad', 1.0)):
            with mock.patch.object(pref_mod.preferences, 'get', return_value=raw), \
                 mock.patch.object(pref_mod, '_primary_monitor_size_px', return_value=WIDE):
                self.assertEqual(pref_mod.ui_scale_factor(), expect)

    def test_manual_scale_is_clamped_to_screen(self):
        """★窗口跑出屏幕的回归：1080p 选 200% 必须回落，4K 才放行 200%。"""
        for size, raw, expect in ((FHD, '2.0', 1.25), (FHD, '1.5', 1.25),
                                  ((2560, 1440), '2.0', 1.5), (WIDE, '2.0', 2.0)):
            with self.subTest(size=size, raw=raw), \
                 mock.patch.object(pref_mod.preferences, 'get', return_value=raw), \
                 mock.patch.object(pref_mod, '_primary_monitor_size_px', return_value=size):
                self.assertEqual(pref_mod.ui_scale_factor(), expect)

    def test_auto_small_screen_never_scales(self):
        with mock.patch.object(pref_mod.preferences, 'get', return_value='auto'), \
             mock.patch.object(pref_mod, '_primary_monitor_size_px', return_value=FHD), \
             mock.patch.object(pref_mod, '_windows_applied_dpi', return_value=144):
            self.assertEqual(pref_mod.ui_scale_factor(), 1.0)

    def test_auto_wide_screen_compensates_round_prefer_floor(self):
        cases = ((96, 1.0), (120, 1.25), (144, 1.5), (192, 1.0))
        for dpi, expect in cases:
            with self.subTest(dpi=dpi), \
                 mock.patch.object(pref_mod.preferences, 'get', return_value='auto'), \
                 mock.patch.object(pref_mod, '_primary_monitor_size_px', return_value=WIDE), \
                 mock.patch.object(pref_mod, '_windows_applied_dpi', return_value=dpi):
                self.assertEqual(pref_mod.ui_scale_factor(), expect)


if __name__ == '__main__':
    unittest.main()
