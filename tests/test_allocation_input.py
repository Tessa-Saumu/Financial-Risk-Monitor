"""The Power BI allocation input: adapter behaviour and the generated Power Query."""
import base64
import json
import re
import sqlite3
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import pytest

from dashboard import adapter
from dashboard.allocation_input import EXAMPLE, PARAMETERS, SCRIPT, input_m, parameter_m
from dashboard.build_report import render
from database.connection import connect
from pipeline.allocation import evaluate_allocation
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.evaluate_allocation import load_request, main
from tests.portfolio_helpers import build_database, fetch, make_portfolio

FAST = ReviewSettings(history_days=5, asset_history_days=5, n_paths=100, horizon_days=5)
HALVE = [("BTC-USD", -0.5, None), ("TLT", None, 1.0)]
TARGETS = [("SPY", "0.6", None), ("TLT", "0.4", None), ("BTC-USD", "0", None)]
ROOT = Path(__file__).parents[1]


@pytest.fixture
def db(tmp_path):
    path = build_database(str(tmp_path / "a.db"), [make_portfolio(limits={"max_volatility": 0.05})])
    with connect(path) as conn:
        run_review(conn, "p1", "2024-12-31", settings=FAST)
    return path


def inputs(rows):
    return pd.DataFrame(rows, columns=["ticker", "value", "funding_share"])


def settings(db, **changes):
    values = {"project_path": str(ROOT), "portfolio_id": "p1", "run_id": None, "scenario_name": "test",
              "mode": "relative_change", "funding_rule": "tickers", "database_path": db, **changes}
    return pd.DataFrame({"name": list(values), "value": list(values.values())})


def targets(db, **changes):
    return settings(db, **{"mode": "target_weights", "funding_rule": "none", **changes})


def stored(db):
    with connect(db) as conn:
        return fetch(conn, "SELECT * FROM allocations")


def section(result, name):
    return result[result["section"] == name].set_index("item")


def test_result_equals_the_service_and_is_one_evaluation(db):
    result = adapter.run(inputs(HALVE), settings(db))
    with connect(db) as conn:
        run_id = fetch(conn, "SELECT calculation_run_id r FROM latest_reviews")[0]["r"]
        request = adapter.build_request(adapter.read_settings(settings(db)), adapter.read_rows(inputs(HALVE)))
        direct = evaluate_allocation(conn, run_id, request)
    assert not direct.is_new
    for column, scenario in (("before_value", direct.baseline), ("after_value", direct.candidate)):
        values = section(result, "metric")[column]
        for name in ("volatility", "var_95", "cvar_95", "max_drawdown", "risk_score"):
            assert values[name] == getattr(scenario.metrics, name)
        assert values["effective_bets"] == scenario.diversification.effective_bets
        assert section(result, "check")[column].to_dict() == {c.limit_name: c.current_value for c in scenario.checks}
    assert section(result, "weight")["after_value"].to_dict() == direct.allocation.effective
    for column in ("scenario_id", "input_hash", "evaluated_at", "refreshed_at", "calculation_run_id"):
        assert result[column].nunique(dropna=False) == 1
    assert set(result["scenario_id"]) == {direct.candidate.definition.scenario_id}
    assert set(result["evaluation_status"]) == {"evaluated"}


def test_the_command_finds_the_adapter_result_already_stored(db, tmp_path, capsys):
    result = adapter.run(inputs(TARGETS), targets(db))
    file = tmp_path / "request.json"
    file.write_text(json.dumps({"name": "test", "mode": "target_weights",
                                "changes": {"BTC-USD": 0, "SPY": 0.6, "TLT": 0.4}}))
    assert main([str(file), "--portfolio", "p1", "--db", db]) == 0
    out = capsys.readouterr().out
    assert f"{result['scenario_id'][0]} on review" in out and "already stored" in out
    assert load_request(file).changes["BTC-USD"] == 0


def test_repeated_calls_store_one_scenario(db):
    first, second = (adapter.run(inputs(rows), settings(db)) for rows in (HALVE, HALVE[::-1]))
    assert len(stored(db)) == 1
    pd.testing.assert_frame_equal(first.drop(columns="refreshed_at"), second.drop(columns="refreshed_at"))


def test_concurrent_calls_store_one_scenario(db):
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: adapter.run(inputs(HALVE), settings(db)), range(4)))
    assert {r["evaluation_status"][0] for r in results} == {"evaluated"}
    assert len({(r["scenario_id"][0], r["evaluated_at"][0]) for r in results}) == 1
    assert len(stored(db)) == 1


