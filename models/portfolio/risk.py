"""Portfolio risk metrics from an aligned return panel.

Exposure model: constant target weights, rebalanced every interval. This is an
analytical replay of an allocation, not the performance of a real account.
"""
from collections.abc import Mapping
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from models.risk_metrics import combined_risk_score, conditional_var, max_drawdown, value_at_risk

CALIBRATION_VERSION = "fixed-1"
SCORE_REFERENCES = {"volatility": 0.40, "max_drawdown": 0.50, "var_95": 0.04, "cvar_95": 0.06}


@dataclass(frozen=True)
class RiskMetrics:
    """Units: annualized volatility; signed 1-interval VaR/CVaR; signed drawdowns; score 0 to 1."""
    volatility: float | None
    var_95: float | None
    cvar_95: float | None
    current_drawdown: float | None
    max_drawdown: float | None
    risk_score: float | None
    sample_count: int
    status: str

    def as_row(self) -> dict:
        return asdict(self)


def loss(signed: float) -> float:
    """Convert a signed return or drawdown to a loss magnitude (>= 0)."""
    return max(0.0, -signed)


def portfolio_returns(returns: pd.DataFrame, weights: Mapping[str, float]) -> pd.Series:
    """Weighted return per interval. Every holding must be present and complete."""
    if set(weights) != set(returns.columns):
        raise ValueError(f"weights {sorted(weights)} do not match panel {sorted(returns.columns)}")
    if returns.isna().any().any():
        raise ValueError("panel contains missing returns")
    return returns @ pd.Series(weights, dtype=float)[returns.columns]


def covariance_volatility(weights: Mapping[str, float], cov: pd.DataFrame) -> float:
    """sqrt(w'Σw), in the covariance's own annualization."""
    w = pd.Series(weights, dtype=float)[cov.columns].to_numpy()
    return float(np.sqrt(max(0.0, w @ cov.to_numpy() @ w)))


def wealth(returns: pd.Series) -> pd.Series:
    """Compounded value of 1.0 invested before the first interval."""
    return pd.Series(np.concatenate([[1.0], np.cumprod(1 + returns.to_numpy())]))


def risk_score(volatility: float, worst_drawdown: float, var_95: float, cvar_95: float) -> float:
    """Equal-weight mean of loss magnitudes against fixed references, each capped at 1."""
    magnitudes = {"volatility": volatility, "max_drawdown": loss(worst_drawdown),
                  "var_95": loss(var_95), "cvar_95": loss(cvar_95)}
    return combined_risk_score(*(min(magnitudes[k] / ref, 1.0) for k, ref in SCORE_REFERENCES.items()))


def compute_metrics(returns: pd.Series, periods_per_year: int, min_observations: int) -> RiskMetrics:
    """All risk metrics for one return series, or an explicit insufficient_data result."""
    if len(returns) < max(2, min_observations):
        return RiskMetrics(None, None, None, None, None, None, len(returns), "insufficient_data")
    volatility = float(returns.std() * np.sqrt(periods_per_year))
    var_95 = value_at_risk(returns)
    cvar_95 = min(var_95, conditional_var(returns))  # the tail mean can exceed VaR by rounding only
    drawdown = max_drawdown(wealth(returns))
    worst = float(drawdown.min())
    return RiskMetrics(volatility, var_95, cvar_95, float(drawdown.iloc[-1]), worst,
                       risk_score(volatility, worst, var_95, cvar_95), len(returns), "ok")


def rolling_metrics(returns: pd.Series, periods_per_year: int, window: int, min_observations: int,
                    days: int) -> dict[pd.Timestamp, RiskMetrics]:
    """Metrics at each of the last `days` dates, each from its own trailing window only."""
    first = max(0, len(returns) - days)
    return {
        returns.index[i]: compute_metrics(returns.iloc[max(0, i + 1 - window):i + 1], periods_per_year,
                                          min_observations)
        for i in range(first, len(returns))
    }
