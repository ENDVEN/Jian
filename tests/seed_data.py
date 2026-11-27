"""确定性测试数据种子（CI integration / ui_smoke 共用）。

不读用户 `~/.jian_data`、不联网；所有文件写进调用方给的临时目录。
`seed_lake()` 只负责数据湖，数据库/偏好由各测试按自己的隔离策略初始化。
"""
from __future__ import annotations

import tempfile

import pandas as pd

from config import settings


def _bars(symbol: str, base: float, days: int = 24) -> pd.DataFrame:
    dates = pd.bdate_range("2026-01-05", periods=days)
    closes = [base * (1.0 + 0.002 * i) for i in range(days)]
    return pd.DataFrame({
        "date": dates,
        "open": [c * 0.998 for c in closes],
        "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes],
        "close": closes,
        "volume": [100000.0 + i * 100 for i in range(days)],
        "amount": [c * 100000.0 for c in closes],
        "symbol": [symbol] * days,
    })


def _futures_bars(symbol: str, base: float, days: int = 6) -> pd.DataFrame:
    dates = pd.bdate_range("2026-01-05", periods=days)
    closes = [base * (1.0 + 0.004 * i) for i in range(days)]
    return pd.DataFrame({
        "date": dates,
        "open": [c * 0.998 for c in closes],
        "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes],
        "close": closes,
        "volume": [5000.0 + i * 10 for i in range(days)],
        "open_interest": [2000.0 + i * 20 for i in range(days)],
        "symbol": [symbol] * days,
    })


def seed_lake(root: str | None = None) -> dict:
    """在 `root`（默认新建临时目录）写一份可复用的最小数据湖。

    返回 `{root, dates, symbols}`，不修改调用方的 `USER_DATA_DIR` 之外的全局状态。
    """
    if root is None:
        root = tempfile.mkdtemp(prefix="jian_seed_")
    old_root = settings.USER_DATA_DIR
    settings.USER_DATA_DIR = str(root)
    try:
        from data.market_db import get_lake
        lake = get_lake()

        stock = _bars("600000", 10.0)
        stock2 = _bars("000001", 12.0)
        etf = _bars("510300", 4.0)
        future = _futures_bars("LI0", 70000.0)
        assert lake.save_data("kline_daily", "600000", stock)
        assert lake.save_data("kline_daily", "000001", stock2)
        assert lake.save_data("etf_daily", "510300", etf)
        assert lake.save_data("futures_daily", "LI0", future)

        last_day = stock["date"].iloc[-1].strftime("%Y-%m-%d")
        valuation = pd.DataFrame({
            "symbol": ["600000", "000001"],
            "date": [last_day, last_day],
            "pe": [8.5, 7.2],
            "pb": [0.9, 0.8],
            "total_mktcap": [1.0e11, 2.0e11],
            "source": ["seed", "seed"],
            "fetched_at": [last_day, last_day],
        })
        assert lake.save_data("valuation", last_day, valuation)
        fin = pd.DataFrame({
            "symbol": ["600000", "000001"],
            "name": ["浦发银行", "平安银行"],
            "report_date": ["2025-12-31", "2025-12-31"],
            "roe": [12.34, 10.5],
            "source": ["seed", "seed"],
        })
        assert lake.save_data("fin_report", "2025-12-31", fin)
        return {
            "root": str(root),
            "dates": stock["date"],
            "last_day": last_day,
            "symbols": ["600000", "000001", "510300", "LI0"],
        }
    finally:
        settings.USER_DATA_DIR = old_root


def make_temp_root(prefix: str = "jian_test_") -> str:
    """统一临时目录入口（调用方负责清理）。"""
    return tempfile.mkdtemp(prefix=prefix)


if __name__ == "__main__":
    info = seed_lake()
    print(info)
    print("seed_root=" + info["root"])
