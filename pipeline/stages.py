"""Calculation stages. Each takes a ReviewContext and returns rows per table.

Add a stage by writing a function and listing it in STAGES.
"""
from collections.abc import Callable
from dataclasses import dataclass

from models.portfolio.changes import MEANINGFUL_RISE, is_meaningful_rise, risk_changes
from models.portfolio.events import Signal, update_events
from models.portfolio.policy import RULE_VERSION, evaluate, policy_values
from pipeline.context import ReviewContext
from pipeline.scenarios import evaluate_scenarios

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


def policy_and_events(ctx: ReviewContext) -> Rows:
    checks = evaluate(policy_values(ctx.metrics, ctx.weights), ctx.portfolio.policy.limits)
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
    ]
    events = update_events(ctx.portfolio.portfolio_id, ctx.date, signals,
                           ctx.previous.events if ctx.previous else (), ctx.previous is not None)
    return {"policy_checks": [c.as_row() for c in checks], "risk_changes": changes, "risk_events": events}


def scenarios(ctx: ReviewContext) -> Rows:
    rows: Rows = {}
    for result in evaluate_scenarios(ctx):
        for table, table_rows in result.as_rows().items():
            rows.setdefault(table, []).extend(table_rows)
    return rows


STAGES = [
    Stage("portfolio risk", portfolio_risk),
    Stage("asset risk", asset_risk),
    Stage("risk attribution", risk_attribution),
    Stage("policy and events", policy_and_events),
    Stage("scenarios", scenarios, required=False),
]
