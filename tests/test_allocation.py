import json

import pytest

from config import TICKERS
from database.connection import connect
from database.queries import load_portfolio
from models.portfolio.allocation import (AllocationError, AllocationRequest, compare_policy, parse_request,
                                         resolve_allocation)
from models.portfolio.policy import evaluate
from pipeline.allocation import evaluate_allocation
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.evaluate_allocation import main
from tests.portfolio_helpers import WEIGHTS, build_database, fetch, make_portfolio, synthetic_prices

FAST = ReviewSettings(history_days=5, asset_history_days=5, n_paths=100, horizon_days=5)
CURRENT = {"SPY": 0.5, "TLT": 0.3, "BTC-USD": 0.2}
TABLES = ("scenarios", "scenario_contributions", "scenario_policy_checks", "allocations", "allocation_weights")


def resolve(mode, changes, rule="none", shares=None):
    return resolve_allocation(CURRENT, AllocationRequest("x", mode, changes, rule, shares or {}), TICKERS)


def test_relative_and_point_changes_are_different():
    halved = resolve("relative_change", {"BTC-USD": -0.5}, "tickers", {"TLT": 1.0})
    points = resolve("percentage_points", {"BTC-USD": -0.05}, "tickers", {"TLT": 1.0})
    assert halved.effective == pytest.approx({"SPY": 0.5, "TLT": 0.4, "BTC-USD": 0.1})
    assert points.effective == pytest.approx({"SPY": 0.5, "TLT": 0.35, "BTC-USD": 0.15})
    assert halved.turnover == pytest.approx(0.1)
    assert halved.proposed["TLT"] == 0.3


def test_proportional_funding_leaves_changed_holdings_alone():
    result = resolve("percentage_points", {"BTC-USD": -0.08}, "proportional")
    assert result.effective == pytest.approx({"SPY": 0.55, "TLT": 0.33, "BTC-USD": 0.12})


def test_target_weights_may_add_a_new_asset():
    result = resolve("target_weights", {"SPY": 0.4, "TLT": 0.3, "BTC-USD": 0, "GLD": 0.3})
    assert result.current["GLD"] == 0 and result.effective["BTC-USD"] == 0


@pytest.mark.parametrize("args, message", [
    (("relative_change", {"BTC-USD": -0.5}), "choose a funding rule"),
    (("relative_change", {"BTC-USD": -50}), "as a fraction"),
    (("relative_change", {"GLD": 0.5}, "proportional"), "not held"),
    (("percentage_points", {"BTC-USD": -0.5}, "proportional"), "must not be negative"),
    (("target_weights", {"SPY": 0.6, "TLT": 0.3}), "changes.BTC-USD: state a target"),
    (("target_weights", {"SPY": 0.6, "TLT": 0.3, "BTC-USD": 0.2}), "sum to 1.1"),
    (("target_weights", {"SPY": 0.5, "TLT": 0.3, "BTC-USD": 0.2}, "proportional"), "must be none"),
    (("percentage_points", {"NOPE": 0.1}, "proportional"), "unknown ticker"),
    (("percentage_points", {"SPY": 0.1}, "tickers", {"SPY": 1.0}), "is also changed"),
    (("percentage_points", {"SPY": 0.1}, "tickers", {"TLT": 0.5}), "must sum to 1.0"),
    (("percentage_points", {"SPY": 0.4}, "tickers", {"TLT": 1.0}), "must not be negative"),
    (("percentage_points", {"SPY": float("nan")}, "proportional"), "as a fraction"),
])
def test_invalid_requests(args, message):
    with pytest.raises(AllocationError, match=message):
        resolve(*args)


@pytest.mark.parametrize("raw, message", [
    ({"name": "a", "changes": {"BTC-USD": -0.5}}, "state how to read the numbers"),
    ({"name": "a", "mode": "relative_change", "changes": {}}, "changes"),
    ({"name": "", "mode": "relative_change", "changes": {"SPY": 1}}, "name"),
    ({"name": "a", "mode": "relative_change", "changes": {"SPY": 1}, "funding": {"rule": "magic"}}, "funding.rule"),
    ([], "one JSON object"),
])
def test_unclear_files_are_rejected(raw, message):
    with pytest.raises(AllocationError, match=message):
        parse_request(raw)


@pytest.mark.parametrize("volatility, weight, bets, outcome", [
    (0.10, 0.3, 3, "within_policy"),
    (0.16, 0.3, 3, "improved_but_breaching"),
    (0.16, 0.5, 3, "breaching"),  # better volatility, new concentration breach
    (0.19, 0.3, 3, "breaching"),
    (0.10, 0.3, None, "not_verified"),
    (0.16, 0.3, None, "breaching"),
])
def test_outcomes(volatility, weight, bets, outcome):
    limits = {"max_volatility": 0.14, "max_single_name_weight": 0.4, "min_effective_bets": 2}

    def checks(v, w, b):
        return evaluate({"volatility": v, "single_name_weight": w, "effective_bets": b}, limits)

    assert compare_policy(checks(0.18, 0.3, 3), checks(volatility, weight, bets)) == outcome


