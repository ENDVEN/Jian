import os
import sqlite3
import tempfile
import unittest

from config import settings
from core.database import DatabaseManager


class TestDatabaseIsolation(unittest.TestCase):
    def test_db_path_follows_user_data_dir(self):
        old = settings.USER_DATA_DIR
        tmp = tempfile.TemporaryDirectory(prefix="jian_db_iso_")
        settings.USER_DATA_DIR = tmp.name
        try:
            db = DatabaseManager()
            self.assertEqual(os.path.dirname(db.db_path), tmp.name)
            self.assertTrue(os.path.exists(db.db_path))
        finally:
            settings.USER_DATA_DIR = old
            tmp.cleanup()

    def test_interrupted_v1_migration_resumes_instead_of_renaming_again(self):
        # ★2.11：备份表残留 = 上次迁移中断；不得再次 ALTER TABLE，
        #   必须直接回填并删除备份表，否则启动反复失败。
        old = settings.USER_DATA_DIR
        tmp = tempfile.TemporaryDirectory(prefix="jian_db_mig_")
        settings.USER_DATA_DIR = tmp.name
        try:
            path = os.path.join(tmp.name, "jian_trades.db")
            conn = sqlite3.connect(path)
            conn.execute(
                "CREATE TABLE trades_v1_backup ("
                "internal_id TEXT, trade_time TEXT, trade_id TEXT, account TEXT, "
                "symbol TEXT, direction TEXT, lots REAL, net_profit REAL)")
            conn.execute(
                "INSERT INTO trades_v1_backup VALUES (?,?,?,?,?,?,?,?)",
                ("id-1", "2026-01-05", "T-1", "A", "600000", "LONG", 1.0, 12.5))
            conn.commit()
            conn.close()

            DatabaseManager()   # 启动即应完成回填

            conn = sqlite3.connect(path)
            left = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' "
                "AND name='trades_v1_backup'").fetchone()[0]
            row = conn.execute(
                "SELECT trade_id, net_profit FROM trades").fetchone()
            conn.close()
            self.assertEqual(left, 0)
            self.assertEqual(row, ("T-1", 12.5))
        finally:
            settings.USER_DATA_DIR = old
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
