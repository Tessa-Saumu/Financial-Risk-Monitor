import json

import numpy as np
import pytest

from database.connection import connect
from database.queries import latest_run, refresh_status, save_portfolio
from models.monte_carlo.simulation import path_statistics, simulate
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from pipeline.stages import STAGES, Stage
from scripts.run_portfolio_review import main
from tests.portfolio_helpers import build_database, fetch, make_portfolio, synthetic_prices

FAST = ReviewSettings(history_days=40, asset_history_days=40, n_paths=200, horizon_days=10)
AS_OF = "2024-12-31"


@pytest.fixture
def conn(tmp_path):
    path = build_database(str(tmp_path / "r.db"), [make_portfolio("p1"), make_portfolio("p2", {"SPY": 1.0})])
    with connect(path) as connection:
        yield connection


def review(conn, pid="p1", as_of=AS_OF, **kwargs):
    return run_review(conn, pid, as_of, settings=kwargs.pop("settings", FAST), **kwargs)


def snapshot(conn, run_id):
    tables = ("portfolio_risk", "asset_risk", "simulation_summaries")
    return {t: fetch(conn, f"SELECT * FROM {t} WHERE calculation_run_id = ?", run_id) for t in tables}


def test_fresh_review_stores_all_metrics(conn):
    result = review(conn)
    assert result.status == "complete"
    current = snapshot(conn, result.run_id)["portfolio_risk"][-1]
    assert (current["date"], current["basis"], current["status"]) == (AS_OF, "snapshot", "ok")
    assert all(current[m] is not None for m in ("volatility", "var_95", "cvar_95", "max_drawdown", "risk_score"))
    run = fetch(conn, "SELECT * FROM latest_reviews")[0]
    diagnostics = json.loads(run["diagnostics"])
    assert run["source_fingerprint"] and diagnostics["exposure"] == "effective_holdings"
    assert [s["status"] for s in diagnostics["stages"]] == ["ok"] * len(STAGES)


def test_identical_rerun_is_unchanged(conn):
    first, second = review(conn), review(conn)
    assert (second.status, second.run_id) == ("unchanged", first.run_id)
    assert len(fetch(conn, "SELECT * FROM calculation_runs")) == 1


def test_same_inputs_give_the_same_numbers_in_another_database(conn, tmp_path):
    first = review(conn)
    with connect(build_database(str(tmp_path / "b.db"), [make_portfolio("p1")])) as other:
        second = review(other)
        assert second.run_id == first.run_id
        assert snapshot(other, second.run_id) == snapshot(conn, first.run_id)


@pytest.mark.parametrize("change", [
    {"seed": 7}, {"settings": ReviewSettings(history_days=40, asset_history_days=40, n_paths=201, horizon_days=10)}])
def test_changed_parameters_make_a_new_run(conn, change):
    assert review(conn).run_id != review(conn, **change).run_id


def test_changed_policy_or_holdings_make_a_new_run_and_keep_the_old_one(conn):
    runs = [review(conn).run_id]
    save_portfolio(conn, make_portfolio("p1", limits={"max_volatility": 0.2}, effective="2024-07-01"))
    runs.append(review(conn).run_id)
    save_portfolio(conn, make_portfolio("p1", {"SPY": 0.2, "TLT": 0.8}, as_of="2024-07-01"))
    runs.append(review(conn).run_id)
    assert len(set(runs)) == len(fetch(conn, "SELECT * FROM calculation_runs WHERE status = 'complete'")) == 3


def test_portfolios_do_not_mix(conn):
    ids = {review(conn, pid).run_id for pid in ("p1", "p2")}
    latest = fetch(conn, "SELECT portfolio_id, calculation_run_id FROM latest_reviews")
    assert {r["calculation_run_id"] for r in latest} == ids
    tickers = fetch(conn, "SELECT DISTINCT ticker FROM asset_risk JOIN latest_reviews USING (calculation_run_id) "
                          "WHERE portfolio_id = 'p2'")
    assert tickers == [{"ticker": "SPY"}]


def test_review_before_first_holdings_is_hypothetical(conn):
    result = review(conn, as_of="2024-03-01")
    assert result.status == "complete"
    assert fetch(conn, "SELECT * FROM monitored_history") == []
    diagnostics = json.loads(fetch(conn, "SELECT diagnostics FROM calculation_runs")[0]["diagnostics"])
    assert diagnostics["exposure"] == "hypothetical_backfill"


def test_history_does_not_use_later_prices(conn):
    late = snapshot(conn, review(conn).run_id)["portfolio_risk"]
    early = snapshot(conn, review(conn, as_of="2024-12-20").run_id)["portfolio_risk"][-1]
    match = next(row for row in late if row["date"] == "2024-12-20")
    metrics = ("volatility", "var_95", "cvar_95", "max_drawdown", "risk_score")
    assert [early[m] for m in metrics] == pytest.approx([match[m] for m in metrics])


