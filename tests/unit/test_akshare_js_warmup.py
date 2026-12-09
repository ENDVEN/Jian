import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

from data import akshare_feed as af


class _FakeMiniRacer:
    active = 0
    max_active = 0
    calls = 0
    lock = None

    def __init__(self):
        import threading
        if _FakeMiniRacer.lock is None:
            _FakeMiniRacer.lock = threading.Lock()
        with _FakeMiniRacer.lock:
            _FakeMiniRacer.active += 1
            _FakeMiniRacer.max_active = max(
                _FakeMiniRacer.max_active, _FakeMiniRacer.active)
            _FakeMiniRacer.calls += 1
        time.sleep(0.02)

    def eval(self, _code):
        with _FakeMiniRacer.lock:
            _FakeMiniRacer.active -= 1
        return 1


class TestAkshareJSWarmup(unittest.TestCase):
    def test_warmup_is_single_flight_and_idempotent(self):
        _FakeMiniRacer.active = 0
        _FakeMiniRacer.max_active = 0
        _FakeMiniRacer.calls = 0
        _FakeMiniRacer.lock = None
        fake = SimpleNamespace(MiniRacer=_FakeMiniRacer)
        old_ready = af._JS_WARMED
        af._JS_WARMED = False
        try:
            with patch.dict(sys.modules, {"py_mini_racer": fake}):
                with ThreadPoolExecutor(max_workers=8) as ex:
                    results = list(ex.map(lambda _i: af.ensure_js_engine(), range(8)))
            self.assertTrue(all(results))
            self.assertEqual(_FakeMiniRacer.calls, 1)
            self.assertEqual(_FakeMiniRacer.max_active, 1)
        finally:
            af._JS_WARMED = old_ready


if __name__ == "__main__":
    unittest.main()
