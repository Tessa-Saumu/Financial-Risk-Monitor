"""Frozen inputs of one review, shared by every calculation stage."""
from dataclasses import dataclass
from functools import cached_property

import pandas as pd

from config import FORECAST_HORIZON_DAYS, MONTE_CARLO_DRAWDOWN_THRESHOLD, MONTE_CARLO_PATHS
from models.portfolio.definition import Portfolio
from models.portfolio.panel import ReturnPanel, covariance
from models.portfolio.risk import RiskMetrics, compute_metrics, portfolio_returns


@dataclass(frozen=True)
class ReviewSettings:
    """Parameters that change results. All of them are part of the run ID."""
    history_days: int = 252
    asset_history_days: int = 60
    n_paths: int = MONTE_CARLO_PATHS
    horizon_days: int = FORECAST_HORIZON_DAYS
    loss_threshold: float = MONTE_CARLO_DRAWDOWN_THRESHOLD


@dataclass(frozen=True)
class ReviewContext:
    portfolio: Portfolio
    as_of: str
    seed: int
    panel: ReturnPanel
    settings: ReviewSettings = ReviewSettings()

    @property
    def weights(self) -> dict[str, float]:
        return self.portfolio.holdings.weights

    @property
    def is_hypothetical(self) -> bool:
        """True when the review predates the first known holdings."""
        return self.portfolio.holdings.as_of_date > self.as_of

    @cached_property
    def returns(self) -> pd.Series:
        """Full portfolio return history under the current weights."""
        return portfolio_returns(self.panel.returns, self.weights)

    @cached_property
    def window_returns(self) -> pd.Series:
        return self.returns.tail(self.panel.rules.window)

    @cached_property
    def covariance(self) -> pd.DataFrame:
        return covariance(self.panel.window, self.panel.periods_per_year)

    @cached_property
    def metrics(self) -> RiskMetrics:
        return compute_metrics(self.window_returns, self.panel.periods_per_year, self.panel.rules.min_observations)

    @property
    def date(self) -> str:
        """The last common price date, which may be earlier than as_of."""
        return self.returns.index[-1].strftime("%Y-%m-%d")
