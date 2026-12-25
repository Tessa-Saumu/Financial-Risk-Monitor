"""Run V2 portfolio reviews over stored data.

Usage:
    python -m scripts.run_portfolio_review --portfolio sample_diversified
    python -m scripts.run_portfolio_review --as-of 2026-07-16 --seed 42   # all active portfolios
    python -m scripts.run_portfolio_review --ingest                      # download data first
"""
import argparse
import logging
import sys
from datetime import date

from config import DB_PATH
from database.connection import connect
from database.migrations import migrate
from database.queries import active_portfolios, latest_price_date
from pipeline.review import DEFAULT_SEED, run_review


def _iso_date(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def _ingest(db_path: str) -> None:
    from scripts.ingest_macro import ingest_macro
    from scripts.ingest_prices import ingest_prices
    ingest_prices(db_path, full_refresh=True)
    ingest_macro(db_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run portfolio reviews.")
    parser.add_argument("--portfolio", nargs="*", help="portfolio IDs (default: all active)")
    parser.add_argument("--as-of", type=_iso_date, help="review date (default: latest stored price date)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--db", default=DB_PATH)
    parser.add_argument("--ingest", action="store_true", help="reload prices and macro data first")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    migrate(args.db)
    if args.ingest:
        _ingest(args.db)
    failed = False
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
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
