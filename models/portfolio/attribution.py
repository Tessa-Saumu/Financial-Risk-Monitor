"""Split covariance volatility into the contribution of each holding."""
from collections.abc import Mapping
from dataclasses import asdict, dataclass

import pandas as pd

from models.portfolio.risk import covariance_volatility

ZERO_VOLATILITY = 1e-10


@dataclass(frozen=True)
class Contribution:
    """Components sum to portfolio volatility. A negative component reduces risk."""
    ticker: str
    weight: float
    marginal: float | None
    component: float
    percentage: float | None
    status: str  # ok or undefined

    def as_row(self) -> dict:
        return asdict(self)


def attribute(weights: Mapping[str, float], cov: pd.DataFrame) -> list[Contribution]:
    """Contributions ranked from largest risk driver to largest risk reducer.

    At zero portfolio volatility the marginal and percentage values are
    undefined, while every component is a valid zero.
    """
    volatility = covariance_volatility(weights, cov)
    if volatility <= ZERO_VOLATILITY:
        return [Contribution(t, weights[t], None, 0.0, None, "undefined") for t in cov.columns]
    w = pd.Series(weights, dtype=float)[cov.columns]
    marginal = cov @ w / volatility
    component = w * marginal
    ranked = component.sort_values(ascending=False, kind="stable").index
    return [Contribution(t, float(w[t]), float(marginal[t]), float(component[t]), float(component[t] / volatility), "ok")
            for t in ranked]
