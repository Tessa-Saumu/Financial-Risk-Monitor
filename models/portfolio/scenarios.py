"""Scenario contract and the one evaluator used by the baseline and every scenario."""
import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from models.monte_carlo.simulation import bootstrap_paths, path_statistics
from models.portfolio.attribution import Contribution, attribute
from models.portfolio.definition import validate_weights
from models.portfolio.diversification import Diversification, diversification
from models.portfolio.panel import covariance
from models.portfolio.policy import PolicyCheck, evaluate, policy_values
from models.portfolio.risk import RiskMetrics, compute_metrics, portfolio_returns

MAX_PATHS = 100_000
MAX_HORIZON_DAYS = 252
PERCENTILES = (5, 25, 50, 75, 95)
SAMPLE_PATHS = 20

Rows = dict[str, list[dict]]


class ScenarioUnavailable(ValueError):
    """The scenario cannot be calculated. The message is stored as the reason."""


def _in_range(value, low: float, high: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and low <= value <= high)


@dataclass(frozen=True)
class ScenarioDefinition:
    """What is calculated. Every numeric parameter needs an inclusive (low, high) bound."""
    name: str
    scenario_type: str
    version: str
    method: str
    horizon_days: int
    n_paths: int
    loss_threshold: float
    parameters: Mapping[str, float | str] = field(default_factory=dict)
    bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)

    def __post_init__(self):
        errors = [f"{f}: must be non-empty text" for f in ("name", "scenario_type", "version", "method")
                  if not isinstance(getattr(self, f), str) or not getattr(self, f).strip()]
        for f, limit in (("horizon_days", MAX_HORIZON_DAYS), ("n_paths", MAX_PATHS)):
            value = getattr(self, f)
            if not isinstance(value, int) or not _in_range(value, 1, limit):
                errors.append(f"{f}: must be a whole number from 1 to {limit}, got {value!r}")
        if not _in_range(self.loss_threshold, 0, 1):
            errors.append(f"loss_threshold: must be from 0 to 1, got {self.loss_threshold!r}")
        for key, value in self.parameters.items():
            if isinstance(value, str):
                continue
            if key not in self.bounds:
                errors.append(f"parameters.{key}: has no bounds")
            elif not _in_range(value, *self.bounds[key]):
                errors.append(f"parameters.{key}: must be from {self.bounds[key][0]} to {self.bounds[key][1]}, "
                              f"got {value!r}")
        if errors:
            raise ValueError("; ".join(errors))

    @property
    def scenario_id(self) -> str:
        """Content hash of everything that defines the calculation."""
        content = {k: v for k, v in asdict(self).items() if k != "bounds"}
        return f"s-{hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:12]}"


@dataclass(frozen=True)
class ScenarioInputs:
    """Transformed asset returns (one column per holding) and the weights applied to them."""
    returns: pd.DataFrame
    weights: Mapping[str, float]
    one_off_return: float = 0.0  # portfolio return applied once, in the first simulated interval
    assumptions: Mapping[str, object] = field(default_factory=dict)
    expected_direction: str | None = None


@dataclass(frozen=True)
class EvaluationSettings:
    """Shared by the baseline and every scenario of one review, so results are comparable."""
    origin: str
    seed: int
    periods_per_year: int
    min_observations: int
    limits: Mapping[str, float]


@dataclass(frozen=True)
class ScenarioResult:
    """metrics are daily risk; statistics, bands and paths are over the simulation horizon."""
    definition: ScenarioDefinition
    seed: int
    origin: str
    status: str  # ok or unavailable
    reason: str | None = None
    window_start: str | None = None
    window_end: str | None = None
    weights: Mapping[str, float] = field(default_factory=dict)
    metrics: RiskMetrics | None = None
    checks: tuple[PolicyCheck, ...] = ()
    contributions: tuple[Contribution, ...] = ()
    diversification: Diversification | None = None
    statistics: Mapping[str, float] = field(default_factory=dict)
    bands: tuple[dict, ...] = ()
    paths: tuple[dict, ...] = ()
    one_off_return: float = 0.0
    assumptions: Mapping[str, object] = field(default_factory=dict)
    expected_direction: str | None = None

    def as_rows(self) -> Rows:
        """Rows per table. An unavailable scenario has only its scenarios row."""
        d, m, key = self.definition, self.metrics, {"scenario_id": self.definition.scenario_id}
        rows = {"scenarios": [{
            **key, "scenario_name": d.name, "scenario_type": d.scenario_type, "scenario_version": d.version,
            "method": d.method, "parameters": json.dumps(dict(d.parameters), sort_keys=True), "seed": self.seed,
            "n_paths": d.n_paths, "horizon_days": d.horizon_days,
            "window_start": self.window_start, "window_end": self.window_end,
            "portfolio_volatility": m and m.volatility, "portfolio_var": m and m.var_95,
            "portfolio_cvar": m and m.cvar_95, "portfolio_drawdown": m and m.max_drawdown,
            "risk_score": m and m.risk_score,
            "effective_bets": self.diversification and self.diversification.effective_bets, "status": self.status, "reason": self.reason}]}
        if self.status != "ok":
            return rows
        return {
            **rows,
            "simulation_summaries": [{
                **key, "origin_date": self.origin, "n_paths": d.n_paths, "horizon_days": d.horizon_days,
                "loss_threshold": d.loss_threshold, **self.statistics}],
            "scenario_weights": [{**key, "ticker": t, "weight": w} for t, w in self.weights.items()],
            "scenario_policy_checks": [{**key, **c.as_row()} for c in self.checks],
            "scenario_contributions": [{**key, **c.as_row()} for c in self.contributions],
            "scenario_bands": [{**key, **row} for row in self.bands],
            "scenario_paths": [{**key, **row} for row in self.paths],
            "scenario_assumptions": [{
                **key, "one_off_return": self.one_off_return, "expected_direction": self.expected_direction,
                "assumptions": json.dumps(dict(self.assumptions), sort_keys=True)}] if self.assumptions else [],
        }


