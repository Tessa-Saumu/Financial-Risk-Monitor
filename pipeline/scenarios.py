"""Registered scenarios.

Add a scenario by writing one function that turns a ReviewContext into
ScenarioInputs, or raises ScenarioUnavailable(reason), and listing it in SCENARIOS.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from models.portfolio.scenarios import (EvaluationSettings, ScenarioDefinition, ScenarioInputs, ScenarioResult,
                                        evaluate_scenario, unavailable)
from pipeline.context import ReviewContext, ReviewSettings


@dataclass(frozen=True)
class Scenario:
    name: str
    scenario_type: str
    version: str
    method: str
    transform: Callable[[ReviewContext], ScenarioInputs]
    parameters: Mapping[str, float | str] = field(default_factory=dict)
    bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)

    def define(self, settings: ReviewSettings) -> ScenarioDefinition:
        return ScenarioDefinition(self.name, self.scenario_type, self.version, self.method, settings.horizon_days,
                                  settings.n_paths, settings.loss_threshold, self.parameters, self.bounds)


def baseline(ctx: ReviewContext) -> ScenarioInputs:
    """The current estimation window and weights, unchanged."""
    return ScenarioInputs(ctx.panel.window, ctx.weights)


SCENARIOS = [
    Scenario("baseline", "baseline", "1", "historical_bootstrap", baseline),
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
            results.append(evaluate_scenario(definition, scenario.transform(ctx), shared))
        except ValueError as exc:
            results.append(unavailable(definition, shared, str(exc)))
    return results
