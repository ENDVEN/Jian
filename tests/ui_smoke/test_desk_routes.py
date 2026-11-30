import unittest
from types import SimpleNamespace

from data.sync_service import ADJUST_QFQ, ZONE_ETF
from ui.widgets.desk_data import DeskData


class TestDeskRoutes(unittest.TestCase):
    def test_desk_routes_etf_to_etf_zone(self):
        d = DeskData.__new__(DeskData)
        d.page = SimpleNamespace(current_period="D", current_adjust=ADJUST_QFQ,
                                 current_symbol="510300")
        self.assertEqual(d._data_zone_and_key(), (ZONE_ETF, "510300"))
        d.page.current_symbol = "600000"
        self.assertEqual(d._data_zone_and_key(), ("kline_daily", "600000"))


if __name__ == "__main__":
    unittest.main()
