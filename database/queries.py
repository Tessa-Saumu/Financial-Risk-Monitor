"""Every V2 read and write of SQLite. Calculation modules never import this."""
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone

import pandas as pd

from database.connection import transaction
from models.portfolio.definition import LIMIT_RULES, Holdings, Portfolio, RiskPolicy

from models.portfolio.events import PreviousReview


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def insert_rows(conn: sqlite3.Connection, table: str, rows: list[Mapping]) -> None:
    """Insert dict rows. Table and column names come from code, never from user input."""
    if not rows:
        return
    columns = list(rows[0])
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)})"
    conn.executemany(sql, rows)


def save_portfolio(conn: sqlite3.Connection, portfolio: Portfolio) -> None:
    """Import a portfolio. The content of existing versions never changes.

    Importing a version again makes it the latest import, so going back to
    earlier weights or limits with the same date takes effect.
    """
    now, pid = utc_now(), portfolio.portfolio_id
    holdings, policy = portfolio.holdings, portfolio.policy
    with transaction(conn):
        conn.execute(
            "INSERT INTO portfolios VALUES (?, ?, ?, ?, ?) ON CONFLICT (portfolio_id) DO UPDATE SET "
            "portfolio_name = excluded.portfolio_name, active = excluded.active",
            (pid, portfolio.portfolio_name, portfolio.base_currency, int(portfolio.active), now))
        added = conn.execute("INSERT OR IGNORE INTO holdings_versions VALUES (?, ?, ?, ?)",
                             (pid, holdings.version, holdings.as_of_date, now)).rowcount
        if added:
            insert_rows(conn, "holdings", [
                {"portfolio_id": pid, "holdings_version": holdings.version, "ticker": t, "weight": w}
                for t, w in holdings.weights.items()])
        else:
            conn.execute("UPDATE holdings_versions SET imported_at = ? WHERE portfolio_id = ? AND holdings_version = ?",
                         (now, pid, holdings.version))
        conn.execute(
            "INSERT INTO risk_policy VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (portfolio_id, policy_version) DO UPDATE SET imported_at = excluded.imported_at",
            (pid, policy.version, policy.effective_date, *(policy.limits.get(name) for name in LIMIT_RULES),
             policy.confidence, policy.horizon_days, now))


def load_portfolio(conn: sqlite3.Connection, portfolio_id: str, as_of: str) -> Portfolio:
    """Return the portfolio with the holdings and policy in force on as_of.

    A review dated before the first version uses the earliest one; the caller
    must label it hypothetical (holdings.as_of_date is later than as_of).
    """
    if conn.execute("SELECT 1 FROM portfolios WHERE portfolio_id = ?", (portfolio_id,)).fetchone() is None:
        raise LookupError(f"Portfolio '{portfolio_id}' is not in the database. Import it first.")
    h_version = _effective(conn, "holdings_versions", "holdings_version", "as_of_date", portfolio_id, as_of)
    p_version = _effective(conn, "risk_policy", "policy_version", "effective_date", portfolio_id, as_of)
    return load_portfolio_version(conn, portfolio_id, h_version, p_version)


def load_portfolio_version(conn: sqlite3.Connection, portfolio_id: str, h_version: str, p_version: str) -> Portfolio:
    """Return a portfolio with exactly these holdings and policy versions."""
    row = conn.execute("SELECT portfolio_name, base_currency, active FROM portfolios WHERE portfolio_id = ?",
                       (portfolio_id,)).fetchone()
    h_date = conn.execute("SELECT as_of_date FROM holdings_versions WHERE portfolio_id = ? AND holdings_version = ?",
                          (portfolio_id, h_version)).fetchone()[0]
    weights = dict(conn.execute(
        "SELECT ticker, weight FROM holdings WHERE portfolio_id = ? AND holdings_version = ? ORDER BY ticker",
        (portfolio_id, h_version)))
    p_date, *values = conn.execute(f"SELECT effective_date, {', '.join(LIMIT_RULES)} FROM risk_policy "
                                   "WHERE portfolio_id = ? AND policy_version = ?",
                                   (portfolio_id, p_version)).fetchone()
    limits = {name: value for name, value in zip(LIMIT_RULES, values) if value is not None}
    return Portfolio(portfolio_id, row[0], row[1], bool(row[2]), Holdings(h_date, weights), RiskPolicy(p_date, limits))


