"""Calculation stages. Each takes a ReviewContext and returns rows per table.

Add a stage by writing a function and listing it in STAGES.
"""
from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from models.monte_carlo.simulation import bootstrap_paths, path_statistics
from models.portfolio.risk import rolling_metrics
from pipeline.context import ReviewContext

Rows = dict[str, list[dict]]


@dataclass(frozen=True)
class Stage:
    name: str
    run: Callable[[ReviewContext], Rows]
    required: bool = True


def _history(ctx: ReviewContext, returns: pd.Series, days: int) -> list[dict]:
    rules = ctx.panel.rules
    history = rolling_metrics(returns, ctx.panel.periods_per_year, rules.window, rules.min_observations, days)
    return [{"date": day.strftime("%Y-%m-%d"), **metrics.as_row()} for day, metrics in history.items()]


def portfolio_risk(ctx: ReviewContext) -> Rows:
    rows = _history(ctx, ctx.returns, ctx.settings.history_days)
    current = "replay" if ctx.is_hypothetical else "snapshot"
    return {"portfolio_risk": [{**row, "basis": current if row["date"] == ctx.date else "replay"} for row in rows]}


def asset_risk(ctx: ReviewContext) -> Rows:
    return {"asset_risk": [
        {"ticker": ticker, **row}
        for ticker, returns in ctx.panel.returns.items()
        for row in _history(ctx, returns, ctx.settings.asset_history_days)]}


def simulation(ctx: ReviewContext) -> Rows:
    s = ctx.settings
    growth = bootstrap_paths(ctx.window_returns, s.n_paths, s.horizon_days, ctx.seed)
    return {"simulation_summaries": [{
        "scenario_id": "baseline", "origin_date": ctx.date, "n_paths": s.n_paths, "horizon_days": s.horizon_days,
        "loss_threshold": s.loss_threshold, **path_statistics(growth, s.loss_threshold)}]}


STAGES = [
    Stage("portfolio risk", portfolio_risk),
    Stage("asset risk", asset_risk),
    Stage("simulation", simulation),
]
