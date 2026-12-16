import unittest

from ui.download_jobs import STATUS_DONE, STATUS_RUNNING, DownloadJob


class TestDownloadJobCancel(unittest.TestCase):
    def test_receipt_mentions_no_data(self):
        job = DownloadJob(id=2, label="全市场 A 股 日线", symbols=["600000"],
                          status=STATUS_DONE)
        job.stats = {"ok": 1, "skipped": 0, "no_data": 2, "fail": 0, "added": 1}
        self.assertIn("无数据 2", job.receipt_text())
        job.stats = {"ok": 1, "skipped": 0, "fail": 0, "added": 1}
        self.assertNotIn("无数据", job.receipt_text())

    def test_cancel_requested_is_visible_immediately(self):
        job = DownloadJob(id=1, label="期货主连", symbols=["LI0", "RB0"],
                          status=STATUS_RUNNING)
        job.done = 1
        job.current = "RB0"
        self.assertEqual(job.progress_text(), "1/2 · 正在处理 RB0")
        job.cancel_requested = True
        self.assertIn("正在停止", job.progress_text())
        self.assertEqual(job.eta_text(), "")
        self.assertTrue(job.to_dict()["cancel_requested"])


if __name__ == "__main__":
    unittest.main()
