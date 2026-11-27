import unittest

import pandas as pd

from data.etf_action_audit import audit_etf_actions, build_etf_events
from data.etf_adjust import compute_etf_qfq


def _raw(dates, closes):
    return pd.DataFrame({
        "date": pd.to_datetime(dates), "open": closes, "high": closes,
        "low": closes, "close": closes, "volume": 100.0,
    })


def _divs(pairs):
    return pd.DataFrame({"date": pd.to_datetime([p[0] for p in pairs]),
                         "cumdiv": [p[1] for p in pairs]})


class TestEtfActionAudit(unittest.TestCase):
    def test_events_match_compute_etf_qfq(self):
        raw = _raw(["2026-01-15", "2026-01-16", "2026-01-19",
                    "2026-02-02", "2026-02-03"],
                   [10.0, 10.2, 9.2, 8.2, 8.2])
        divs = _divs([("2026-01-19", 1.0), ("2026-02-02", 2.0)])
        local, meta = compute_etf_qfq(raw, divs)
        events, rebuilt, boundary = build_etf_events(raw, divs)
        self.assertEqual(len(events), 2)
        self.assertEqual(boundary, "2026-01-19")
        self.assertEqual(meta["events"], 2)
        rep = audit_etf_actions("510300", raw, divs, local)
        self.assertEqual(rep.status, "ok")
        self.assertEqual(rep.event_count, 2)
        self.assertEqual(rep.common_rows, len(raw))
        self.assertLessEqual(rep.max_rel_diff, 1e-9)
        self.assertAlmostEqual(float(rebuilt["close"].iloc[-1]),
                               float(local["close"].iloc[-1]))

    def test_no_dividends_is_rebuilt_only(self):
        raw = _raw(["2026-01-15", "2026-01-16"], [10.0, 10.1])
        divs = pd.DataFrame(columns=["date", "cumdiv"])
        rep = audit_etf_actions("510300", raw, divs, None)
        self.assertEqual(rep.status, "rebuilt_only")
        self.assertEqual(rep.event_count, 0)


if __name__ == "__main__":
    unittest.main()
