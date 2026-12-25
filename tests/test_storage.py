import json
import sqlite3
from pathlib import Path

import pytest

from config import TICKERS
from database.connection import connect, transaction
from database.migrations import MIGRATIONS, migrate
from database.queries import load_portfolio, load_prices, publish_run, record_failure, save_portfolio
from models.portfolio.definition import parse_portfolio
from scripts.init_db import init_db
from scripts.migrate_db import back_up, main


def portfolio(pid="p1", spy=0.6, as_of="2026-01-02", limit=0.14, effective="2026-01-02"):
    return parse_portfolio({
        "portfolio_id": pid, "portfolio_name": pid, "base_currency": "USD", "active": True,
        "holdings": {"as_of_date": as_of, "weights": [{"ticker": "SPY", "weight": spy},
                                                      {"ticker": "TLT", "weight": round(1 - spy, 10)}]},
        "policy": {"effective_date": effective, "limits": {"max_volatility": limit}},
    }, TICKERS)


def run_for(p, run_id="r1", as_of="2026-02-02") -> dict:
    return {"calculation_run_id": run_id, "portfolio_id": p.portfolio_id, "as_of_date": as_of,
            "holdings_version": p.holdings.version, "policy_version": p.policy.version,
            "calculation_version": "test", "source_fingerprint": "f", "window_start": None, "window_end": None,
            "parameters": {}, "seed": 1, "confidence": 0.95, "horizon_days": 1,
            "started_at": "2026-02-02T00:00:00", "diagnostics": {}}


RISK_ROW = {"date": "2026-02-02", "basis": "snapshot", "volatility": 0.1, "sample_count": 200, "status": "ok"}


@pytest.fixture
def db(tmp_path) -> str:
    path = str(tmp_path / "v2.db")
    migrate(path)
    return path


@pytest.fixture
def conn(db):
    with connect(db) as connection:
        yield connection


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_repeated_migration_is_a_no_op(db):
    assert migrate(db) == migrate(db) == MIGRATIONS[-1][0]


def test_upgrade_preserves_v1_rows_and_makes_a_backup(tmp_path):
    path = str(tmp_path / "old.db")
    init_db(path)
    with sqlite3.connect(path) as old:
        old.execute("INSERT INTO raw_prices (date, ticker, close) VALUES ('2026-01-02', 'SPY', 100)")
        old.execute("INSERT INTO monte_carlo VALUES (0, '2026-01-02', 1, 1, 0)")
    old.close()
    assert main(["--db", path]) == 0
    with connect(path) as conn:
        assert count(conn, "raw_prices") == count(conn, "monte_carlo") == 1
        assert count(conn, "calculation_runs") == 0
    assert (tmp_path / "old.pre-v2.db.bak").exists()


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    path = str(tmp_path / "x.db")
    broken = [*MIGRATIONS, (999, "broken", "CREATE TABLE half (a); CREATE TABLE half (a)")]
    monkeypatch.setattr("database.migrations.MIGRATIONS", broken)
    with pytest.raises(sqlite3.OperationalError):
        migrate(path)
    with connect(path) as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'half'").fetchone() is None
        assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == MIGRATIONS[-1][0]


def test_foreign_keys_are_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO holdings VALUES ('ghost', 'h', 'SPY', 1.0)")


def test_import_is_idempotent_and_keeps_old_versions(conn):
    for p in (portfolio(), portfolio(), portfolio(spy=0.5, as_of="2026-02-01")):
        save_portfolio(conn, p)
    assert count(conn, "holdings_versions") == 2
    assert load_portfolio(conn, "p1", "2026-01-15").holdings.weights["SPY"] == 0.6
    assert load_portfolio(conn, "p1", "2026-02-15").holdings.weights["SPY"] == 0.5


def test_versions_survive_a_round_trip(conn):
    p = portfolio()
    save_portfolio(conn, p)
    loaded = load_portfolio(conn, "p1", "2026-01-02")
    assert (loaded.holdings.version, loaded.policy.version) == (p.holdings.version, p.policy.version)


