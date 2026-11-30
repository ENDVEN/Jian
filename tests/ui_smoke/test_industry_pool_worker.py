import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

from ui.workers_sync import IndustryPoolWorker


class TestIndustryPoolWorkerPartial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_partial_response_is_not_reported_as_missing_data(self):
        worker = IndustryPoolWorker(["600000", "600001"])
        got = []
        worker.finished.connect(got.append)
        with patch("ui.workers.fetch_enrich_map",
                   return_value={"600000": {"industry": "银行"}}):
            worker.run()
        self.assertEqual(got[0]["map"], {"600000": "银行"})
        self.assertIn("只返回 1/2", got[0]["error"])
        self.assertEqual(got[0]["missed"], ["600001"])


if __name__ == "__main__":
    unittest.main()
