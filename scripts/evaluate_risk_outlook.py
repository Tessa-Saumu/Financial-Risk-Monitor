"""Compare the Prophet volatility model with simple baselines on held-out data.

Usage:
    python -m scripts.evaluate_risk_outlook --db database/financial_risk.db --out results.json
"""
import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

from config import ASSET_CLASS, DB_PATH
from database.connection import connect
from database.queries import latest_price_date, load_prices
from models.portfolio.outlook import BASELINES, HORIZON, Criteria, decide, predictions, score
from models.portfolio.panel import PanelRules, build_panel
from models.portfolio.risk import portfolio_returns
from models.prophet.volatility import prophet_volatility
from scripts.validate_portfolio import load_portfolio

SAMPLES = sorted(str(path) for path in Path("portfolios").glob("sample_*.json"))
CANDIDATE = "prophet"


def evaluate(db_path: str, files: list[str], as_of: str | None = None) -> dict:
    """Run every method on every portfolio and apply the acceptance criteria."""
    methods, rows, coverage = {**BASELINES, CANDIDATE: prophet_volatility}, [], {}
    with connect(db_path) as conn:
        as_of = as_of or latest_price_date(conn)
        prices = load_prices(conn, as_of)
    for portfolio in map(load_portfolio, files):
        weights = portfolio.holdings.weights
        panel = build_panel(prices, list(weights), ASSET_CLASS, as_of, PanelRules())
        returns = portfolio_returns(panel.returns, weights)
        found = predictions(portfolio.portfolio_id, returns, panel.periods_per_year, methods)
        rows += found
        coverage[portfolio.portfolio_id] = {"intervals": len(returns), "source_fingerprint": panel.fingerprint} | {
            split: {"origins": len(days), "first_origin": min(days), "last_origin": max(days),
                    "last_target": max(r["target_end"] for r in found if r["split"] == split)}
            for split in ("validation", "test")
            for days in [{r["origin"] for r in found if r["split"] == split}]}
    scores = score(rows)
    return {"as_of": as_of, "horizon_intervals": HORIZON, "criteria": asdict(Criteria()), "coverage": coverage,
            "scores": scores, "decision": decide(scores, CANDIDATE), "predictions": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the risk outlook.")
    parser.add_argument("--db", default=DB_PATH)
    parser.add_argument("--out", required=True, help="results JSON")
    parser.add_argument("--as-of")
    parser.add_argument("--portfolio", nargs="*", default=SAMPLES, help="portfolio files")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    result = evaluate(args.db, args.portfolio, args.as_of)
    Path(args.out).write_text(json.dumps(result, indent=1, default=lambda day: day.strftime("%Y-%m-%d")),
                              encoding="utf-8")
    print(json.dumps({"scores": result["scores"], "decision": result["decision"]}, indent=1))
    print(f"{len(result['predictions'])} forecasts in {time.perf_counter() - started:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
