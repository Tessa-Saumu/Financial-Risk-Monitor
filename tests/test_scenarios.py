import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

import pipeline.scenarios as registry
from database.connection import connect
from models.monte_carlo.simulation import bootstrap_paths
from models.portfolio.scenarios import (EvaluationSettings, ScenarioDefinition, ScenarioInputs, ScenarioUnavailable,
                                        evaluate_scenario, path_dates)
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from pipeline.scenarios import Scenario
from tests.portfolio_helpers import WEIGHTS, build_database, fetch, make_portfolio, synthetic_prices

AS_OF = "2024-12-31"
FAST = ReviewSettings(history_days=40, asset_history_days=40, n_paths=200, horizon_days=10)
DEFINITION = ScenarioDefinition("baseline", "baseline", "1", "historical_bootstrap", 10, 200, 0.2)
SETTINGS = EvaluationSettings(AS_OF, 42, 252, 126, {"max_volatility": 0.14})
CHILD_TABLES = ("simulation_summaries", "scenario_weights", "scenario_policy_checks", "scenario_contributions",
                "scenario_bands", "scenario_paths")


@pytest.fixture(autouse=True)
def only_baseline(monkeypatch):
    """These tests cover the contract. Named scenarios have their own tests."""
    monkeypatch.setattr(registry, "SCENARIOS", registry.SCENARIOS[:1])


@pytest.fixture
def returns():
    return synthetic_prices(tuple(WEIGHTS)).dropna().pct_change().dropna().tail(252)


@pytest.fixture
def conn(tmp_path):
    with connect(build_database(str(tmp_path / "s.db"), [make_portfolio("p1")])) as connection:
        yield connection


def halved(ctx):
    return ScenarioInputs(ctx.panel.window * 0.5, ctx.weights)


def no_data(ctx):
    raise ScenarioUnavailable("no prices in the window")


def register(monkeypatch, *extra):
    monkeypatch.setattr(registry, "SCENARIOS", [*registry.SCENARIOS, *extra])


def test_same_inputs_give_identical_results(returns):
    inputs = ScenarioInputs(returns, WEIGHTS)
    first, second = (evaluate_scenario(DEFINITION, inputs, SETTINGS).as_rows() for _ in range(2))
    assert first == second


def test_scenario_id_follows_content():
    assert DEFINITION.scenario_id == replace(DEFINITION).scenario_id
    changes = ({"version": "2"}, {"n_paths": 201}, {"horizon_days": 11}, {"parameters": {"mode": "x"}})
    assert len({DEFINITION.scenario_id, *(replace(DEFINITION, **c).scenario_id for c in changes)}) == 5


def test_path_identity_shape_and_dates(returns):
    result = evaluate_scenario(DEFINITION, ScenarioInputs(returns, WEIGHTS), SETTINGS)
    paths = pd.DataFrame(result.paths)
    assert len(paths) == 20 * 11 and not paths.duplicated(["path_id", "step"]).any()
    assert len(result.bands) == 5 * 11
    assert set(paths.loc[paths["step"] == 0, "value"]) == {1.0}
    bands = pd.DataFrame(result.bands).pivot(index="step", columns="percentile", values="value")
    assert (bands.diff(axis=1).iloc[:, 1:] >= 0).all().all()


def test_dates_come_from_the_origin():
    assert path_dates("2024-12-27", 2, 252) == ["2024-12-27", "2024-12-30", "2024-12-31"]
    assert path_dates("2024-12-27", 2, 365) == ["2024-12-27", "2024-12-28", "2024-12-29"]


def test_moving_the_origin_changes_only_dates(returns):
    inputs = ScenarioInputs(returns, WEIGHTS)
    a = evaluate_scenario(DEFINITION, inputs, SETTINGS)
    b = evaluate_scenario(DEFINITION, inputs, replace(SETTINGS, origin="2024-06-03"))
    assert (a.metrics, a.statistics) == (b.metrics, b.statistics)
    assert [p["value"] for p in a.paths] == [p["value"] for p in b.paths]
    assert a.paths[1]["date"] != b.paths[1]["date"]


@pytest.mark.parametrize("weights, message", [
    ({"SPY": 0.5, "TLT": 0.3}, "sum to 1.0"),
    ({"SPY": 0.7, "TLT": 0.3}, "do not match panel"),
    ({**WEIGHTS, "GLD": 0.0}, "unknown ticker"),
    ({"SPY": 1.2, "TLT": -0.4, "BTC-USD": 0.2}, "negative")])
def test_invalid_weights_are_refused_not_repaired(returns, weights, message):
    with pytest.raises(ValueError, match=message):
        evaluate_scenario(DEFINITION, ScenarioInputs(returns, weights), SETTINGS)


@pytest.mark.parametrize("value, message", [(np.nan, "missing or infinite"), (-1.0, "100% or more")])
def test_invalid_returns_are_refused(returns, value, message):
    returns.iloc[3, 0] = value
    with pytest.raises(ScenarioUnavailable, match=message):
        evaluate_scenario(DEFINITION, ScenarioInputs(returns, WEIGHTS), SETTINGS)


