"""End-to-end offline journey: define, monitor, detect, explain, test, verify. Synthetic data only."""
import json
import sqlite3
from datetime import date

import numpy as np
import pytest

from database.connection import connect
from database.queries import refresh_status, save_portfolio
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.review_status import next_step
from scripts.run_portfolio_review import main
from tests.portfolio_helpers import build_database, fetch, make_portfolio, synthetic_prices

FAST = ReviewSettings(history_days=60, asset_history_days=60, n_paths=100, horizon_days=5)
TIGHT = {"max_volatility": 0.13, "max_single_name_weight": 0.6, "min_effective_bets": 1.2}
RISKY = {"SPY": 0.3, "TLT": 0.4, "BTC-USD": 0.3}


@pytest.fixture
def path(tmp_path) -> str:
    return build_database(str(tmp_path / "j.db"), [
        make_portfolio("risky", RISKY, limits=TIGHT),
        make_portfolio("calm", {"TLT": 0.6, "SPY": 0.4}, limits={"max_volatility": 0.9})])


def test_full_journey_through_the_command(path, tmp_path, capsys):
    request = tmp_path / "less.json"
    request.write_text(json.dumps({"name": "No bitcoin", "mode": "relative_change", "changes": {"BTC-USD": -1},
                                   "funding": {"rule": "tickers", "shares": {"TLT": 1.0}}}))
    unfunded = tmp_path / "unfunded.json"
    unfunded.write_text(json.dumps({"name": "Unfunded", "mode": "relative_change", "changes": {"SPY": -0.5}}))
    code = main(["--db", path, "--portfolio", "risky", "--as-of", "2024-12-31", "--allocations", str(request),
                 str(unfunded)])
    out = capsys.readouterr().out
    assert code == 1 and "choose a funding rule" in out and "complete" in out
    with connect(path) as conn:
        run = fetch(conn, "SELECT * FROM latest_reviews WHERE portfolio_id = 'risky'")[0]["calculation_run_id"]
        breach = fetch(conn, "SELECT * FROM policy_checks WHERE limit_name = 'max_volatility'")[0]
        assert breach["status"] == "breach"
        top = fetch(conn, "SELECT ticker FROM risk_contributions ORDER BY component DESC LIMIT 1")
        assert top == [{"ticker": "BTC-USD"}]
        names = {r["scenario_name"]: r["status"] for r in fetch(conn, "SELECT * FROM scenarios")}
        assert {"baseline", "2x volatility", "correlation crisis", "parallel rate shock", "COVID-19 crash replay",
                "2022 rate-shock replay", "No bitcoin"} == set(names)
        assert names["COVID-19 crash replay"] == "unavailable"  # synthetic prices start in 2023
        change = fetch(conn, "SELECT change FROM allocation_comparison WHERE metric = 'volatility'")
        assert change[0]["change"] < 0
        tables = [r["name"] for r in fetch(conn, "SELECT m.name FROM sqlite_master m JOIN pragma_table_info(m.name) c "
                                                 "WHERE m.type = 'table' AND c.name = 'calculation_run_id'")]
        for table in tables:  # everything belongs to the one review
            assert {r["calculation_run_id"] for r in fetch(conn, f"SELECT calculation_run_id FROM {table}")} <= {run}


def test_three_reviews_two_portfolios_breach_then_resolution(path):
    with connect(path) as conn:
        for day in ("2024-10-31", "2024-11-29"):
            for pid in ("risky", "calm"):
                assert run_review(conn, pid, day, settings=FAST).status == "complete"
        save_portfolio(conn, make_portfolio("risky", {"TLT": 0.6, "SPY": 0.4}, as_of="2024-12-02", limits=TIGHT))
        last = run_review(conn, "risky", "2024-12-31", settings=FAST)
        again = run_review(conn, "risky", "2024-12-31", settings=FAST)
        assert (again.status, again.run_id) == ("unchanged", last.run_id)
        events = fetch(conn, "SELECT * FROM risk_events WHERE metric = 'volatility' AND event_type = 'policy_breach' "
                             "AND subject = 'portfolio' ORDER BY event_date")
        assert [e["breach_status"] for e in events] == ["active", "active", "resolved"]
        assert {e["portfolio_id"] for e in events} == {"risky"} and len({e["event_id"] for e in events}) == 1
        assert len(fetch(conn, "SELECT * FROM monitored_history")) == 5


def test_failed_review_keeps_the_last_one_and_says_what_to_do(tmp_path):
    prices = synthetic_prices()
    prices.loc["2024-12-01":, "BTC-USD"] = np.nan
    path = build_database(str(tmp_path / "f.db"), [make_portfolio("risky", RISKY)], prices)
    with connect(path) as conn:
        good = run_review(conn, "risky", "2024-11-29", settings=FAST)
        assert run_review(conn, "risky", "2024-12-31", settings=FAST).status == "failed"
        row = refresh_status(conn)[0]
        assert row["calculation_run_id"] == good.run_id
        step = next_step(row, date(2025, 1, 2))
        assert step.startswith("FIX") and "BTC-USD" in step and "2024-11-29 is still shown" in step


def test_status_steps(path):
    with connect(path) as conn:
        assert next_step(refresh_status(conn)[0], date(2025, 1, 2)).startswith("CALCULATE")
        for pid in ("calm", "risky"):
            run_review(conn, pid, "2024-12-31", settings=FAST)
        rows = refresh_status(conn)
    assert next_step(rows[0], date(2025, 1, 2)).startswith("REFRESH")
    assert next_step(rows[0], date(2025, 2, 2)).startswith("INGEST")
    assert next_step({**rows[0], "latest_price": None}, date(2025, 1, 2)).startswith("INGEST")


def test_locked_database_gives_a_clear_error(path):
    with connect(path) as holder:
        holder.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="Close other programs"):
            with connect(path, timeout=0.1) as conn:
                run_review(conn, "calm", "2024-12-31", settings=FAST)
        holder.execute("ROLLBACK")
    with connect(path) as conn:
        assert run_review(conn, "calm", "2024-12-31", settings=FAST).status == "complete"
