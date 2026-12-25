"""Search for a small allocation change that would meet every policy limit.

The result is a hypothetical candidate for you to review, not a recommendation.

Usage:
    python -m scripts.find_allocation --portfolio sample_concentrated --allow TLT GLD --max-turnover 0.5
    python -m scripts.find_allocation --portfolio sample_concentrated --freeze AAPL --bound QQQ=0.1:0.4
"""
import argparse
import sys

from config import DB_PATH
from database.connection import connect
from database.migrations import migrate
from database.queries import latest_run
from models.portfolio.heuristic import SearchConstraints
from pipeline.allocation import load_base_review, search_allocation
from scripts.evaluate_allocation import report


def _bound(text: str) -> tuple[str, tuple[float, float]]:
    ticker, _, limits = text.partition("=")
    low, _, high = limits.partition(":")
    return ticker, (float(low), float(high))


def main(argv: list[str] | None = None) -> int:
    defaults = SearchConstraints(())
    parser = argparse.ArgumentParser(description="Search for an allocation within policy.")
    parser.add_argument("--portfolio", required=True)
    parser.add_argument("--allow", nargs="*", default=[], help="assets to consider besides current holdings")
    parser.add_argument("--freeze", nargs="*", default=[], help="holdings that must keep their weight")
    parser.add_argument("--bound", nargs="*", type=_bound, default=[], metavar="TICKER=LOW:HIGH")
    parser.add_argument("--step", type=float, default=defaults.step)
    parser.add_argument("--max-turnover", type=float, default=defaults.max_turnover)
    parser.add_argument("--max-evaluations", type=int, default=defaults.max_evaluations)
    parser.add_argument("--db", default=DB_PATH)
    args = parser.parse_args(argv)
    try:
        migrate(args.db)
        with connect(args.db) as conn:
            run_id = latest_run(conn, args.portfolio)
            allowed = sorted({*load_base_review(conn, run_id).weights, *args.allow})
            result, outcome = search_allocation(conn, run_id, SearchConstraints(
                tuple(allowed), args.step, args.max_turnover, args.max_evaluations,
                frozen=tuple(sorted(args.freeze)), bounds=dict(args.bound)))
    except (LookupError, ValueError) as exc:
        print(f"Search not run. {exc}")
        return 1
    print(f"Search: {result.status} after {result.evaluations} evaluations. {result.reason}".rstrip())
    if outcome:
        print(report(outcome))
    return int(result.status == "invalid_constraints")


if __name__ == "__main__":
    sys.exit(main())
