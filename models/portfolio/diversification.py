"""Measure whether diversification is working.

effective_bets is the squared diversification ratio, a proxy for the number of
independent exposures. It can exceed the number of assets when holdings hedge
each other.
"""
from collections.abc import Mapping
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from models.portfolio.attribution import ZERO_VOLATILITY
from models.portfolio.panel import covariance

METHOD_VERSION = "dr2-1"


@dataclass(frozen=True)
class DiversificationRules:
    """Rolling windows and attention thresholds.

    The two compared windows do not overlap. With 63 observations, sampling noise
    alone moves one pair's correlation by about 0.18, so the thresholds sit above it.
    """
    window: int = 63
    lookback: int = 63
    correlation_rise: float = 0.30
    benefit_fall: float = 0.10


@dataclass(frozen=True)
class Diversification:
    """weighted_correlation is NULL when no two held assets have a defined correlation."""
    portfolio_volatility: float
    sum_of_parts_volatility: float
    diversification_benefit: float | None
    diversification_ratio: float | None
    effective_bets: float | None
    weighted_correlation: float | None
    status: str  # ok or undefined

    def as_row(self) -> dict:
        return {**asdict(self), "method_version": METHOD_VERSION}


def _weighted_correlation(w: np.ndarray, sigma: np.ndarray, cov: np.ndarray) -> float | None:
    """Sum of wi*wj*rho_ij over pairs, divided by the sum of wi*wj over the same pairs."""
    held = w > 0
    if (sigma[held] <= ZERO_VOLATILITY).any() or held.sum() < 2:
        return None
    w, sigma, cov = w[held], sigma[held], cov[np.ix_(held, held)]
    pairs = np.outer(w, w)
    np.fill_diagonal(pairs, 0.0)
    return float((pairs * cov / np.outer(sigma, sigma)).sum() / pairs.sum())


def diversification(weights: Mapping[str, float], cov: pd.DataFrame) -> Diversification:
    w = pd.Series(weights, dtype=float)[cov.columns].to_numpy()
    values = cov.to_numpy()
    sigma = np.sqrt(np.diag(values))
    volatility = float(np.sqrt(max(0.0, w @ values @ w)))
    parts = float(w @ sigma)
    correlation = _weighted_correlation(w, sigma, values)
    if volatility <= ZERO_VOLATILITY:
        benefit = 1.0 if parts > ZERO_VOLATILITY else None
        return Diversification(volatility, parts, benefit, None, None, correlation, "undefined")
    ratio = parts / volatility
    return Diversification(volatility, parts, 1 - volatility / parts, ratio, ratio**2, correlation, "ok")


def rolling_diversification(returns: pd.DataFrame, weights: Mapping[str, float], periods_per_year: int, window: int,
                            days: int) -> dict[pd.Timestamp, Diversification]:
    """Diversification on each of the last `days` dates that have a full trailing window."""
    first = max(window, len(returns) - days + 1)
    return {returns.index[end - 1]: diversification(weights, covariance(returns.iloc[end - window:end], periods_per_year))
            for end in range(first, len(returns) + 1)}


def deterioration(history: Mapping[str, Diversification], rules: DiversificationRules) -> dict[str, dict]:
    """Compare the latest window with the one `lookback` intervals earlier.

    Returns, per rule, the current value, its change and whether the rule is
    triggered (None when it cannot be evaluated).
    """
    points = list(history.values())
    now = points[-1] if points else None
    before = points[-1 - rules.lookback] if len(points) > rules.lookback else None

    def change(name: str) -> tuple[float | None, float | None]:
        current = getattr(now, name, None)
        past = getattr(before, name, None)
        return current, None if current is None or past is None else current - past

    correlation, rise = change("weighted_correlation")
    benefit, gain = change("diversification_benefit")
    return {
        "weighted_correlation": {"current_value": correlation, "change": rise,
                                 "triggered": None if rise is None else rise >= rules.correlation_rise},
        "diversification_benefit": {"current_value": benefit, "change": gain,
                                    "triggered": None if gain is None else gain <= -rules.benefit_fall},
    }
