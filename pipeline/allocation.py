"""Evaluate what-if allocations against a stored review, on that review's exact inputs."""
import hashlib
import json
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, fields

from config import ASSET_CLASS, TICKERS
from database import queries
from models.portfolio.allocation import (AllocationError, AllocationRequest, ResolvedAllocation, compare_policy,
                                         resolve_allocation)
from models.portfolio.definition import Portfolio
from models.portfolio.diversification import DiversificationRules, diversification
from models.portfolio.heuristic import METHOD_VERSION as HEURISTIC_VERSION
from models.portfolio.heuristic import Evaluate, SearchConstraints, SearchResult, find_allocation
from models.portfolio.panel import PanelRules, ReturnPanel, build_panel, covariance
from models.portfolio.policy import PolicyCheck, evaluate, policy_values
from models.portfolio.risk import compute_metrics, portfolio_returns
from models.portfolio.scenarios import (EvaluationSettings, ScenarioDefinition, ScenarioInputs, ScenarioResult,
                                        evaluate_scenario)
from pipeline.context import ReviewSettings
from pipeline.scenarios import SCENARIOS

ALLOCATION_VERSION = "1"


@dataclass(frozen=True)
class BaseReview:
    """The frozen inputs of a complete review."""
    run_id: str
    portfolio: Portfolio
    panel: ReturnPanel
    settings: ReviewSettings
    evaluation: EvaluationSettings

    @property
    def weights(self) -> dict[str, float]:
        return self.portfolio.holdings.weights


@dataclass(frozen=True)
class AllocationOutcome:
    run_id: str
    allocation: ResolvedAllocation
    baseline: ScenarioResult
    candidate: ScenarioResult
    outcome: str
    is_new: bool


def _from_parameters(cls, parameters: dict):
    return cls(**{f.name: parameters[f.name] for f in fields(cls) if f.name in parameters})


def load_base_review(conn: sqlite3.Connection, run_id: str, extra_tickers: Collection[str] = ()) -> BaseReview:
    """Rebuild a review's inputs. Fails if prices changed or an added ticker lacks the same history."""
    run = queries.load_run(conn, run_id)
    portfolio = queries.load_portfolio_version(conn, run["portfolio_id"], run["holdings_version"], run["policy_version"])
    parameters = run["parameters"]
    settings = _from_parameters(ReviewSettings, {**parameters,
                                                 "diversification": DiversificationRules(**parameters["diversification"])})
    rules = _from_parameters(PanelRules, parameters)
    prices, held = queries.load_prices(conn, run["as_of_date"]), set(portfolio.holdings.weights)
    panel = build_panel(prices, list(held), ASSET_CLASS, run["as_of_date"], rules)
    if panel.fingerprint != run["source_fingerprint"]:
        raise AllocationError(["base review: stored prices have changed since it ran; run the review again first"])
    if added := sorted(set(extra_tickers) - held):
        wider = build_panel(prices, sorted(held | set(added)), ASSET_CLASS, run["as_of_date"], rules)
        if wider.periods_per_year != panel.periods_per_year:
            raise AllocationError([f"changes: {', '.join(added)} trades on market days, but the base review of a "
                                   "crypto-only portfolio uses every calendar day"])
        if not wider.window.index.equals(panel.window.index):
            raise AllocationError([f"changes: {', '.join(added)} has no prices on every date of the base review window"])
        panel = wider
    evaluation = EvaluationSettings(run["window_end"], run["seed"], panel.periods_per_year, rules.min_observations,
                                    portfolio.policy.limits)
    return BaseReview(run_id, portfolio, panel, settings, evaluation)


def evaluate_weights(base: BaseReview, definition: ScenarioDefinition, weights: dict[str, float]) -> ScenarioResult:
    complete = {ticker: weights.get(ticker, 0.0) for ticker in base.panel.returns.columns}
    return evaluate_scenario(definition, ScenarioInputs(base.panel.window, complete), base.evaluation)