def _effective(conn, table: str, version: str, dated: str, portfolio_id: str, as_of: str) -> str:
    return conn.execute(
        f"SELECT {version} FROM {table} WHERE portfolio_id = :pid "
        f"ORDER BY {dated} <= :as_of DESC, CASE WHEN {dated} <= :as_of THEN {dated} END DESC, "
        f"{dated}, imported_at DESC LIMIT 1", {"pid": portfolio_id, "as_of": as_of}).fetchone()[0]


def load_prices(conn: sqlite3.Connection, as_of: str) -> pd.DataFrame:
    """Return long-format closes (date, ticker, close) on or before as_of."""
    return pd.read_sql("SELECT date, ticker, close FROM raw_prices WHERE date <= ? ORDER BY date, ticker",
                       conn, params=(as_of,))


def load_macro(conn: sqlite3.Connection, as_of: str) -> list[tuple[str, str, float]]:
    """Return (series, observation date, value) rows observed on or before as_of."""
    return conn.execute("SELECT indicator_name, date, indicator_value FROM raw_macro "
                        "WHERE date <= ? AND indicator_value IS NOT NULL ORDER BY indicator_name, date",
                        (as_of,)).fetchall()


def publish_run(conn: sqlite3.Connection, run: dict, outputs: Mapping[str, list[dict]]) -> None:
    """Store a complete run and all its rows in one transaction, replacing the same run ID."""
    run_id = run["calculation_run_id"]
    with transaction(conn):
        conn.execute("DELETE FROM calculation_runs WHERE calculation_run_id = ?", (run_id,))
        insert_rows(conn, "calculation_runs", [_run_row(run, "complete")])
        for table, rows in outputs.items():
            insert_rows(conn, table, [{"calculation_run_id": run_id, **row} for row in rows])


def record_failure(conn: sqlite3.Connection, run: dict, error: str) -> None:
    """Keep diagnostics for a failed run without touching a complete run with the same ID."""
    row = _run_row({**run, "diagnostics": {**run["diagnostics"], "error": error}}, "failed")
    with transaction(conn):
        conn.execute("DELETE FROM calculation_runs WHERE calculation_run_id = ? AND status = 'failed'",
                     (run["calculation_run_id"],))
        if not run_is_complete(conn, run["calculation_run_id"]):
            insert_rows(conn, "calculation_runs", [row])


def _run_row(run: dict, status: str) -> dict:
    return {**run, "status": status, "finished_at": utc_now(),
            "parameters": json.dumps(run["parameters"], sort_keys=True),
            "diagnostics": json.dumps(run["diagnostics"], sort_keys=True)}


def run_is_complete(conn: sqlite3.Connection, run_id: str) -> bool:
    return conn.execute("SELECT 1 FROM calculation_runs WHERE calculation_run_id = ? AND status = 'complete'",
                        (run_id,)).fetchone() is not None


def make_current(conn: sqlite3.Connection, run_id: str) -> None:
    """Make a complete run the latest for its portfolio and date if a newer run, complete or failed, replaced it."""
    with transaction(conn):
        conn.execute("""
            UPDATE calculation_runs SET finished_at = ? WHERE calculation_run_id = ? AND EXISTS (
                SELECT 1 FROM calculation_runs n
                WHERE n.portfolio_id = calculation_runs.portfolio_id AND n.as_of_date = calculation_runs.as_of_date
                  AND n.calculation_run_id <> calculation_runs.calculation_run_id
                  AND n.finished_at >= calculation_runs.finished_at)""", (utc_now(), run_id))


