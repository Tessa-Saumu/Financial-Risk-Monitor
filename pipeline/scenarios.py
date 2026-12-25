"""Registered scenarios.

Add a scenario by writing one function that turns a ReviewContext into
ScenarioInputs, or raises ScenarioUnavailable(reason), and listing it in SCENARIOS.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from config import BOND_SENSITIVITIES
from models.portfolio.replay import (COVID_CRASH, METHOD, RATE_SHOCK_2022, ReplayWindow, evaluate_replay,
                                     replay_inputs)
from models.portfolio.scenarios import (EvaluationSettings, ScenarioDefinition, ScenarioInputs, ScenarioResult,
                                        evaluate_scenario, unavailable)
from models.portfolio.stress import (BondSensitivity, raise_correlation, rate_shock,
                                     scale_volatility, varying_assets)
from pipeline.context import ReviewContext, ReviewSettings

VOLATILITY_FACTOR = 2.0
CORRELATION_MIXTURE = 0.5
RATE_SHOCK_BP = 100.0
BONDS = {ticker: BondSensitivity(**values) for ticker, values in BOND_SENSITIVITIES.items()}


@dataclass(frozen=True)
class Scenario:
    name: str
    scenario_type: str
    version: str
    method: str
    transform: Callable[[ReviewContext], ScenarioInputs]
    parameters: Mapping[str, float | str] = field(default_factory=dict)
    bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    evaluate: Callable[..., ScenarioResult] = evaluate_scenario
    horizon_days: int | None = None  # None uses the review setting
    n_paths: int | None = None

    def define(self, settings: ReviewSettings) -> ScenarioDefinition:
        return ScenarioDefinition(self.name, self.scenario_type, self.version, self.method,
                                  self.horizon_days or settings.horizon_days, self.n_paths or settings.n_paths,
                                  settings.loss_threshold, self.parameters, self.bounds)


def baseline(ctx: ReviewContext) -> ScenarioInputs:
    """The current estimation window and weights, unchanged."""
    return ScenarioInputs(ctx.panel.window, ctx.weights)


def double_volatility(ctx: ReviewContext) -> ScenarioInputs:
    returns = scale_volatility(ctx.panel.window, VOLATILITY_FACTOR)
    return ScenarioInputs(returns, ctx.weights, expected_direction="higher_volatility", assumptions={
        "mean": "unchanged", "volatility_multiplier": VOLATILITY_FACTOR,
        "covariance_multiplier": VOLATILITY_FACTOR ** 2})


def correlation_crisis(ctx: ReviewContext) -> ScenarioInputs:
    window = ctx.panel.window
    varying = varying_assets(window)
    affected = sum(ctx.weights[t] > 0 for t in varying) > 1
    return ScenarioInputs(
        raise_correlation(window, CORRELATION_MIXTURE), ctx.weights,
        expected_direction="higher_volatility" if affected else "unchanged",
        assumptions={"target": "(1 - k) * sample correlation + k * ones", "k": CORRELATION_MIXTURE,
                     "mean": "unchanged", "asset_volatility": "unchanged",
                     "constant_assets": sorted(set(window) - set(varying))})


def parallel_rate_shock(ctx: ReviewContext) -> ScenarioInputs:
    """A one-off repricing of supported bonds. Daily returns do not change."""
    impacts = rate_shock(ctx.weights, BONDS, RATE_SHOCK_BP)
    total = sum(impacts.values())
    held = {ticker for ticker, weight in ctx.weights.items() if weight > 0}
    return ScenarioInputs(
        ctx.panel.window, ctx.weights, one_off_return=total,
        expected_direction="lower_value" if total < 0 else "higher_value" if total > 0 else "unchanged",
        assumptions={
            "timing": "first simulated interval", "modelled_holdings": sorted(impacts),
            "modelled_weight": sum(ctx.weights[t] for t in impacts), "not_modelled": sorted(held - set(impacts)),
            "portfolio_impact_by_holding": impacts,
            "sensitivity_after_review_date": sorted(t for t in impacts if BONDS[t].as_of > ctx.as_of),
            "daily_metrics": "unchanged: volatility, VaR, CVaR, drawdown and score do not estimate a one-off shock",
            "path_metrics": "include the shock"})


def _rate_parameters() -> tuple[dict[str, float | str], dict[str, tuple[float, float]]]:
    """Shock size and bond metadata, so that a change to either gives a new scenario ID."""
    parameters: dict[str, float | str] = {"basis_points": RATE_SHOCK_BP}
    bounds = {"basis_points": (-300.0, 300.0)}
    for ticker, bond in BONDS.items():
        parameters |= {f"{ticker}_duration": bond.duration, f"{ticker}_convexity": bond.convexity,
                       f"{ticker}_as_of": bond.as_of, f"{ticker}_source": bond.source}
        bounds |= {f"{ticker}_duration": (0.0, 50.0), f"{ticker}_convexity": (0.0, 2000.0)}
    return parameters, bounds


def replay(name: str, window: ReplayWindow) -> Scenario:
    """The actual path of a past window under the selected weights."""
    return Scenario(name, "historical_replay", "1", METHOD,
                    lambda ctx: replay_inputs(ctx.panel, ctx.weights, window), window.parameters,
                    evaluate=evaluate_replay, horizon_days=window.listed_sessions - 1, n_paths=1)


SCENARIOS = [
    Scenario("baseline", "baseline", "1", "historical_bootstrap", baseline),
    Scenario("2x volatility", "synthetic", "1", "scaled_centred_returns", double_volatility,
             {"factor": VOLATILITY_FACTOR}, {"factor": (0, 5)}),
    Scenario("correlation crisis", "synthetic", "1", "correlation_mixture", correlation_crisis,
             {"k": CORRELATION_MIXTURE}, {"k": (0, 1)}),
    Scenario("parallel rate shock", "synthetic", "1", "duration_convexity", parallel_rate_shock, *_rate_parameters()),
    replay("COVID-19 crash replay", COVID_CRASH),
    replay("2022 rate-shock replay", RATE_SHOCK_2022),
]


def scenario_ids(settings: ReviewSettings) -> list[str]:
    """IDs of every registered scenario. They are part of the run ID."""
    ids = [scenario.define(settings).scenario_id for scenario in SCENARIOS]
    if len(set(ids)) != len(ids):
        raise ValueError("two registered scenarios have the same definition")
    return ids


def evaluate_scenarios(ctx: ReviewContext) -> list[ScenarioResult]:
    """Evaluate every registered scenario. One that cannot be calculated does not stop the others."""
    shared = EvaluationSettings(ctx.date, ctx.seed, ctx.panel.periods_per_year, ctx.panel.rules.min_observations,
                                ctx.portfolio.policy.limits)
    results = []
    for scenario in SCENARIOS:
        definition = scenario.define(ctx.settings)
        try:
            results.append(scenario.evaluate(definition, scenario.transform(ctx), shared))
        except ValueError as exc:
            results.append(unavailable(definition, shared, str(exc)))
    return results
