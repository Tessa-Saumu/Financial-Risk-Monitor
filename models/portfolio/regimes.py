"""How today's allocation would have behaved in past macro regimes like the current one.

This is a hypothetical fixed-allocation replay. It describes association, not
cause, and does not predict returns.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from models.portfolio.macro import UNKNOWN, Regime
from models.portfolio.risk import wealth
from models.risk_metrics import max_drawdown

RULE_VERSION = "similar-1"
BASIS = "hypothetical_fixed_allocation_replay"


@dataclass(frozen=True)
class RegimeRules:
    """Similarity and sample rules, in intervals. Change RULE_VERSION when a definition changes."""
    min_known: int = 3           # current components that must be known
    relaxed_mismatches: int = 1  # components that may differ or be unknown in a relaxed match
    max_gap: int = 3             # unmatched intervals bridged inside one episode
    min_length: int = 10         # shorter episodes are dropped
    min_episodes: int = 5
    min_observations: int = 126


@dataclass(frozen=True)
class Episode:
    """One contiguous period. The current period is listed but never summarized."""
    start_date: str
    end_date: str
    observations: int
    matched_observations: int
    volatility: float
    max_drawdown: float
    elevated: bool
    is_current: bool


@dataclass(frozen=True)
class RegimeSummary:
    """Statistics are None unless status is ok. Counts cover past episodes only."""
    status: str  # ok, insufficient_history or insufficient_coverage
    reason: str | None
    match_level: str | None  # exact or relaxed
    components: dict[str, str]
    left_out: tuple[str, ...]
    history_start: str
    history_end: str
    history_observations: int
    comparable_observations: int  # dates where every compared component is known
    episode_count: int
    episode_observations: int
    median_volatility: float | None
    median_drawdown: float | None
    worst_drawdown: float | None
    elevated_threshold: float
    elevated_frequency: float | None
    episodes: tuple[Episode, ...]


def _known(regimes: Sequence[Regime]) -> dict[str, str]:
    return {r.component: r.state for r in regimes if r.state != UNKNOWN}


def _runs(matched: np.ndarray, max_gap: int) -> list[tuple[int, int]]:
    """Inclusive (first, last) positions of matched runs, bridging gaps up to max_gap."""
    runs: list[tuple[int, int]] = []
    for i in np.flatnonzero(matched).tolist():
        if runs and i - runs[-1][1] - 1 <= max_gap:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    return runs


def _volatility(returns: pd.Series, periods_per_year: int) -> float:
    return float(returns.std() * np.sqrt(periods_per_year))


def _episodes(returns: pd.Series, matched: np.ndarray, periods_per_year: int, threshold: float,
              rules: RegimeRules) -> tuple[Episode, ...]:
    episodes = []
    for first, last in _runs(matched, rules.max_gap):
        part = returns.iloc[first:last + 1]
        if len(part) < rules.min_length:
            continue
        volatility = _volatility(part, periods_per_year)
        episodes.append(Episode(
            part.index[0].strftime("%Y-%m-%d"), part.index[-1].strftime("%Y-%m-%d"), len(part),
            int(matched[first:last + 1].sum()), volatility, float(max_drawdown(wealth(part)).min()),
            volatility > threshold, len(returns) - 1 - last <= rules.max_gap))
    return tuple(episodes)


def similar_regimes(returns: pd.Series, current: Sequence[Regime], history: Sequence[Sequence[Regime]],
                    periods_per_year: int, rules: RegimeRules) -> RegimeSummary:
    """Summarize past episodes like the current regime. history has one entry per return."""
    if len(history) != len(returns):
        raise ValueError("history must have one classification per return")
    components = _known(current)
    states = [_known(regimes) for regimes in history]
    comparable = sum(components.keys() <= known.keys() for known in states) if components else 0
    threshold = _volatility(returns, periods_per_year)

    def summary(status: str, reason: str | None, level: str | None = None,
                episodes: tuple[Episode, ...] = ()) -> RegimeSummary:
        past = [e for e in episodes if not e.is_current]
        ok = status == "ok"
        drawdowns = [e.max_drawdown for e in past]
        return RegimeSummary(
            status, reason, level, components,
            tuple(r.component for r in current if r.state == UNKNOWN),
            returns.index[0].strftime("%Y-%m-%d"), returns.index[-1].strftime("%Y-%m-%d"),
            len(returns), comparable, len(past), sum(e.observations for e in past),
            float(np.median([e.volatility for e in past])) if ok else None,
            float(np.median(drawdowns)) if ok else None, min(drawdowns) if ok else None,
            threshold, sum(e.elevated for e in past) / len(past) if ok else None, episodes)

    if len(components) < rules.min_known:
        return summary("insufficient_coverage",
                       f"{len(components)} of {len(current)} current components are known, {rules.min_known} needed")
    agreeing = np.array([sum(known.get(c) == s for c, s in components.items()) for known in states])
    for level, needed in (("exact", len(components)), ("relaxed", len(components) - rules.relaxed_mismatches)):
        episodes = _episodes(returns, agreeing >= needed, periods_per_year, threshold, rules)
        past = [e.observations for e in episodes if not e.is_current]
        if len(past) >= rules.min_episodes and sum(past) >= rules.min_observations:
            return summary("ok", None, level, episodes)
    return summary("insufficient_history",
                   f"{len(past)} past episodes with {sum(past)} observations, "
                   f"{rules.min_episodes} and {rules.min_observations} needed", "relaxed", episodes)
