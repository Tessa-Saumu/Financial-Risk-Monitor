"""Replay the actual joint returns of a past window under the selected weights.

This is hypothetical. It does not mean the user held this allocation then.
"""
from collections.abc import Mapping
from dataclasses import dataclass

import pandas as pd

from models.portfolio.attribution import attribute
from models.portfolio.diversification import diversification
from models.portfolio.panel import ReturnPanel, covariance
from models.portfolio.policy import evaluate, policy_values
from models.portfolio.risk import RiskMetrics, compute_metrics, loss, portfolio_returns, wealth
from models.portfolio.scenarios import (EvaluationSettings, Rows, ScenarioDefinition, ScenarioInputs, ScenarioResult,
                                        ScenarioUnavailable, check_inputs)
from models.risk_metrics import max_drawdown

METHOD = "historical_replay"
BASIS = "actual_path_hypothetical_allocation"
COMPARABILITY = "matched_length_only"
MAX_DATES_IN_REASON = 5


@dataclass(frozen=True)
class ReplayWindow:
    """Both price dates are included. The first return is from the start close to the next close."""
    start: str
    end: str
    listed_sessions: int  # exchange sessions from start to end, both included
    rationale: str

    @property
    def parameters(self) -> dict[str, str]:
        return {"price_start": self.start, "price_end": self.end, "endpoints": "both price dates included",
                "listed_sessions": str(self.listed_sessions), "basis": BASIS, "rationale": self.rationale}


COVID_CRASH = ReplayWindow("2020-02-19", "2020-03-23", 24, "S&P 500 closing peak to closing trough")
RATE_SHOCK_2022 = ReplayWindow("2022-01-03", "2022-10-12", 196,
                               "S&P 500 closing peak to closing trough while the Federal Reserve raised rates")


@dataclass(frozen=True, kw_only=True)
class ReplayInputs(ScenarioInputs):
    """recent holds the latest returns of the review, with the same number of intervals if available."""
    start: str
    recent: pd.DataFrame


@dataclass(frozen=True)
class ReplayResult(ScenarioResult):
    summary: Mapping[str, object] | None = None
    path: tuple[dict, ...] = ()
    assets: tuple[dict, ...] = ()

    def as_rows(self) -> Rows:
        rows = super().as_rows()
        del rows["simulation_summaries"]  # nothing is simulated
        key = {"scenario_id": self.definition.scenario_id}
        rows["scenarios"][0]["horizon_days"] = self.summary["return_count"]
        return {**rows, "scenario_replays": [{**key, **self.summary}],
                "scenario_replay_path": [{**key, **row} for row in self.path],
                "scenario_replay_assets": [{**key, **row} for row in self.assets]}


def _dates(days) -> str:
    shown = ", ".join(d.strftime("%Y-%m-%d") for d in days[:MAX_DATES_IN_REASON])
    return shown + (f" and {len(days) - MAX_DATES_IN_REASON} more" if len(days) > MAX_DATES_IN_REASON else "")


def replay_inputs(panel: ReturnPanel, weights: Mapping[str, float], window: ReplayWindow) -> ReplayInputs:
    """Returns inside the window. Refuses the window unless every holding has every price."""
    start, end = pd.Timestamp(window.start), pd.Timestamp(window.end)
    prices = panel.prices.loc[start:end]
    if panel.calendar == "crypto_daily":
        prices = prices.reindex(pd.date_range(start, end))
        expected = len(prices)
    else:
        prices = prices.reindex(prices.index.union([start, end]))
        expected = window.listed_sessions
    gaps = [f"{t} ({_dates(prices.index[prices[t].isna()])})" for t in prices if prices[t].isna().any()]
    if gaps:
        raise ScenarioUnavailable(f"incomplete prices from {window.start} to {window.end}: {'; '.join(gaps)}")
    if len(prices) != expected:
        raise ScenarioUnavailable(f"{len(prices)} market dates from {window.start} to {window.end} for "
                                  f"{', '.join(prices)}; {expected} are expected")
    returns = panel.returns
    inside = returns[(returns.index > start) & (returns.index <= end)]
    return ReplayInputs(inside, weights, start=window.start, recent=returns.tail(len(inside)))


