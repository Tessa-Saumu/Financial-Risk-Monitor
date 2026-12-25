"""Descriptive macro regimes, using only observations assumed published by a given date."""
from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import cached_property

import numpy as np

CLASSIFIER_VERSION = "macro-1"
AVAILABILITY_BASIS = "assumed_lag_revised_data"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class SeriesRule:
    """Publication lag is in calendar days for monthly series and weekdays for daily ones."""
    frequency: str
    lag: int
    max_age_days: int


# Lags err on the late side. The maximum age is the oldest normal observation plus some slack.
SERIES = {
    "FEDFUNDS": SeriesRule("monthly", 40, 85),
    "CPIAUCSL": SeriesRule("monthly", 55, 100),
    "DGS10": SeriesRule("daily", 2, 10),
    "DGS2": SeriesRule("daily", 2, 10),
    "VIXCLS": SeriesRule("daily", 2, 10),
}


@dataclass(frozen=True)
class MacroRules:
    """Classifier thresholds. Change CLASSIFIER_VERSION when any of them changes."""
    trend_months: int = 3
    rate_change: float = 0.20       # percentage points
    inflation_change: float = 0.25  # percentage points of year-over-year inflation
    inverted_below: float = 0.0     # DGS10 minus DGS2, percentage points
    vix_elevated: float = 20.0      # index level


RULES = MacroRules()


@dataclass(frozen=True)
class Observation:
    series: str
    observation_date: str
    available_date: str
    value: float


@dataclass(frozen=True)
class Regime:
    """One component. An unknown state always has a reason."""
    component: str
    frequency: str
    state: str
    value: float | None = None
    observation_date: str | None = None
    available_date: str | None = None
    freshness: str = "missing"  # "fresh", "stale" or "missing"
    reason: str | None = None
    inputs: tuple[Observation, ...] = ()


class _Unavailable(Exception):
    """A component cannot be classified. Carries the observations that were found."""

    def __init__(self, reason: str, freshness: str = "missing", inputs: tuple[Observation, ...] = ()):
        super().__init__(reason)
        self.freshness, self.inputs = freshness, inputs


def months_before(day: str, months: int) -> str:
    """The first day of the month that many months earlier."""
    index = int(day[:4]) * 12 + int(day[5:7]) - 1 - months
    return f"{index // 12:04d}-{index % 12 + 1:02d}-01"


def _available_dates(days: list[str], rule: SeriesRule) -> list[str]:
    dates = np.array(days, dtype="datetime64[D]")
    if rule.frequency == "monthly":
        return (dates + np.timedelta64(rule.lag, "D")).astype(str).tolist()
    return np.busday_offset(dates, rule.lag, roll="backward").astype(str).tolist()