def test_review_before_first_version_uses_the_earliest(conn):
    save_portfolio(conn, portfolio(as_of="2026-03-01"))
    save_portfolio(conn, portfolio(spy=0.5, as_of="2026-04-01"))
    loaded = load_portfolio(conn, "p1", "2025-01-01")
    assert loaded.holdings.as_of_date == "2026-03-01"


def test_unknown_portfolio(conn):
    with pytest.raises(LookupError, match="ghost"):
        load_portfolio(conn, "ghost", "2026-01-01")


def test_prices_stop_at_as_of(conn):
    with transaction(conn):
        conn.executemany("INSERT INTO raw_prices (date, ticker, close) VALUES (?, 'SPY', 1)",
                         [("2026-01-01",), ("2026-01-02",), ("2026-01-03",)])
    assert load_prices(conn, "2026-01-02")["date"].max() == "2026-01-02"


def test_republishing_does_not_duplicate_rows(conn):
    p = portfolio()
    save_portfolio(conn, p)
    for _ in range(2):
        publish_run(conn, run_for(p), {"portfolio_risk": [RISK_ROW]})
    assert count(conn, "calculation_runs") == count(conn, "portfolio_risk") == 1


def test_failed_publish_keeps_the_previous_review(conn):
    p = portfolio()
    save_portfolio(conn, p)
    publish_run(conn, run_for(p), {"portfolio_risk": [RISK_ROW]})
    later = run_for(p, "r2", "2026-03-02")
    with pytest.raises(sqlite3.IntegrityError):
        publish_run(conn, later, {"portfolio_risk": [RISK_ROW, RISK_ROW]})
    record_failure(conn, later, "duplicate rows")
    assert conn.execute("SELECT calculation_run_id FROM latest_reviews").fetchall() == [("r1",)]
    status, diagnostics = conn.execute(
        "SELECT status, diagnostics FROM calculation_runs WHERE calculation_run_id = 'r2'").fetchone()
    assert status == "failed" and json.loads(diagnostics)["error"] == "duplicate rows"


def test_failure_never_overwrites_a_complete_run(conn):
    p = portfolio()
    save_portfolio(conn, p)
    publish_run(conn, run_for(p), {"portfolio_risk": [RISK_ROW]})
    record_failure(conn, run_for(p), "late error")
    assert conn.execute("SELECT status FROM calculation_runs").fetchall() == [("complete",)]


def test_latest_review_is_kept_per_portfolio(conn):
    for pid in ("p1", "p2"):
        p = portfolio(pid)
        save_portfolio(conn, p)
        publish_run(conn, run_for(p, f"{pid}-new", "2026-03-01"), {})
        publish_run(conn, run_for(p, f"{pid}-old", "2026-02-01"), {})
    rows = conn.execute("SELECT calculation_run_id FROM latest_reviews ORDER BY 1").fetchall()
    assert rows == [("p1-new",), ("p2-new",)]


def test_import_command_is_all_or_nothing(tmp_path):
    good = Path(__file__).parent.parent / "portfolios" / "sample_diversified.json"
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    path = str(tmp_path / "c.db")
    assert main(["--db", path, "--import", str(good), str(bad)]) == 1
    assert not Path(path).exists()
    assert main(["--db", path, "--import", str(good)]) == 0


def test_reimporting_an_earlier_version_makes_it_effective_again(conn):
    first, second = portfolio(spy=0.6, limit=0.14), portfolio(spy=0.3, limit=0.20)  # same dates
    for p in (first, second, first):
        save_portfolio(conn, p)
    assert load_portfolio(conn, "p1", "2026-02-02") == first


def test_interrupted_backup_is_made_again(tmp_path, monkeypatch):
    db = tmp_path / "v1.db"
    init_db(str(db))

    class Broken(sqlite3.Connection):
        def backup(self, *args, **kwargs):
            raise sqlite3.OperationalError("disk full")

    connect_ = sqlite3.connect
    with monkeypatch.context() as m:
        m.setattr("scripts.migrate_db.sqlite3.connect", lambda path: connect_(path, factory=Broken))
        with pytest.raises(sqlite3.OperationalError):
            back_up(str(db))
    target = back_up(str(db))
    assert target is not None and target.exists() and not target.with_suffix(".partial").exists()
    assert back_up(str(db)) is None