def evaluate_allocation(conn: sqlite3.Connection, run_id: str, request: AllocationRequest,
                        source: str = "manual") -> AllocationOutcome:
    """Compare a requested allocation with its base review and store the result once."""
    added = [t for t in (*request.changes, *request.funding_shares) if t in TICKERS]
    base = load_base_review(conn, run_id, added)
    allocation = resolve_allocation(base.weights, request, TICKERS)
    baseline_definition = SCENARIOS[0].define(base.settings)
    definition = ScenarioDefinition(
        request.name, "allocation", ALLOCATION_VERSION, source, base.settings.horizon_days, base.settings.n_paths,
        base.settings.loss_threshold,
        {"request": json.dumps(asdict(request), sort_keys=True), "effective": json.dumps(allocation.effective)})
    baseline = evaluate_weights(base, baseline_definition, base.weights)
    candidate = evaluate_weights(base, definition, allocation.effective)
    outcome = compare_policy(baseline.checks, candidate.checks)
    key = {"scenario_id": definition.scenario_id}
    is_new = queries.add_scenario(conn, run_id, definition.scenario_id, {
        **candidate.as_rows(),
        "allocations": [{**key, "baseline_scenario_id": baseline_definition.scenario_id, "source": source,
                         "change_mode": request.mode, "funding_rule": request.funding_rule,
                         "turnover": allocation.turnover, "outcome": outcome, "evaluated_at": queries.utc_now()}],
        "allocation_weights": [{**key, "ticker": t, "current_weight": allocation.current[t],
                                "proposed_weight": allocation.proposed[t], "effective_weight": w}
                               for t, w in allocation.effective.items()]})
    return AllocationOutcome(run_id, allocation, baseline, candidate, outcome, is_new)


def policy_evaluator(base: BaseReview) -> Evaluate:
    """Policy checks for any weights on the review's window, without the path simulation."""
    window, e = base.panel.window, base.evaluation
    cov = covariance(window, e.periods_per_year)

    def evaluate_policy(weights: Mapping[str, float]) -> list[PolicyCheck]:
        metrics = compute_metrics(portfolio_returns(window, weights), e.periods_per_year, e.min_observations)
        return evaluate(policy_values(metrics, weights, diversification(weights, cov).effective_bets), e.limits)

    return evaluate_policy


def search_allocation(conn: sqlite3.Connection, run_id: str,
                      constraints: SearchConstraints) -> tuple[SearchResult, AllocationOutcome | None]:
    """Search for a compliant allocation, then check it again through the full evaluator."""
    if unknown := sorted({*constraints.allowed, *constraints.frozen} - set(TICKERS)):
        raise AllocationError([f"allowed: unknown ticker {', '.join(unknown)}"])
    base = load_base_review(conn, run_id, constraints.allowed)
    result = find_allocation(base.weights, constraints, policy_evaluator(base))
    settings = json.dumps(asdict(constraints), sort_keys=True)
    search_id = "h-" + hashlib.sha256(f"{HEURISTIC_VERSION}|{settings}".encode()).hexdigest()[:12]
    outcome = None
    if result.weights is not None:
        request = AllocationRequest(f"Risk-restoring candidate {search_id}", "target_weights", result.weights)
        outcome = evaluate_allocation(conn, run_id, request, "heuristic")
        if outcome.outcome != "within_policy":
            raise RuntimeError(f"search candidate failed its second check: {outcome.outcome}")
    queries.save_search(conn, {
        "calculation_run_id": run_id, "search_id": search_id, "status": result.status, "reason": result.reason,
        "constraints": settings, "method_version": HEURISTIC_VERSION, "evaluations": result.evaluations,
        "turnover": result.turnover, "scenario_id": outcome and outcome.candidate.definition.scenario_id,
        "validated_outcome": outcome and outcome.outcome, "searched_at": queries.utc_now()})
    return result, outcome
