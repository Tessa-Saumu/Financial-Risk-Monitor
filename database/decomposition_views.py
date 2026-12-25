"""Views read by the Risk Decomposition page. Totals are taken over the whole run, never a filtered subset."""

ROUNDING = 1e-9  # largest accepted gap between summed contributions and portfolio volatility
TOP_DRIVERS = 3

_METRIC_LABEL = """CASE {0} WHEN 'weighted_correlation' THEN 'Weighted correlation'
        WHEN 'diversification_benefit' THEN 'Diversification benefit'
        WHEN 'volatility' THEN 'Volatility (annualized)'
        WHEN 'var_loss' THEN 'VaR loss (1-day)' WHEN 'cvar_loss' THEN 'CVaR loss (1-day)'
        WHEN 'drawdown_loss' THEN 'Maximum drawdown loss' WHEN 'risk_score' THEN 'Risk score (0 to 1)'
        WHEN 'single_name_weight' THEN 'Largest holding weight' WHEN 'effective_bets' THEN 'Effective bets'
        ELSE {0} END"""
_VALUE_KIND = ("CASE WHEN {0} IN ('risk_score', 'effective_bets', 'weighted_correlation') "
               "THEN 'number' ELSE 'percent' END")

# pbi_events is replaced to label diversification events and show the change that triggered them.
DECOMPOSITION_VIEWS = f"""
CREATE VIEW pbi_contributions AS
WITH ranked AS (
    SELECT c.*, ROW_NUMBER() OVER (PARTITION BY calculation_run_id ORDER BY component DESC, ticker) AS driver_rank,
        CASE WHEN status = 'undefined' OR component IS NULL THEN 'Undefined'
             WHEN component > 1e-10 THEN 'Driver' WHEN component < -1e-10 THEN 'Reducer'
             ELSE 'Neutral' END AS role_label
    FROM risk_contributions c
)
SELECT k.calculation_run_id, k.ticker, k.weight, k.marginal, k.component, k.percentage, k.status, k.driver_rank,
    k.role_label,
    CASE WHEN k.driver_rank <= {TOP_DRIVERS} AND k.role_label IN ('Driver', 'Undefined') THEN 1 ELSE 0 END
        AS is_top_driver
FROM ranked k JOIN pbi_reviews r USING (calculation_run_id);

CREATE VIEW pbi_diversification AS
WITH totals AS (
    SELECT calculation_run_id, SUM(component) AS component_total,
        CASE WHEN COUNT(percentage) = COUNT(*) THEN SUM(percentage) END AS percentage_total
    FROM risk_contributions GROUP BY calculation_run_id
), rows AS (
    SELECT d.*, CASE WHEN window = MAX(window) OVER (PARTITION BY calculation_run_id) THEN 1 ELSE 0 END
        AS is_full_window
    FROM diversification d
)
SELECT k.calculation_run_id, k.date, k.window, k.is_full_window, k.portfolio_volatility, k.sum_of_parts_volatility,
    k.diversification_benefit, k.effective_bets, k.weighted_correlation, k.status, k.method_version,
    CASE k.is_full_window WHEN 1 THEN t.component_total END AS component_total,
    CASE k.is_full_window WHEN 1 THEN t.percentage_total END AS percentage_total,
    CASE WHEN k.is_full_window = 0 OR t.component_total IS NULL THEN NULL
         WHEN ABS(t.component_total - k.portfolio_volatility) <= {ROUNDING}
              AND (ABS(t.percentage_total - 1) <= {ROUNDING} OR (t.percentage_total IS NULL AND k.status = 'undefined'))
         THEN 1 ELSE 0 END AS reconciles
FROM rows k JOIN pbi_reviews r USING (calculation_run_id)
LEFT JOIN totals t USING (calculation_run_id);

CREATE VIEW pbi_correlations AS
SELECT k.calculation_run_id, k.date, k.window, k.is_full_window, k.ticker_a, k.ticker_b, k.correlation,
    k.sample_count, k.status
FROM (
    SELECT c.*, CASE WHEN window = MAX(window) OVER (PARTITION BY calculation_run_id) THEN 1 ELSE 0 END
        AS is_full_window
    FROM correlations c
) k JOIN pbi_reviews r USING (calculation_run_id);

DROP VIEW pbi_events;
CREATE VIEW pbi_events AS
SELECT k.calculation_run_id, k.event_id, k.event_date, k.event_type,
    CASE k.event_type WHEN 'policy_breach' THEN 'Policy breach' WHEN 'risk_increase' THEN 'Risk increase'
         WHEN 'diversification' THEN 'Diversification weakening'
         ELSE k.event_type END AS event_label,
    CASE k.subject WHEN 'portfolio' THEN 'Portfolio' ELSE k.subject END AS subject_label,
    k.metric, {_METRIC_LABEL.format('k.metric')} AS metric_label, {_VALUE_KIND.format('k.metric')} AS value_kind,
    k.current_value, k.policy_limit, k.distance_to_limit, k.change_7d, k.change_30d, k.lookback_change,
    k.severity, k.breach_status,
    CASE WHEN k.breach_status = 'resolved' THEN 0 ELSE 1 END AS needs_attention,
    k.first_breached_date, k.onset_known,
    CASE k.onset_known WHEN 1 THEN k.first_breached_date
         ELSE 'On or before ' || k.first_breached_date END AS onset_label,
    k.status_since, k.rule_version
FROM risk_events k JOIN pbi_reviews r USING (calculation_run_id);
"""

# One row per holding, plus the portfolio itself. The report uses it to filter and drill through by asset.
ASSET_VIEW = """
CREATE VIEW pbi_assets AS
SELECT 'Portfolio' AS ticker UNION SELECT ticker FROM pbi_holdings;
"""
