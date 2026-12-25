"""Portfolio and risk-policy contract: parse, validate and version user input."""
import hashlib
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date

SUPPORTED_CURRENCIES = ("USD",)
WEIGHT_TOLERANCE = 1e-4
CONFIDENCE = 0.95
HORIZON_DAYS = 1


@dataclass(frozen=True)
class LimitRule:
    """How one policy limit is read."""
    metric: str
    bound: str  # "upper" or "lower"
    unit: str
    maximum: float  # largest accepted limit value


LIMIT_RULES = {
    "max_volatility": LimitRule("volatility", "upper", "annualized fraction", 5.0),
    "max_drawdown": LimitRule("drawdown_loss", "upper", "loss fraction", 1.0),
    "max_cvar": LimitRule("cvar_loss", "upper", "1-day loss fraction", 1.0),
    "max_single_name_weight": LimitRule("single_name_weight", "upper", "capital fraction", 1.0),
    "min_effective_bets": LimitRule("effective_bets", "lower", "count", 1000.0),
}


class PortfolioConfigError(ValueError):
    """Every problem found in one portfolio file, each prefixed with its field."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass(frozen=True)
class RiskPolicy:
    effective_date: str
    limits: dict[str, float]
    confidence: float = CONFIDENCE
    horizon_days: int = HORIZON_DAYS

    @property
    def version(self) -> str:
        return _version("p", asdict(self))


@dataclass(frozen=True)
class Holdings:
    as_of_date: str
    weights: dict[str, float]

    @property
    def version(self) -> str:
        return _version("h", asdict(self))


@dataclass(frozen=True)
class Portfolio:
    portfolio_id: str
    portfolio_name: str
    base_currency: str
    active: bool
    holdings: Holdings
    policy: RiskPolicy


def _version(prefix: str, content: dict) -> str:
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return f"{prefix}-{hashlib.sha256(canonical.encode()).hexdigest()[:12]}"


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _check_text(value, field: str, errors: list[str]) -> None:
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{field}: must be non-empty text")


def _check_date(value, field: str, errors: list[str]) -> None:
    try:
        valid = date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        valid = False
    if not valid:
        errors.append(f"{field}: must be a YYYY-MM-DD date, got {value!r}")


def _section(raw: dict, field: str, errors: list[str]) -> dict:
    value = raw.get(field)
    if isinstance(value, dict):
        return value
    errors.append(f"{field}: must be an object")
    return {}


def validate_weights(positions: list[tuple[str, float]], known_tickers: list[str]) -> list[str]:
    """Return field-specific errors for a long-only, fully invested allocation."""
    if not positions:
        return ["weights: at least one holding is required"]
    errors = [f"weights.{t}: duplicate ticker" for t, n in Counter(t for t, _ in positions).items() if n > 1]
    for ticker, weight in positions:
        if ticker not in known_tickers:
            errors.append(f"weights.{ticker}: unknown ticker")
        if not _is_number(weight):
            errors.append(f"weights.{ticker}: must be a finite number, got {weight!r}")
        elif weight < 0:
            errors.append(f"weights.{ticker}: must not be negative, got {weight}")
    if not errors:
        total = sum(weight for _, weight in positions)
        if abs(total - 1.0) > WEIGHT_TOLERANCE:
            errors.append(f"weights: must sum to 1.0 within {WEIGHT_TOLERANCE}, got {total:.6f}")
    return errors


def _validate_policy(policy: dict, errors: list[str]) -> dict:
    _check_date(policy.get("effective_date"), "policy.effective_date", errors)
    if policy.get("confidence", CONFIDENCE) != CONFIDENCE:
        errors.append(f"policy.confidence: only {CONFIDENCE} is supported")
    if policy.get("horizon_days", HORIZON_DAYS) != HORIZON_DAYS:
        errors.append(f"policy.horizon_days: only {HORIZON_DAYS} is supported")
    limits = _section(policy, "limits", errors)
    for name, value in limits.items():
        rule = LIMIT_RULES.get(name)
        if rule is None:
            errors.append(f"policy.limits.{name}: unknown limit")
        elif not _is_number(value) or not 0 < value <= rule.maximum:
            errors.append(f"policy.limits.{name}: must be in (0, {rule.maximum}] {rule.unit}, got {value!r}")
    if not limits:
        errors.append("policy.limits: at least one limit is required")
    return limits


def parse_portfolio(raw: dict, known_tickers: list[str]) -> Portfolio:
    """Build a Portfolio, or raise PortfolioConfigError listing every problem."""
    if not isinstance(raw, dict):
        raise PortfolioConfigError(["file: must contain one JSON object"])
    errors: list[str] = []
    for field in ("portfolio_id", "portfolio_name"):
        _check_text(raw.get(field), field, errors)
    if raw.get("base_currency") not in SUPPORTED_CURRENCIES:
        errors.append(f"base_currency: must be one of {SUPPORTED_CURRENCIES}, got {raw.get('base_currency')!r}")
    if not isinstance(raw.get("active"), bool):
        errors.append("active: must be true or false")

    holdings = _section(raw, "holdings", errors)
    _check_date(holdings.get("as_of_date"), "holdings.as_of_date", errors)
    rows = holdings.get("weights")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        errors.append("holdings.weights: must be a list of {ticker, weight} objects")
        rows = []
    else:
        errors += validate_weights([(str(r.get("ticker")), r.get("weight")) for r in rows], known_tickers)

    policy = _section(raw, "policy", errors)
    limits = _validate_policy(policy, errors)
    if errors:
        raise PortfolioConfigError(errors)
    return Portfolio(
        raw["portfolio_id"], raw["portfolio_name"], raw["base_currency"], raw["active"],
        Holdings(holdings["as_of_date"], {r["ticker"]: float(r["weight"]) for r in rows}),
        RiskPolicy(policy["effective_date"], {k: float(v) for k, v in limits.items()}),
    )
