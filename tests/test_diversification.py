import numpy as np
import pandas as pd
import pytest

from database.connection import connect
from models.portfolio.diversification import (DiversificationRules, deterioration, diversification,
                                              rolling_diversification)
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio
from tests.test_risk_attribution import cov

EQUAL4 = dict.fromkeys("ABCD", 0.25)
RULES = DiversificationRules(window=40, lookback=40)


def test_equal_risk_uncorrelated_assets_are_independent_bets():
    result = diversification(EQUAL4, cov([0.2] * 4))
    assert result.effective_bets == pytest.approx(4)
    assert result.diversification_benefit == pytest.approx(0.5)
    assert result.weighted_correlation == pytest.approx(0)


def test_perfectly_correlated_assets_are_one_bet():
    result = diversification(EQUAL4, cov([0.1, 0.2, 0.3, 0.4], 1.0))
    assert (result.effective_bets, result.weighted_correlation) == pytest.approx((1, 1))
    assert result.diversification_benefit == pytest.approx(0)


def test_single_asset_is_one_bet_without_a_correlation():
    result = diversification({"A": 1.0, "B": 0.0}, cov([0.2, 0.3]))
    assert result.effective_bets == pytest.approx(1)
    assert result.weighted_correlation is None


def test_hedge_can_exceed_the_asset_count():
    assert diversification({"A": 0.5, "B": 0.5}, cov([0.2, 0.2], -0.9)).effective_bets > 2


@pytest.mark.parametrize("matrix, benefit", [(cov([0.0, 0.0]), None), (cov([0.2, 0.2], -1.0), 1.0)])
def test_zero_portfolio_variance_is_undefined(matrix, benefit):
    result = diversification({"A": 0.5, "B": 0.5}, matrix)
    assert (result.status, result.effective_bets, result.diversification_ratio) == ("undefined", None, None)
    assert result.diversification_benefit == benefit


def two_phase_returns(late_correlation: float) -> pd.DataFrame:
    """80 days: uncorrelated assets, then the given correlation for the last 40."""
    angle = np.arange(80) * np.pi / 4  # sine and cosine are exactly uncorrelated over 40 days
    a, b = 0.01 * np.sin(angle), 0.01 * np.cos(angle)
    b[40:] = late_correlation * a[40:] + np.sqrt(1 - late_correlation**2) * b[40:]
    return pd.DataFrame({"A": a, "B": b}, index=pd.bdate_range("2024-01-01", periods=80))


def signals(returns):
    history = rolling_diversification(returns, {"A": 0.5, "B": 0.5}, 252, RULES.window, 100)
    return deterioration(history, RULES)


def test_rising_correlation_triggers_both_rules():
    result = signals(two_phase_returns(0.95))
    assert result["weighted_correlation"]["triggered"] is True
    assert result["diversification_benefit"]["triggered"] is True
    assert result["weighted_correlation"]["change"] > 0.5


def test_stable_correlation_triggers_nothing_and_short_history_is_unknown():
    assert signals(two_phase_returns(0.0))["weighted_correlation"]["triggered"] is False
    assert signals(two_phase_returns(0.95).tail(60))["weighted_correlation"]["triggered"] is None
    assert deterioration({}, RULES)["diversification_benefit"]["triggered"] is None


@pytest.fixture
def conn(tmp_path):
    limits = {"min_effective_bets": 50}
    portfolios = [make_portfolio(limits=limits), make_portfolio("solo", {"SPY": 1.0}, limits=limits)]
    with connect(build_database(str(tmp_path / "d.db"), portfolios)) as c:
        yield c


SETTINGS = ReviewSettings(history_days=5, asset_history_days=5, n_paths=50, horizon_days=5)


def test_review_stores_diversification_and_applies_the_limit(conn):
    run = run_review(conn, "p1", "2024-12-31", settings=SETTINGS)
    current = fetch(conn, "SELECT * FROM diversification WHERE calculation_run_id = ? AND window = 252", run.run_id)[0]
    check = fetch(conn, "SELECT * FROM policy_checks WHERE calculation_run_id = ?", run.run_id)[0]
    risk = fetch(conn, "SELECT volatility FROM monitored_history WHERE calculation_run_id = ?", run.run_id)[0]
    assert (check["status"], check["current_value"]) == ("breach", current["effective_bets"])
    assert current["portfolio_volatility"] == pytest.approx(risk["volatility"])
    matrix = fetch(conn, "SELECT * FROM correlations WHERE calculation_run_id = ? AND window = 252", run.run_id)
    assert len(matrix) == 9
    assert all(r["correlation"] == pytest.approx(1) for r in matrix if r["ticker_a"] == r["ticker_b"])


def test_deterioration_event_is_stored_once_on_rerun(conn):
    sensitive = ReviewSettings(history_days=5, asset_history_days=5, n_paths=50, horizon_days=5,
                               diversification=DiversificationRules(correlation_rise=-1.0, benefit_fall=-1.0))
    for _ in range(2):
        run = run_review(conn, "p1", "2024-12-31", settings=sensitive)
    events = fetch(conn, "SELECT * FROM risk_events WHERE calculation_run_id = ? AND event_type = 'diversification'",
                   run.run_id)
    assert {e["metric"] for e in events} == {"weighted_correlation", "diversification_benefit"}
    assert all(e["breach_status"] == "active" and e["lookback_change"] is not None for e in events)


def test_single_asset_portfolio_completes(conn):
    assert run_review(conn, "solo", "2024-12-31", settings=SETTINGS).status == "complete"
