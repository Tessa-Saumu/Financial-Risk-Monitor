"""Views read by the Risk Outlook & Regime page. Comparisons use stored reviews of the same portfolio only."""

_COMPONENT = """CASE {0} WHEN 'rate_direction' THEN 'Interest rates' WHEN 'yield_curve' THEN 'Yield curve'
        WHEN 'inflation_trend' THEN 'Inflation' WHEN 'volatility_regime' THEN 'VIX' ELSE {0} END"""
_BASIS = """CASE {0} WHEN 'assumed_lag_revised_data' THEN 'Revised data, assumed release dates' ELSE {0} END"""
_STATE = """CASE WHEN {0}.state <> 'unknown' THEN {0}.state WHEN {0}.freshness = 'stale' THEN 'UNKNOWN (stale)'
        ELSE 'UNKNOWN' END"""

# Regime history lists the reviews up to the selected one, so a later review never appears.
OUTLOOK_VIEWS = f"""
CREATE VIEW pbi_macro_context AS
WITH ordered AS (
    SELECT calculation_run_id, LAG(calculation_run_id) OVER (PARTITION BY portfolio_id ORDER BY as_of_date)
        AS previous_run_id, LAG(as_of_date) OVER (PARTITION BY portfolio_id ORDER BY as_of_date) AS previous_as_of
    FROM pbi_reviews
), compared AS (
    SELECT k.*, o.previous_as_of, p.state AS previous_state,
        CASE WHEN p.state IS NULL THEN 'No earlier value'
             WHEN p.classifier_version <> k.classifier_version THEN 'Not comparable'
             WHEN p.state = k.state THEN 'Unchanged' WHEN k.state = 'unknown' THEN 'Now unknown'
             WHEN p.state = 'unknown' THEN 'Now known' ELSE 'Changed' END AS change_label
    FROM macro_context k JOIN ordered o USING (calculation_run_id)
    LEFT JOIN macro_context p ON p.calculation_run_id = o.previous_run_id AND p.component = k.component
)
SELECT k.calculation_run_id, k.component, {_COMPONENT.format('k.component')} AS component_label, k.state,
    {_STATE.format('k')} AS state_label, k.value,
    CASE k.component WHEN 'volatility_regime' THEN 'index level' ELSE 'percentage points' END AS unit,
    k.observation_date, k.available_date, COALESCE(k.freshness, 'missing') AS freshness, k.reason,
    {_BASIS.format('k.availability_basis')} AS basis_label, k.classifier_version, k.previous_as_of,
    k.previous_state, k.change_label,
    CASE WHEN k.change_label IN ('Changed', 'Now unknown', 'Now known') THEN 1 ELSE 0 END AS is_changed
FROM compared k;

CREATE VIEW pbi_regime_history AS
SELECT r.calculation_run_id, h.as_of_date AS review_date, k.component,
    {_COMPONENT.format('k.component')} AS component_label, {_STATE.format('k')} AS state_label, k.value
FROM pbi_reviews r JOIN pbi_reviews h ON h.portfolio_id = r.portfolio_id AND h.as_of_date <= r.as_of_date
JOIN macro_context k ON k.calculation_run_id = h.calculation_run_id;

CREATE VIEW pbi_regime_summary AS
SELECT k.calculation_run_id, k.status, k.reason, k.match_level,
    CASE k.left_out WHEN '[]' THEN 'None'
         ELSE REPLACE(REPLACE(REPLACE(k.left_out, '[', ''), ']', ''), '"', '') END AS left_out,
    k.history_start, k.history_end, k.history_observations, k.comparable_observations, k.episode_count,
    k.episode_observations, k.median_volatility, k.median_drawdown, k.worst_drawdown, k.elevated_threshold,
    k.elevated_frequency,
    CASE k.basis WHEN 'hypothetical_fixed_allocation_replay' THEN 'Hypothetical replay of current weights'
         ELSE k.basis END AS exposure_basis,
    {_BASIS.format('k.availability_basis')} AS basis_label, k.rule_version
FROM regime_summaries k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_regime_episodes AS
SELECT k.calculation_run_id, k.episode, k.start_date, k.end_date, k.observations, k.matched_observations,
    k.volatility, k.max_drawdown, CASE k.elevated WHEN 1 THEN 'Elevated' ELSE 'Not elevated' END AS elevated_label,
    CASE k.is_current WHEN 1 THEN 'Current (not summarized)' ELSE 'Past' END AS period_label
FROM regime_episodes k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_risk_outlook AS
SELECT k.calculation_run_id, k.status, k.reason, k.method, k.point, k.lower, k.upper, k.origin_date, k.target_start,
    k.target_end, k.horizon_intervals, k.outlook_version
FROM risk_outlook k JOIN pbi_reviews r USING (calculation_run_id);
"""
