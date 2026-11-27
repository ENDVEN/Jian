import unittest

from ui.download_jobs import STATUS_RUNNING, DownloadJob


class TestDownloadJobCancel(unittest.TestCase):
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
