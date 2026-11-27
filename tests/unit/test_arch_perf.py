import os
import subprocess
import sys
import tempfile
import unittest

from config import settings
from data.market_db import get_lake


class TestLazyAkShare(unittest.TestCase):
    def test_import_feed_does_not_import_akshare(self):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        code = ("import sys; import data.akshare_feed; "
                "print('akshare' in sys.modules)")
        got = subprocess.run([sys.executable, "-c", code], cwd=root,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout.strip(), "False")


class TestGetLake(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp1 = tempfile.TemporaryDirectory(prefix="jian_lake1_")
        self._tmp2 = tempfile.TemporaryDirectory(prefix="jian_lake2_")

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp1.cleanup()
        self._tmp2.cleanup()

    def test_singleton_and_user_dir_isolation(self):
        settings.USER_DATA_DIR = self._tmp1.name
        first = get_lake()
        self.assertIs(first, get_lake())
        self.assertEqual(first.lake_root,
                         os.path.join(self._tmp1.name, "data_lake"))

        settings.USER_DATA_DIR = self._tmp2.name
        second = get_lake()
        self.assertIsNot(first, second)          # 换测试/换用户目录必须换湖
        self.assertEqual(second.lake_root,
                         os.path.join(self._tmp2.name, "data_lake"))
        self.assertIs(second, get_lake())


if __name__ == "__main__":
    unittest.main()