def path_dates(origin: str, horizon_days: int, periods_per_year: int) -> list[str]:
    """The origin (step 0), then one date per step: weekdays, or every day for a crypto-only portfolio."""
    start = pd.Timestamp(origin)
    freq = "D" if periods_per_year == 365 else "B"
    later = pd.date_range(start + pd.Timedelta(days=1), periods=horizon_days, freq=freq)
    return [day.strftime("%Y-%m-%d") for day in [start, *later]]


def _path_rows(growth: np.ndarray, dates: list[str]) -> tuple[tuple[dict, ...], tuple[dict, ...]]:
    """Percentile bands of all paths and the first few paths, as growth of 1.0."""
    full = np.column_stack([np.ones(len(growth)), growth])
    bands = np.percentile(full, PERCENTILES, axis=0)
    steps = list(enumerate(dates))
    return (
        tuple({"percentile": p, "step": i, "date": day, "value": float(bands[row, i])}
              for row, p in enumerate(PERCENTILES) for i, day in steps),
        tuple({"path_id": p, "step": i, "date": day, "value": float(full[p, i])}
              for p in range(min(SAMPLE_PATHS, len(full))) for i, day in steps))


def _check_inputs(inputs: ScenarioInputs) -> None:
    errors = validate_weights(list(inputs.weights.items()), list(inputs.returns.columns))
    values = inputs.returns.to_numpy(dtype=float)
    if not np.isfinite(values).all():
        errors.append("returns: contain missing or infinite values")
    elif (values <= -1).any():
        errors.append("returns: contain a loss of 100% or more")
    if not math.isfinite(inputs.one_off_return) or inputs.one_off_return <= -1:
        errors.append("one_off_return: must be finite and above -100%")
    if errors:
        raise ScenarioUnavailable("; ".join(errors))


def evaluate_scenario(definition: ScenarioDefinition, inputs: ScenarioInputs,
                      settings: EvaluationSettings) -> ScenarioResult:
    """Every metric of one scenario, with the baseline's functions and calibration.

    The same seed and number of observations give common random draws. Holdings
    are never dropped or renormalized. Raises ValueError if it cannot be valid.
    """
    _check_inputs(inputs)
    returns = portfolio_returns(inputs.returns, inputs.weights)
    metrics = compute_metrics(returns, settings.periods_per_year, settings.min_observations)
    if metrics.status != "ok":
        raise ScenarioUnavailable(f"only {len(returns)} returns; {settings.min_observations} are required")
    cov = covariance(inputs.returns, settings.periods_per_year)
    spread = diversification(inputs.weights, cov)
    growth = bootstrap_paths(returns, definition.n_paths, definition.horizon_days, settings.seed)
    growth = growth * (1 + inputs.one_off_return)
    bands, paths = _path_rows(growth, path_dates(settings.origin, definition.horizon_days, settings.periods_per_year))
    return ScenarioResult(
        definition, settings.seed, settings.origin, "ok",
        window_start=returns.index[0].strftime("%Y-%m-%d"), window_end=returns.index[-1].strftime("%Y-%m-%d"),
        weights=dict(inputs.weights), metrics=metrics,
        checks=tuple(evaluate(policy_values(metrics, inputs.weights, spread.effective_bets), settings.limits)),
        contributions=tuple(attribute(inputs.weights, cov)),
        statistics=path_statistics(growth, definition.loss_threshold), bands=bands, paths=paths, diversification=spread,
        one_off_return=inputs.one_off_return, assumptions=inputs.assumptions,
        expected_direction=inputs.expected_direction)


def unavailable(definition: ScenarioDefinition, settings: EvaluationSettings, reason: str) -> ScenarioResult:
    return ScenarioResult(definition, settings.seed, settings.origin, "unavailable", reason)