def previous_review(conn: sqlite3.Connection, portfolio_id: str, as_of: str) -> PreviousReview | None:
    """The latest complete review dated before as_of, with its events."""
    run = _records(conn, "SELECT calculation_run_id, window_end, holdings_version, policy_version "
                         "FROM calculation_runs WHERE portfolio_id = ? AND status = 'complete' AND as_of_date < ? "
                         "ORDER BY as_of_date DESC, finished_at DESC, rowid DESC LIMIT 1", (portfolio_id, as_of))
    if not run:
        return None
    run_id = run[0]["calculation_run_id"]
    events = _records(conn, "SELECT * FROM risk_events WHERE calculation_run_id = ?", (run_id,))
    risk = _records(conn, "SELECT * FROM portfolio_risk WHERE calculation_run_id = ? AND date = ?",
                    (run_id, run[0]["window_end"]))
    return PreviousReview(run_id, run[0]["window_end"], run[0]["holdings_version"], run[0]["policy_version"],
                          tuple(events), risk[0] if risk else {})


def _records(conn: sqlite3.Connection, sql: str, params: tuple) -> list[dict]:
    cursor = conn.execute(sql, params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def active_portfolios(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT portfolio_id FROM portfolios WHERE active = 1 ORDER BY portfolio_id")]


def latest_price_date(conn: sqlite3.Connection) -> str | None:
    return conn.execute("SELECT MAX(date) FROM raw_prices").fetchone()[0]


def price_load_types(conn: sqlite3.Connection, tickers: list[str]) -> dict[str, str]:
    """How each ticker's prices were loaded; not_recorded for data loaded before V2."""
    known = dict(conn.execute("SELECT ticker, load_type FROM price_metadata"))
    return {t: known.get(t, "not_recorded") for t in tickers}


def dashboard_headlines(conn: sqlite3.Connection) -> list[dict]:
    """Headline values of the latest complete run per portfolio and date, read from the base tables.

    It does not use the pbi_ views, so it can be used to check them.
    """
    return _records(conn, """
        WITH runs AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY portfolio_id, as_of_date
                                         ORDER BY finished_at DESC, rowid DESC) AS recency
            FROM calculation_runs WHERE status = 'complete')
        SELECT r.portfolio_id, r.as_of_date, r.calculation_run_id, r.window_end, r.holdings_version, r.policy_version,
            k.status AS data_status, k.risk_score, k.volatility, v.policy_limit AS volatility_limit,
            (SELECT COUNT(*) FROM policy_checks c
             WHERE c.calculation_run_id = r.calculation_run_id AND c.status = 'breach') AS breaches,
            (SELECT COUNT(*) FROM policy_checks c
             WHERE c.calculation_run_id = r.calculation_run_id AND c.status = 'unknown') AS unknown_checks,
            s.change_7d AS score_change_7d, s.change_30d AS score_change_30d,
            o.change_7d AS volatility_change_7d, o.change_30d AS volatility_change_30d,
            (SELECT COUNT(*) FROM risk_events e
             WHERE e.calculation_run_id = r.calculation_run_id AND e.breach_status <> 'resolved') AS open_events,
            (SELECT c.ticker FROM risk_contributions c WHERE c.calculation_run_id = r.calculation_run_id
             AND c.status = 'ok' ORDER BY c.component DESC, c.ticker LIMIT 1) AS top_driver,
            (SELECT c.percentage FROM risk_contributions c WHERE c.calculation_run_id = r.calculation_run_id
             AND c.status = 'ok' ORDER BY c.component DESC, c.ticker LIMIT 1) AS top_driver_share,
            (SELECT SUM(c.component) FROM risk_contributions c
             WHERE c.calculation_run_id = r.calculation_run_id) AS component_total,
            (SELECT SUM(c.percentage) FROM risk_contributions c
             WHERE c.calculation_run_id = r.calculation_run_id) AS percentage_total,
            d.sum_of_parts_volatility, d.diversification_benefit, d.effective_bets, d.weighted_correlation
        FROM runs r
        LEFT JOIN portfolio_risk k ON k.calculation_run_id = r.calculation_run_id AND k.date = r.window_end
        LEFT JOIN policy_checks v ON v.calculation_run_id = r.calculation_run_id AND v.limit_name = 'max_volatility'
        LEFT JOIN risk_changes s ON s.calculation_run_id = r.calculation_run_id
            AND s.subject = 'portfolio' AND s.metric = 'risk_score'
        LEFT JOIN risk_changes o ON o.calculation_run_id = r.calculation_run_id
            AND o.subject = 'portfolio' AND o.metric = 'volatility'
        LEFT JOIN diversification d ON d.calculation_run_id = r.calculation_run_id AND d.window = (
            SELECT MAX(window) FROM diversification m WHERE m.calculation_run_id = r.calculation_run_id)
        WHERE r.recency = 1 ORDER BY r.portfolio_id, r.as_of_date DESC""", ())


def latest_run(conn: sqlite3.Connection, portfolio_id: str) -> str:
    row = conn.execute("SELECT calculation_run_id FROM latest_reviews WHERE portfolio_id = ?", (portfolio_id,)).fetchone()
    if row is None:
        raise LookupError(f"Portfolio '{portfolio_id}' has no complete review. Run scripts.run_portfolio_review first.")
    return row[0]


def load_run(conn: sqlite3.Connection, run_id: str) -> dict:
    """Return a complete run with its parameters decoded."""
    rows = _records(conn, "SELECT * FROM calculation_runs WHERE calculation_run_id = ? AND status = 'complete'", (run_id,))
    if not rows:
        raise LookupError(f"No complete review has run ID '{run_id}'")
    return {**rows[0], "parameters": json.loads(rows[0]["parameters"])}


def scenario_exists(conn: sqlite3.Connection, run_id: str, scenario_id: str) -> bool:
    return conn.execute("SELECT 1 FROM scenarios WHERE calculation_run_id = ? AND scenario_id = ?",
                        (run_id, scenario_id)).fetchone() is not None


def add_scenario(conn: sqlite3.Connection, run_id: str, scenario_id: str, outputs: Mapping[str, list[dict]]) -> bool:
    """Add one scenario to a complete run. Returns False if it is already stored."""
    with transaction(conn):
        if scenario_exists(conn, run_id, scenario_id):
            return False
        for table, rows in outputs.items():
            insert_rows(conn, table, [{"calculation_run_id": run_id, **row} for row in rows])
    return True


def allocation_time(conn: sqlite3.Connection, run_id: str, scenario_id: str) -> str:
    """When a stored allocation was first evaluated."""
    return conn.execute("SELECT evaluated_at FROM allocations WHERE calculation_run_id = ? AND scenario_id = ?",
                        (run_id, scenario_id)).fetchone()[0]


def stored_allocations(conn: sqlite3.Connection) -> list[dict]:
    """The 50 most recent stored allocations, newest first."""
    return _records(conn, """
        SELECT a.evaluated_at, a.scenario_id, a.calculation_run_id, a.outcome, s.scenario_name, r.portfolio_id
        FROM allocations a JOIN scenarios s USING (calculation_run_id, scenario_id)
        JOIN calculation_runs r USING (calculation_run_id)
        ORDER BY a.evaluated_at DESC LIMIT 50""", ())


def save_search(conn: sqlite3.Connection, row: dict) -> None:
    """Store a search result once per review and search ID."""
    with transaction(conn):
        known = conn.execute("SELECT 1 FROM allocation_searches WHERE calculation_run_id = ? AND search_id = ?",
                             (row["calculation_run_id"], row["search_id"])).fetchone()
        if not known:
            insert_rows(conn, "allocation_searches", [row])


def refresh_status(conn: sqlite3.Connection) -> list[dict]:
    """Per active portfolio: newest price, last complete review, and any later failure for that date or after."""
    return _records(conn, """
        SELECT p.portfolio_id, (SELECT MAX(date) FROM raw_prices) AS latest_price,
               l.calculation_run_id, l.as_of_date, l.finished_at, f.as_of_date AS failed_as_of,
               json_extract(f.diagnostics, '$.error') AS failure
        FROM portfolios p
        LEFT JOIN latest_reviews l USING (portfolio_id)
        LEFT JOIN calculation_runs f ON f.rowid = (
            SELECT rowid FROM calculation_runs r
            WHERE r.portfolio_id = p.portfolio_id AND r.status = 'failed'
              AND r.finished_at > COALESCE(l.finished_at, '') AND r.as_of_date >= COALESCE(l.as_of_date, '')
            ORDER BY r.finished_at DESC LIMIT 1)
        WHERE p.active = 1 ORDER BY p.portfolio_id""", ())
