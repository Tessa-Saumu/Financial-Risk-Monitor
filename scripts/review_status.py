"""Show whether ingestion, calculation or a Power BI refresh is outstanding.

Usage:
    python -m scripts.review_status
"""
import argparse
import sys
from datetime import date

from config import DB_PATH
from database.connection import connect
from database.migrations import migrate
from database.queries import refresh_status

MAX_PRICE_AGE_DAYS = 5


def next_step(row: dict, today: date) -> str:
    """The first outstanding step for one portfolio."""
    if row["latest_price"] is None:
        return "INGEST: no prices are stored. Run scripts.run_portfolio_review --ingest"
    age = (today - date.fromisoformat(row["latest_price"])).days
    if row["failure"]:
        shown = f"the review of {row['as_of_date']} is still shown" if row["as_of_date"] else "no review is available"
        return f"FIX: the review of {row['failed_as_of']} failed ({row['failure']}); {shown}"
    if age > MAX_PRICE_AGE_DAYS:
        return f"INGEST: the newest price is {age} days old. Run scripts.run_portfolio_review --ingest"
    if row["as_of_date"] is None or row["as_of_date"] < row["latest_price"]:
        return "CALCULATE: prices are newer than the review. Run scripts.run_portfolio_review"
    return f"REFRESH: data is current. Refresh Power BI if it does not show run {row['calculation_run_id']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show the outstanding refresh step per portfolio.")
    parser.add_argument("--db", default=DB_PATH)
    args = parser.parse_args(argv)
    migrate(args.db)
    with connect(args.db) as conn:
        rows = refresh_status(conn)
    for row in rows:
        print(f"{row['portfolio_id']}: last review {row['as_of_date'] or 'none'}. {next_step(row, date.today())}")
    if not rows:
        print("No active portfolios. Import one with scripts.migrate_db --import")
    return 0


if __name__ == "__main__":
    sys.exit(main())
