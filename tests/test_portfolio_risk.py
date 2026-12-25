import numpy as np
import pandas as pd
import pytest

from config import ASSET_CLASS
from models.portfolio.panel import build_panel, covariance
from models.portfolio.risk import (compute_metrics, covariance_volatility, portfolio_returns, risk_score,
                                   rolling_metrics, wealth)
from tests.portfolio_helpers import WEIGHTS, long_prices, synthetic_prices


@pytest.fixture(scope="module")
def panel():
    return build_panel(long_prices(synthetic_prices()), list(WEIGHTS), ASSET_CLASS, "2024-12-31")


def metrics(values, ppy=252):
    return compute_metrics(pd.Series(values, dtype=float), ppy, 2)


def test_two_asset_covariance_volatility_by_hand():
    # 0.36*0.04 + 0.16*0.01 + 2*0.6*0.4*0.01 = 0.0208
    cov = pd.DataFrame([[0.04, 0.01], [0.01, 0.01]], index=["A", "B"], columns=["A", "B"])
    assert covariance_volatility({"A": 0.6, "B": 0.4}, cov) == pytest.approx(np.sqrt(0.0208))


def test_covariance_volatility_equals_series_volatility(panel):
    series = portfolio_returns(panel.window, WEIGHTS)
    result = compute_metrics(series, panel.periods_per_year, 126)
    cov = covariance(panel.window, panel.periods_per_year)
    assert result.volatility == pytest.approx(covariance_volatility(WEIGHTS, cov), rel=1e-12)


def test_portfolio_risk_is_below_weighted_average_volatility(panel):
    cov = covariance(panel.window, 252)
    average = sum(w * np.sqrt(cov.loc[t, t]) for t, w in WEIGHTS.items())
    assert covariance_volatility(WEIGHTS, cov) < average


def test_anticorrelated_holdings_cancel_out():
    returns = pd.DataFrame({"A": [0.01, -0.02, 0.03], "B": [-0.01, 0.02, -0.03]})
    assert portfolio_returns(returns, {"A": 0.5, "B": 0.5}).abs().max() == 0


def test_drawdown_with_recovery():
    result = metrics([0.10, -0.20, 0.25, 0.10])  # 1.10, 0.88, 1.10, 1.21
    assert result.max_drawdown == pytest.approx(-0.20)
    assert result.current_drawdown == 0
    assert wealth(pd.Series([0.1, -0.2])).tolist() == pytest.approx([1, 1.1, 0.88])


def test_first_day_loss_counts_as_drawdown():
    assert metrics([-0.10, 0.0]).max_drawdown == pytest.approx(-0.10)


def test_signs_for_all_positive_and_all_negative_returns():
    gains, losses = metrics([0.01] * 10), metrics([-0.01, -0.02] * 5)
    assert (gains.var_95, gains.cvar_95) == pytest.approx((0.01, 0.01))
    assert gains.max_drawdown == 0
    assert losses.cvar_95 <= losses.var_95 < 0


def test_flat_prices_are_valid_zero_risk():
    result = metrics([0.0] * 10)
    assert (result.volatility, result.risk_score, result.status) == (0, 0, "ok")


@pytest.mark.parametrize("values", [[], [0.01], [0.01] * 5])
def test_insufficient_data_is_not_zero_risk(values):
    result = compute_metrics(pd.Series(values, dtype=float), 252, 6)
    assert result.status == "insufficient_data"
    assert result.volatility is None and result.risk_score is None


def test_missing_holding_or_return_is_rejected(panel):
    with pytest.raises(ValueError, match="do not match"):
        portfolio_returns(panel.window, {"SPY": 1.0})
    with pytest.raises(ValueError, match="missing returns"):
        portfolio_returns(pd.DataFrame({"A": [0.1, np.nan]}), {"A": 1.0})


def test_score_bounds_and_midpoint():
    assert risk_score(0, 0.1, 0.1, 0.1) == 0
    assert risk_score(9, -1, -1, -1) == 1
    assert risk_score(0.20, -0.25, -0.02, -0.03) == pytest.approx(0.5)


def test_new_data_never_changes_an_old_score(panel):
    series = portfolio_returns(panel.returns, WEIGHTS)
    before = rolling_metrics(series.iloc[:-50], 252, 252, 126, 20)
    after = rolling_metrics(series, 252, 252, 126, 70)
    assert all(after[date] == value for date, value in before.items())
