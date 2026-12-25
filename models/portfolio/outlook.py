"""Forecast the volatility of the next 21 intervals, and test whether a method deserves to be shown.

Every value is an annualized volatility (a fraction). Forecasts see returns up
to their origin only.
"""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

HORIZON = 21
MIN_HISTORY = 252
BAND = 0.80
EWMA_DECAY = 0.94
OUTLOOK_VERSION = "outlook-1"
UNAVAILABLE = "validated forward risk outlook unavailable"

Forecast = Callable[[pd.Series, int], float]


def realized_volatility(returns: pd.Series, periods_per_year: int) -> float:
    return float(returns.std() * np.sqrt(periods_per_year))


def _ewma(returns: pd.Series, periods_per_year: int) -> float:
    ages = np.arange(len(returns))[::-1]
    return float(np.sqrt(np.average(returns.to_numpy() ** 2, weights=EWMA_DECAY ** ages) * periods_per_year))


BASELINES: dict[str, Forecast] = {
    "trailing_21": lambda returns, periods: realized_volatility(returns.tail(21), periods),
    "trailing_63": lambda returns, periods: realized_volatility(returns.tail(63), periods),
    "ewma": _ewma,
    "long_run": realized_volatility,
}


# Evaluation

@dataclass(frozen=True)
class Splits:
    """Origin positions. The origin is the last interval a forecast can see."""
    validation: tuple[int, ...]
    test: tuple[int, ...]


def chronological_splits(n: int, train: float = 0.4, validation: float = 0.2) -> Splits:
    """Origins HORIZON apart, so targets never overlap, with a HORIZON gap between splits."""
    first = max(MIN_HISTORY, int(n * train)) - 1
    boundary = int(n * (train + validation))
    validating = tuple(range(first, boundary - HORIZON, HORIZON))
    if not validating:
        raise ValueError(f"{n} intervals are too few to evaluate")
    testing = tuple(range(validating[-1] + 2 * HORIZON, n - HORIZON, HORIZON))
    if not testing:
        raise ValueError(f"{n} intervals are too few to evaluate")
    return Splits(validating, testing)


def predictions(portfolio: str, returns: pd.Series, periods_per_year: int,
                methods: Mapping[str, Forecast]) -> list[dict]:
    """One row per split, origin and method."""
    splits, rows = chronological_splits(len(returns)), []
    for split, origins in (("validation", splits.validation), ("test", splits.test)):
        for origin in origins:
            past = returns.iloc[:origin + 1]
            target = returns.iloc[origin + 1:origin + 1 + HORIZON]
            shared = {"portfolio": portfolio, "split": split, "origin": past.index[-1],
                      "target_start": target.index[0], "target_end": target.index[-1],
                      "realized": realized_volatility(target, periods_per_year),
                      "trailing": realized_volatility(past.tail(HORIZON), periods_per_year)}
            rows += [{**shared, "method": name, "forecast": forecast(past, periods_per_year)}
                     for name, forecast in methods.items()]
    return rows


def score(rows: Sequence[dict]) -> dict[str, dict]:
    """Test scores per method, with bands taken from the validation errors."""
    frame = pd.DataFrame(rows)
    frame["ratio"] = np.log(frame["realized"] / frame["forecast"])
    frame["error"] = (frame["realized"] - frame["forecast"]).abs()
    results = {}
    for name, group in frame.groupby("method", sort=False):
        validation, test = group[group["split"] == "validation"], group[group["split"] == "test"]
        low, high = validation["ratio"].quantile([(1 - BAND) / 2, (1 + BAND) / 2])
        moves = test[~np.isclose(test["forecast"], test["trailing"])]
        right = (moves["forecast"] > moves["trailing"]) == (moves["realized"] > moves["trailing"])
        results[name] = {
            "test_mae": float(test["error"].mean()), "validation_mae": float(validation["error"].mean()),
            "test_bias": float((test["forecast"] - test["realized"]).mean()),
            "directional_accuracy": float(right.mean()) if len(moves) else None,
            "band_coverage": float(test["ratio"].between(low, high).mean()),
            "band_log_ratios": [float(low), float(high)],
            "test_mae_by_portfolio": {p: float(e) for p, e in test.groupby("portfolio")["error"].mean().items()},
            "validation_count": len(validation), "test_count": len(test)}
    return results


