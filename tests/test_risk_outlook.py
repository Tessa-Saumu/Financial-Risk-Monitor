import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from database.connection import connect
from models.portfolio import outlook
from models.portfolio.outlook import (BASELINES, HORIZON, UNAVAILABLE, ValidatedMethod, chronological_splits, decide,
                                      predictions, risk_outlook, score)
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio

METHOD = ValidatedMethod("trailing_63", "test-1", BASELINES["trailing_63"], (-0.4, 0.3))


def noise(n=900, scale=0.01, seed=1):
    return pd.Series(np.random.default_rng(seed).normal(0, scale, n), index=pd.bdate_range("2020-01-01", periods=n))


def test_baselines_are_annualized_volatilities():
    returns = pd.Series([0.01, -0.01] * 150, index=pd.bdate_range("2020-01-01", periods=300))
    for name, forecast in BASELINES.items():
        assert forecast(returns, 252) == pytest.approx(0.01 * np.sqrt(252), rel=0.03), name


def test_splits_are_ordered_with_a_purge_gap_and_no_overlap():
    n = 900
    splits = chronological_splits(n)
    origins = splits.validation + splits.test
    assert min(np.diff(origins)) == HORIZON and origins[-1] + HORIZON <= n - 1
    last_target = splits.validation[-1] + HORIZON
    assert splits.test[0] - last_target == HORIZON


def test_too_little_history_cannot_be_evaluated():
    with pytest.raises(ValueError, match="too few"):
        chronological_splits(260)


def test_forecasts_see_only_the_past_and_targets_follow_the_origin():
    returns, seen = noise(), []

    def spy(past, periods):
        seen.append(past.index[-1])
        return 0.1

    rows = predictions("p", returns, 252, {"spy": spy})
    assert seen == [r["origin"] for r in rows]
    for row in rows:
        start = returns.index.get_loc(row["origin"]) + 1
        target = returns.iloc[start:start + HORIZON]
        assert (row["target_start"], row["target_end"]) == (target.index[0], target.index[-1])
        assert row["realized"] == pytest.approx(target.std() * np.sqrt(252))


def test_changing_the_future_does_not_change_a_forecast():
    returns = noise()
    origin = chronological_splits(len(returns)).test[0]
    changed = returns.copy()
    changed.iloc[origin + 1:] *= 5
    first, second = ([r["forecast"] for r in predictions("p", x, 252, BASELINES) if r["origin"] <= returns.index[origin]]
                     for x in (returns, changed))
    assert first == second


def test_bands_come_from_validation_only():
    rows = predictions("p", noise(), 252, {"trailing_63": BASELINES["trailing_63"]})
    before = score(rows)["trailing_63"]
    after = score([{**r, "realized": r["realized"] * (3 if r["split"] == "test" else 1)} for r in rows])["trailing_63"]
    assert before["band_log_ratios"] == after["band_log_ratios"]
    assert after["band_coverage"] < before["band_coverage"]


def scored(mae, by_portfolio, direction, coverage=0.8):
    return {"test_mae": mae, "test_mae_by_portfolio": dict(zip("abc", by_portfolio)),
            "directional_accuracy": direction, "band_coverage": coverage}


BASE = {"persistence": scored(0.10, (0.1, 0.1, 0.1), None), "mean": scored(0.12, (0.1, 0.1, 0.16), 0.6)}


@pytest.mark.parametrize("candidate, failed", [
    (scored(0.09, (0.09, 0.09, 0.11), 0.6), None),
    (scored(0.096, (0.09, 0.09, 0.108), 0.6), "error"),
    (scored(0.09, (0.05, 0.11, 0.11), 0.6), "portfolios"),
    (scored(0.09, (0.09, 0.09, 0.09), 0.59), "direction"),
    (scored(0.09, (0.09, 0.09, 0.09), 0.6, 0.69), "coverage")])
def test_every_criterion_must_hold(candidate, failed):
    decision = decide({**BASE, "candidate": candidate}, "candidate")
    assert decision["best_baseline"] == "persistence" and decision["keep"] is (failed is None)
    assert [name for name, ok in decision["checks"].items() if not ok] == ([failed] if failed else [])


def test_no_validated_method_is_an_explicit_unavailable_result():
    result = risk_outlook(noise(), 252, outlook.VALIDATED_METHOD)
    assert (result.status, result.reason, result.method) == ("unavailable", UNAVAILABLE, None)
    assert UNAVAILABLE == "validated forward risk outlook unavailable"
    assert (result.point, result.lower, result.upper) == (None, None, None)


def test_validated_method_gives_ordered_bounds_in_volatility_units():
    returns = noise()
    result = risk_outlook(returns, 252, METHOD)
    assert result.status == "ok" and result.point == pytest.approx(returns.tail(63).std() * np.sqrt(252))
    assert (result.lower, result.upper) == pytest.approx((result.point * np.exp(-0.4), result.point * np.exp(0.3)))


@pytest.mark.parametrize("periods, start, end", [(252, "2024-06-10", "2024-07-08"), (365, "2024-06-08", "2024-06-28")])
def test_target_dates_follow_the_calendar(periods, start, end):
    returns = pd.Series(0.0, index=pd.date_range(end="2024-06-07", periods=5))
    result = risk_outlook(returns, periods, None)
    assert (result.origin_date, result.target_start, result.target_end) == ("2024-06-07", start, end)


def test_sparse_or_constant_history_is_unavailable():
    assert "100 intervals" in risk_outlook(noise(100), 252, METHOD).reason
    assert risk_outlook(noise() * 0, 252, METHOD).status == "unavailable"


def test_prophet_candidate_returns_a_volatility():
    from models.prophet.volatility import prophet_volatility
    assert 0.08 < prophet_volatility(noise(300), 252) < 0.30


# Through a review

@pytest.fixture
def conn(tmp_path):
    with connect(build_database(str(tmp_path / "o.db"), [make_portfolio("p1")])) as connection:
        yield connection


def stored(conn):
    settings = ReviewSettings(history_days=40, asset_history_days=40, n_paths=200, horizon_days=10)
    run = run_review(conn, "p1", "2024-12-31", settings=settings)
    parameters = json.loads(fetch(conn, "SELECT parameters FROM calculation_runs")[0]["parameters"])
    assert run.status == "complete" and parameters["risk_outlook"] == outlook.OUTLOOK_VERSION
    return fetch(conn, "SELECT * FROM risk_outlook WHERE calculation_run_id = ?", run.run_id)


def test_review_stores_the_unavailable_state(conn):
    row, = stored(conn)
    assert (row["status"], row["reason"], row["point"]) == ("unavailable", UNAVAILABLE, None)
    assert row["origin_date"] < row["target_start"] < row["target_end"] and row["horizon_intervals"] == HORIZON


def test_review_can_store_a_validated_method(conn, monkeypatch):
    monkeypatch.setattr(outlook, "VALIDATED_METHOD", METHOD)
    row, = stored(conn)
    assert (row["status"], row["method"], row["calibration_version"]) == ("ok", "trailing_63", "test-1")
    assert 0 < row["lower"] < row["point"] < row["upper"]


@pytest.mark.parametrize("band", [(0.3, -0.4), (0.1, 0.4)])
def test_a_band_must_contain_the_point(band):
    with pytest.raises(ValueError, match="band"):
        replace(METHOD, band=band)
