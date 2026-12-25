"""Bounded search for a small allocation change that meets every policy limit.

Beam search by turnover: level k holds allocations that move k steps of weight
between assets. The search stops at the first level with a compliant
allocation, so it prefers low turnover. It is a heuristic: finding nothing does
not prove that no compliant allocation exists.
"""
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from models.portfolio.definition import WEIGHT_TOLERANCE
from models.portfolio.policy import PolicyCheck, overall_status

METHOD_VERSION = "beam-1"
Evaluate = Callable[[Mapping[str, float]], Sequence[PolicyCheck]]


@dataclass(frozen=True)
class SearchConstraints:
    """User limits on the search. Bounds default to 0 and 1; frozen assets keep their weight."""
    allowed: tuple[str, ...]
    step: float = 0.01
    max_turnover: float = 0.30
    max_evaluations: int = 2_000
    beam_width: int = 20
    frozen: tuple[str, ...] = ()
    bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)

    def bound(self, ticker: str) -> tuple[float, float]:
        return self.bounds.get(ticker, (0.0, 1.0))


@dataclass(frozen=True)
class SearchResult:
    """weights is None unless status is feasible_found."""
    status: str  # feasible_found, no_feasible_within_budget, invalid_constraints or insufficient_data
    weights: dict[str, float] | None
    turnover: float | None
    evaluations: int
    reason: str = ""


def _constraint_errors(current: Mapping[str, float], c: SearchConstraints) -> list[str]:
    errors = []
    if not 0 < c.step <= 0.25:
        errors.append("step: must be above 0 and at most 0.25")
    if not 0 <= c.max_turnover <= 1:
        errors.append("max_turnover: must be from 0 to 1")
    if not 1 <= c.max_evaluations <= 20_000 or not 1 <= c.beam_width <= 200:
        errors.append("max_evaluations must be 1 to 20000 and beam_width 1 to 200")
    held = {t for t, w in current.items() if w > 0}
    if outside := sorted(held - {*c.allowed, *c.frozen}):
        errors.append(f"allowed: held assets must be allowed or frozen: {', '.join(outside)}")
    for ticker, (low, high) in c.bounds.items():
        if ticker not in c.allowed:
            errors.append(f"bounds.{ticker}: is not an allowed asset")
        if not (math.isfinite(low) and math.isfinite(high) and 0 <= low <= high <= 1):
            errors.append(f"bounds.{ticker}: must satisfy 0 <= low <= high <= 1")
    movable = [t for t in c.allowed if t not in c.frozen]
    fixed = sum(current.get(t, 0.0) for t in c.frozen)
    if not errors and not (fixed + sum(c.bound(t)[0] for t in movable) <= 1 + WEIGHT_TOLERANCE
                           and fixed + sum(c.bound(t)[1] for t in movable) >= 1 - WEIGHT_TOLERANCE):
        errors.append("bounds: no fully invested allocation fits the bounds and frozen weights")
    return errors


def _violation(checks: Sequence[PolicyCheck]) -> float:
    """Total excess as a share of each limit. An unknown check counts as a full limit."""
    return sum(1.0 if c.distance_to_limit is None else max(0.0, -c.distance_to_limit) / c.policy_limit for c in checks)


def _outside_bounds(weights: Mapping[str, float], c: SearchConstraints) -> float:
    movable = [t for t in c.allowed if t not in c.frozen]
    return sum(max(0.0, c.bound(t)[0] - weights[t], weights[t] - c.bound(t)[1]) for t in movable)


def find_allocation(current: Mapping[str, float], constraints: SearchConstraints, evaluate: Evaluate) -> SearchResult:
    """Return the first compliant allocation found, in order of turnover. Fully deterministic."""
    if errors := _constraint_errors(current, constraints):
        return SearchResult("invalid_constraints", None, None, 0, "; ".join(errors))
    c = constraints
    tickers = sorted({*current, *c.allowed})
    start = {t: float(current.get(t, 0.0)) for t in tickers}
    movable = sorted(t for t in c.allowed if t not in c.frozen)
    evaluations = 0

    def weights_of(moves: tuple[int, ...]) -> dict[str, float]:
        changed = dict(zip(movable, moves))
        return {t: max(0.0, round(w + changed.get(t, 0) * c.step, 10)) for t, w in start.items()}

    beam: list[tuple[int, ...]] = [(0,) * len(movable)]
    seen = set(beam)
    known = False
    for level in range(int(c.max_turnover / c.step + 1e-9) + 1):
        scored = []
        for moves in beam:
            if evaluations >= c.max_evaluations:
                break
            weights = weights_of(moves)
            checks = evaluate(weights)
            evaluations += 1
            known |= all(check.status != "unknown" for check in checks)
            outside = _outside_bounds(weights, c)
            if overall_status(list(checks)) == "within" and outside <= 1e-9:
                return SearchResult("feasible_found", weights, round(level * c.step, 10), evaluations)
            scored.append((_violation(checks) + outside, moves))
        if evaluations >= c.max_evaluations:
            break
        best = [moves for _, moves in sorted(scored)[:c.beam_width]]
        beam = _next_level(best, movable, weights_of, c, seen)
        if not beam:
            break
    if not known:
        return SearchResult("insufficient_data", None, None, evaluations, "a policy limit could not be checked")
    return SearchResult("no_feasible_within_budget", None, None, evaluations,
                        "none found within the turnover and evaluation limits; one may still exist")


def _next_level(states: list[tuple[int, ...]], movable: list[str], weights_of, c: SearchConstraints,
                seen: set) -> list[tuple[int, ...]]:
    """Move one more step from one asset to another. An asset only ever sells or only buys."""
    result = []
    for moves in states:
        weights = weights_of(moves)
        for i, seller in enumerate(movable):
            if moves[i] > 0 or weights[seller] - c.step < c.bound(seller)[0] - 1e-9:
                continue
            for j, buyer in enumerate(movable):
                if i == j or moves[j] < 0 or weights[buyer] + c.step > c.bound(buyer)[1] + 1e-9:
                    continue
                new = tuple(m - (k == i) + (k == j) for k, m in enumerate(moves))
                if new not in seen:
                    seen.add(new)
                    result.append(new)
    return result