@dataclass(frozen=True)
class Criteria:
    """Written in docs/v2/risk_outlook_evaluation.md before the first evaluation."""
    min_improvement: float = 0.05
    min_portfolio_share: float = 2 / 3
    coverage: tuple[float, float] = (0.70, 0.90)


def decide(scores: Mapping[str, dict], candidate: str, criteria: Criteria = Criteria()) -> dict:
    """Apply the acceptance criteria. The candidate is kept only if all of them hold."""
    baselines = {name: s for name, s in scores.items() if name != candidate}
    best = min(baselines, key=lambda name: baselines[name]["test_mae"])
    ours, reference = scores[candidate], baselines[best]
    improvement = 1 - ours["test_mae"] / reference["test_mae"]
    wins = [ours["test_mae_by_portfolio"][p] < mae for p, mae in reference["test_mae_by_portfolio"].items()]
    directions = [s["directional_accuracy"] for s in baselines.values() if s["directional_accuracy"] is not None]
    direction = ours["directional_accuracy"]
    checks = {
        "error": improvement >= criteria.min_improvement,
        "portfolios": sum(wins) / len(wins) >= criteria.min_portfolio_share - 1e-9,
        "direction": direction is not None and direction >= max(directions, default=0.5),
        "coverage": criteria.coverage[0] <= ours["band_coverage"] <= criteria.coverage[1]}
    return {"candidate": candidate, "best_baseline": best, "improvement": improvement, "portfolios_won": sum(wins),
            "checks": checks, "keep": all(checks.values())}


# Output

@dataclass(frozen=True)
class ValidatedMethod:
    """A method that met every criterion, with its band as log(realized / forecast) quantiles."""
    name: str
    calibration_version: str
    forecast: Forecast
    band: tuple[float, float]

    def __post_init__(self):
        if not self.band[0] <= 0 <= self.band[1]:
            raise ValueError(f"band {self.band} does not contain the point forecast")


@dataclass(frozen=True)
class Outlook:
    """Target dates are expected dates; market holidays can move them."""
    origin_date: str
    target_start: str
    target_end: str
    horizon_intervals: int
    method: str | None
    calibration_version: str | None
    point: float | None
    lower: float | None
    upper: float | None
    status: str  # ok or unavailable
    reason: str | None

    def as_row(self) -> dict:
        return {**asdict(self), "outlook_version": OUTLOOK_VERSION}


# No tested method met the criteria. See docs/v2/risk_outlook_evaluation.md.
VALIDATED_METHOD: ValidatedMethod | None = None


def future_dates(origin: pd.Timestamp, periods_per_year: int, count: int = HORIZON) -> pd.DatetimeIndex:
    """Expected dates of the next intervals: weekdays, or every day for a 365-day calendar."""
    return pd.date_range(origin, periods=count + 1, freq="D" if periods_per_year == 365 else "B")[-count:]


def risk_outlook(returns: pd.Series, periods_per_year: int, method: ValidatedMethod | None) -> Outlook:
    """The validated outlook from the last date of returns, or an explicit unavailable result."""
    origin = returns.index[-1]
    days = future_dates(origin, periods_per_year)
    dates = (*(d.strftime("%Y-%m-%d") for d in (origin, days[0], days[-1])), HORIZON)
    if method is None:
        return Outlook(*dates, None, None, None, None, None, "unavailable", UNAVAILABLE)
    used = (method.name, method.calibration_version)
    if len(returns) < MIN_HISTORY:
        return Outlook(*dates, *used, None, None, None, "unavailable",
                       f"{UNAVAILABLE}: {len(returns)} intervals, {MIN_HISTORY} needed")
    point = method.forecast(returns, periods_per_year)
    if not np.isfinite(point) or point <= 0:
        return Outlook(*dates, *used, None, None, None, "unavailable", f"{UNAVAILABLE}: no positive forecast")
    low, high = (point * float(np.exp(ratio)) for ratio in method.band)
    return Outlook(*dates, *used, point, low, high, "ok", None)
