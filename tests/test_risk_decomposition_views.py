"""The Risk Decomposition views for a hedged, a concentrated and a zero-risk portfolio. Prices are synthetic."""
import csv

import numpy as np
import pandas as pd
import pytest

from database.connection import connect
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.reconcile_dashboard import main as reconcile
from tests.portfolio_helpers import build_database, fetch, make_portfolio

FAST = ReviewSettings(history_days=60, asset_history_days=60, n_paths=100, horizon_days=5)


def hedge_prices() -> pd.DataFrame:
    """TLT moves against SPY, BTC-USD is very volatile and GLD never moves."""
    days = pd.date_range("2023-01-02", "2024-12-31")
    rng = np.random.default_rng(5)
    market = rng.normal(0, 0.01, len(days))
    returns = {"SPY": market, "TLT": -0.5 * market + rng.normal(0, 0.001, len(days)),
               "BTC-USD": rng.normal(0, 0.05, len(days)), "GLD": np.zeros(len(days))}
    prices = pd.DataFrame({t: 100 * np.cumprod(1 + r) for t, r in returns.items()}, index=days)
    prices.loc[days.dayofweek >= 5, ["SPY", "TLT", "GLD"]] = np.nan
    return prices


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("decomposition") / "risk.db")
    weights = {"hedged": {"SPY": 0.8, "TLT": 0.2}, "concentrated": {"SPY": 0.7, "BTC-USD": 0.3},
               "flat": {"GLD": 1.0}}
    build_database(path, [make_portfolio(pid, weights=w) for pid, w in weights.items()], hedge_prices())
    with connect(path) as conn:
        for pid in weights:
            assert run_review(conn, pid, "2024-12-31", settings=FAST).status == "complete"
    return path


@pytest.fixture
def conn(db):
    with connect(db) as connection:
        yield connection


def rows(conn, view, pid, where="1 = 1"):
    return fetch(conn, f"SELECT v.* FROM {view} v JOIN pbi_reviews r USING (calculation_run_id) "
                       f"WHERE r.portfolio_id = ? AND {where}", pid)


def test_a_hedge_is_a_reducer_with_a_negative_share(conn):
    spy, tlt = sorted(rows(conn, "pbi_contributions", "hedged"), key=lambda r: r["driver_rank"])
    assert (spy["ticker"], spy["role_label"], spy["is_top_driver"]) == ("SPY", "Driver", 1)
    assert (tlt["ticker"], tlt["role_label"], tlt["is_top_driver"]) == ("TLT", "Reducer", 0)
    assert tlt["percentage"] < 0 < 1 < spy["percentage"]


def test_the_largest_weight_is_not_the_largest_risk(conn):
    holdings = rows(conn, "pbi_contributions", "concentrated")
    assert max(holdings, key=lambda r: r["weight"])["ticker"] == "SPY"
    assert min(holdings, key=lambda r: r["driver_rank"])["ticker"] == "BTC-USD"


@pytest.mark.parametrize("pid", ["hedged", "concentrated"])
def test_totals_reconcile_with_portfolio_volatility(conn, pid):
    [full] = rows(conn, "pbi_diversification", pid, "v.is_full_window = 1")
    [risk] = rows(conn, "pbi_portfolio_risk", pid, "v.is_current = 1")
    holdings = rows(conn, "pbi_contributions", pid)
    assert full["reconciles"] == 1
    assert full["component_total"] == pytest.approx(sum(h["component"] for h in holdings))
    assert full["component_total"] == pytest.approx(risk["volatility"])
    assert full["percentage_total"] == pytest.approx(1)


def test_a_wrong_component_is_reported_as_not_reconciled(conn):
    conn.execute("BEGIN")
    conn.execute("UPDATE risk_contributions SET component = component + 0.01 WHERE ticker = 'TLT'")
    [full] = rows(conn, "pbi_diversification", "hedged", "v.is_full_window = 1")
    conn.rollback()
    assert full["reconciles"] == 0


def test_zero_risk_values_are_undefined_not_zero(conn):
    [gold] = rows(conn, "pbi_contributions", "flat")
    assert (gold["role_label"], gold["marginal"], gold["percentage"]) == ("Undefined", None, None)
    [full] = rows(conn, "pbi_diversification", "flat", "v.is_full_window = 1")
    assert (full["effective_bets"], full["weighted_correlation"], full["percentage_total"]) == (None, None, None)
    assert full["reconciles"] == 1
    assert {r["correlation"] for r in rows(conn, "pbi_correlations", "flat")} == {None}


def test_one_full_window_matrix_and_a_separate_rolling_history(conn):
    matrix = rows(conn, "pbi_correlations", "hedged", "v.is_full_window = 1")
    assert len(matrix) == 4 and len({r["window"] for r in matrix}) == 1
    assert next(r for r in matrix if (r["ticker_a"], r["ticker_b"]) == ("SPY", "TLT"))["correlation"] < -0.9
    rolling = rows(conn, "pbi_diversification", "hedged", "v.is_full_window = 0")
    assert len(rolling) == len({r["date"] for r in rolling}) > 1
    assert {(r["window"], r["component_total"], r["reconciles"]) for r in rolling} == {(63, None, None)}


def test_diversification_events_have_readable_labels(conn):
    conn.execute("BEGIN")
    conn.execute("INSERT INTO risk_events (calculation_run_id, event_id, portfolio_id, event_date, metric, "
                 "current_value, severity, breach_status, first_breached_date, onset_known, rule_version, event_type, "
                 "lookback_change) SELECT calculation_run_id, 'e1', portfolio_id, as_of_date, 'weighted_correlation', "
                 "0.7, 'medium', 'active', as_of_date, 1, 'x', 'diversification', 0.4 "
                 "FROM calculation_runs WHERE portfolio_id = 'hedged'")
    [event] = rows(conn, "pbi_events", "hedged", "v.event_id = 'e1'")
    conn.rollback()
    assert (event["event_label"], event["metric_label"], event["value_kind"], event["lookback_change"]) == (
        "Diversification weakening", "Weighted correlation", "number", 0.4)


def test_reconciliation_export_has_the_top_driver_and_totals(db, tmp_path):
    out = tmp_path / "out.csv"
    assert reconcile(["--db", db, "--out", str(out)]) == 0
    export = {r["portfolio_id"]: r for r in csv.DictReader(out.open(encoding="utf-8"))}
    assert {pid: r["top_driver"] for pid, r in export.items()} == {
        "hedged": "SPY", "concentrated": "BTC-USD", "flat": "unavailable"}
    assert float(export["hedged"]["component_total"]) == pytest.approx(float(export["hedged"]["volatility"]))
    assert float(export["hedged"]["percentage_total"]) == pytest.approx(1)
