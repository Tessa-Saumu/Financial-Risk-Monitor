import json

import pytest

from database.connection import connect
from database.queries import save_portfolio
from models.portfolio.changes import compare, is_meaningful_rise, risk_changes
from models.portfolio.events import Signal, update_events
from models.portfolio.policy import evaluate, overall_status, policy_values
from models.portfolio.risk import RiskMetrics
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio

FAST = ReviewSettings(history_days=60, asset_history_days=60, n_paths=100, horizon_days=5)


def metrics(volatility: float) -> RiskMetrics:
    return RiskMetrics(volatility, -0.01, -0.02, -0.01, -0.05, volatility, 252, "ok")


def check(name, limit, **values):
    return evaluate(values, {name: limit})[0]


@pytest.mark.parametrize("name, metric, limit, value, distance, status, severity", [
    ("max_volatility", "volatility", 0.14, 0.174, -0.034, "breach", "high"),
    ("max_volatility", "volatility", 0.14, 0.15, -0.01, "breach", "medium"),
    ("max_volatility", "volatility", 0.14, 0.14, 0.0, "within", "near_limit"),
    ("max_volatility", "volatility", 0.14, 0.05, 0.09, "within", "none"),
    ("max_drawdown", "drawdown_loss", 0.20, 0.25, -0.05, "breach", "high"),
    ("max_cvar", "cvar_loss", 0.02, 0.021, -0.001, "breach", "medium"),
    ("max_single_name_weight", "single_name_weight", 0.4, 0.4, 0.0, "within", "near_limit"),
    ("min_effective_bets", "effective_bets", 2.0, 1.5, -0.5, "breach", "high"),
    ("min_effective_bets", "effective_bets", 2.0, 2.0, 0.0, "within", "near_limit"),
    ("min_effective_bets", "effective_bets", 2.0, 3.0, 1.0, "within", "none"),
])
def test_limit_directions_and_boundaries(name, metric, limit, value, distance, status, severity):
    result = check(name, limit, **{metric: value})
    assert (result.status, result.severity) == (status, severity)
    assert result.distance_to_limit == pytest.approx(distance)


def test_unknown_metric_never_passes():
    empty = RiskMetrics(None, None, None, None, None, None, 5, "insufficient_data")
    checks = evaluate(policy_values(empty, {"SPY": 1.0}),
                      {"max_volatility": 0.1, "max_drawdown": 0.1, "max_cvar": 0.1, "min_effective_bets": 2})
    assert {c.status for c in checks} == {"unknown"}
    assert overall_status(checks) == "unknown"


def test_losses_are_positive_magnitudes():
    values = policy_values(metrics(0.1), {"SPY": 0.7, "TLT": 0.3})
    assert (values["cvar_loss"], values["drawdown_loss"], values["single_name_weight"]) == (0.02, 0.05, 0.7)


def test_specification_example_changes():
    history = {"2024-06-28": metrics(0.127), "2024-07-22": metrics(0.153), "2024-07-29": metrics(0.174)}
    row = risk_changes("portfolio", history, "2024-07-29")[0]
    assert (row["metric"], row["unit"]) == ("volatility", "percentage points")
    assert (row["change_7d"], row["change_30d"]) == pytest.approx((0.021, 0.047))
    assert (row["comparison_date_7d"], row["comparison_date_30d"]) == ("2024-07-22", "2024-06-28")


def test_weekend_target_uses_the_friday_before():
    history = {"2024-07-19": 1.0, "2024-07-22": 9.0, "2024-07-28": 2.0}
    assert compare(history, "2024-07-28", 7).comparison_date == "2024-07-19"


@pytest.mark.parametrize("history", [{"2024-07-29": 1.0}, {"2024-07-10": 1.0, "2024-07-29": 1.0}])
def test_missing_or_old_history_is_unavailable(history):
    assert compare(history, "2024-07-29", 7) == compare({}, "2024-07-29", 7)


def test_meaningful_rise_is_unknown_without_history():
    row = {"metric": "volatility", "change_7d": None, "change_30d": None}
    assert is_meaningful_rise(row) is None
    assert is_meaningful_rise({**row, "change_30d": 0.03}) is True
    assert is_meaningful_rise({**row, "change_7d": -0.05}) is False