def test_missing_prices_fail_without_replacing_the_last_review(tmp_path):
    prices = synthetic_prices()
    prices.loc["2024-12-01":, "TLT"] = np.nan
    with connect(build_database(str(tmp_path / "m.db"), [make_portfolio("p1")], prices)) as conn:
        good = review(conn, as_of="2024-11-29")
        bad = review(conn)
        assert (good.status, bad.status) == ("complete", "failed")
        assert "TLT" in bad.message
        assert fetch(conn, "SELECT calculation_run_id FROM latest_reviews") == [{"calculation_run_id": good.run_id}]


def _broken(ctx):
    raise ValueError("stage broke")


def test_required_stage_failure_publishes_nothing(conn):
    result = review(conn, stages=[*STAGES, Stage("broken", _broken)])
    assert result.status == "failed"
    assert fetch(conn, "SELECT * FROM portfolio_risk") == []
    log = json.loads(fetch(conn, "SELECT diagnostics FROM calculation_runs")[0]["diagnostics"])["stages"]
    assert log[-1] == {"stage": "broken", "status": "failed", "rows": 0, "reason": "stage broke"}


def test_optional_stage_failure_is_recorded_as_unavailable(conn):
    result = review(conn, stages=[*STAGES, Stage("extra", _broken, required=False)])
    assert result.status == "complete"
    log = json.loads(fetch(conn, "SELECT diagnostics FROM calculation_runs")[0]["diagnostics"])["stages"]
    assert (log[-1]["status"], log[-1]["reason"]) == ("unavailable", "stage broke")


def test_inactive_portfolio_is_refused(conn):
    save_portfolio(conn, make_portfolio("p3", active=False))
    with pytest.raises(ValueError, match="inactive"):
        review(conn, "p3")


def test_terminal_loss_and_path_drawdown_are_different():
    growth = np.array([[0.7, 1.1], [0.9, 0.7], [1.0, 1.0], [1.1, 1.2]])
    stats = path_statistics(growth, 0.20)
    assert stats["terminal_loss_probability"] == 0.25  # only the second path ends below 0.8
    assert stats["path_drawdown_probability"] == 0.5  # the first path recovers, but fell 30%


def test_explicit_origin_makes_simulation_dates_reproducible():
    returns = synthetic_prices(["SPY"]).dropna().pct_change().dropna()
    runs = [simulate(returns, {"SPY": 1.0}, 3, 4, random_seed=1, start_date="2024-01-05") for _ in range(2)]
    assert runs[0].equals(runs[1])
    assert runs[0]["date"].iloc[0].isoformat() == "2024-01-05T00:00:00"


def test_command_runs_all_active_portfolios(tmp_path, capsys):
    path = build_database(str(tmp_path / "c.db"), [make_portfolio("p1"), make_portfolio("p2", {"SPY": 1.0})])
    assert main(["--db", path]) == 0
    assert capsys.readouterr().out.count("complete") == 2
    assert main(["--db", path, "--portfolio", "ghost"]) == 1


def test_unchanged_rerun_becomes_the_latest_again(conn):
    first, other = review(conn), review(conn, seed=7)
    assert latest_run(conn, "p1") == other.run_id
    again = review(conn)
    assert (again.status, again.run_id, latest_run(conn, "p1")) == ("unchanged", first.run_id, first.run_id)


def test_unchanged_rerun_clears_a_failure_that_was_fixed(conn):
    review(conn)
    where = "FROM raw_prices WHERE ticker = 'SPY' AND date > '2024-12-01'"
    rows = conn.execute(f"SELECT date, ticker, close {where}").fetchall()
    conn.execute(f"DELETE {where}")
    assert review(conn).status == "failed" and refresh_status(conn)[0]["failure"]
    conn.executemany("INSERT INTO raw_prices (date, ticker, close) VALUES (?, ?, ?)", rows)
    assert review(conn).status == "unchanged" and refresh_status(conn)[0]["failure"] is None


def test_failed_review_of_an_old_date_does_not_hide_the_current_status(conn):
    review(conn)
    assert review(conn, as_of="2023-02-01").status == "failed"
    assert refresh_status(conn)[0]["failure"] is None


@pytest.mark.parametrize("broken, reviews, message", [
    ("ingest_macro", 1, "Macro data not fully updated"), ("ingest_prices", 0, "Price download failed")])
def test_ingestion_failure_is_reported(tmp_path, monkeypatch, capsys, broken, reviews, message):
    path = build_database(str(tmp_path / "i.db"), [make_portfolio("p1")])

    def fail(*args, **kwargs):
        raise RuntimeError("no download")

    monkeypatch.setattr("scripts.ingest_prices.ingest_prices", lambda *args, **kwargs: None)
    monkeypatch.setattr("scripts.ingest_macro.ingest_macro", lambda *args, **kwargs: None)
    monkeypatch.setattr(f"scripts.{broken}.{broken}", fail)
    assert main(["--db", path, "--ingest", "--as-of", AS_OF]) == 1
    assert message in capsys.readouterr().out
    with connect(path) as connection:
        assert len(fetch(connection, "SELECT * FROM latest_reviews")) == reviews
