"""Synthetic inputs shared by the V2 tests. Not market data."""
import numpy as np
import pandas as pd

from config import ASSET_CLASS

WEIGHTS = {"SPY": 0.5, "TLT": 0.3, "BTC-USD": 0.2}


def long_prices(wide: pd.DataFrame) -> pd.DataFrame:
    frame = wide.rename_axis(index="date", columns="ticker").stack().rename("close").reset_index()
    return frame.assign(date=frame["date"].dt.strftime("%Y-%m-%d"))


def synthetic_prices(tickers=tuple(ASSET_CLASS), start="2023-01-02", end="2024-12-31", seed=3) -> pd.DataFrame:
    """Wide daily prices with one shared factor. Listed assets have no weekend prices."""
    days = pd.date_range(start, end)
    rng = np.random.default_rng(seed)
    market = rng.normal(0.0003, 0.008, len(days))
    prices = {}
    for i, ticker in enumerate(tickers):
        crypto = ASSET_CLASS[ticker] == "crypto"
        noise = rng.normal(0, 0.03 if crypto else 0.006, len(days))
        series = pd.Series(100 * (i + 1) * np.cumprod(1 + (0.2 if ticker == "TLT" else 1) * market + noise), index=days)
        prices[ticker] = series if crypto else series[days.dayofweek < 5]
    return pd.DataFrame(prices)