def test_event_lifecycle_keeps_identity_and_onset():
    events, seen = [], []
    for day, triggered in [("d1", True), ("d2", True), ("d3", None), ("d4", True), ("d5", False), ("d6", False),
                           ("d7", None), ("d8", True), ("d9", True)]:
        signal = Signal("policy_breach", "portfolio", "volatility", triggered, "high", "v")
        events = update_events("p", day, [signal], events, has_previous_review=True)
        seen.append((events[0]["breach_status"], events[0]["status_since"], events[0]["event_id"],
                     events[0]["first_breached_date"]))
    assert [s[0] for s in seen] == ["active", "active", "unknown", "active", "resolved", "resolved", "resolved",
                                    "reopened", "active"]
    assert (seen[1][1], seen[5][1]) == ("d1", "d5")
    assert len({s[2] for s in seen}) == 1
    assert {s[3] for s in seen} == {"d1"}


def test_no_event_without_a_trigger_and_unknown_onset_on_first_review():
    signal = Signal("policy_breach", "portfolio", "volatility", False)
    assert update_events("p", "d1", [signal], [], True) == []
    breach = Signal("policy_breach", "portfolio", "volatility", True)
    assert update_events("p", "d1", [breach], [], False)[0]["onset_known"] == 0


@pytest.fixture
def conn(tmp_path):
    with connect(build_database(str(tmp_path / "e.db"), [make_portfolio(limits={"max_volatility": 0.01})])) as c:
        yield c


def breaches(conn, run_id):
    return fetch(conn, "SELECT * FROM risk_events WHERE calculation_run_id = ? AND event_type = 'policy_breach'",
                 run_id)


def test_breach_continues_then_resolves_after_a_policy_edit(conn):
    first = run_review(conn, "p1", "2024-10-31", settings=FAST)
    second = run_review(conn, "p1", "2024-11-29", settings=FAST)
    save_portfolio(conn, make_portfolio(limits={"max_volatility": 0.9}, effective="2024-12-01"))
    third = run_review(conn, "p1", "2024-12-31", settings=FAST)
    history = [breaches(conn, r.run_id)[0] for r in (first, second, third)]
    assert [e["breach_status"] for e in history] == ["active", "active", "resolved"]
    assert {e["event_id"] for e in history} == {history[0]["event_id"]}
    assert {e["first_breached_date"] for e in history} == {"2024-10-31"}
    diagnostics = json.loads(fetch(conn, "SELECT diagnostics FROM latest_reviews")[0]["diagnostics"])
    assert (diagnostics["revisions"]["policy_changed"], diagnostics["revisions"]["holdings_changed"]) == (True, False)


def test_holdings_edit_is_reported_separately_from_market_change(conn):
    run_review(conn, "p1", "2024-11-29", settings=FAST)
    save_portfolio(conn, make_portfolio(weights={"SPY": 0.1, "TLT": 0.9}, as_of="2024-12-02",
                                        limits={"max_volatility": 0.01}))
    run_review(conn, "p1", "2024-12-31", settings=FAST)
    revisions = json.loads(fetch(conn, "SELECT diagnostics FROM latest_reviews")[0]["diagnostics"])["revisions"]
    assert revisions["holdings_changed"] is True
    assert revisions["holdings_effect_on_volatility"] < 0


def test_changes_are_stored_for_portfolio_and_assets(conn):
    run = run_review(conn, "p1", "2024-12-31", settings=FAST)
    rows = fetch(conn, "SELECT * FROM risk_changes WHERE calculation_run_id = ? AND metric = 'volatility'", run.run_id)
    assert {r["subject"] for r in rows} == {"portfolio", "SPY", "TLT", "BTC-USD"}
    assert all(r["comparison_date_7d"] == "2024-12-24" and r["comparison_date_30d"] == "2024-11-29" for r in rows)


def test_identical_rerun_keeps_events(conn):
    for _ in range(2):
        run = run_review(conn, "p1", "2024-12-31", settings=FAST)
    assert len(breaches(conn, run.run_id)) == 1