@pytest.fixture
def conn(tmp_path):
    limits = {"max_volatility": 0.05, "max_single_name_weight": 0.6, "min_effective_bets": 1.0}
    with connect(build_database(str(tmp_path / "a.db"), [make_portfolio(limits=limits)])) as c:
        run_review(c, "p1", "2024-12-31", settings=FAST)
        yield c


@pytest.fixture
def run_id(conn):
    return fetch(conn, "SELECT calculation_run_id FROM latest_reviews")[0]["calculation_run_id"]


def test_zero_change_reproduces_the_baseline_exactly(conn, run_id):
    result = evaluate_allocation(conn, run_id, AllocationRequest("same", "target_weights", WEIGHTS))
    assert result.candidate.metrics == result.baseline.metrics
    assert result.candidate.contributions == result.baseline.contributions
    assert result.allocation.turnover == 0
    stored = fetch(conn, "SELECT * FROM monitored_history")[0]
    assert result.baseline.metrics.volatility == pytest.approx(stored["volatility"], rel=1e-12)
    assert all(row["change"] == 0 for row in fetch(conn, "SELECT change FROM allocation_comparison"))


def test_candidate_is_stored_once_and_holdings_do_not_change(conn, run_id):
    request = AllocationRequest("less bitcoin", "relative_change", {"BTC-USD": -0.5}, "tickers", {"TLT": 1.0})
    before = load_portfolio(conn, "p1", "2024-12-31")
    first, second = (evaluate_allocation(conn, run_id, request) for _ in range(2))
    assert (first.is_new, second.is_new) == (True, False)
    assert first.candidate == second.candidate
    assert load_portfolio(conn, "p1", "2024-12-31") == before
    assert {t: bool(fetch(conn, f"SELECT 1 FROM {t} WHERE scenario_id = ?", first.candidate.definition.scenario_id))
            for t in TABLES} == dict.fromkeys(TABLES, True)
    change = {r["metric"]: r["change"] for r in fetch(conn, "SELECT * FROM allocation_comparison")}
    assert change["volatility"] < 0
    assert set(change) == {"volatility", "var_95", "cvar_95", "max_drawdown", "risk_score", "effective_bets"}


def test_new_asset_uses_the_same_window(conn, run_id):
    request = AllocationRequest("gold", "percentage_points", {"GLD": 0.1}, "proportional")
    result = evaluate_allocation(conn, run_id, request)
    assert result.candidate.window_start == result.baseline.window_start
    assert result.baseline.metrics.volatility == pytest.approx(
        fetch(conn, "SELECT volatility v FROM monitored_history")[0]["v"], rel=1e-12)


def test_asset_without_full_history_is_refused(tmp_path):
    prices = synthetic_prices()
    prices.loc[:"2024-06-30", "GLD"] = float("nan")
    with connect(build_database(str(tmp_path / "g.db"), [make_portfolio()], prices)) as c:
        run = run_review(c, "p1", "2024-12-31", settings=FAST).run_id
        with pytest.raises(AllocationError, match="GLD"):
            evaluate_allocation(c, run, AllocationRequest("gold", "percentage_points", {"GLD": 0.1}, "proportional"))


def test_listed_asset_cannot_join_a_crypto_only_review(tmp_path):
    portfolio = make_portfolio(weights={"BTC-USD": 0.5, "ETH-USD": 0.5})
    with connect(build_database(str(tmp_path / "x.db"), [portfolio])) as c:
        run = run_review(c, "p1", "2024-12-31", settings=FAST).run_id
        with pytest.raises(AllocationError, match="every calendar day"):
            evaluate_allocation(c, run, AllocationRequest("add", "percentage_points", {"SPY": 0.1}, "proportional"))


def test_changed_prices_are_refused(conn, run_id):
    conn.execute("UPDATE raw_prices SET close = close * 2 WHERE ticker = 'SPY' AND date = '2024-12-30'")
    with pytest.raises(AllocationError, match="prices have changed"):
        evaluate_allocation(conn, run_id, AllocationRequest("same", "target_weights", WEIGHTS))


def test_command(tmp_path, capsys):
    path = build_database(str(tmp_path / "c.db"), [make_portfolio()])
    with connect(path) as c:
        run_review(c, "p1", "2024-12-31", settings=FAST)
    file = tmp_path / "request.json"
    file.write_text(json.dumps({"name": "gold", "mode": "percentage_points", "changes": {"GLD": 0.1},
                                "funding": {"rule": "proportional"}}))
    assert main([str(file), "--portfolio", "p1", "--db", path]) == 0
    assert "holdings are unchanged" in capsys.readouterr().out
    file.write_text('{"name": "x", "mode": "percentage_points", "changes": {"GLD": 0.1, "GLD": 0.2}}')
    assert main([str(file), "--portfolio", "p1", "--db", path]) == 1
    assert "repeated" in capsys.readouterr().out
