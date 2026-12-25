"""Freeze V1 numerical behaviour against committed expected values.

Regenerate deliberately (never to silence a failure):
    python -m tests.test_v1_regression
"""
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from models.monte_carlo.simulation import simulate
from models.risk_metrics import conditional_var, daily_returns, max_drawdown, value_at_risk
from scripts.compute_risk import compute_returns, compute_risk_scores
from scripts.init_db import init_db

FIXTURE = Path(__file__).parent / "fixtures" / "v1_baseline.json"
SCORE_COLUMNS = ["var_95", "cvar_95", "volatility_score", "drawdown_score", "combined_risk_score"]


def _prices() -> pd.DataFrame:
    """Two deterministic synthetic price series (not market data)."""
    step = np.arange(80)
    return pd.DataFrame(
        {
            "SPY": 100 * np.cumprod(1 + 0.01 * np.sin(step) + 0.0005),
            "BTC-USD": 1000 * np.cumprod(1 + 0.03 * np.cos(step * 1.7)),
        },
        index=pd.bdate_range("2024-01-01", periods=80),
    )


def _stored_scores(prices: pd.DataFrame) -> list[dict]:
    with tempfile.TemporaryDirectory() as folder:
        db = str(Path(folder) / "v1.db")
        init_db(db)
        with closing(sqlite3.connect(db)) as conn:
            conn.executemany(
                "INSERT INTO raw_prices (date, ticker, close) VALUES (?, ?, ?)",
                [(d.strftime("%Y-%m-%d"), t, float(p)) for t in prices for d, p in prices[t].items()],
            )
            conn.commit()
        compute_returns(db)
        compute_risk_scores(db)
        with closing(sqlite3.connect(db)) as conn:
            rows = pd.read_sql("SELECT * FROM risk_scores ORDER BY ticker, date", conn)
    return rows.groupby("ticker").tail(3)[["ticker", "date", *SCORE_COLUMNS]].to_dict("records")


def snapshot() -> dict:
    prices = _prices()
    returns = prices.pct_change().dropna()
    paths = simulate(returns, {"SPY": 0.6, "BTC-USD": 0.4}, n_paths=5, horizon=4, random_seed=7)
    return {
        "metrics": {
            t: {
                "last_return": float(daily_returns(prices[t]).iloc[-1]),
                "var_95": value_at_risk(returns[t]),
                "cvar_95": conditional_var(returns[t]),
                "worst_drawdown": float(max_drawdown(prices[t]).min()),
            }
            for t in prices
        },
        "stored_scores": _stored_scores(prices),
        "monte_carlo_values": paths["portfolio_value"].tolist(),
        "monte_carlo_breaches": paths["breach_flag"].tolist(),
    }


@pytest.fixture(scope="module")
def actual() -> dict:
    return snapshot()


@pytest.fixture(scope="module")
def expected() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_asset_metrics_match_baseline(actual, expected):
    for ticker, metrics in expected["metrics"].items():
        assert actual["metrics"][ticker] == pytest.approx(metrics, rel=1e-9)


def test_stored_score_components_match_baseline(actual, expected):
    assert len(actual["stored_scores"]) == len(expected["stored_scores"])
    for got, want in zip(actual["stored_scores"], expected["stored_scores"]):
        assert got == pytest.approx(want, rel=1e-9)


def test_seeded_monte_carlo_matches_baseline(actual, expected):
    assert actual["monte_carlo_values"] == pytest.approx(expected["monte_carlo_values"], rel=1e-9)
    assert actual["monte_carlo_breaches"] == expected["monte_carlo_breaches"]


def test_var_keeps_raw_return_sign():
    """Constant +1% returns give +0.01: VaR is a signed return, not a loss."""
    gains = pd.Series([0.01] * 50)
    assert value_at_risk(gains) == pytest.approx(0.01)
    assert conditional_var(gains) == pytest.approx(0.01)


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(snapshot(), indent=1), encoding="utf-8")
