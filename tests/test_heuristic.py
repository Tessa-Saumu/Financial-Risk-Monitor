import pytest

from database.connection import connect
from models.portfolio.heuristic import SearchConstraints, find_allocation
from models.portfolio.policy import evaluate, overall_status
from pipeline.allocation import load_base_review, policy_evaluator, search_allocation
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.find_allocation import main
from tests.portfolio_helpers import build_database, fetch, make_portfolio

START = {"A": 0.6, "B": 0.4}
FAST = ReviewSettings(history_days=5, asset_history_days=5, n_paths=100, horizon_days=5)


def concentration(limit):
    """A policy on the largest weight only, so the answer is known by hand."""
    return lambda w: evaluate({"single_name_weight": max(w.values())}, {"max_single_name_weight": limit})


def constraints(**changes) -> SearchConstraints:
    return SearchConstraints(**{"allowed": ("A", "B"), "step": 0.05, "max_turnover": 0.5, **changes})


def test_compliant_portfolio_is_returned_unchanged():
    result = find_allocation(START, constraints(), concentration(0.7))
    assert (result.status, result.weights, result.turnover, result.evaluations) == ("feasible_found", START, 0, 1)


def test_known_feasible_case_uses_the_least_turnover():
    result = find_allocation(START, constraints(), concentration(0.5))
    assert result.weights == pytest.approx({"A": 0.5, "B": 0.5})
    assert result.turnover == pytest.approx(0.10)


def test_new_allowed_asset_can_be_used():
    result = find_allocation(START, constraints(allowed=("A", "B", "C")), concentration(0.4))
    assert result.weights == pytest.approx({"A": 0.4, "B": 0.4, "C": 0.2})


def test_turnover_cap_and_frozen_holding_block_the_solution():
    for limits in ({"max_turnover": 0.05}, {"frozen": ("A",), "allowed": ("A", "B")}):
        result = find_allocation(START, constraints(**limits), concentration(0.5))
        assert (result.status, result.weights) == ("no_feasible_within_budget", None)
        assert "may still exist" in result.reason


def test_frozen_weight_never_moves():
    start = {"A": 0.6, "B": 0.1, "C": 0.3}
    result = find_allocation(start, constraints(allowed=("A", "B"), frozen=("C",)), concentration(0.5))
    assert result.weights["C"] == 0.3 and result.status == "feasible_found"


def test_evaluation_budget_is_respected():
    result = find_allocation(START, constraints(step=0.01, max_evaluations=3), concentration(0.5))
    assert (result.status, result.evaluations) == ("no_feasible_within_budget", 3)


def test_bounds_are_part_of_feasibility():
    result = find_allocation(START, constraints(bounds={"A": (0.0, 0.45)}), concentration(0.9))
    assert result.weights["A"] == pytest.approx(0.45)


@pytest.mark.parametrize("change, message", [
    ({"step": 0}, "step"), ({"max_turnover": 2}, "max_turnover"), ({"max_evaluations": 0}, "max_evaluations"),
    ({"allowed": ("A",)}, "held assets"), ({"bounds": {"Z": (0, 1)}}, "bounds.Z"),
    ({"bounds": {"A": (0.9, 0.1)}}, "bounds.A"), ({"bounds": {"A": (0, 0.3), "B": (0, 0.3)}}, "fully invested"),
])
def test_invalid_constraints(change, message):
    result = find_allocation(START, constraints(**change), concentration(0.5))
    assert result.status == "invalid_constraints" and message in result.reason


def test_unknown_limit_is_insufficient_data():
    result = find_allocation(START, constraints(), lambda w: evaluate({}, {"max_volatility": 0.1}))
    assert (result.status, result.weights) == ("insufficient_data", None)


@pytest.fixture
def conn(tmp_path):
    limits = {"max_volatility": 0.12, "max_single_name_weight": 0.6, "min_effective_bets": 1.5}
    portfolio = make_portfolio(weights={"SPY": 0.3, "TLT": 0.4, "BTC-USD": 0.3}, limits=limits)
    with connect(build_database(str(tmp_path / "h.db"), [portfolio])) as c:
        run_review(c, "p1", "2024-12-31", settings=FAST)
        yield c


def run_id(conn):
    return fetch(conn, "SELECT calculation_run_id FROM latest_reviews")[0]["calculation_run_id"]


def test_real_candidate_passes_an_independent_check_and_is_stored_once(conn):
    limits = SearchConstraints(("BTC-USD", "GLD", "SPY", "TLT"), step=0.05, max_turnover=0.5)
    first, second = (search_allocation(conn, run_id(conn), limits) for _ in range(2))
    assert first[0] == second[0]
    result, outcome = first
    assert result.status == "feasible_found" and 0 < result.turnover <= 0.5
    assert outcome.outcome == "within_policy"
    assert outcome.allocation.turnover == pytest.approx(result.turnover)
    base = load_base_review(conn, run_id(conn), ["GLD"])
    assert overall_status(policy_evaluator(base)(result.weights)) == "within"
    assert policy_evaluator(base)(result.weights) == list(outcome.candidate.checks)
    stored = fetch(conn, "SELECT * FROM allocation_searches")
    assert len(stored) == 1 and stored[0]["validated_outcome"] == "within_policy"
    assert fetch(conn, "SELECT source FROM allocations") == [{"source": "heuristic"}]


def test_failed_search_stores_no_candidate(conn):
    result, outcome = search_allocation(conn, run_id(conn), SearchConstraints(("BTC-USD", "SPY", "TLT"), 0.05, 0.05))
    assert (result.status, outcome) == ("no_feasible_within_budget", None)
    assert fetch(conn, "SELECT scenario_id FROM allocation_searches") == [{"scenario_id": None}]
    assert fetch(conn, "SELECT * FROM allocations") == []


def test_command(tmp_path, capsys):
    path = build_database(str(tmp_path / "c.db"), [make_portfolio(limits={"max_volatility": 0.9})])
    with connect(path) as c:
        run_review(c, "p1", "2024-12-31", settings=FAST)
    assert main(["--portfolio", "p1", "--db", path]) == 0
    out = capsys.readouterr().out
    assert "feasible_found after 1 evaluations" in out and "Turnover 0.00%" in out
    assert main(["--portfolio", "p1", "--db", path, "--allow", "NOPE"]) == 1
