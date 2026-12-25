"""Views read by the Scenario Lab page. A delta is NULL whenever the two values are not comparable."""
from database.decomposition_views import _METRIC_LABEL, _VALUE_KIND

_METRICS = {"volatility": "portfolio_volatility", "var_95": "portfolio_var", "cvar_95": "portfolio_cvar",
            "max_drawdown": "portfolio_drawdown", "risk_score": "risk_score", "effective_bets": "effective_bets"}
_VALUES = ",\n    ".join(
    f"s.{c} AS {n}, b.{c} AS baseline_{n},\n    "
    f"CASE WHEN s.scenario_type NOT IN ('baseline', 'historical_replay') THEN s.{c} - b.{c} END AS {n}_delta"
    for n, c in _METRICS.items())


def _keyed(columns: str, source: str) -> str:
    return f"SELECT {columns} FROM {source} JOIN pbi_reviews r USING (calculation_run_id)"


SCENARIO_VIEWS = f"""
CREATE VIEW pbi_scenarios AS
WITH checks AS (
    SELECT calculation_run_id, scenario_id, SUM(status = 'breach') AS breaches, SUM(status = 'unknown') AS unknowns
    FROM scenario_policy_checks GROUP BY calculation_run_id, scenario_id
)
SELECT s.calculation_run_id, s.scenario_id,
    CASE WHEN COUNT(*) OVER (PARTITION BY s.calculation_run_id, s.scenario_name) > 1
         THEN s.scenario_name || ' [' || s.scenario_id || ']' ELSE s.scenario_name END AS scenario_label,
    CASE WHEN a.source = 'heuristic' THEN 'Heuristic candidate' WHEN a.source = 'manual' THEN 'Manual allocation'
         WHEN s.scenario_type = 'baseline' THEN 'Current baseline'
         WHEN s.scenario_type = 'synthetic' THEN 'Synthetic stress'
         WHEN s.scenario_type = 'historical_replay' THEN 'Historical replay' ELSE s.scenario_type END AS type_label,
    s.status, s.reason, s.parameters, s.window_start, s.window_end, s.horizon_days,
    CASE WHEN s.status = 'unavailable' THEN 'Unavailable: ' || COALESCE(s.reason, 'no reason stored')
         WHEN a.outcome = 'within_policy' THEN 'Within policy'
         WHEN a.outcome = 'improved_but_breaching' THEN 'Improved but still breaching'
         WHEN a.outcome = 'breaching' THEN 'Breaching'
         WHEN a.outcome = 'not_verified' THEN 'Not verified: a limit could not be checked'
         WHEN c.breaches > 0 THEN 'Breaching' WHEN c.unknowns > 0 THEN 'Not verified: a limit could not be checked'
         WHEN c.breaches IS NULL THEN 'Not verified: no policy checks stored' ELSE 'Within policy' END
    || CASE WHEN s.status = 'ok' AND t.one_off_return <> 0 THEN '. The one-off loss is not part of these checks'
            ELSE '' END AS outcome_label,
    {_VALUES},
    t.one_off_return, a.turnover, a.funding_rule, a.change_mode, a.evaluated_at,
    m.terminal_loss_probability, m.path_drawdown_probability, m.loss_threshold,
    p.cumulative_return AS replay_return, p.max_drawdown AS replay_drawdown, p.return_count AS replay_returns,
    p.matched_cumulative_return AS matched_return, p.matched_max_drawdown AS matched_drawdown, p.metrics_reason
FROM scenarios s JOIN pbi_reviews r USING (calculation_run_id)
LEFT JOIN scenarios b ON b.calculation_run_id = s.calculation_run_id AND b.scenario_type = 'baseline'
LEFT JOIN checks c ON c.calculation_run_id = s.calculation_run_id AND c.scenario_id = s.scenario_id
LEFT JOIN allocations a ON a.calculation_run_id = s.calculation_run_id AND a.scenario_id = s.scenario_id
LEFT JOIN scenario_assumptions t ON t.calculation_run_id = s.calculation_run_id AND t.scenario_id = s.scenario_id
LEFT JOIN simulation_summaries m ON m.calculation_run_id = s.calculation_run_id AND m.scenario_id = s.scenario_id
LEFT JOIN scenario_replays p ON p.calculation_run_id = s.calculation_run_id AND p.scenario_id = s.scenario_id;

CREATE VIEW pbi_scenario_checks AS
SELECT k.calculation_run_id, k.scenario_id, k.limit_name, {_METRIC_LABEL.format('k.metric')} AS metric_label,
    {_VALUE_KIND.format('k.metric')} AS value_kind, b.current_value AS before_value, k.current_value AS after_value,
    k.policy_limit, k.distance_to_limit, COALESCE(b.status, 'unknown') AS before_status, k.status AS after_status
FROM scenario_policy_checks k JOIN pbi_reviews r USING (calculation_run_id)
LEFT JOIN policy_checks b ON b.calculation_run_id = k.calculation_run_id AND b.limit_name = k.limit_name;

CREATE VIEW pbi_scenario_weights AS
{_keyed('k.calculation_run_id, k.scenario_id, k.ticker, k.current_weight, k.proposed_weight, k.effective_weight',
        'allocation_weights k')};

CREATE VIEW pbi_scenario_contributions AS
SELECT k.calculation_run_id, k.scenario_id, k.ticker, b.percentage AS current_share, k.percentage AS scenario_share,
    k.status
FROM scenario_contributions k JOIN pbi_reviews r USING (calculation_run_id)
LEFT JOIN risk_contributions b ON b.calculation_run_id = k.calculation_run_id AND b.ticker = k.ticker;

CREATE VIEW pbi_scenario_bands AS
{_keyed('k.calculation_run_id, k.scenario_id, k.percentile, k.step, k.date, k.value', 'scenario_bands k')};

CREATE VIEW pbi_replay_path AS
{_keyed('k.calculation_run_id, k.scenario_id, k.step, k.date, k.value, k.drawdown', 'scenario_replay_path k')};

CREATE VIEW pbi_allocation_searches AS
SELECT k.calculation_run_id, k.search_id, k.status,
    CASE k.status WHEN 'feasible_found' THEN 'Feasible candidate found'
         WHEN 'no_feasible_within_budget' THEN 'No feasible candidate found within budget'
         WHEN 'insufficient_data' THEN 'Not verified: insufficient data' ELSE 'Invalid constraints' END AS outcome_label,
    k.reason, k.evaluations, k.turnover, k.scenario_id, k.searched_at
FROM allocation_searches k JOIN pbi_reviews r USING (calculation_run_id);
"""
