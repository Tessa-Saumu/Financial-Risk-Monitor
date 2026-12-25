"""Synthetic stress: pure transformations of asset returns, and one-off bond repricing.

Every transformation keeps the row count, so the baseline and the scenario
resample the same days.
"""
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

EIGENVALUE_CUTOFF = 1e-10  # relative to the largest eigenvalue
CORRELATION_TOLERANCE = 1e-6
BASIS_POINT = 1e-4


class StressError(ValueError):
    """The stress cannot be applied to these returns."""


@dataclass(frozen=True)
class BondSensitivity:
    """Effective duration in years and convexity in years squared, as published for one date."""
    duration: float
    convexity: float
    as_of: str
    source: str


def _require_valid(returns: pd.DataFrame) -> pd.DataFrame:
    lowest = returns.min()
    invalid = lowest[lowest <= -1]
    if len(invalid):
        raise StressError("transformed returns reach -100% or less for: " + ", ".join(invalid.index))
    return returns


def scale_volatility(returns: pd.DataFrame, factor: float) -> pd.DataFrame:
    """Scale centred returns and keep each mean. Covariance scales by factor squared."""
    mean = returns.mean()
    return _require_valid(mean + factor * (returns - mean))


def mix_correlation(correlation: np.ndarray, k: float) -> np.ndarray:
    """(1 - k) C + k ones. Both parts are PSD with a unit diagonal, so the mixture is too."""
    if not 0 <= k <= 1:
        raise StressError(f"correlation mixture must be from 0 to 1, got {k!r}")
    return (1 - k) * correlation + k * np.ones_like(correlation)


def _root(matrix: np.ndarray, power: float) -> np.ndarray:
    """Symmetric power of a PSD matrix. Eigenvalues below the cutoff are treated as zero."""
    values, vectors = np.linalg.eigh(matrix)
    keep = values > EIGENVALUE_CUTOFF * values.max()
    return (vectors[:, keep] * values[keep] ** power) @ vectors[:, keep].T


def varying_assets(returns: pd.DataFrame) -> list[str]:
    """Assets with a defined correlation. Constant assets have none."""
    deviation = returns.std()
    return list(deviation.index[deviation > 1e-12])


def raise_correlation(returns: pd.DataFrame, k: float) -> pd.DataFrame:
    """Move sample correlation to the mixture, keeping each mean and volatility.

    Constant assets do not change. Raises StressError if a singular sample
    cannot reach the target.
    """
    names = varying_assets(returns)
    if len(names) < 2 or k == 0:
        mix_correlation(np.eye(1), k)
        return returns.copy()
    data = returns[names]
    mean, deviation = data.mean(), data.std()
    current = data.corr().to_numpy()
    target = mix_correlation(current, k)
    moved = ((data - mean) / deviation).to_numpy() @ _root(current, -0.5) @ _root(target, 0.5)
    if not np.allclose(np.cov(moved, rowvar=False), target, atol=CORRELATION_TOLERANCE):
        raise StressError("the target correlation cannot be reached: the sample correlation is singular")
    result = returns.astype(float)
    result[names] = mean.to_numpy() + moved * deviation.to_numpy()
    return _require_valid(result)


def bond_price_impact(sensitivity: BondSensitivity, basis_points: float) -> float:
    """Signed price return for a parallel yield change: -D dy + C dy^2 / 2."""
    dy = basis_points * BASIS_POINT
    return -sensitivity.duration * dy + 0.5 * sensitivity.convexity * dy ** 2


def rate_shock(weights: Mapping[str, float], sensitivities: Mapping[str, BondSensitivity],
               basis_points: float) -> dict[str, float]:
    """Portfolio return contribution of each held bond. Other holdings are not modelled."""
    return {ticker: weight * bond_price_impact(sensitivities[ticker], basis_points)
            for ticker, weight in weights.items() if weight > 0 and ticker in sensitivities}
