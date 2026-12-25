import json

import numpy as np
import pandas as pd
import pytest

from config import BOND_SENSITIVITIES
from database.connection import connect
from models.portfolio.stress import (BondSensitivity, StressError, bond_price_impact, mix_correlation,
                                     raise_correlation, rate_shock, scale_volatility)
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import WEIGHTS, build_database, fetch, make_portfolio, synthetic_prices

AS_OF = "2024-12-31"
FAST = ReviewSettings(history_days=40, asset_history_days=40, n_paths=200, horizon_days=10)
BOND = BondSensitivity(10.0, 200.0, "2024-01-01", "test")


@pytest.fixture
def returns():
    return synthetic_prices(tuple(WEIGHTS)).dropna().pct_change().dropna().tail(252)


def test_zero_shock_is_identity(returns):
    pd.testing.assert_frame_equal(scale_volatility(returns, 1.0), returns)
    pd.testing.assert_frame_equal(raise_correlation(returns, 0.0), returns)
    assert bond_price_impact(BOND, 0) == 0


def test_double_volatility_scales_covariance_by_four(returns):
    stressed = scale_volatility(returns, 2.0)
    assert stressed.shape == returns.shape
    np.testing.assert_allclose(stressed.mean(), returns.mean(), atol=1e-15)
    np.testing.assert_allclose(stressed.std(), 2 * returns.std())
    np.testing.assert_allclose(stressed.cov(), 4 * returns.cov())


def test_impossible_returns_are_refused(returns):
    returns.iloc[3, 0] = -0.6
    with pytest.raises(StressError, match="-100% or less for: " + returns.columns[0]):
        scale_volatility(returns, 2.0)


@pytest.mark.parametrize("k", [0.25, 0.5, 1.0])
def test_correlation_reaches_a_valid_target(returns, k):
    stressed = raise_correlation(returns, k)
    target = mix_correlation(returns.corr().to_numpy(), k)
    assert np.linalg.eigvalsh(target).min() > -1e-12
    np.testing.assert_allclose(np.diag(target), 1)
    np.testing.assert_allclose(stressed.corr(), target, atol=1e-6)
    np.testing.assert_allclose(stressed.mean(), returns.mean(), atol=1e-12)
    np.testing.assert_allclose(stressed.std(), returns.std())
    assert stressed.index.equals(returns.index)


@pytest.mark.parametrize("k", [-0.1, 1.1])
def test_mixture_is_bounded(returns, k):
    with pytest.raises(StressError, match="from 0 to 1"):
        raise_correlation(returns, k)


def test_singular_and_constant_assets(returns):
    returns = returns.assign(copy=returns["SPY"], cash=0.0001)
    stressed = raise_correlation(returns, 0.5)
    assert (stressed["cash"] == 0.0001).all()
    names = [*WEIGHTS, "copy"]
    np.testing.assert_allclose(stressed[names].corr(), mix_correlation(returns[names].corr().to_numpy(), 0.5),
                               atol=1e-6)
    single = returns[["SPY", "cash"]]
    pd.testing.assert_frame_equal(raise_correlation(single, 0.5), single)


def test_unreachable_singular_target_is_refused(returns):
    with pytest.raises(StressError, match="singular"):
        raise_correlation(pd.DataFrame({"a": returns["SPY"], "b": -returns["SPY"]}), 0.5)


def test_bond_repricing_by_hand():
    # -10 * 0.01 + 0.5 * 200 * 0.0001
    assert bond_price_impact(BOND, 100) == pytest.approx(-0.09)
    assert bond_price_impact(BOND, -100) == pytest.approx(0.11)
    assert rate_shock({"TLT": 0.5, "SPY": 0.5}, {"TLT": BOND}, 100) == {"TLT": pytest.approx(-0.045)}
    assert rate_shock({"SPY": 1.0}, {"TLT": BOND}, 100) == {}


def review(tmp_path, weights=None):
    path = build_database(str(tmp_path / "s.db"), [make_portfolio("p1", weights)])
    with connect(path) as conn:
        assert run_review(conn, "p1", AS_OF, settings=FAST).status == "complete"
        tables = ("scenarios", "scenario_deltas", "scenario_assumptions", "simulation_summaries")
        rows = {t: fetch(conn, f"SELECT * FROM {t}") for t in tables}
    names = {r["scenario_id"]: r["scenario_name"] for r in rows["scenarios"]}
    return {t: {names[r["scenario_id"]]: r for r in rows[t]} for t in tables}


def test_review_stores_isolated_scenarios(tmp_path):
    stored = review(tmp_path)
    scenarios, deltas = stored["scenarios"], stored["scenario_deltas"]
    base = scenarios["baseline"]
    assert {scenarios[n]["status"] for n in deltas} == {"ok"}
    assert scenarios["2x volatility"]["portfolio_volatility"] == pytest.approx(2 * base["portfolio_volatility"])
    assert deltas["correlation crisis"]["volatility_delta"] > 0
    rate = deltas["parallel rate shock"]
    assert rate["volatility_delta"] == rate["var_delta"] == rate["risk_score_delta"] == 0
    tlt = BOND_SENSITIVITIES["TLT"]
    shock = WEIGHTS["TLT"] * (-tlt["duration"] * 0.01 + tlt["convexity"] * 0.01 ** 2 / 2)
    assert rate["one_off_return"] == pytest.approx(shock) and rate["expected_direction"] == "lower_value"
    before, after = (stored["simulation_summaries"][n]["terminal_var_95"] for n in ("baseline", "parallel rate shock"))
    assert 1 + after == pytest.approx((1 + before) * (1 + shock))
    assumptions = json.loads(stored["scenario_assumptions"]["parallel rate shock"]["assumptions"])
    assert assumptions["not_modelled"] == ["BTC-USD", "SPY"] and assumptions["sensitivity_after_review_date"] == ["TLT"]


def test_no_exposure_is_not_forced(tmp_path):
    deltas = review(tmp_path, {"SPY": 1.0})["scenario_deltas"]
    for name in ("correlation crisis", "parallel rate shock"):
        row = deltas[name]
        assert (row["status"], row["expected_direction"], row["one_off_return"]) == ("ok", "unchanged", 0)
        assert {v for k, v in row.items() if k.endswith("_delta")} == {0}
    assert deltas["2x volatility"]["volatility_delta"] > 0