def _path_metrics(returns: pd.Series, settings: EvaluationSettings) -> RiskMetrics:
    """All metrics, or only the drawdowns when there are too few returns to estimate the others."""
    metrics = compute_metrics(returns, settings.periods_per_year, settings.min_observations)
    if metrics.status == "ok":
        return metrics
    drawdown = max_drawdown(wealth(returns))
    return RiskMetrics(None, None, None, float(drawdown.iloc[-1]), float(drawdown.min()), None, len(returns),
                       metrics.status)


def asset_results(returns: pd.DataFrame, weights: Mapping[str, float]) -> tuple[dict, ...]:
    """Return of each asset and its share of the replay return.

    Contribution is the sum of weight x return x portfolio value before the
    interval, so contributions add up to the cumulative portfolio return.
    """
    before = wealth(portfolio_returns(returns, weights)).to_numpy()[:-1]
    return tuple({"ticker": t, "weight": weights[t], "cumulative_return": float((1 + r).prod() - 1),
                  "return_contribution": float((weights[t] * r.to_numpy() * before).sum())}
                 for t, r in returns.items())


def _matched(inputs: ReplayInputs) -> dict:
    """The same allocation over the latest window of the same length, or NULLs if history is too short."""
    recent, complete = inputs.recent, len(inputs.recent) == len(inputs.returns)
    value = wealth(portfolio_returns(recent, inputs.weights))
    return {"matched_first_return": recent.index[0].strftime("%Y-%m-%d") if complete else None,
            "matched_end": recent.index[-1].strftime("%Y-%m-%d") if complete else None,
            "matched_cumulative_return": float(value.iloc[-1] - 1) if complete else None,
            "matched_max_drawdown": float(max_drawdown(value).min()) if complete else None}


def evaluate_replay(definition: ScenarioDefinition, inputs: ReplayInputs,
                    settings: EvaluationSettings) -> ReplayResult:
    """Metrics of the actual path, rebalanced to the weights every interval. Nothing is resampled."""
    check_inputs(inputs)
    returns = portfolio_returns(inputs.returns, inputs.weights)
    metrics, value = _path_metrics(returns, settings), wealth(returns)
    estimated = metrics.status == "ok"
    cov = covariance(inputs.returns, settings.periods_per_year) if estimated else None
    spread = diversification(inputs.weights, cov) if estimated else None
    values = {**policy_values(metrics, inputs.weights, spread and spread.effective_bets),
              "drawdown_loss": loss(metrics.max_drawdown)}
    days = [inputs.start, *returns.index.strftime("%Y-%m-%d")]
    summary = {
        "basis": BASIS, "price_start": inputs.start, "first_return_date": days[1], "price_end": days[-1],
        "return_count": len(returns), "cumulative_return": float(value.iloc[-1] - 1),
        "max_drawdown": metrics.max_drawdown, "metrics_status": metrics.status,
        "metrics_reason": None if estimated else
        f"only {len(returns)} returns; {settings.min_observations} are required for volatility, VaR, CVaR, "
        "score, risk contributions and effective bets",
        "comparability": COMPARABILITY, **_matched(inputs)}
    return ReplayResult(
        definition, settings.seed, settings.origin, "ok", window_start=days[1], window_end=days[-1],
        weights=dict(inputs.weights), metrics=metrics, checks=tuple(evaluate(values, settings.limits)),
        contributions=tuple(attribute(inputs.weights, cov)) if estimated else (), diversification=spread,
        summary=summary, assets=asset_results(inputs.returns, inputs.weights),
        path=tuple({"step": i, "date": d, "value": float(v), "drawdown": float(f)}
                   for i, (d, v, f) in enumerate(zip(days, value, max_drawdown(value)))))
