"""Stable views read by the Power BI report. Every fact view is keyed by calculation_run_id only."""

_METRIC_LABEL = """CASE {0} WHEN 'volatility' THEN 'Volatility (annualized)'
        WHEN 'var_loss' THEN 'VaR loss (1-day)' WHEN 'cvar_loss' THEN 'CVaR loss (1-day)'
        WHEN 'drawdown_loss' THEN 'Maximum drawdown loss' WHEN 'risk_score' THEN 'Risk score (0 to 1)'
        WHEN 'single_name_weight' THEN 'Largest holding weight' WHEN 'effective_bets' THEN 'Effective bets'
        ELSE {0} END"""
_VALUE_KIND = "CASE WHEN {0} IN ('risk_score', 'effective_bets') THEN 'number' ELSE 'percent' END"

DASHBOARD_VIEWS = f"""
CREATE VIEW pbi_reviews AS
WITH ranked AS (
    SELECT r.*, ROW_NUMBER() OVER (
        PARTITION BY portfolio_id, as_of_date ORDER BY finished_at DESC, rowid DESC) AS recency
    FROM calculation_runs r WHERE status = 'complete'
), checks AS (
    SELECT calculation_run_id, COUNT(*) AS n, SUM(status = 'breach') AS breaches, SUM(status = 'unknown') AS unknowns
    FROM policy_checks GROUP BY calculation_run_id
)
SELECT r.calculation_run_id, r.portfolio_id,
    p.portfolio_name || ' (' || r.portfolio_id || ')' AS portfolio_label,
    p.portfolio_name || ' (' || r.portfolio_id || ') as of ' || r.as_of_date AS review_label,
    r.as_of_date, r.as_of_date AS as_of_label,
    CASE WHEN r.as_of_date = MAX(r.as_of_date) OVER (PARTITION BY r.portfolio_id) THEN 1 ELSE 0 END AS is_latest,
    r.window_start, r.window_end,
    CAST(julianday(r.as_of_date) - julianday(r.window_end) AS INTEGER) AS price_age_days,
    REPLACE(substr(r.finished_at, 1, 16), 'T', ' ') AS finished_at, r.holdings_version, r.policy_version, r.calculation_version, r.confidence, r.horizon_days,
    CASE WHEN h.as_of_date > r.as_of_date THEN 'Hypothetical: holdings date is after the review'
         ELSE 'Holdings in force at the review date' END AS exposure_label,
    CASE WHEN c.n IS NULL THEN 'not_evaluated' WHEN c.breaches > 0 THEN 'breach'
         WHEN c.unknowns > 0 THEN 'unknown' ELSE 'within' END AS policy_status,
    COALESCE(c.breaches, 0) AS breach_count, COALESCE(c.unknowns, 0) AS unknown_count
FROM ranked r
JOIN portfolios p USING (portfolio_id)
JOIN holdings_versions h ON h.portfolio_id = r.portfolio_id AND h.holdings_version = r.holdings_version
LEFT JOIN checks c ON c.calculation_run_id = r.calculation_run_id
WHERE r.recency = 1;

CREATE VIEW pbi_portfolio_risk AS
SELECT k.calculation_run_id, k.date, CASE WHEN k.date = r.window_end THEN 1 ELSE 0 END AS is_current,
    k.basis, k.volatility, k.var_95, k.cvar_95, k.current_drawdown, k.max_drawdown, k.risk_score,
    k.sample_count, k.status
FROM portfolio_risk k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_asset_risk AS
SELECT k.calculation_run_id, k.ticker, k.date, CASE WHEN k.date = r.window_end THEN 1 ELSE 0 END AS is_current,
    k.volatility, k.var_95, k.cvar_95, k.current_drawdown, k.max_drawdown, k.risk_score, k.sample_count, k.status
FROM asset_risk k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_holdings AS
SELECT r.calculation_run_id, h.ticker, h.weight
FROM pbi_reviews r
JOIN holdings h ON h.portfolio_id = r.portfolio_id AND h.holdings_version = r.holdings_version;

CREATE VIEW pbi_policy_checks AS
SELECT k.calculation_run_id, k.limit_name, k.metric, {_METRIC_LABEL.format('k.metric')} AS metric_label,
    {_VALUE_KIND.format('k.metric')} AS value_kind,
    CASE WHEN k.limit_name LIKE 'min%' THEN 'at least' ELSE 'at most' END AS bound,
    k.current_value, k.policy_limit, k.distance_to_limit, k.status, k.severity, k.rule_version
FROM policy_checks k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_risk_changes AS
SELECT k.calculation_run_id, k.subject, CASE WHEN k.subject = 'portfolio' THEN 1 ELSE 0 END AS is_portfolio,
    k.metric, {_METRIC_LABEL.format('k.metric')} AS metric_label, {_VALUE_KIND.format('k.metric')} AS value_kind,
    k.unit, k.current_value, k.change_7d, k.comparison_date_7d, k.change_30d, k.comparison_date_30d
FROM risk_changes k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_events AS
SELECT k.calculation_run_id, k.event_id, k.event_date, k.event_type,
    CASE k.event_type WHEN 'policy_breach' THEN 'Policy breach' WHEN 'risk_increase' THEN 'Risk increase'
         ELSE k.event_type END AS event_label,
    CASE k.subject WHEN 'portfolio' THEN 'Portfolio' ELSE k.subject END AS subject_label,
    k.metric, {_METRIC_LABEL.format('k.metric')} AS metric_label, {_VALUE_KIND.format('k.metric')} AS value_kind,
    k.current_value, k.policy_limit, k.distance_to_limit, k.change_7d, k.change_30d, k.severity, k.breach_status,
    CASE WHEN k.breach_status = 'resolved' THEN 0 ELSE 1 END AS needs_attention,
    k.first_breached_date, k.onset_known,
    CASE k.onset_known WHEN 1 THEN k.first_breached_date
         ELSE 'On or before ' || k.first_breached_date END AS onset_label,
    k.status_since, k.rule_version
FROM risk_events k JOIN pbi_reviews r USING (calculation_run_id);
"""
