import unittest

from PyQt6.QtWidgets import QApplication

from ui.widgets.scan_enrich import EnrichScheduler


class TestEnrichSchedulerPartial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_partial_response_retries_missing_symbols(self):
        sched = EnrichScheduler(["600000", "600001"], per_round=2, gap=1)
        sched._chunk = ["600000", "600001"]

        sched._on_round_done({"600000": {"industry": "银行"}})
        self.assertIn("600000", sched._asked)
        self.assertNotIn("600001", sched._asked)
        self.assertEqual(sched.next_chunk(), ["600001"])

        sched._on_round_done({"600000": {"industry": "银行"}})
        self.assertIn("600001", sched._asked)
        self.assertEqual(sched.next_chunk(), [])
        self.assertIn("源未返回", sched.should_stop())
        sched.cancel()


if __name__ == "__main__":
    unittest.main()
