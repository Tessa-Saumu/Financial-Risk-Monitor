"""Export each review's headline values from SQLite, to compare with Power BI Desktop.

Usage:
    python -m scripts.reconcile_dashboard --out reconciliation.csv
"""
import argparse
import csv
import sys

from config import DB_PATH
from database.connection import connect
from database.queries import dashboard_headlines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export dashboard headline values per review.")
    parser.add_argument("--db", default=DB_PATH)
    parser.add_argument("--out", default="reconciliation.csv")
    args = parser.parse_args(argv)
    with connect(args.db) as conn:
        rows = dashboard_headlines(conn)
    if not rows:
        print("No complete reviews. Run scripts.run_portfolio_review first.")
        return 1
    with open(args.out, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        # An empty cell would look like a missing export, so say that the value is unavailable.
        writer.writerows({k: "unavailable" if v is None else v for k, v in row.items()} for row in rows)
    print(f"Wrote {len(rows)} reviews to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
