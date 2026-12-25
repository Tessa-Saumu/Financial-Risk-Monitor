"""Run V2 portfolio reviews over stored data.

Usage:
    python -m scripts.run_portfolio_review --portfolio sample_diversified
    python -m scripts.run_portfolio_review --as-of 2026-07-16 --seed 42   # all active portfolios
    python -m scripts.run_portfolio_review --ingest                      # download data first
    python -m scripts.run_portfolio_review --portfolio sample_concentrated --allocations request.json
"""
import argparse
import logging
import sqlite3
import sys
from datetime import date

from config import DB_PATH
from database.connection import connect
from database.migrations import migrate
from database.queries import active_portfolios, latest_price_date
from models.portfolio.allocation import AllocationRequest
from pipeline.allocation import evaluate_allocation
from pipeline.review import DEFAULT_SEED, run_review
from scripts.evaluate_allocation import load_request


def _iso_date(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def _ingest(db_path: str) -> bool:
    """Reload prices, then macro data. Returns False if macro data failed, because reviews can run without it."""
    from scripts.ingest_macro import ingest_macro
    from scripts.ingest_prices import ingest_prices
    ingest_prices(db_path, full_refresh=True)
    try:
        ingest_macro(db_path)
    except (OSError, RuntimeError) as exc:
        print(f"Macro data not fully updated; reviews use what is stored. {exc}")
        return False
    return True


def _evaluate(conn: sqlite3.Connection, run_id: str, requests: list[AllocationRequest]) -> bool:
    """Evaluate each what-if request. A failed one does not affect the review or the others."""
    succeeded = True
    for request in requests:
        try:
            print(f"  what-if '{request.name}': {evaluate_allocation(conn, run_id, request).outcome}")
        except ValueError as exc:
            succeeded = False
            print(f"  what-if '{request.name}': not evaluated. {exc}")
    return succeeded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run portfolio reviews.")
    parser.add_argument("--portfolio", nargs="*", help="portfolio IDs (default: all active)")
    parser.add_argument("--as-of", type=_iso_date, help="review date (default: latest stored price date)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--db", default=DB_PATH)
    parser.add_argument("--ingest", action="store_true", help="reload prices and macro data first")
    parser.add_argument("--allocations", nargs="*", default=[], help="what-if request files to evaluate on each review")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    try:
        requests = [load_request(path) for path in args.allocations]
    except (ValueError, OSError) as exc:
        print(f"Nothing run. {exc}")
        return 1
    migrate(args.db)
    failed = False
    if args.ingest:
        try:
            failed = not _ingest(args.db)
        except RuntimeError as exc:
            print(f"Nothing run. Price download failed: {exc}")
            return 1
    with connect(args.db) as conn:
        portfolios = args.portfolio or active_portfolios(conn)
        as_of = args.as_of or latest_price_date(conn)
        if not portfolios or as_of is None:
            print("Nothing to review: import a portfolio (scripts.migrate_db --import) and load prices first.")
            return 1
        for portfolio_id in portfolios:
            try:
                result = run_review(conn, portfolio_id, as_of, args.seed)
            except (LookupError, ValueError) as exc:
                failed = True
                print(f"{portfolio_id}: not run. {exc}")
                continue
            failed |= result.status == "failed"
            print(f"{portfolio_id} {as_of}: {result.status} {result.run_id} {result.message}")
            if result.status != "failed":
                failed |= not _evaluate(conn, result.run_id, requests)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
