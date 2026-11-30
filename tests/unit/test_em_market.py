import unittest
from unittest.mock import patch

from data import em_market


class TestIndustryPagePartial(unittest.TestCase):
    def test_page_failure_keeps_previous_pages(self):
        calls = []

        def fake_page(page, pz=100, fields=None):
            calls.append(page)
            if page == 1:
                return ([{"f12": "600000", "f14": "浦发银行", "f100": "银行"}], 5000)
            raise RuntimeError("simulated disconnect")

        with patch.object(em_market, "clist_page", side_effect=fake_page), \
             patch.object(em_market.em_throttle, "describe", return_value=""), \
             patch.object(em_market, "budget_blocked", return_value=""), \
             patch.object(em_market, "_record_failure", return_value="本页失败"):
            result = em_market.fetch_industry_page(1, 3, sleep_fn=lambda _s: None)

        self.assertEqual(calls, [1, 2])
        self.assertEqual(result["map"], {"600000": "银行"})
        self.assertEqual(result["pages_done"], 1)
        self.assertEqual(result["total_pages"], 50)
        self.assertFalse(result["done"])
        self.assertEqual(result["error"], "本页失败")


if __name__ == "__main__":
    unittest.main()
