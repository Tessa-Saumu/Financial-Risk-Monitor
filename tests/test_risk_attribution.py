import numpy as np
import pandas as pd
import pytest

from database.connection import connect
from models.portfolio.attribution import attribute
from models.portfolio.risk import covariance_volatility
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio


def cov(volatilities, correlation=0.0) -> pd.DataFrame:
    n = len(volatilities)
    corr = np.full((n, n), float(correlation))
    np.fill_diagonal(corr, 1.0)
    names = list("ABCDE")[:n]
    return pd.DataFrame(np.outer(volatilities, volatilities) * corr, names, names)


def by_ticker(weights, matrix):
    return {c.ticker: c for c in attribute(weights, matrix)}


def assert_reconciles(weights, matrix):
    rows = attribute(weights, matrix)
    assert sum(r.component for r in rows) == pytest.approx(covariance_volatility(weights, matrix))
    assert sum(r.percentage for r in rows) == pytest.approx(1.0)


def test_single_risky_asset_contributes_everything():
    row = by_ticker({"A": 1.0}, cov([0.2]))["A"]
    assert (row.marginal, row.component, row.percentage) == pytest.approx((0.2, 0.2, 1.0))


def test_two_uncorrelated_assets_by_hand():
    # variance = 0.25*0.09 + 0.25*0.16 = 0.0625, so volatility = 0.25
    weights, matrix = {"A": 0.5, "B": 0.5}, cov([0.3, 0.4])
    rows = by_ticker(weights, matrix)
    assert (rows["A"].marginal, rows["A"].component, rows["A"].percentage) == pytest.approx((0.18, 0.09, 0.36))
    assert (rows["B"].marginal, rows["B"].component, rows["B"].percentage) == pytest.approx((0.32, 0.16, 0.64))
    assert_reconciles(weights, matrix)


def test_identical_assets_share_risk_by_weight():
    rows = by_ticker({"A": 0.7, "B": 0.3}, cov([0.2, 0.2], 1.0))  # singular covariance
    assert (rows["A"].percentage, rows["B"].percentage) == pytest.approx((0.7, 0.3))


def test_hedge_keeps_its_negative_contribution_and_ranks_last():
    weights, matrix = {"A": 0.8, "B": 0.2}, cov([0.3, 0.2], -0.8)
    rows = attribute(weights, matrix)
    assert [r.ticker for r in rows] == ["A", "B"]
    assert rows[1].component < 0 and rows[0].percentage > 1
    assert_reconciles(weights, matrix)


def test_zero_weight_contributes_nothing():
    assert by_ticker({"A": 1.0, "B": 0.0}, cov([0.2, 0.9], 0.5))["B"].component == 0


@pytest.mark.parametrize("weights, matrix", [
    ({"A": 1.0}, cov([0.0])),
    ({"A": 0.5, "B": 0.5}, cov([0.2, 0.2], -1.0)),
])
def test_zero_volatility_is_undefined_not_an_error(weights, matrix):
    for row in attribute(weights, matrix):
        assert (row.component, row.percentage, row.marginal, row.status) == (0.0, None, None, "undefined")


def test_capital_weight_is_not_risk_share():
    rows = attribute({"A": 0.8, "B": 0.2}, cov([0.05, 0.60]))
    assert rows[0].ticker == "B" and rows[0].weight < 0.5 < rows[0].percentage


def test_stored_contributions_match_the_run_volatility(tmp_path):
    with connect(build_database(str(tmp_path / "a.db"), [make_portfolio()])) as conn:
        settings = ReviewSettings(history_days=5, asset_history_days=5, n_paths=50, horizon_days=5)
        run = run_review(conn, "p1", "2024-12-31", settings=settings)
        total = fetch(conn, "SELECT SUM(component) c, SUM(percentage) p, COUNT(*) n FROM risk_contributions "
                            "WHERE calculation_run_id = ?", run.run_id)[0]
        risk = fetch(conn, "SELECT volatility FROM monitored_history WHERE calculation_run_id = ?", run.run_id)[0]
    assert total["n"] == 3
    assert (total["c"], total["p"]) == pytest.approx((risk["volatility"], 1.0))
