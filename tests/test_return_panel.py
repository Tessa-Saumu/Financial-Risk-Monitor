import sqlite3
from contextlib import closing
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from config import ASSET_CLASS
from models.portfolio.panel import PanelError, PanelRules, build_panel, correlation, covariance
from scripts.ingest_prices import ingest_prices
from scripts.init_db import init_db
from tests.portfolio_helpers import long_prices, synthetic_prices

SMALL = PanelRules(window=10, min_observations=2, min_coverage=0.5)


def panel(wide: pd.DataFrame, tickers, as_of, rules=SMALL):
    return build_panel(long_prices(wide), list(tickers), ASSET_CLASS, as_of, rules)


@pytest.fixture
def week() -> pd.DataFrame:
    """Thursday 4 Jan 2024 to Tuesday 9 Jan. Bitcoin also trades on the weekend."""
    nan = np.nan
    return pd.DataFrame(
        {"SPY": [100, 101, nan, nan, 103.02, 104], "TLT": [50, 50, nan, nan, 51, 51.0],
         "BTC-USD": [1000, 1100, 1210, 1331, 1331, 1331.0]},
        index=pd.date_range("2024-01-04", periods=6))


def test_crypto_weekend_moves_are_kept(week):
    returns = panel(week, ["SPY", "BTC-USD"], "2024-01-09").returns
    assert returns.index.strftime("%a").tolist() == ["Fri", "Mon", "Tue"]
    assert returns["BTC-USD"].tolist() == pytest.approx([0.10, 0.21, 0.0])
    assert returns["SPY"].tolist() == pytest.approx([0.01, 0.02, 104 / 103.02 - 1])


def test_holiday_is_a_closure_not_a_gap(week):
    week.loc["2024-01-08", ["SPY", "TLT"]] = np.nan
    result = panel(week, ["SPY", "BTC-USD"], "2024-01-09")
    assert result.excluded == {}
    assert len(result.returns) == 2


def test_missing_midweek_price_is_excluded_for_all_and_reported(week):
    week.loc["2024-01-08", "SPY"] = np.nan  # TLT traded, so the market was open
    result = panel(week, ["SPY", "BTC-USD"], "2024-01-09")
    assert result.excluded == {"2024-01-08": ["SPY"]}
    assert result.returns["SPY"].iloc[-1] == pytest.approx(104 / 101 - 1)
    assert result.returns["BTC-USD"].iloc[-1] == pytest.approx(0.21)


def test_future_prices_cannot_change_an_earlier_panel(week):
    before = panel(week, ["SPY", "BTC-USD"], "2024-01-08")
    week.loc["2024-01-09"] *= 5
    after = panel(week, ["SPY", "BTC-USD"], "2024-01-08")
    pd.testing.assert_frame_equal(before.returns, after.returns)
    assert before.fingerprint == after.fingerprint


def test_unsorted_rows_give_the_same_panel_and_duplicates_fail(week):
    rows = long_prices(week)
    shuffled = build_panel(rows.sample(frac=1, random_state=1), ["SPY", "TLT"], ASSET_CLASS, "2024-01-09", SMALL)
    assert shuffled.fingerprint == panel(week, ["TLT", "SPY"], "2024-01-09").fingerprint
    with pytest.raises(PanelError, match="duplicate"):
        build_panel(pd.concat([rows, rows.head(1)]), ["SPY"], ASSET_CLASS, "2024-01-09", SMALL)


@pytest.mark.parametrize("breakage, message", [
    (lambda w: w.assign(SPY=np.nan), "no prices.*SPY"),
    (lambda w: w.drop(columns="SPY"), "no prices.*SPY"),
    (lambda w: w.assign(SPY=w["SPY"].where(w.index > "2024-01-07")), "only 1 common returns"),
])
def test_unusable_holding_fails_by_name(week, breakage, message):
    with pytest.raises(PanelError, match=message):
        panel(breakage(week), ["SPY", "BTC-USD"], "2024-01-09")


def test_stale_and_low_coverage_data_fail(week):
    with pytest.raises(PanelError, match="latest common price"):
        panel(week, ["SPY"], "2024-02-09")
    week.loc["2024-01-08", "SPY"] = np.nan
    with pytest.raises(PanelError, match="coverage"):
        panel(week, ["SPY"], "2024-01-09", PanelRules(window=10, min_observations=1, min_coverage=0.95))


def test_crypto_only_portfolio_uses_every_day():
    result = panel(synthetic_prices(), ["BTC-USD", "ETH-USD"], "2024-12-31", PanelRules())
    assert (result.periods_per_year, result.calendar) == (365, "crypto_daily")
    assert set(result.returns.index.dayofweek) == set(range(7))


def test_covariance_matches_hand_calculation():
    returns = pd.DataFrame({"A": [0.01, -0.01, 0.03], "B": [0.02, 0.00, -0.02]})
    # means 0.01 and 0.00; deviations A 0, -0.02, 0.02; B 0.02, 0, -0.02
    cov = covariance(returns, 1)
    assert cov.loc["A", "A"] == pytest.approx(0.0004)
    assert cov.loc["B", "B"] == pytest.approx(0.0004)
    assert cov.loc["A", "B"] == pytest.approx(-0.0002)
    assert correlation(returns).loc["A", "B"] == pytest.approx(-0.5)
    assert np.isnan(correlation(returns.assign(B=0.0)).loc["A", "B"])


def _download(price, periods=3):
    def fake(**kwargs):
        days = pd.bdate_range("2024-01-01", periods=periods)
        return pd.DataFrame({c: price for c in ("Open", "High", "Low", "Close", "Volume")}, index=days)
    return fake


def test_full_refresh_replaces_history_on_one_price_basis(tmp_path):
    db = str(tmp_path / "p.db")
    init_db(db)
    with patch("scripts.ingest_prices.TICKERS", ["SPY"]), patch("scripts.ingest_prices.MIN_TICKERS_REQUIRED", 1):
        with patch("scripts.ingest_prices.yf.download", _download(100.0)):
            ingest_prices(db)
        with patch("scripts.ingest_prices.yf.download", _download(50.0)):  # e.g. after a 2:1 split
            ingest_prices(db, full_refresh=True)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT DISTINCT close FROM raw_prices").fetchall() == [(50.0,)]
        assert conn.execute("SELECT price_basis, load_type FROM price_metadata").fetchall() == [
            ("yahoo_auto_adjusted_close", "full")]


def test_full_refresh_keeps_history_when_the_download_is_short(tmp_path):
    db = str(tmp_path / "p.db")
    init_db(db)
    with patch("scripts.ingest_prices.TICKERS", ["SPY"]), patch("scripts.ingest_prices.MIN_TICKERS_REQUIRED", 1):
        with patch("scripts.ingest_prices.yf.download", _download(100.0, 100)):
            ingest_prices(db)
        with patch("scripts.ingest_prices.yf.download", _download(50.0, 5)), pytest.raises(RuntimeError):
            ingest_prices(db, full_refresh=True)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT COUNT(*), MIN(close) FROM raw_prices").fetchone() == (100, 100.0)
