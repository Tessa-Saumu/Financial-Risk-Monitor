"""Changes in risk over 7 and 30 calendar days."""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from models.portfolio.risk import RiskMetrics, loss

LOOKBACK_DAYS = (7, 30)
MAX_COMPARISON_AGE_DAYS = 5

# metric -> (unit, how to read it so that a rise means more risk)
TRACKED_METRICS = {
    "volatility": ("percentage points", lambda m: m.volatility),
    "var_loss": ("percentage points", lambda m: loss(m.var_95)),
    "cvar_loss": ("percentage points", lambda m: loss(m.cvar_95)),
    "drawdown_loss": ("percentage points", lambda m: loss(m.max_drawdown)),
    "risk_score": ("score points", lambda m: m.risk_score),
}
# Smallest rise, over either lookback, that raises an attention event.
MEANINGFUL_RISE = {"volatility": 0.03, "cvar_loss": 0.005, "drawdown_loss": 0.05, "risk_score": 0.10}


@dataclass(frozen=True)
class Comparison:
    change: float | None
    comparison_date: str | None


def compare(history: Mapping[str, float], current_date: str, days: int) -> Comparison:
    """Change since the latest observation at or before current_date - days, if recent enough."""
    target = date.fromisoformat(current_date) - timedelta(days=days)
    earliest = (target - timedelta(days=MAX_COMPARISON_AGE_DAYS)).isoformat()
    base = max((d for d in history if earliest <= d <= target.isoformat()), default=None)
    if base is None or current_date not in history:
        return Comparison(None, None)
    return Comparison(history[current_date] - history[base], base)


def risk_changes(subject: str, history: Mapping[str, RiskMetrics], current_date: str) -> list[dict]:
    """One row per tracked metric. Changes use constant weights, so they are market-driven."""
    valid = {day: m for day, m in history.items() if m.status == "ok"}
    rows = []
    for metric, (unit, read) in TRACKED_METRICS.items():
        values = {day: read(m) for day, m in valid.items()}
        row = {"subject": subject, "metric": metric, "unit": unit, "current_value": values.get(current_date)}
        for days in LOOKBACK_DAYS:
            result = compare(values, current_date, days)
            row[f"change_{days}d"] = result.change
            row[f"comparison_date_{days}d"] = result.comparison_date
        rows.append(row)
    return rows


def is_meaningful_rise(row: Mapping) -> bool | None:
    """True or False, or None when neither lookback is available."""
    changes = [row[f"change_{d}d"] for d in LOOKBACK_DAYS if row[f"change_{d}d"] is not None]
    return max(changes) >= MEANINGFUL_RISE[row["metric"]] if changes else None
