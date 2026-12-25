"""Test a proposed allocation against a portfolio's latest review. Real holdings never change.

Usage:
    python -m scripts.evaluate_allocation request.json --portfolio sample_concentrated

Request file:
    {"name": "Halve bitcoin into bonds", "mode": "relative_change",
     "changes": {"BTC-USD": -0.5}, "funding": {"rule": "tickers", "shares": {"TLT": 1.0}}}
"""
import argparse
import json
import sys
from pathlib import Path

from config import DB_PATH
from database.connection import connect
from database.migrations import migrate
from database.queries import latest_run
from models.portfolio.allocation import AllocationError, AllocationRequest, parse_request
from pipeline.allocation import AllocationOutcome, evaluate_allocation


def _no_duplicates(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise AllocationError(["file: contains a repeated name or ticker"])
    return result


def load_request(path: str | Path) -> AllocationRequest:
    try:
        return parse_request(json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_no_duplicates))
    except json.JSONDecodeError as exc:
        raise AllocationError([f"file: invalid JSON at line {exc.lineno}: {exc.msg}"]) from exc


def report(result: AllocationOutcome) -> str:
    a, before, after = result.allocation, result.baseline, result.candidate
    lines = [f"What-if '{after.definition.name}' {after.definition.scenario_id} on review {result.run_id}"
             f"{'' if result.is_new else ' (already stored)'}", "", "Ticker      Current  Proposed  Effective"]
    lines += [f"{t:<10} {a.current[t]:>8.2%} {a.proposed[t]:>9.2%} {a.effective[t]:>10.2%}" for t in a.effective]
    lines += [f"Turnover {a.turnover:.2%}", "", "Limit                      Before      After      Limit  Status"]
    old = {c.limit_name: c for c in before.checks}

    def number(value: float | None) -> str:
        return "unknown" if value is None else f"{value:.4f}"

    lines += [f"{c.limit_name:<24} {number(old[c.limit_name].current_value):>8} {number(c.current_value):>10} "
              f"{c.policy_limit:>10.4f}  {c.status}" for c in after.checks]
    return "\n".join([*lines, "", f"Outcome: {result.outcome}. Hypothetical only; holdings are unchanged."])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate a what-if allocation.")
    parser.add_argument("request")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--portfolio", help="use this portfolio's latest review")
    target.add_argument("--run", help="use this review")
    parser.add_argument("--db", default=DB_PATH)
    args = parser.parse_args(argv)
    try:
        request = load_request(args.request)
        migrate(args.db)
        with connect(args.db) as conn:
            print(report(evaluate_allocation(conn, args.run or latest_run(conn, args.portfolio), request)))
    except (LookupError, ValueError, OSError) as exc:
        for error in getattr(exc, "errors", [str(exc)]):
            print(f"Not evaluated. {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
