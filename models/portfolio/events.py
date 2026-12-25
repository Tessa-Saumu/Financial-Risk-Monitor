"""Event lifecycle: turn rule results into events that keep their identity between reviews."""
import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

OPEN_STATUSES = ("active", "reopened", "unknown")


@dataclass(frozen=True)
class Signal:
    """One rule result. triggered is None when the rule could not be evaluated."""
    event_type: str
    subject: str
    metric: str
    triggered: bool | None
    severity: str = "none"
    rule_version: str = ""
    details: Mapping = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, str]:
        return self.event_type, self.subject, self.metric


@dataclass(frozen=True)
class PreviousReview:
    """What the next review needs to know about the last one."""
    run_id: str
    date: str
    holdings_version: str
    policy_version: str
    events: tuple[dict, ...]
    risk: dict


def _event_id(portfolio_id: str, key: tuple, first_date: str) -> str:
    return "e-" + hashlib.sha256("|".join((portfolio_id, *key, first_date)).encode()).hexdigest()[:16]


def _next_status(triggered: bool | None, before: str | None) -> str | None:
    """Decision table. None means there is no event."""
    if before is None:
        return "active" if triggered else None
    if triggered:
        return "reopened" if before == "resolved" else "active"
    if before == "resolved":
        return "resolved"
    return "unknown" if triggered is None else "resolved"


def update_events(portfolio_id: str, event_date: str, signals: Iterable[Signal], previous: Iterable[Mapping],
                  has_previous_review: bool) -> list[dict]:
    """Return this review's events from its signals and the previous review's events.

    onset_known is False when the first review already breaches, because the
    breach may have started before monitoring did.
    """
    before = {(e["event_type"], e["subject"], e["metric"]): e for e in previous}
    current = {s.key: s for s in signals}
    # A rule that no longer exists (for example a removed limit) closes its event.
    for key in before.keys() - current.keys():
        current[key] = Signal(*key, triggered=False, rule_version=before[key]["rule_version"])
    events = []
    for key, signal in sorted(current.items()):
        old = before.get(key)
        status = _next_status(signal.triggered, old and old["breach_status"])
        if status is None:
            continue
        first_date = old["first_breached_date"] if old else event_date
        details = {name: signal.details.get(name) for name in
                   ("current_value", "policy_limit", "distance_to_limit", "change_7d", "change_30d",
                    "lookback_change")}
        events.append({
            "event_id": old["event_id"] if old else _event_id(portfolio_id, key, first_date),
            "portfolio_id": portfolio_id, "event_date": event_date,
            "event_type": signal.event_type, "subject": signal.subject, "metric": signal.metric, **details,
            "severity": {"resolved": "none", "unknown": "unknown"}.get(status, signal.severity),
            "breach_status": status, "first_breached_date": first_date,
            "status_since": old["status_since"] if old and old["breach_status"] == status else event_date,
            "onset_known": old["onset_known"] if old else int(has_previous_review),
            "rule_version": signal.rule_version,
        })
    return events
