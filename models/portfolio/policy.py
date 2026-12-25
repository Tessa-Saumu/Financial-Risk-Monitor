"""Evaluate risk metrics against policy limits."""
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from models.portfolio.definition import LIMIT_RULES
from models.portfolio.risk import RiskMetrics, loss

RULE_VERSION = "policy-1"
BOUNDARY_TOLERANCE = 1e-12
NEAR_LIMIT_FRACTION = 0.10  # headroom at or below 10% of the limit
HIGH_BREACH_FRACTION = 0.20  # excess at or above 20% of the limit


@dataclass(frozen=True)
class PolicyCheck:
    """distance_to_limit is positive inside the limit and negative in breach."""
    limit_name: str
    metric: str
    current_value: float | None
    policy_limit: float
    distance_to_limit: float | None
    status: str  # within, breach or unknown
    severity: str  # none, near_limit, medium, high or unknown

    def as_row(self) -> dict:
        return {**asdict(self), "rule_version": RULE_VERSION}


def policy_values(metrics: RiskMetrics, weights: Mapping[str, float],
                  effective_bets: float | None = None) -> dict[str, float | None]:
    """Values compared with limits. Losses are positive magnitudes."""
    known = metrics.status == "ok"
    return {
        "volatility": metrics.volatility,
        "drawdown_loss": loss(metrics.max_drawdown) if known else None,
        "cvar_loss": loss(metrics.cvar_95) if known else None,
        "single_name_weight": max(weights.values()),
        "effective_bets": effective_bets,
    }


def _severity(distance: float, limit: float) -> str:
    if distance < 0:
        return "high" if -distance >= HIGH_BREACH_FRACTION * limit - BOUNDARY_TOLERANCE else "medium"
    return "near_limit" if distance <= NEAR_LIMIT_FRACTION * limit + BOUNDARY_TOLERANCE else "none"


def evaluate(values: Mapping[str, float | None], limits: Mapping[str, float]) -> list[PolicyCheck]:
    """Check every configured limit. A value equal to its limit is within policy."""
    checks = []
    for name, limit in limits.items():
        rule = LIMIT_RULES[name]
        value = values.get(rule.metric)
        if value is None:
            checks.append(PolicyCheck(name, rule.metric, None, limit, None, "unknown", "unknown"))
            continue
        distance = limit - value if rule.bound == "upper" else value - limit
        distance = 0.0 if abs(distance) <= BOUNDARY_TOLERANCE else distance
        checks.append(PolicyCheck(name, rule.metric, value, limit, distance,
                                  "breach" if distance < 0 else "within", _severity(distance, limit)))
    return checks


def overall_status(checks: list[PolicyCheck]) -> str:
    """breach if any limit is broken, unknown if any cannot be checked, otherwise within."""
    statuses = {check.status for check in checks}
    return next((s for s in ("breach", "unknown") if s in statuses), "within")
