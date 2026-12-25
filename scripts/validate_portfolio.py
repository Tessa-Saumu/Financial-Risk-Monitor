"""Validate portfolio files without touching the database.

Usage:
    python -m scripts.validate_portfolio portfolios/sample_diversified.json
"""
import argparse
import json
import sys
from pathlib import Path

from config import TICKERS
from models.portfolio.definition import Portfolio, PortfolioConfigError, parse_portfolio


def _no_duplicates(pairs: list[tuple]) -> dict:
    names = [name for name, _ in pairs]
    if repeated := sorted({name for name in names if names.count(name) > 1}):
        raise PortfolioConfigError([f"file: {name} is given more than once in one object" for name in repeated])
    return dict(pairs)


def load_portfolio(path: str | Path) -> Portfolio:
    """Read and validate one portfolio file."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_no_duplicates)
    except json.JSONDecodeError as exc:
        raise PortfolioConfigError([f"file: invalid JSON at line {exc.lineno}: {exc.msg}"]) from exc
    return parse_portfolio(raw, TICKERS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate portfolio files.")
    parser.add_argument("files", nargs="+")
    failed = False
    for path in parser.parse_args(argv).files:
        try:
            portfolio = load_portfolio(path)
        except (PortfolioConfigError, OSError) as exc:
            failed = True
            print(f"INVALID {path}")
            for error in getattr(exc, "errors", [str(exc)]):
                print(f"  - {error}")
        else:
            print(f"VALID {path}: {portfolio.portfolio_id} "
                  f"holdings={portfolio.holdings.version} policy={portfolio.policy.version}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
