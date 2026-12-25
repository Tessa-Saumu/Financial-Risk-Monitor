"""The Risk Outlook & Regime views, checked against the stored tables. Inputs are synthetic."""
import json
import re

import pytest

from dashboard.build_report import render
from database.connection import connect
from models.portfolio.outlook import UNAVAILABLE
from models.portfolio.regimes import RegimeRules
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio
from tests.test_similar_regimes import macro_rows

SETTINGS = ReviewSettings(history_days=40, asset_history_days=40, n_paths=100, horizon_days=5,
                          regimes=RegimeRules(min_episodes=2, min_observations=40))
DATES = ("2024-10-31", "2024-12-31")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    """p1 has a normal VIX in October and an elevated one in December. DGS10 and DGS2 are missing."""
    path = build_database(str(tmp_path_factory.mktemp("outlook") / "r.db"),
                          [make_portfolio("p1"), make_portfolio("p2", {"BTC-USD": 1.0})])
    with connect(path) as conn:
        conn.executemany("INSERT INTO raw_macro (indicator_name, date, indicator_value) VALUES (?, ?, ?)",
                         macro_rows())
        conn.commit()
        for as_of in DATES:
            assert run_review(conn, "p1", as_of, settings=SETTINGS).status == "complete"
        conn.execute("DELETE FROM raw_macro")
        conn.commit()
        assert run_review(conn, "p2", DATES[1], settings=SETTINGS).status == "complete"
    return path


@pytest.fixture
def conn(db):
    with connect(db) as connection:
        yield connection


def rows(conn, view, pid="p1", as_of=DATES[1]):
    return fetch(conn, f"SELECT v.* FROM {view} v JOIN pbi_reviews r USING (calculation_run_id) "
                       "WHERE r.portfolio_id = ? AND r.as_of_date = ?", pid, as_of)


def test_context_matches_the_stored_run_and_uses_released_data_only(conn):
    context = rows(conn, "pbi_macro_context")
    stored = {r["component"]: r for r in fetch(conn, "SELECT * FROM macro_context WHERE calculation_run_id = ?",
                                               context[0]["calculation_run_id"])}
    assert len(context) == len(stored) == 4
    for row in context:
        for column in ("state", "value", "observation_date", "available_date", "reason"):
            assert row[column] == stored[row["component"]][column]
        assert row["available_date"] is None or row["available_date"] <= DATES[1]
        assert row["basis_label"] == "Revised data, assumed release dates"


def test_unknown_is_distinct_and_has_a_reason(conn):
    curve = next(r for r in rows(conn, "pbi_macro_context") if r["component"] == "yield_curve")
    assert (curve["state_label"], curve["value"]) == ("UNKNOWN", None)
    assert curve["reason"]


def test_changes_compare_with_the_previous_review(conn):
    context = {r["component"]: r for r in rows(conn, "pbi_macro_context")}
    vix = context["volatility_regime"]
    assert (vix["previous_state"], vix["state"], vix["change_label"], vix["is_changed"]) == (
        "normal", "elevated", "Changed", 1)
    assert {r["previous_as_of"] for r in context.values()} == {DATES[0]}
    assert context["yield_curve"]["change_label"] == "Unchanged"
    assert {r["change_label"] for r in rows(conn, "pbi_macro_context", as_of=DATES[0])} == {"No earlier value"}


def test_history_never_shows_a_later_review(conn):
    assert {r["review_date"] for r in rows(conn, "pbi_regime_history", as_of=DATES[0])} == {DATES[0]}
    assert {r["review_date"] for r in rows(conn, "pbi_regime_history")} == set(DATES)
    assert {r["review_date"] for r in rows(conn, "pbi_regime_history", "p2")} == {DATES[1]}


def test_summary_agrees_with_its_past_episodes(conn):
    [summary] = rows(conn, "pbi_regime_summary")
    past = [e for e in rows(conn, "pbi_regime_episodes") if e["period_label"] == "Past"]
    assert (summary["status"], summary["left_out"]) == ("ok", "yield_curve")
    assert summary["exposure_basis"] == "Hypothetical replay of current weights"
    assert summary["episode_count"] == len(past)
    assert summary["episode_observations"] == sum(e["observations"] for e in past)
    assert summary["worst_drawdown"] == min(e["max_drawdown"] for e in past)


def test_missing_macro_data_has_no_statistics(conn):
    [summary] = rows(conn, "pbi_regime_summary", "p2")
    assert (summary["status"], summary["median_volatility"], summary["elevated_frequency"]) == (
        "insufficient_coverage", None, None)
    assert summary["reason"]


def test_outlook_is_explicitly_unavailable(conn):
    [outlook] = rows(conn, "pbi_risk_outlook")
    assert (outlook["status"], outlook["reason"], outlook["point"]) == ("unavailable", UNAVAILABLE, None)


def test_no_page_shows_a_price_forecast():
    visuals = [json.dumps(json.loads(t)) for p, t in render().items() if p.endswith("visual.json")]
    assert not [v for v in visuals if re.search(r"prophet|yhat|price forecast|predicted price", v, re.I)]
