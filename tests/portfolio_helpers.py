"""Synthetic inputs shared by the V2 tests. Not market data."""
import numpy as np
import pandas as pd

from config import ASSET_CLASS, TICKERS
from database.connection import connect, transaction
from database.migrations import migrate
from database.queries import save_portfolio
from models.portfolio.definition import parse_portfolio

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


def make_portfolio(pid="p1", weights=None, as_of="2024-06-03", limits=None, effective="2024-06-03", active=True):
    return parse_portfolio({
        "portfolio_id": pid, "portfolio_name": pid.upper(), "base_currency": "USD", "active": active,
        "holdings": {"as_of_date": as_of,
                     "weights": [{"ticker": t, "weight": w} for t, w in (weights or WEIGHTS).items()]},
        "policy": {"effective_date": effective, "limits": limits or {"max_volatility": 0.14}},
    }, TICKERS)


def build_database(path: str, portfolios=(), prices: pd.DataFrame | None = None) -> str:
    """Create a V2 database holding synthetic prices and the given portfolios."""
    migrate(path)
    rows = long_prices(synthetic_prices() if prices is None else prices)
    with connect(path) as conn:
        with transaction(conn):
            conn.executemany("INSERT INTO raw_prices (date, ticker, close) VALUES (?, ?, ?)",
                             rows[["date", "ticker", "close"]].itertuples(index=False, name=None))
        for portfolio in portfolios:
            save_portfolio(conn, portfolio)
    return path


def fetch(conn, sql: str, *params) -> list[dict]:
    cursor = conn.execute(sql, params)
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, row)) for row in cursor]
