"""Upgrade a database to the V2 schema and import portfolio files.

Usage:
    python -m scripts.migrate_db
    python -m scripts.migrate_db --import portfolios/sample_diversified.json
"""
import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from config import DB_PATH
from database.connection import connect
from database.migrations import migrate
from database.queries import save_portfolio
from models.portfolio.definition import PortfolioConfigError
from scripts.validate_portfolio import load_portfolio


def back_up(db_path: str) -> Path | None:
    """Copy an existing database to <name>.pre-v2.db.bak once, before its first V2 migration."""
    target = Path(f"{Path(db_path).with_suffix('')}.pre-v2.db.bak")
    if not Path(db_path).exists() or target.exists():
        return None
    # Only a finished copy gets the final name, so an interrupted backup is made again.
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    with closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(partial)) as copy:
        source.backup(copy)
    return partial.replace(target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate the database and import portfolios.")
    parser.add_argument("--db", default=DB_PATH)
    parser.add_argument("--import", dest="files", nargs="*", default=[])
    args = parser.parse_args(argv)
    try:
        portfolios = [load_portfolio(path) for path in args.files]
    except (PortfolioConfigError, OSError) as exc:
        print(f"Nothing imported. {exc}")
        return 1
    if backup := back_up(args.db):
        print(f"Backup: {backup}")
    print(f"Schema version: {migrate(args.db)}")
    with connect(args.db) as conn:
        for portfolio in portfolios:
            save_portfolio(conn, portfolio)
            print(f"Imported {portfolio.portfolio_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
