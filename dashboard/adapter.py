"""Run the allocation service on the two DataFrames Power BI passes, and return one result DataFrame.

Every row carries the scenario ID, input hash and times of the evaluation it belongs to, so a
refresh cannot mix results. Invalid input returns one error status row and stores nothing.
"""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

import pandas as pd

from database import queries
from database.connection import connect
from models.portfolio.allocation import AllocationError, AllocationRequest, parse_request
from pipeline.allocation import AllocationOutcome, evaluate_allocation

LOCK_ATTEMPTS = 3
LOCK_TIMEOUT_SECONDS = 5
SETTINGS = ("portfolio_id", "run_id", "scenario_name", "mode", "funding_rule", "database_path")
INPUT_COLUMNS = ("ticker", "value", "funding_share")
COLUMNS = ("section", "item", "before_value", "after_value", "limit_value", "detail", "evaluation_status", "message",
           "portfolio_id", "calculation_run_id", "scenario_id", "input_hash", "evaluated_at", "refreshed_at")
# metric -> column of the scenarios table
METRICS = {"volatility": "portfolio_volatility", "var_95": "portfolio_var", "cvar_95": "portfolio_cvar",
           "max_drawdown": "portfolio_drawdown", "risk_score": "risk_score", "effective_bets": "effective_bets"}


def _text(value) -> str:
    return "" if value is None or value is pd.NA or value != value else str(value).strip()


def _number(value) -> float | str | None:
    """A float, None for an empty cell, or the original text so that validation can name it."""
    text = _text(value)
    try:
        return float(text) if text else None
    except ValueError:
        return text


def read_settings(frame: pd.DataFrame) -> dict[str, str]:
    given = {_text(name): _text(value) for name, value in zip(frame["name"], frame["value"])}
    return {name: given.get(name, "") for name in SETTINGS}


def read_rows(frame: pd.DataFrame) -> list[dict]:
    """Input rows sorted by ticker. Fully empty rows are ignored."""
    if missing := [c for c in INPUT_COLUMNS if c not in frame.columns]:
        raise AllocationError([f"allocation_input: column {', '.join(missing)} is missing"])
    rows = [{"ticker": _text(t), "value": _number(v), "funding_share": _number(s)}
            for t, v, s in zip(*(frame[c] for c in INPUT_COLUMNS))]
    return sorted((r for r in rows if any(v not in ("", None) for v in r.values())), key=lambda r: r["ticker"])


def build_request(settings: dict[str, str], rows: list[dict]) -> AllocationRequest:
    """The same request the command line reads from a file."""
    tickers = [r["ticker"] for r in rows]
    errors = [f"allocation_input.{t}: is listed twice" for t in sorted({t for t in tickers if tickers.count(t) > 1})]
    if "" in tickers:
        errors.append("allocation_input: a row has a number but no ticker")
    errors += [f"allocation_input.{r['ticker']}: needs a value or a funding share" for r in rows
               if r["value"] is None and r["funding_share"] is None]
    shares = {r["ticker"]: r["funding_share"] for r in rows if r["funding_share"] is not None}
    if shares and settings["funding_rule"] != "tickers":
        errors.append("allocation_input.funding_share: is used only when the funding rule is tickers")
    if errors:
        raise AllocationError(errors)
    return parse_request({"name": settings["scenario_name"], "mode": settings["mode"],
                          "changes": {r["ticker"]: r["value"] for r in rows if r["value"] is not None},
                          "funding": {"rule": settings["funding_rule"], "shares": shares}})


def input_hash(settings: dict[str, str], rows: list[dict], run_id: str | None) -> str:
    """Identify the input as typed, and the review it was applied to."""
    inputs = {k: v for k, v in settings.items() if k != "database_path"}
    return hashlib.sha256(json.dumps([inputs, rows, run_id], sort_keys=True).encode()).hexdigest()[:16]


def _evaluate(path: str, settings: dict[str, str], request: AllocationRequest) -> tuple[AllocationOutcome, str]:
    """Evaluate, retrying while another program or preview holds the database."""
    for attempt in range(1, LOCK_ATTEMPTS + 1):
        try:
            with connect(path, LOCK_TIMEOUT_SECONDS) as conn:
                run_id = settings["run_id"] or queries.latest_run(conn, settings["portfolio_id"])
                outcome = evaluate_allocation(conn, run_id, request)
                return outcome, queries.allocation_time(conn, run_id, outcome.candidate.definition.scenario_id)
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or attempt == LOCK_ATTEMPTS:
                raise
            time.sleep(0.2 * attempt)
    raise AssertionError("unreachable")


