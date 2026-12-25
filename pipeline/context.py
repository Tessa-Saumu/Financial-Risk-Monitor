"""Frozen inputs of one review, shared by every calculation stage."""
from dataclasses import dataclass
from functools import cached_property

import pandas as pd

from config import FORECAST_HORIZON_DAYS, MONTE_CARLO_DRAWDOWN_THRESHOLD, MONTE_CARLO_PATHS
from models.portfolio.attribution import Contribution, attribute
from models.portfolio.definition import Portfolio
from models.portfolio.diversification import (Diversification, DiversificationRules, diversification,
                                              rolling_diversification)
from models.portfolio.events import PreviousReview
from models.portfolio.macro import MacroHistory
from models.portfolio.panel import ReturnPanel, covariance
from models.portfolio.regimes import RegimeRules, RegimeSummary, similar_regimes
from models.portfolio.risk import RiskMetrics, compute_metrics, portfolio_returns, rolling_metrics


@dataclass(frozen=True)
class ReviewSettings:
    """Parameters that change results. All of them are part of the run ID."""
    history_days: int = 252
    asset_history_days: int = 60
    n_paths: int = MONTE_CARLO_PATHS
    horizon_days: int = FORECAST_HORIZON_DAYS
    loss_threshold: float = MONTE_CARLO_DRAWDOWN_THRESHOLD
    diversification: DiversificationRules = DiversificationRules()
    regimes: RegimeRules = RegimeRules()


@dataclass(frozen=True)
class ReviewContext:
    portfolio: Portfolio
    as_of: str
    seed: int
    panel: ReturnPanel
    settings: ReviewSettings = ReviewSettings()
    previous: PreviousReview | None = None
    macro_rows: tuple[tuple[str, str, float], ...] = ()

    @property
    def weights(self) -> dict[str, float]:
        return self.portfolio.holdings.weights

    @property
    def is_hypothetical(self) -> bool:
        """True when the review predates the first known holdings."""
        return self.portfolio.holdings.as_of_date > self.as_of

    @cached_property
    def macro(self) -> MacroHistory:
        """Classifies macro regimes as of any date up to the review date."""
        return MacroHistory(self.macro_rows)

    @cached_property
    def similar_regimes(self) -> RegimeSummary:
        """The current weights replayed through past regimes like the one on the review date."""
        history = [self.macro.classify(day.strftime("%Y-%m-%d")) for day in self.returns.index]
        return similar_regimes(self.returns, self.macro.classify(self.as_of), history,
                               self.panel.periods_per_year, self.settings.regimes)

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
    def contributions(self) -> list[Contribution]:
        return attribute(self.weights, self.covariance)

    @cached_property
    def diversification(self) -> Diversification:
        return diversification(self.weights, self.covariance)

    @cached_property
    def rolling_diversification(self) -> dict[str, Diversification]:
        rules = self.settings.diversification
        history = rolling_diversification(self.panel.returns, self.weights, self.panel.periods_per_year, rules.window,
                                          max(self.settings.history_days, rules.lookback + 1))
        return {day.strftime("%Y-%m-%d"): value for day, value in history.items()}

    @cached_property
    def metrics(self) -> RiskMetrics:
        return compute_metrics(self.window_returns, self.panel.periods_per_year, self.panel.rules.min_observations)

    def _history(self, returns: pd.Series, days: int) -> dict[str, RiskMetrics]:
        rules = self.panel.rules
        history = rolling_metrics(returns, self.panel.periods_per_year, rules.window, rules.min_observations, days)
        return {day.strftime("%Y-%m-%d"): metrics for day, metrics in history.items()}

    @cached_property
    def history(self) -> dict[str, RiskMetrics]:
        """Portfolio metrics per date under the current weights."""
        return self._history(self.returns, self.settings.history_days)

    @cached_property
    def asset_history(self) -> dict[str, dict[str, RiskMetrics]]:
        return {ticker: self._history(returns, self.settings.asset_history_days)
                for ticker, returns in self.panel.returns.items()}

    @property
    def revisions(self) -> dict:
        """What the user changed since the last review, and its effect on volatility.

        The effect compares two allocations on the same past date, so market
        moves are not part of it.
        """
        old = self.previous
        if old is None:
            return {"previous_run_id": None}
        holdings_changed = old.holdings_version != self.portfolio.holdings.version
        effect = None
        replayed = self.history.get(old.date)
        if holdings_changed and replayed and replayed.status == "ok" and old.risk.get("volatility") is not None:
            effect = replayed.volatility - old.risk["volatility"]
        return {"previous_run_id": old.run_id, "holdings_changed": holdings_changed,
                "policy_changed": old.policy_version != self.portfolio.policy.version,
                "holdings_effect_on_volatility": effect}

    @property
    def date(self) -> str:
        """The last common price date, which may be earlier than as_of."""
        return self.returns.index[-1].strftime("%Y-%m-%d")
