"""Calculation stages. Each takes a ReviewContext and returns rows per table.

Add a stage by writing a function and listing it in STAGES.
"""
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass

import pandas as pd

from models.monte_carlo.simulation import bootstrap_paths, path_statistics
from models.portfolio import outlook
from models.portfolio.changes import MEANINGFUL_RISE, is_meaningful_rise, risk_changes
from models.portfolio.diversification import METHOD_VERSION, deterioration
from models.portfolio.events import Signal, update_events
from models.portfolio.macro import AVAILABILITY_BASIS, CLASSIFIER_VERSION
from models.portfolio.panel import correlation
from models.portfolio.policy import RULE_VERSION, evaluate, policy_values
from models.portfolio.regimes import BASIS, RULE_VERSION as REGIME_RULE_VERSION
from pipeline.context import ReviewContext

Rows = dict[str, list[dict]]


@dataclass(frozen=True)
class Stage:
    name: str
    run: Callable[[ReviewContext], Rows]
    required: bool = True


def portfolio_risk(ctx: ReviewContext) -> Rows:
    current = "replay" if ctx.is_hypothetical else "snapshot"
    return {"portfolio_risk": [
        {"date": day, "basis": current if day == ctx.date else "replay", **metrics.as_row()}
        for day, metrics in ctx.history.items()]}


def asset_risk(ctx: ReviewContext) -> Rows:
    return {"asset_risk": [
        {"ticker": ticker, "date": day, **metrics.as_row()}
        for ticker, history in ctx.asset_history.items() for day, metrics in history.items()]}


def risk_attribution(ctx: ReviewContext) -> Rows:
    return {"risk_contributions": [c.as_row() for c in ctx.contributions]}


def diversification_history(ctx: ReviewContext) -> Rows:
    estimation, rolling = ctx.panel.window, ctx.panel.returns.tail(ctx.settings.diversification.window)
    rows = [{"date": ctx.date, "window": len(estimation), **ctx.diversification.as_row()}]
    rows += [{"date": day, "window": len(rolling), **value.as_row()}
             for day, value in ctx.rolling_diversification.items()]
    return {"diversification": rows,
            "correlations": _correlation_rows(ctx.date, estimation) + _correlation_rows(ctx.date, rolling)}


def _correlation_rows(day: str, returns: pd.DataFrame) -> list[dict]:
    matrix = correlation(returns)
    return [{"date": day, "window": len(returns), "ticker_a": a, "ticker_b": b,
             "correlation": None if pd.isna(value) else float(value), "sample_count": len(returns),
             "status": "undefined" if pd.isna(value) else "ok"}
            for a, row in matrix.iterrows() for b, value in row.items()]


def _diversification_signals(ctx: ReviewContext) -> list[Signal]:
    results = deterioration(ctx.rolling_diversification, ctx.settings.diversification)
    return [Signal("diversification", "portfolio", metric, r["triggered"], "medium", METHOD_VERSION,
                   {"current_value": r["current_value"], "lookback_change": r["change"]})
            for metric, r in results.items()]


def policy_and_events(ctx: ReviewContext) -> Rows:
    checks = evaluate(policy_values(ctx.metrics, ctx.weights, ctx.diversification.effective_bets), ctx.portfolio.policy.limits)
    changes = risk_changes("portfolio", ctx.history, ctx.date)
    for ticker, history in ctx.asset_history.items():
        changes += risk_changes(ticker, history, ctx.date)
    by_metric = {row["metric"]: row for row in changes if row["subject"] == "portfolio"}
    signals = [
        Signal("policy_breach", "portfolio", check.metric, None if check.status == "unknown" else check.status == "breach",
               check.severity, RULE_VERSION, {**by_metric.get(check.metric, {}), **check.as_row()})
        for check in checks
    ] + [
        Signal("risk_increase", row["subject"], row["metric"], is_meaningful_rise(row), "medium", RULE_VERSION, row)
        for row in changes if row["metric"] in MEANINGFUL_RISE
    ] + _diversification_signals(ctx)
    events = update_events(ctx.portfolio.portfolio_id, ctx.date, signals,
                           ctx.previous.events if ctx.previous else (), ctx.previous is not None)
    return {"policy_checks": [c.as_row() for c in checks], "risk_changes": changes, "risk_events": events}


def simulation(ctx: ReviewContext) -> Rows:
    s = ctx.settings
    growth = bootstrap_paths(ctx.window_returns, s.n_paths, s.horizon_days, ctx.seed)
    return {"simulation_summaries": [{
        "scenario_id": "baseline", "origin_date": ctx.date, "n_paths": s.n_paths, "horizon_days": s.horizon_days,
        "loss_threshold": s.loss_threshold, **path_statistics(growth, s.loss_threshold)}]}


def macro_context(ctx: ReviewContext) -> Rows:
    return {"macro_context": [
        {**asdict(regime), "inputs": json.dumps([asdict(o) for o in regime.inputs]),
         "availability_basis": AVAILABILITY_BASIS, "classifier_version": CLASSIFIER_VERSION}
        for regime in ctx.macro.classify(ctx.as_of)]}


def similar_regimes(ctx: ReviewContext) -> Rows:
    summary = asdict(ctx.similar_regimes)
    episodes = summary.pop("episodes")
    return {
        "regime_summaries": [{
            **summary, "components": json.dumps(summary["components"]), "left_out": json.dumps(summary["left_out"]),
            "basis": BASIS, "availability_basis": AVAILABILITY_BASIS, "classifier_version": CLASSIFIER_VERSION,
            "rule_version": REGIME_RULE_VERSION}],
        "regime_episodes": [{"episode": i, **row} for i, row in enumerate(episodes, 1)]}


def risk_outlook(ctx: ReviewContext) -> Rows:
    result = outlook.risk_outlook(ctx.returns, ctx.panel.periods_per_year, outlook.VALIDATED_METHOD)
    return {"risk_outlook": [result.as_row()]}


STAGES = [
    Stage("portfolio risk", portfolio_risk),
    Stage("asset risk", asset_risk),
    Stage("risk attribution", risk_attribution),
    Stage("diversification", diversification_history),
    Stage("policy and events", policy_and_events),
    Stage("simulation", simulation),
    Stage("macro context", macro_context, required=False),
    Stage("similar regimes", similar_regimes, required=False),
    Stage("risk outlook", risk_outlook, required=False),
]