@pytest.mark.parametrize("rows, changes, message", [
    ([("SPY", 0.6, None), ("TLT", 0.3, None), ("BTC-USD", 0.2, None)], {}, "sum to 1.1"),
    ([("SPY", "abc", None)], {}, "changes.SPY"),
    ([("SPY", 0.5, None), ("SPY", 0.5, None)], {}, "listed twice"),
    ([(None, 0.5, None)], {}, "no ticker"),
    ([("SPY", None, None)], {}, "needs a value"),
    ([("SPY", 1.0, 0.5)], {}, "only when the funding rule is tickers"),
    ([], {}, "changes: must be"),
    (TARGETS, {"mode": None}, "mode: state how"),
    (TARGETS, {"scenario_name": float("nan")}, "name: must be"),
    (TARGETS, {"portfolio_id": "nobody"}, "no complete review"),
    (TARGETS, {"run_id": "r1"}, "not both"),
    (TARGETS, {"portfolio_id": None, "run_id": "r1"}, "No complete review has run ID 'r1'"),
])
def test_invalid_input_gives_an_error_row_and_stores_nothing(db, rows, changes, message):
    result = adapter.run(inputs(rows), targets(db, **changes))
    status = result[result["section"] == "status"]
    assert len(status) == 1 and status["message"][0].startswith("NOT EVALUATED") and message in status["message"][0]
    assert pd.isna(status["scenario_id"][0]) and pd.isna(status["evaluated_at"][0])
    assert set(result["section"]) <= {"status", "input"}
    assert not stored(db)


def test_earlier_results_stay_visible_and_labelled_after_a_failure(db):
    good = adapter.run(inputs(TARGETS), targets(db))
    bad = adapter.run(inputs(TARGETS[:2]), targets(db))
    old = bad[bad["section"] == "stored"]
    assert bad["evaluation_status"][0] == "error"
    assert old["scenario_id"].tolist() == [good["scenario_id"][0]]
    assert old["evaluated_at"].tolist() == [good["evaluated_at"][0]]
    assert "not the current input" in old["message"].iloc[0] and old["input_hash"].isna().all()


def test_locked_database_is_retried_then_reported(db, monkeypatch):
    monkeypatch.setattr(adapter, "LOCK_TIMEOUT_SECONDS", 0.05)
    other = sqlite3.connect(db, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    assert "is locked" in adapter.run(inputs(HALVE), settings(db))["message"][0]
    monkeypatch.setattr(adapter.time, "sleep", lambda _: other.in_transaction and other.execute("ROLLBACK"))
    assert adapter.run(inputs(HALVE), settings(db))["evaluation_status"][0] == "evaluated"
    other.close()


def test_wrong_database_path_creates_no_file(tmp_path):
    missing = tmp_path / "missing.db"
    assert "no file at" in adapter.run(inputs(HALVE), settings(str(missing)))["message"][0]
    assert not missing.exists()
    sqlite3.connect(missing).close()
    assert "migrate_db" in adapter.run(inputs(HALVE), settings(str(missing)))["message"][0]


def generated(name):
    return next(t for p, t in render().items() if p.endswith(name))


def embedded_script():
    literal = re.search(r'Python\.Execute\("((?:[^"]|"")*)"', generated("allocation_result.tmdl")).group(1)
    return literal.replace("#(lf)", "\n").replace('""', '"')


def test_generated_script_is_constant_and_holds_no_input():
    script = embedded_script()
    assert script == SCRIPT
    typed = [value for _, value, _, _ in PARAMETERS.values() if value] + [cell for row in EXAMPLE for cell in row if cell]
    assert not [value for value in typed if value in script]
    assert "&" not in script and "FinancialRiskMonitor" not in script


def test_a_python_failure_gives_a_status_row_and_does_not_block_the_refresh():
    query = generated("tables/allocation_result.tmdl")
    assert "Attempt = try Table.Buffer(" in query
    assert "if Attempt[HasError] then Failed else Attempt[Value]" in query
    assert '"NOT EVALUATED: Python did not run. "' in query


def test_editable_table_and_parameters_have_the_desktop_form():
    packed = re.search(r'FromText\("([^"]+)"', generated("expressions.tmdl")).group(1)
    assert json.loads(zlib.decompress(base64.b64decode(packed), -15)) == EXAMPLE
    assert "Binary.Decompress" in input_m()[1]
    assert 'List={"none", "proportional", "tickers"}' in parameter_m("AllocationFundingRule")
    assert '"allocation_input"' in generated("model.tmdl")


def test_embedded_script_runs_in_a_separate_python(db, tmp_path):
    """Pass the frames through CSV and globals, with odd text that would break spliced code."""
    name = """it's "quoted" #(lf) \\ ; import os"""
    inputs(TARGETS).to_csv(tmp_path / "i.csv", index=False)
    targets(db, scenario_name=name).to_csv(tmp_path / "s.csv", index=False)
    (tmp_path / "wrapper.py").write_text(
        "import pandas\nallocation_input = pandas.read_csv('i.csv')\nallocation_settings = pandas.read_csv('s.csv')\n"
        + embedded_script() + "allocation_result.to_csv('o.csv', index=False)\n", encoding="utf-8")
    done = subprocess.run([sys.executable, "wrapper.py"], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    result = pd.read_csv(tmp_path / "o.csv")
    assert result["evaluation_status"][0] == "evaluated" and result["item"][0] == name
    assert result["scenario_id"][0] == stored(db)[0]["scenario_id"]


def test_the_same_request_on_another_review_stays_in_the_stored_list(db):
    with connect(db) as conn:
        older = run_review(conn, "p1", "2024-12-30", settings=FAST).run_id
    adapter.run(inputs(HALVE), settings(db, portfolio_id=None, run_id=older))
    result = section(adapter.run(inputs(HALVE), settings(db)), "stored")
    assert result["calculation_run_id"].tolist() == [older]
