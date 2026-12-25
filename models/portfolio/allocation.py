"""What-if allocations: resolve an explicit request into final weights and judge the outcome.

Nothing here changes the real holdings or suggests a trade.
"""
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from models.portfolio.definition import WEIGHT_TOLERANCE, validate_weights
from models.portfolio.policy import PolicyCheck, overall_status

# mode -> (what a value means, lowest value, highest value)
MODES = {
    "target_weights": ("final weight of every holding", 0.0, 1.0),
    "relative_change": ("fraction of the current weight: -0.5 halves it", -1.0, 10.0),
    "percentage_points": ("amount added to the weight: -0.05 takes 5 points off", -1.0, 1.0),
}
FUNDING_RULES = ("none", "proportional", "tickers")


class AllocationError(ValueError):
    """Every problem in an allocation request, each prefixed with its field."""

    def __init__(self, errors: Sequence[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class AllocationRequest:
    """funding says who absorbs the difference: nobody, all unchanged holdings, or named tickers by share."""
    name: str
    mode: str
    changes: Mapping[str, float]
    funding_rule: str = "none"
    funding_shares: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedAllocation:
    current: dict[str, float]
    proposed: dict[str, float]  # after the changes, before funding
    effective: dict[str, float]  # what is evaluated

    @property
    def turnover(self) -> float:
        """Half the sum of absolute weight changes."""
        return 0.5 * sum(abs(self.effective[t] - self.current[t]) for t in self.effective)


def parse_request(raw: object) -> AllocationRequest:
    """Read the JSON form: {name, mode, changes, funding: {rule, shares}}."""
    if not isinstance(raw, dict):
        raise AllocationError(["file: must contain one JSON object"])
    funding = raw.get("funding", {"rule": "none"})
    errors = []
    if not isinstance(raw.get("name"), str) or not raw["name"].strip():
        errors.append("name: must be non-empty text")
    if raw.get("mode") not in MODES:
        meanings = "; ".join(f"{mode} ({meaning[0]})" for mode, meaning in MODES.items())
        errors.append(f"mode: state how to read the numbers, one of {meanings}")
    if not isinstance(raw.get("changes"), dict) or not raw["changes"]:
        errors.append("changes: must be an object of ticker and number")
    if not isinstance(funding, dict) or funding.get("rule") not in FUNDING_RULES:
        errors.append(f"funding.rule: must be one of {FUNDING_RULES}")
    elif not isinstance(funding.get("shares", {}), dict):
        errors.append("funding.shares: must be an object of ticker and share")
    if errors:
        raise AllocationError(errors)
    changes, shares = ({t: float(v) if _number(v) else v for t, v in numbers.items()}  # 0 and 0.0 are one request
                       for numbers in (raw["changes"], funding.get("shares", {})))
    return AllocationRequest(raw["name"].strip(), raw["mode"], changes, funding["rule"], shares)


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _apply_changes(current: Mapping[str, float], request: AllocationRequest) -> dict[str, float]:
    _, low, high = MODES[request.mode]
    errors = [f"changes.{t}: must be from {low} to {high} as a fraction, got {v!r}"
              for t, v in request.changes.items() if not _number(v) or not low <= v <= high]
    held = {t for t, w in current.items() if w > 0}
    if request.mode == "relative_change":
        errors += [f"changes.{t}: not held, so a relative change has no meaning" for t in request.changes if t not in held]
    if request.mode == "target_weights":
        errors += [f"changes.{t}: state a target for every current holding (0 to sell all)"
                   for t in sorted(held - set(request.changes))]
        if request.funding_rule != "none":
            errors.append("funding.rule: must be none, because target weights are already final")
    if errors:
        raise AllocationError(errors)
    if request.mode == "target_weights":
        return {t: float(v) for t, v in request.changes.items()}
    proposed = dict(current)
    for ticker, value in request.changes.items():
        before = current.get(ticker, 0.0)
        proposed[ticker] = before * (1 + value) if request.mode == "relative_change" else before + value
    return proposed


def _funding_shares(proposed: Mapping[str, float], request: AllocationRequest) -> dict[str, float]:
    if request.funding_rule == "tickers":
        shares = dict(request.funding_shares)
        errors = [f"funding.shares.{t}: is also changed" for t in shares if t in request.changes]
        errors += [f"funding.shares.{t}: must be a positive number" for t, s in shares.items() if not _number(s) or s <= 0]
        if not errors and not math.isclose(sum(shares.values()), 1.0, abs_tol=WEIGHT_TOLERANCE):
            errors.append("funding.shares: must sum to 1.0")
        if errors:
            raise AllocationError(errors)
        return shares
    unchanged = {t: w for t, w in proposed.items() if t not in request.changes and w > 0}
    if not unchanged:
        raise AllocationError(["funding.rule: proportional needs at least one unchanged holding"])
    return {t: w / sum(unchanged.values()) for t, w in unchanged.items()}


def resolve_allocation(current: Mapping[str, float], request: AllocationRequest,
                       known_tickers: Sequence[str]) -> ResolvedAllocation:
    """Turn a request into complete final weights, or raise AllocationError."""
    proposed = _apply_changes(current, request)
    effective = dict(proposed)
    residual = 1.0 - sum(proposed.values())
    if abs(residual) > WEIGHT_TOLERANCE:
        if request.funding_rule == "none":
            raise AllocationError([f"weights: sum to {1 - residual:.4f}; choose a funding rule for the "
                                   f"remaining {residual:+.4f}"])
        for ticker, share in _funding_shares(proposed, request).items():
            effective[ticker] = effective.get(ticker, 0.0) + share * residual
    if errors := validate_weights(list(effective.items()), list(known_tickers)):
        raise AllocationError(errors)
    tickers = sorted({*current, *effective})
    return ResolvedAllocation(*({t: float(weights.get(t, 0.0)) for t in tickers}
                                for weights in (current, proposed, effective)))


def compare_policy(before: Sequence[PolicyCheck], after: Sequence[PolicyCheck]) -> str:
    """within_policy, not_verified, improved_but_breaching or breaching.

    improved_but_breaching needs a smaller breach somewhere, no larger breach
    and no new one, so a gain in one metric cannot hide a loss in another.
    """
    status = overall_status(list(after))
    if any(c.status == "unknown" for c in after) and status != "breach":
        return "not_verified"
    if status == "within":
        return "within_policy"
    if any(c.status == "unknown" for c in after):
        return "breaching"
    old = {c.limit_name: c for c in before}

    def excess(check: PolicyCheck) -> float:
        return max(0.0, -(check.distance_to_limit or 0.0))

    changes = [excess(c) - excess(old[c.limit_name]) for c in after]
    improved = min(changes) < -1e-9 and max(changes) <= 1e-9
    return "improved_but_breaching" if improved else "breaching"
