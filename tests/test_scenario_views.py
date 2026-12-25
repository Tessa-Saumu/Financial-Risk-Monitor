"""The Scenario Lab views, from a real review with one stored allocation. Prices are synthetic."""
import pytest

from database.connection import connect
from dashboard.model import TABLES
from models.portfolio.allocation import AllocationRequest
from pipeline.allocation import evaluate_allocation
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio

FAST = ReviewSettings(history_days=5, asset_history_days=5, n_paths=100, horizon_days=5)
HALVE = AllocationRequest("Halve bitcoin", "relative_change", {"BTC-USD": -0.5}, "tickers", {"TLT": 1.0})


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("lab") / "risk.db")
    build_database(path, [make_portfolio("p", weights={"SPY": 0.5, "TLT": 0.3, "BTC-USD": 0.2})])
    with connect(path) as conn:
        run_id = run_review(conn, "p", "2024-12-31", settings=FAST).run_id
        evaluate_allocation(conn, run_id, HALVE)
    return path


@pytest.fixture
def conn(db):
    with connect(db) as connection:
        connection.execute("BEGIN")
        yield connection
        connection.rollback()


def scenario(conn, label):
    [row] = fetch(conn, "SELECT * FROM pbi_scenarios WHERE scenario_label = ?", label)
    return row


def test_labels_identify_one_scenario_even_with_a_repeated_name(conn):
    conn.execute("UPDATE scenarios SET scenario_name = 'baseline' WHERE scenario_name = 'Halve bitcoin'")
    rows = fetch(conn, "SELECT * FROM pbi_scenarios")
    assert len(rows) == 7 == len({r["scenario_label"] for r in rows})


def test_an_allocation_matches_the_stored_result(conn):
    row = scenario(conn, "Halve bitcoin")
    stored = {r["metric"]: r for r in fetch(conn, "SELECT * FROM allocation_comparison")}
    for metric in ("volatility", "var_95", "cvar_95", "max_drawdown", "risk_score", "effective_bets"):
        assert (row[f"baseline_{metric}"], row[metric], row[f"{metric}_delta"]) == (
            stored[metric]["baseline_value"], stored[metric]["scenario_value"], stored[metric]["change"])
    assert (row["type_label"], row["funding_rule"]) == ("Manual allocation", "tickers")
    assert row["turnover"] == pytest.approx(0.1) and row["evaluated_at"]
    weights = {r["ticker"]: r for r in fetch(conn, "SELECT * FROM pbi_scenario_weights")}
    assert weights["TLT"]["proposed_weight"] == pytest.approx(0.3)
    assert weights["TLT"]["effective_weight"] == pytest.approx(0.4)


def test_unavailable_replays_give_the_reason_and_no_path(conn):
    row = scenario(conn, "COVID-19 crash replay")
    assert row["status"] == "unavailable" and row["outcome_label"] == f"Unavailable: {row['reason']}"
    assert not fetch(conn, "SELECT * FROM pbi_scenario_bands WHERE scenario_id = ?", row["scenario_id"])


def test_a_replay_never_has_a_difference_from_the_baseline(conn):
    conn.execute("UPDATE scenarios SET status = 'ok', portfolio_volatility = 0.5, portfolio_drawdown = -0.3 "
                 "WHERE scenario_type = 'historical_replay'")
    row = scenario(conn, "COVID-19 crash replay")
    assert row["volatility"] == 0.5 and row["volatility_delta"] is None and row["max_drawdown_delta"] is None


def test_the_rate_shock_shows_its_one_off_return(conn):
    row = scenario(conn, "parallel rate shock")
    assert row["one_off_return"] < 0 and "one-off loss is not part" in row["outcome_label"]


@pytest.mark.parametrize("outcome, label", [
    ("within_policy", "Within policy"), ("improved_but_breaching", "Improved but still breaching"),
    ("breaching", "Breaching"), ("not_verified", "Not verified: a limit could not be checked")])
def test_outcomes_have_distinct_text(conn, outcome, label):
    conn.execute("UPDATE allocations SET outcome = ?", (outcome,))
    assert scenario(conn, "Halve bitcoin")["outcome_label"] == label


def test_a_failed_search_is_reported(conn):
    conn.execute("INSERT INTO allocation_searches SELECT calculation_run_id, 'x', 'no_feasible_within_budget', 'r', "
                 "'{}', 'beam-1', 9, NULL, NULL, NULL, 't' FROM calculation_runs")
    [row] = fetch(conn, "SELECT * FROM pbi_allocation_searches")
    assert row["outcome_label"] == "No feasible candidate found within budget"


def test_scenario_measures_only_read_the_selected_scenario():
    for table in TABLES:
        if "scenario_id" in table.columns and table.name != "pbi_scenarios":
            for dax in table.measures.values():
                assert f"{table.name}[scenario_id] = s" in dax and "pbi_scenarios[scenario_id]" in dax