def _result_rows(outcome: AllocationOutcome) -> list[dict]:
    before, after = (r.as_rows()["scenarios"][0] for r in (outcome.baseline, outcome.candidate))
    allocation, old = outcome.allocation, {c.limit_name: c for c in outcome.baseline.checks}
    rows = [{"section": "metric", "item": name, "before_value": before.get(column), "after_value": after.get(column)}
            for name, column in METRICS.items()]
    rows += [{"section": "weight", "item": t, "before_value": allocation.current[t], "after_value": w}
             for t, w in allocation.effective.items()]
    rows += [{"section": "check", "item": c.limit_name, "before_value": old[c.limit_name].current_value,
              "after_value": c.current_value, "limit_value": c.policy_limit, "detail": c.status}
             for c in outcome.candidate.checks]
    return rows


def _stored_rows(path: str, current: tuple[str | None, str | None]) -> list[dict]:
    """Earlier successful evaluations, without the current (run ID, scenario ID).

    Unreadable history never hides the current status.
    """
    try:
        with connect(path, LOCK_TIMEOUT_SECONDS) as conn:
            stored = queries.stored_allocations(conn)
    except sqlite3.Error:
        return []
    return [{"section": "stored", "item": s["scenario_name"], "detail": s["outcome"], "evaluation_status": "stored",
             "message": "Earlier result, not the current input", "portfolio_id": s["portfolio_id"],
             "calculation_run_id": s["calculation_run_id"], "scenario_id": s["scenario_id"],
             "evaluated_at": s["evaluated_at"]} for s in stored
            if (s["calculation_run_id"], s["scenario_id"]) != current]


def _database_error(exc: sqlite3.Error) -> str:
    if "no such table" in str(exc):
        return "database: is not a V2 database; run python -m scripts.migrate_db first"
    return f"database: {exc}"


def run(allocation_input: pd.DataFrame, allocation_settings: pd.DataFrame) -> pd.DataFrame:
    """Return status, input, metric, weight, check and stored rows in one table."""
    settings, rows, outcome, evaluated_at = read_settings(allocation_settings), [], None, None
    path = settings["database_path"]
    found = Path(path).is_file()
    try:
        rows = read_rows(allocation_input)
        request = build_request(settings, rows)
        if not found:
            raise AllocationError([f"database: no file at '{path}'"])
        if bool(settings["portfolio_id"]) == bool(settings["run_id"]):
            raise AllocationError(["settings: give a portfolio ID or a run ID, not both"])
        outcome, evaluated_at = _evaluate(path, settings, request)
        message = f"EVALUATED: {outcome.outcome}. Hypothetical only, holdings are unchanged."
    except sqlite3.Error as exc:
        message = f"NOT EVALUATED: {_database_error(exc)}"
    except (LookupError, ValueError) as exc:
        message = "NOT EVALUATED: " + "; ".join(getattr(exc, "errors", [str(exc.args[0] if exc.args else exc)]))
    scenario_id = outcome.candidate.definition.scenario_id if outcome else None
    run_id = outcome.run_id if outcome else settings["run_id"] or None
    current = {"evaluation_status": "evaluated" if outcome else "error", "message": message,
               "portfolio_id": settings["portfolio_id"] or None, "calculation_run_id": run_id,
               "scenario_id": scenario_id, "input_hash": input_hash(settings, rows, run_id),
               "evaluated_at": evaluated_at}
    result = [{"section": "status", "item": settings["scenario_name"], "detail": outcome and outcome.outcome}]
    result += [{"section": "input", "item": r["ticker"],
                "detail": ", ".join(f"{k} {r[k]}" for k in ("value", "funding_share") if r[k] is not None)}
               for r in rows]
    result += _result_rows(outcome) if outcome else []
    result = [{**current, **row} for row in result] + (_stored_rows(path, (run_id, scenario_id)) if found else [])
    frame = pd.DataFrame(result, columns=COLUMNS).assign(refreshed_at=queries.utc_now())
    for column in ("before_value", "after_value", "limit_value"):
        frame[column] = frame[column].astype(float)
    return frame