class MacroHistory:
    """Macro observations with assumed availability dates. Classifies as of any date."""

    def __init__(self, rows: Iterable[tuple[str, str, float]] = (), rules: MacroRules = RULES):
        """Take (series, observation date, value) rows. Series without a rule are ignored."""
        values: dict[str, dict[str, float]] = {name: {} for name in SERIES}
        for series, day, value in rows:
            if series in values:
                values[series][day] = value
        self._rules = rules
        self._observations = {}
        for series, by_day in values.items():
            days = sorted(by_day)
            self._observations[series] = [
                Observation(series, day, available, by_day[day])
                for day, available in zip(days, _available_dates(days, SERIES[series]))]

    @cached_property
    def _available(self) -> dict[str, list[str]]:
        return {name: [o.available_date for o in found] for name, found in self._observations.items()}

    @cached_property
    def _by_day(self) -> dict[str, dict[str, Observation]]:
        return {name: {o.observation_date: o for o in found} for name, found in self._observations.items()}

    def classify(self, as_of: str) -> tuple[Regime, ...]:
        """Return every component as it could be known on as_of (YYYY-MM-DD)."""
        return tuple(self._component(name, frequency, rule, as_of) for name, frequency, rule in (
            ("rate_direction", "monthly", self._rate_direction),
            ("yield_curve", "daily", self._yield_curve),
            ("inflation_trend", "monthly", self._inflation_trend),
            ("volatility_regime", "daily", self._volatility_regime)))

    @staticmethod
    def _component(name: str, frequency: str, rule, as_of: str) -> Regime:
        try:
            state, value, inputs = rule(as_of)
        except _Unavailable as gap:
            newest = gap.inputs[0] if gap.inputs else None
            return Regime(name, frequency, UNKNOWN, None, newest and newest.observation_date,
                          newest and newest.available_date, gap.freshness, str(gap), gap.inputs)
        return Regime(name, frequency, state, value, inputs[0].observation_date,
                      max(o.available_date for o in inputs), "fresh", None, inputs)

    def _count(self, series: str, as_of: str) -> int:
        count = bisect_right(self._available[series], as_of)
        if not count:
            raise _Unavailable(f"{series} has no observation available by {as_of}")
        return count

    @staticmethod
    def _check_age(newest: Observation, as_of: str, inputs: tuple[Observation, ...]) -> None:
        age = (date.fromisoformat(as_of) - date.fromisoformat(newest.observation_date)).days
        limit = SERIES[newest.series].max_age_days
        if age > limit:
            raise _Unavailable(f"{newest.series} is stale: {age} days old, limit {limit}", "stale", inputs)

    def _latest(self, series: str, as_of: str) -> Observation:
        newest = self._observations[series][self._count(series, as_of) - 1]
        self._check_age(newest, as_of, (newest,))
        return newest

    def _months(self, series: str, as_of: str, lookbacks: tuple[int, ...]) -> tuple[Observation, ...]:
        """The latest month and exact earlier months. A missing month is never filled."""
        newest = self._latest(series, as_of)
        wanted = [months_before(newest.observation_date, n) for n in lookbacks]
        missing = [day[:7] for day in wanted if day not in self._by_day[series]]
        if missing:
            raise _Unavailable(f"{series} has no observation for {', '.join(missing)}", "fresh", (newest,))
        return newest, *(self._by_day[series][day] for day in wanted)

    def _rate_direction(self, as_of: str):
        now, before = inputs = self._months("FEDFUNDS", as_of, (self._rules.trend_months,))
        change = round(now.value - before.value, 6)
        return _direction(change, self._rules.rate_change, "tightening", "easing"), change, inputs

    def _yield_curve(self, as_of: str):
        """Slope on the latest date that has both maturities."""
        self._count("DGS2", as_of)
        for ten in reversed(self._observations["DGS10"][:self._count("DGS10", as_of)]):
            two = self._by_day["DGS2"].get(ten.observation_date)
            if two:
                self._check_age(ten, as_of, (ten, two))
                slope = round(ten.value - two.value, 6)
                return "inverted" if slope < self._rules.inverted_below else "normal", slope, (ten, two)
        raise _Unavailable("DGS10 and DGS2 share no observation date")

    def _inflation_trend(self, as_of: str):
        months = self._rules.trend_months
        now, year_ago, before, before_year_ago = inputs = self._months(
            "CPIAUCSL", as_of, (12, months, months + 12))
        change = round(100 * (now.value / year_ago.value - before.value / before_year_ago.value), 6)
        return _direction(change, self._rules.inflation_change, "accelerating", "decelerating"), change, inputs

    def _volatility_regime(self, as_of: str):
        vix = self._latest("VIXCLS", as_of)
        return "elevated" if vix.value >= self._rules.vix_elevated else "normal", vix.value, (vix,)


def _direction(change: float, threshold: float, up: str, down: str) -> str:
    if change >= threshold:
        return up
    return down if change <= -threshold else "stable"


def coverage(regimes: Iterable[Regime]) -> Mapping[str, int]:
    """How many components are known, out of all of them."""
    states = [r.state for r in regimes]
    return {"known": sum(s != UNKNOWN for s in states), "total": len(states)}
