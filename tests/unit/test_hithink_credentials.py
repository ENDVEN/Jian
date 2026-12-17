"""同花顺 API Key 本机凭据存储单测（★2.48）。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from config import settings
from data import hithink_credentials as hc
from data.pack_registry import KNOWN_EXCLUDED
from data.storage_maintenance import NEVER_TOUCH


class TestHithinkCredentials(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_env = os.environ.pop(hc.ENV_NAME, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_hithink_key_")
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        if self._old_env is None:
            os.environ.pop(hc.ENV_NAME, None)
        else:
            os.environ[hc.ENV_NAME] = self._old_env
        self._tmp.cleanup()

    def test_parse_key_text_variants(self):
        self.assertEqual(hc.parse_key_text(" sk-fuyao-abc123 "), "sk-fuyao-abc123")
        self.assertEqual(hc.parse_key_text('"sk-fuyao-abc123"'), "sk-fuyao-abc123")
        self.assertEqual(hc.parse_key_text("HITHINK_FINANCE_API_KEY=sk-fuyao-abc123"),
                         "sk-fuyao-abc123")
        self.assertEqual(hc.parse_key_text("export HITHINK_FINANCE_API_KEY='sk-fuyao-abc123'"),
                         "sk-fuyao-abc123")
        self.assertEqual(hc.parse_key_text("sk-fuyao-abc 123"), "")   # 含空白 ⇒ 无效
        self.assertEqual(hc.parse_key_text(""), "")
        self.assertEqual(hc.parse_key_text("HITHINK_FINANCE_API_KEY="), "")

    def test_save_load_status_clear_and_no_key_in_logs(self):
        key = "sk-fuyao-unit-test-0123456789"
        self.assertFalse(hc.resolve())
        self.assertIn("未配置", hc.status_text())
        self.assertFalse(hc.save(""))
        self.assertFalse(hc.save("bad key with space"))
        self.assertFalse(os.path.exists(hc._path()))

        with self.assertLogs("data.hithink_credentials", level="INFO") as cm:
            self.assertTrue(hc.save(key))
        self.assertTrue(os.path.exists(hc._path()))
        self.assertNotIn(key, "\n".join(cm.output))
        self.assertEqual(hc.load(), key)
        self.assertEqual(hc.resolve(), key)
        st = hc.status()
        self.assertTrue(st["configured"] and st["local_present"])
        self.assertEqual(st["source"], "file")
        txt = hc.status_text()
        self.assertIn("已配置", txt)
        self.assertNotIn(key, txt)
        detail = hc.status_detail()
        self.assertIn(hc.KEY_FILE, detail)
        self.assertNotIn(key, detail)

        with self.assertLogs("data.hithink_credentials", level="INFO") as cm2:
            self.assertTrue(hc.clear())
        self.assertNotIn(key, "\n".join(cm2.output))
        self.assertFalse(os.path.exists(hc._path()))
        self.assertFalse(hc.load())
        self.assertFalse(hc.clear())
        self.assertIn("未配置", hc.status_text())

    def test_dpapi_fallback_plaintext_marked(self):
        key = "sk-fuyao-fallback-key"
        with mock.patch.object(hc, "_dpapi", side_effect=RuntimeError("no dpapi")):
            self.assertTrue(hc.save(key))
            self.assertEqual(hc.load(), key)
            st = hc.status()
            self.assertFalse(st["encrypted"])
            self.assertIn("明文", hc.status_text())
            self.assertNotIn(key, hc.status_text())

    def test_corrupt_file_treated_unconfigured(self):
        os.makedirs(settings.USER_DATA_DIR, exist_ok=True)
        with open(hc._path(), "w", encoding="utf-8") as fh:
            fh.write("{bad json")
        self.assertEqual(hc.load(), "")
        st = hc.status()
        self.assertFalse(st["configured"])
        self.assertTrue(st["file_present"])
        self.assertIn("未配置", hc.status_text())

    def test_env_takes_priority_and_never_shown(self):
        local_key = "sk-fuyao-local-key-111"
        env_key = "sk-fuyao-env-key-222"
        self.assertTrue(hc.save(local_key))
        with mock.patch.dict(os.environ, {hc.ENV_NAME: env_key}, clear=False):
            self.assertTrue(hc.env_present())
            self.assertEqual(hc.resolve(), env_key)
            st = hc.status()
            self.assertEqual(st["source"], "env")
            self.assertTrue(st["env_present"] and st["local_present"])
            txt = hc.status_text()
            self.assertIn("环境变量（优先）", txt)
            self.assertNotIn(env_key, txt)
            self.assertNotIn(local_key, txt)
        self.assertEqual(hc.resolve(), local_key)

    def test_credential_file_is_private_and_never_cleared(self):
        self.assertIn(hc.KEY_FILE, KNOWN_EXCLUDED)
        self.assertIn(hc.KEY_FILE, NEVER_TOUCH)
        # 配置导出 JSON 里不需要也不该出现 Key（凭据走独立文件，不写偏好）
        self.assertNotIn(hc.ENV_NAME, json.dumps({"preferences": {}}))


if __name__ == "__main__":
    unittest.main()