def test_short_history_is_unavailable(returns):
    with pytest.raises(ScenarioUnavailable, match="only 50 returns"):
        evaluate_scenario(DEFINITION, ScenarioInputs(returns.tail(50), WEIGHTS), SETTINGS)


@pytest.mark.parametrize("change", [
    {"n_paths": 0}, {"n_paths": 100_001}, {"n_paths": 10.5}, {"horizon_days": 253}, {"loss_threshold": 1.5},
    {"name": " "}, {"parameters": {"k": 1.0}}, {"parameters": {"k": 9.0}, "bounds": {"k": (0, 5)}},
    {"parameters": {"k": float("nan")}, "bounds": {"k": (0, 5)}}])
def test_invalid_definitions_are_refused(change):
    with pytest.raises(ValueError):
        replace(DEFINITION, **change)


def test_zero_volatility(returns):
    result = evaluate_scenario(DEFINITION, ScenarioInputs(returns * 0, WEIGHTS), SETTINGS)
    assert (result.metrics.volatility, result.metrics.risk_score) == (0, 0)
    assert {c.status for c in result.contributions} == {"undefined"}
    assert {p["value"] for p in result.paths} == {1.0}


def test_common_draws_use_the_same_days(returns):
    series = returns["SPY"]
    base, scaled = (bootstrap_paths(s, 50, 1, 42) - 1 for s in (series, series * 0.5))
    assert scaled == pytest.approx(base * 0.5)


def test_stored_baseline_equals_the_review(conn):
    run = run_review(conn, "p1", AS_OF, settings=FAST).run_id
    risk = fetch(conn, "SELECT * FROM portfolio_risk WHERE date = ?", AS_OF)[0]
    row = fetch(conn, "SELECT * FROM scenarios WHERE scenario_name = 'baseline'")[0]
    names = {"portfolio_volatility": "volatility", "portfolio_var": "var_95", "portfolio_cvar": "cvar_95",
             "portfolio_drawdown": "max_drawdown", "risk_score": "risk_score"}
    assert [row[k] for k in names] == pytest.approx([risk[v] for v in names.values()], abs=1e-12)
    for table, scenario_table in (("policy_checks", "scenario_policy_checks"),
                                  ("risk_contributions", "scenario_contributions")):
        stored = fetch(conn, f"SELECT * FROM {scenario_table}")
        assert [{k: v for k, v in r.items() if k != "scenario_id"} for r in stored] == fetch(
            conn, f"SELECT * FROM {table}")
    window = fetch(conn, "SELECT window_start, window_end FROM calculation_runs WHERE calculation_run_id = ?", run)[0]
    assert (row["window_start"], row["window_end"]) == (window["window_start"], window["window_end"])


def test_scenarios_coexist_and_one_unavailable_does_not_stop_the_others(conn, monkeypatch):
    before = run_review(conn, "p1", AS_OF, settings=FAST).run_id
    register(monkeypatch, Scenario("no data", "test", "1", "none", no_data),
             Scenario("half", "test", "1", "scaled_returns", halved, {"factor": 0.5}, {"factor": (0, 5)}))
    result = run_review(conn, "p1", AS_OF, settings=FAST)
    assert result.status == "complete" and result.run_id != before
    rows = {r["scenario_name"]: r for r in fetch(
        conn, "SELECT * FROM scenarios WHERE calculation_run_id = ?", result.run_id)}
    assert {n: r["status"] for n, r in rows.items()} == {
        "baseline": "ok", "no data": "unavailable", "half": "ok"}
    assert rows["no data"]["reason"] == "no prices in the window" and rows["no data"]["risk_score"] is None
    assert rows["half"]["portfolio_volatility"] == pytest.approx(rows["baseline"]["portfolio_volatility"] / 2)
    assert rows["half"]["risk_score"] < rows["baseline"]["risk_score"]
    assert json.loads(rows["half"]["parameters"]) == {"factor": 0.5}
    for table in CHILD_TABLES:
        ids = fetch(conn, f"SELECT DISTINCT scenario_id FROM {table} WHERE calculation_run_id = ?", result.run_id)
        assert {r["scenario_id"] for r in ids} == {rows["baseline"]["scenario_id"], rows["half"]["scenario_id"]}
    assert len(fetch(conn, "SELECT * FROM scenarios WHERE calculation_run_id = ?", before)) == 1


def test_stored_results_are_the_same_in_another_database(conn, tmp_path):
    with connect(build_database(str(tmp_path / "o.db"), [make_portfolio("p1")])) as other:
        for c in (conn, other):
            run_review(c, "p1", AS_OF, settings=FAST)
        for table in ("scenarios", *CHILD_TABLES):
            assert fetch(conn, f"SELECT * FROM {table}") == fetch(other, f"SELECT * FROM {table}")


def test_duplicate_definitions_are_refused(conn, monkeypatch):
    register(monkeypatch, registry.SCENARIOS[0])
    with pytest.raises(ValueError, match="same definition"):
        run_review(conn, "p1", AS_OF, settings=FAST)
