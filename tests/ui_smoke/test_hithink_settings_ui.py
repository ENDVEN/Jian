"""设置页 · 同花顺金融数据 API Key 配置入口 UI 冒烟（★2.48）。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from PyQt6.QtWidgets import QApplication

from config import settings
from core.preferences import DEFAULTS, preferences
from data import hithink_credentials as hc
from ui import settings_registry as reg
from ui.dialogs.hithink_key import HithinkKeyDialog
from ui.views.settings_view import SettingsView

app = QApplication.instance() or QApplication([])


class TestHithinkSettingsUI(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_path = preferences.path
        self._old_data = dict(preferences._data)
        self._old_env = os.environ.pop(hc.ENV_NAME, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_hithink_ui_")
        settings.USER_DATA_DIR = self._tmp.name
        preferences.path = os.path.join(self._tmp.name, "preferences.json")
        preferences._data = dict(DEFAULTS)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        preferences.path = self._old_path
        preferences._data = self._old_data
        if self._old_env is None:
            os.environ.pop(hc.ENV_NAME, None)
        else:
            os.environ[hc.ENV_NAME] = self._old_env
        self._tmp.cleanup()

    def test_settings_entries_and_dialog_save_clear(self):
        for key in ("hithink.key_state", "hithink.key", "hithink.clear"):
            self.assertIsNotNone(reg.find(key))
        self.assertEqual(reg.find("hithink.key_state").kind, reg.KIND_READONLY)
        self.assertEqual(reg.find("hithink.key").kind, reg.KIND_ACTION)
        self.assertEqual(reg.find("hithink.clear").kind, reg.KIND_ACTION)
        self.assertTrue(callable(reg.find("hithink.key").action))
        # 只读/动作项不可当作偏好写入
        self.assertFalse(reg.set_value(reg.find("hithink.key_state"), "x"))
        self.assertFalse(reg.set_value(reg.find("hithink.key"), "x"))

        view = SettingsView()
        view.show_group("account")
        try:
            self.assertEqual(view.count_rows("account"), len(reg.items("account")))
            self.assertGreaterEqual(view.count_rows("account"), 10)
            self.assertIn("未配置", reg.get_value(reg.find("hithink.key_state")))
            self.assertIn("未配置", view.control_of("hithink.key_state").text())

            fake_key = "sk-fuyao-ui-test-key-987654321"
            dlg = HithinkKeyDialog()
            self.assertEqual(dlg.editor.echoMode(), dlg.editor.EchoMode.Password)
            dlg.editor.setText(fake_key)
            dlg._on_save()
            self.assertEqual(hc.load(), fake_key)
            self.assertEqual(dlg.editor.text(), "")          # 保存后清空输入框
            self.assertNotIn(fake_key, dlg.lbl_status.text())
            self.assertNotIn(fake_key, dlg.result_text)
            self.assertIn("已加密" if hc.status()["encrypted"] else "明文",
                          dlg.lbl_status.text())
            dlg.close()

            view.reload()
            self.assertIn("已配置", reg.get_value(reg.find("hithink.key_state")))
            self.assertIn("已配置", view.control_of("hithink.key_state").text())
            self.assertNotIn(fake_key, view.control_of("hithink.key_state").text())
            # 清除动作（设置页调用入口）走同一份凭据存储
            cleared = reg.find("hithink.clear").action()
            self.assertIn("已清除", cleared)
            self.assertEqual(hc.load(), "")
            view.reload()
            self.assertIn("未配置", view.control_of("hithink.key_state").text())
        finally:
            view.close()
            view.deleteLater()

    def test_env_priority_reflected_in_settings_status(self):
        env_key = "sk-fuyao-env-ui-key-123456"
        with mock.patch.dict(os.environ, {hc.ENV_NAME: env_key}, clear=False):
            txt = reg.get_value(reg.find("hithink.key_state"))
            self.assertIn("环境变量", txt)
            self.assertNotIn(env_key, txt)
            dlg = HithinkKeyDialog()
            self.assertIn("环境变量", dlg.lbl_status.text())
            self.assertNotIn(env_key, dlg.lbl_status.text())
            dlg.close()


if __name__ == "__main__":
    unittest.main()
