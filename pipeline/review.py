"""Run one portfolio review and publish it, or record why it failed."""
import hashlib
import json
import logging
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from config import ASSET_CLASS
from database import queries
from models.portfolio.macro import CLASSIFIER_VERSION
from models.portfolio.outlook import OUTLOOK_VERSION
from models.portfolio.panel import PanelRules, build_panel
from models.portfolio.policy import RULE_VERSION
from models.portfolio.regimes import RULE_VERSION as REGIME_RULE_VERSION
from models.portfolio.risk import CALIBRATION_VERSION
from pipeline.context import ReviewContext, ReviewSettings
from pipeline.scenarios import scenario_ids
from pipeline.stages import STAGES, Stage

CALCULATION_VERSION = "2.0.0"
DEFAULT_SEED = 42
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReviewResult:
    run_id: str
    status: str  # "complete", "unchanged" or "failed"
    message: str = ""


def _run_id(run: dict, previous: str | None) -> str:
    """Same inputs, versions and parameters always give the same ID."""
    keys = ("portfolio_id", "as_of_date", "holdings_version", "policy_version", "calculation_version",
            "source_fingerprint", "parameters", "seed")
    content = json.dumps([{k: run[k] for k in keys}, previous], sort_keys=True)
    return f"r-{hashlib.sha256(content.encode()).hexdigest()[:16]}"


def _fingerprint(rows: Sequence[tuple]) -> str:
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def _run_stages(ctx: ReviewContext, stages: Sequence[Stage], log: list[dict]) -> dict[str, list[dict]]:
    outputs: dict[str, list[dict]] = {}
    for stage in stages:
        started = time.perf_counter()
        entry = {"stage": stage.name, "status": "ok", "rows": 0}
        log.append(entry)
        try:
            rows = stage.run(ctx)
        except Exception as exc:
            entry.update(status="failed" if stage.required else "unavailable", reason=str(exc))
            if stage.required:
                raise
            rows = {}
        for table, table_rows in rows.items():
            outputs.setdefault(table, []).extend(table_rows)
            entry["rows"] += len(table_rows)
        entry["seconds"] = round(time.perf_counter() - started, 3)
        logger.info("%-22s %-11s %6d rows %7.2fs", stage.name, entry["status"], entry["rows"], entry["seconds"])
    return outputs


def run_review(conn: sqlite3.Connection, portfolio_id: str, as_of: str, seed: int = DEFAULT_SEED,
               settings: ReviewSettings = ReviewSettings(), rules: PanelRules = PanelRules(),
               stages: Sequence[Stage] = STAGES) -> ReviewResult:
    """Calculate and publish one review. A failure leaves earlier reviews in place."""
    portfolio = queries.load_portfolio(conn, portfolio_id, as_of)
    if not portfolio.active:
        raise ValueError(f"Portfolio '{portfolio_id}' is inactive")
    macro_rows = tuple(queries.load_macro(conn, as_of))
    stage_log: list[dict] = []
    run = {
        "portfolio_id": portfolio_id, "as_of_date": as_of,
        "holdings_version": portfolio.holdings.version, "policy_version": portfolio.policy.version,
        "calculation_version": CALCULATION_VERSION, "source_fingerprint": None,
        "window_start": None, "window_end": None,
        "parameters": {
            **asdict(settings), **asdict(rules),
            "score_calibration": CALIBRATION_VERSION,
            "policy_rules": RULE_VERSION,
            "macro_rules": CLASSIFIER_VERSION,
            "regime_rules": REGIME_RULE_VERSION,
            "risk_outlook": OUTLOOK_VERSION,
            "macro_fingerprint": _fingerprint(macro_rows),
            "scenarios": scenario_ids(settings),
        },
        "seed": seed, "confidence": portfolio.policy.confidence, "horizon_days": portfolio.policy.horizon_days,
        "started_at": queries.utc_now(), "diagnostics": {"stages": stage_log},
    }
    previous = queries.previous_review(conn, portfolio_id, as_of)
    tickers = list(portfolio.holdings.weights)
    try:
        panel = build_panel(queries.load_prices(conn, as_of), tickers, ASSET_CLASS, as_of, rules)
        metadata = panel.metadata()
        run.update(source_fingerprint=panel.fingerprint, window_start=metadata["window_start"],
                   window_end=metadata["window_end"])
        run["calculation_run_id"] = _run_id(run, previous and previous.run_id)
        if queries.run_is_complete(conn, run["calculation_run_id"]):
            queries.make_current(conn, run["calculation_run_id"])
            return ReviewResult(run["calculation_run_id"], "unchanged")
        ctx = ReviewContext(portfolio, as_of, seed, panel, settings, previous, macro_rows)
        run["diagnostics"].update(
            panel=metadata, price_loads=queries.price_load_types(conn, tickers),
            exposure="hypothetical_backfill" if ctx.is_hypothetical else "effective_holdings",
            revisions=ctx.revisions)
        queries.publish_run(conn, run, _run_stages(ctx, stages, stage_log))
    except Exception as exc:
        run.setdefault("calculation_run_id", _run_id(run, previous and previous.run_id))
        queries.record_failure(conn, run, f"{type(exc).__name__}: {exc}")
        logger.error("Review of %s failed: %s", portfolio_id, exc)
        return ReviewResult(run["calculation_run_id"], "failed", str(exc))
    return ReviewResult(run["calculation_run_id"], "complete")
