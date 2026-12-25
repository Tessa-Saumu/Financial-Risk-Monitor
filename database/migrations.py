"""Ordered, additive schema migrations. V1 tables are created if absent and never altered."""
import sqlite3
from datetime import datetime, timezone

from database.connection import connect, transaction
from database.dashboard_views import DASHBOARD_VIEWS
from database.decomposition_views import ASSET_VIEW, DECOMPOSITION_VIEWS
from database.outlook_views import OUTLOOK_VIEWS
from database.scenario_views import SCENARIO_VIEWS
from scripts.init_db import MACRO_VINTAGES_SQL, SCHEMA_SQL as V1_SCHEMA

from scripts.init_db import SCHEMA_SQL as V1_SCHEMA

CORE = """
CREATE TABLE portfolios (
    portfolio_id    TEXT PRIMARY KEY,
    portfolio_name  TEXT NOT NULL,
    base_currency   TEXT NOT NULL,
    active          INTEGER NOT NULL CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL
);
CREATE TABLE holdings_versions (
    portfolio_id      TEXT NOT NULL REFERENCES portfolios,
    holdings_version  TEXT NOT NULL,
    as_of_date        TEXT NOT NULL,
    imported_at       TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, holdings_version)
);
CREATE TABLE holdings (
    portfolio_id      TEXT NOT NULL,
    holdings_version  TEXT NOT NULL,
    ticker            TEXT NOT NULL,
    weight            REAL NOT NULL CHECK (weight >= 0),
    PRIMARY KEY (portfolio_id, holdings_version, ticker),
    FOREIGN KEY (portfolio_id, holdings_version) REFERENCES holdings_versions
);
CREATE TABLE risk_policy (
    portfolio_id            TEXT NOT NULL REFERENCES portfolios,
    policy_version          TEXT NOT NULL,
    effective_date          TEXT NOT NULL,
    max_volatility          REAL,
    max_drawdown            REAL,
    max_cvar                REAL,
    max_single_name_weight  REAL,
    min_effective_bets      REAL,
    confidence              REAL NOT NULL,
    horizon_days            INTEGER NOT NULL,
    imported_at             TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, policy_version)
);
CREATE TABLE calculation_runs (
    calculation_run_id   TEXT PRIMARY KEY,
    portfolio_id         TEXT NOT NULL REFERENCES portfolios,
    as_of_date           TEXT NOT NULL,
    holdings_version     TEXT NOT NULL,
    policy_version       TEXT NOT NULL,
    calculation_version  TEXT NOT NULL,
    source_fingerprint   TEXT,
    window_start         TEXT,
    window_end           TEXT,
    parameters           TEXT NOT NULL,
    seed                 INTEGER NOT NULL,
    confidence           REAL NOT NULL,
    horizon_days         INTEGER NOT NULL,
    status               TEXT NOT NULL CHECK (status IN ('complete', 'failed')),
    started_at           TEXT NOT NULL,
    finished_at          TEXT NOT NULL,
    diagnostics          TEXT NOT NULL,
    FOREIGN KEY (portfolio_id, holdings_version) REFERENCES holdings_versions,
    FOREIGN KEY (portfolio_id, policy_version) REFERENCES risk_policy
);
CREATE INDEX idx_runs_latest ON calculation_runs (portfolio_id, status, as_of_date, finished_at);
CREATE TABLE portfolio_risk (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    date                TEXT NOT NULL,
    basis               TEXT NOT NULL CHECK (basis IN ('snapshot', 'replay')),
    volatility          REAL,
    var_95              REAL,
    cvar_95             REAL,
    current_drawdown    REAL,
    max_drawdown        REAL,
    risk_score          REAL CHECK (risk_score BETWEEN 0 AND 1),
    sample_count        INTEGER NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'insufficient_data')),
    PRIMARY KEY (calculation_run_id, date)
);
CREATE TABLE asset_risk (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    ticker              TEXT NOT NULL,
    date                TEXT NOT NULL,
    volatility          REAL,
    var_95              REAL,
    cvar_95             REAL,
    current_drawdown    REAL,
    max_drawdown        REAL,
    risk_score          REAL CHECK (risk_score BETWEEN 0 AND 1),
    sample_count        INTEGER NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'insufficient_data')),
    PRIMARY KEY (calculation_run_id, ticker, date)
);
CREATE TABLE risk_contributions (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    ticker              TEXT NOT NULL,
    weight              REAL NOT NULL,
    marginal            REAL,
    component           REAL,
    percentage          REAL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'undefined')),
    PRIMARY KEY (calculation_run_id, ticker)
);
CREATE TABLE risk_events (
    calculation_run_id   TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    event_id             TEXT NOT NULL,
    portfolio_id         TEXT NOT NULL REFERENCES portfolios,
    event_date           TEXT NOT NULL,
    metric               TEXT NOT NULL,
    current_value        REAL,
    policy_limit         REAL,
    distance_to_limit    REAL,
    change_7d            REAL,
    change_30d           REAL,
    severity             TEXT NOT NULL,
    breach_status        TEXT NOT NULL CHECK (breach_status IN ('active', 'reopened', 'resolved', 'unknown')),
    first_breached_date  TEXT NOT NULL,
    onset_known          INTEGER NOT NULL CHECK (onset_known IN (0, 1)),
    rule_version         TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, event_id)
);
CREATE TABLE macro_context (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    component           TEXT NOT NULL,
    state               TEXT NOT NULL,
    value               REAL,
    observation_date    TEXT,
    available_date      TEXT,
    availability_basis  TEXT NOT NULL,
    classifier_version  TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, component)
);
CREATE TABLE scenarios (
    calculation_run_id    TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    scenario_id           TEXT NOT NULL,
    scenario_name         TEXT NOT NULL,
    scenario_type         TEXT NOT NULL,
    scenario_version      TEXT NOT NULL,
    method                TEXT NOT NULL,
    parameters            TEXT NOT NULL,
    seed                  INTEGER,
    n_paths               INTEGER,
    horizon_days          INTEGER,
    window_start          TEXT,
    window_end            TEXT,
    portfolio_volatility  REAL,
    portfolio_var         REAL,
    portfolio_cvar        REAL,
    portfolio_drawdown    REAL,
    risk_score            REAL CHECK (risk_score BETWEEN 0 AND 1),
    status                TEXT NOT NULL CHECK (status IN ('ok', 'unavailable')),
    reason                TEXT,
    PRIMARY KEY (calculation_run_id, scenario_id)
);
CREATE VIEW latest_reviews AS
SELECT * FROM (
    SELECT r.*, ROW_NUMBER() OVER (
        PARTITION BY portfolio_id ORDER BY as_of_date DESC, finished_at DESC, rowid DESC
    ) AS recency
    FROM calculation_runs r WHERE status = 'complete'
) WHERE recency = 1;
"""

SIMULATIONS = """
CREATE TABLE simulation_summaries (
    calculation_run_id         TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    scenario_id                TEXT NOT NULL,
    origin_date                TEXT NOT NULL,
    n_paths                    INTEGER NOT NULL,
    horizon_days               INTEGER NOT NULL,
    loss_threshold             REAL NOT NULL,
    terminal_var_95            REAL NOT NULL,
    terminal_cvar_95           REAL NOT NULL,
    terminal_loss_probability  REAL NOT NULL,
    path_drawdown_probability  REAL NOT NULL,
    median_path_drawdown       REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id)
);
CREATE VIEW monitored_history AS
SELECT r.portfolio_id, r.as_of_date, r.holdings_version, r.policy_version, p.*
FROM portfolio_risk p JOIN calculation_runs r USING (calculation_run_id)
WHERE r.status = 'complete' AND p.basis = 'snapshot';
"""

POLICY_EVENTS = """
ALTER TABLE risk_events ADD COLUMN event_type TEXT NOT NULL DEFAULT 'policy_breach';
ALTER TABLE risk_events ADD COLUMN subject TEXT NOT NULL DEFAULT 'portfolio';
ALTER TABLE risk_events ADD COLUMN status_since TEXT;
CREATE TABLE policy_checks (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    limit_name          TEXT NOT NULL,
    metric              TEXT NOT NULL,
    current_value       REAL,
    policy_limit        REAL NOT NULL,
    distance_to_limit   REAL,
    status              TEXT NOT NULL CHECK (status IN ('within', 'breach', 'unknown')),
    severity            TEXT NOT NULL,
    rule_version        TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, limit_name)
);
CREATE TABLE risk_changes (
    calculation_run_id   TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    subject              TEXT NOT NULL,
    metric               TEXT NOT NULL,
    unit                 TEXT NOT NULL,
    current_value        REAL,
    change_7d            REAL,
    comparison_date_7d   TEXT,
    change_30d           REAL,
    comparison_date_30d  TEXT,
    PRIMARY KEY (calculation_run_id, subject, metric)
);
"""

MACRO = MACRO_VINTAGES_SQL + """
ALTER TABLE macro_context ADD COLUMN frequency TEXT;
ALTER TABLE macro_context ADD COLUMN freshness TEXT CHECK (freshness IN ('fresh', 'stale', 'missing'));
ALTER TABLE macro_context ADD COLUMN reason TEXT;
ALTER TABLE macro_context ADD COLUMN inputs TEXT;
CREATE VIEW macro_coverage AS
SELECT calculation_run_id, SUM(state <> 'unknown') AS known_components, COUNT(*) AS total_components
FROM macro_context GROUP BY calculation_run_id;
"""

DIVERSIFICATION = """
CREATE TABLE diversification (
    calculation_run_id       TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    date                     TEXT NOT NULL,
    window                   INTEGER NOT NULL,
    portfolio_volatility     REAL NOT NULL,
    sum_of_parts_volatility  REAL NOT NULL,
    diversification_benefit  REAL,
    diversification_ratio    REAL,
    effective_bets           REAL,
    weighted_correlation     REAL,
    status                   TEXT NOT NULL CHECK (status IN ('ok', 'undefined')),
    method_version           TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, date, window)
);
CREATE TABLE correlations (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    date                TEXT NOT NULL,
    window              INTEGER NOT NULL,
    ticker_a            TEXT NOT NULL,
    ticker_b            TEXT NOT NULL,
    correlation         REAL,
    sample_count        INTEGER NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'undefined')),
    PRIMARY KEY (calculation_run_id, date, window, ticker_a, ticker_b)
);
ALTER TABLE risk_events ADD COLUMN lookback_change REAL;
"""

SCENARIO_RESULTS = """
ALTER TABLE scenarios ADD COLUMN effective_bets REAL;
CREATE TABLE scenario_weights (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    ticker              TEXT NOT NULL,
    weight              REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, ticker),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE scenario_policy_checks (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    limit_name          TEXT NOT NULL,
    metric              TEXT NOT NULL,
    current_value       REAL,
    policy_limit        REAL NOT NULL,
    distance_to_limit   REAL,
    status              TEXT NOT NULL CHECK (status IN ('within', 'breach', 'unknown')),
    severity            TEXT NOT NULL,
    rule_version        TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, limit_name),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE scenario_contributions (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    ticker              TEXT NOT NULL,
    weight              REAL NOT NULL,
    marginal            REAL,
    component           REAL,
    percentage          REAL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'undefined')),
    PRIMARY KEY (calculation_run_id, scenario_id, ticker),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE scenario_bands (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    percentile          INTEGER NOT NULL,
    step                INTEGER NOT NULL,
    date                TEXT NOT NULL,
    value               REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, percentile, step),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE scenario_paths (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    path_id             INTEGER NOT NULL,
    step                INTEGER NOT NULL,
    date                TEXT NOT NULL,
    value               REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, path_id, step),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
"""

REGIMES = """
CREATE TABLE regime_summaries (
    calculation_run_id       TEXT PRIMARY KEY REFERENCES calculation_runs ON DELETE CASCADE,
    status                   TEXT NOT NULL CHECK (status IN ('ok', 'insufficient_history', 'insufficient_coverage')),
    reason                   TEXT,
    match_level              TEXT CHECK (match_level IN ('exact', 'relaxed')),
    components               TEXT NOT NULL,
    left_out                 TEXT NOT NULL,
    history_start            TEXT NOT NULL,
    history_end              TEXT NOT NULL,
    history_observations     INTEGER NOT NULL,
    comparable_observations  INTEGER NOT NULL,
    episode_count            INTEGER NOT NULL,
    episode_observations     INTEGER NOT NULL,
    median_volatility        REAL,
    median_drawdown          REAL,
    worst_drawdown           REAL,
    elevated_threshold       REAL NOT NULL,
    elevated_frequency       REAL CHECK (elevated_frequency BETWEEN 0 AND 1),
    basis                    TEXT NOT NULL,
    availability_basis       TEXT NOT NULL,
    classifier_version       TEXT NOT NULL,
    rule_version             TEXT NOT NULL
);
CREATE TABLE regime_episodes (
    calculation_run_id    TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    episode               INTEGER NOT NULL,
    start_date            TEXT NOT NULL,
    end_date              TEXT NOT NULL,
    observations          INTEGER NOT NULL,
    matched_observations  INTEGER NOT NULL,
    volatility            REAL NOT NULL,
    max_drawdown          REAL NOT NULL,
    elevated              INTEGER NOT NULL CHECK (elevated IN (0, 1)),
    is_current            INTEGER NOT NULL CHECK (is_current IN (0, 1)),
    PRIMARY KEY (calculation_run_id, episode)
);
"""

RISK_OUTLOOK = """
CREATE TABLE risk_outlook (
    calculation_run_id   TEXT PRIMARY KEY REFERENCES calculation_runs ON DELETE CASCADE,
    origin_date          TEXT NOT NULL,
    target_start         TEXT NOT NULL,
    target_end           TEXT NOT NULL,
    horizon_intervals    INTEGER NOT NULL,
    method               TEXT,
    calibration_version  TEXT,
    point                REAL,
    lower                REAL,
    upper                REAL,
    status               TEXT NOT NULL CHECK (status IN ('ok', 'unavailable')),
    reason               TEXT,
    outlook_version      TEXT NOT NULL,
    CHECK ((status = 'ok' AND method IS NOT NULL AND point IS NOT NULL AND lower IS NOT NULL AND upper IS NOT NULL
            AND 0 <= lower AND lower <= point AND point <= upper)
        OR (status = 'unavailable' AND reason IS NOT NULL AND point IS NULL AND lower IS NULL AND upper IS NULL))
);
"""

REPLAYS = """
CREATE TABLE scenario_replays (
    calculation_run_id         TEXT NOT NULL,
    scenario_id                TEXT NOT NULL,
    basis                      TEXT NOT NULL,
    price_start                TEXT NOT NULL,
    first_return_date          TEXT NOT NULL,
    price_end                  TEXT NOT NULL,
    return_count               INTEGER NOT NULL,
    cumulative_return          REAL NOT NULL,
    max_drawdown               REAL NOT NULL,
    metrics_status             TEXT NOT NULL CHECK (metrics_status IN ('ok', 'insufficient_data')),
    metrics_reason             TEXT,
    comparability              TEXT NOT NULL,
    matched_first_return       TEXT,
    matched_end                TEXT,
    matched_cumulative_return  REAL,
    matched_max_drawdown       REAL,
    PRIMARY KEY (calculation_run_id, scenario_id),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE scenario_replay_path (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    step                INTEGER NOT NULL,
    date                TEXT NOT NULL,
    value               REAL NOT NULL,
    drawdown            REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, step),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE scenario_replay_assets (
    calculation_run_id   TEXT NOT NULL,
    scenario_id          TEXT NOT NULL,
    ticker               TEXT NOT NULL,
    weight               REAL NOT NULL,
    cumulative_return    REAL NOT NULL,
    return_contribution  REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, ticker),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
"""

STRESS = """
CREATE TABLE scenario_assumptions (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    one_off_return      REAL NOT NULL,
    expected_direction  TEXT,
    assumptions         TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE VIEW scenario_deltas AS
SELECT s.calculation_run_id, s.scenario_id, s.scenario_name, s.status, s.reason,
       a.expected_direction, a.one_off_return,
       s.portfolio_volatility - b.portfolio_volatility AS volatility_delta,
       s.portfolio_var - b.portfolio_var AS var_delta,
       s.portfolio_cvar - b.portfolio_cvar AS cvar_delta,
       s.portfolio_drawdown - b.portfolio_drawdown AS drawdown_delta,
       s.risk_score - b.risk_score AS risk_score_delta,
       s.effective_bets - b.effective_bets AS effective_bets_delta,
       m.terminal_var_95 - n.terminal_var_95 AS terminal_var_delta,
       m.terminal_cvar_95 - n.terminal_cvar_95 AS terminal_cvar_delta,
       m.terminal_loss_probability - n.terminal_loss_probability AS terminal_loss_probability_delta,
       m.path_drawdown_probability - n.path_drawdown_probability AS path_drawdown_probability_delta
FROM scenarios s
JOIN scenarios b ON b.calculation_run_id = s.calculation_run_id AND b.scenario_type = 'baseline'
LEFT JOIN scenario_assumptions a ON a.calculation_run_id = s.calculation_run_id AND a.scenario_id = s.scenario_id
LEFT JOIN simulation_summaries m ON m.calculation_run_id = s.calculation_run_id AND m.scenario_id = s.scenario_id
LEFT JOIN simulation_summaries n ON n.calculation_run_id = b.calculation_run_id AND n.scenario_id = b.scenario_id
WHERE s.scenario_type NOT IN ('baseline', 'historical_replay');
"""

ALLOCATIONS = """
CREATE TABLE allocations (
    calculation_run_id    TEXT NOT NULL,
    scenario_id           TEXT NOT NULL,
    baseline_scenario_id  TEXT NOT NULL,
    source                TEXT NOT NULL CHECK (source IN ('manual', 'heuristic')),
    change_mode           TEXT NOT NULL,
    funding_rule          TEXT NOT NULL,
    turnover              REAL NOT NULL,
    outcome               TEXT NOT NULL CHECK (outcome IN
                          ('within_policy', 'not_verified', 'improved_but_breaching', 'breaching')),
    evaluated_at          TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES scenarios ON DELETE CASCADE
);
CREATE TABLE allocation_weights (
    calculation_run_id  TEXT NOT NULL,
    scenario_id         TEXT NOT NULL,
    ticker              TEXT NOT NULL,
    current_weight      REAL NOT NULL,
    proposed_weight     REAL NOT NULL,
    effective_weight    REAL NOT NULL,
    PRIMARY KEY (calculation_run_id, scenario_id, ticker),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES allocations ON DELETE CASCADE
);
CREATE VIEW allocation_comparison AS
SELECT a.calculation_run_id, a.scenario_id, s.scenario_name, a.source, a.outcome, a.turnover, m.metric,
       m.baseline_value, m.scenario_value, m.scenario_value - m.baseline_value AS change,
       (m.scenario_value - m.baseline_value) / NULLIF(ABS(m.baseline_value), 0) AS relative_change
FROM allocations a
JOIN scenarios s USING (calculation_run_id, scenario_id)
JOIN (
    SELECT c.calculation_run_id, c.scenario_id, b.scenario_id AS baseline_id, v.metric,
           CASE v.metric WHEN 'volatility' THEN b.portfolio_volatility WHEN 'var_95' THEN b.portfolio_var
                WHEN 'cvar_95' THEN b.portfolio_cvar WHEN 'max_drawdown' THEN b.portfolio_drawdown
                WHEN 'risk_score' THEN b.risk_score ELSE b.effective_bets END AS baseline_value,
           CASE v.metric WHEN 'volatility' THEN c.portfolio_volatility WHEN 'var_95' THEN c.portfolio_var
                WHEN 'cvar_95' THEN c.portfolio_cvar WHEN 'max_drawdown' THEN c.portfolio_drawdown
                WHEN 'risk_score' THEN c.risk_score ELSE c.effective_bets END AS scenario_value
    FROM scenarios c JOIN scenarios b USING (calculation_run_id)
    CROSS JOIN (SELECT 'volatility' AS metric UNION ALL SELECT 'var_95' UNION ALL SELECT 'cvar_95'
                UNION ALL SELECT 'max_drawdown' UNION ALL SELECT 'risk_score' UNION ALL SELECT 'effective_bets') v
) m ON m.calculation_run_id = a.calculation_run_id AND m.scenario_id = a.scenario_id
   AND m.baseline_id = a.baseline_scenario_id;
"""

ALLOCATION_SEARCHES = """
CREATE TABLE allocation_searches (
    calculation_run_id  TEXT NOT NULL REFERENCES calculation_runs ON DELETE CASCADE,
    search_id           TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('feasible_found', 'no_feasible_within_budget',
                        'invalid_constraints', 'insufficient_data')),
    reason              TEXT NOT NULL,
    constraints         TEXT NOT NULL,
    method_version      TEXT NOT NULL,
    evaluations         INTEGER NOT NULL,
    turnover            REAL,
    scenario_id         TEXT,
    validated_outcome   TEXT,
    searched_at         TEXT NOT NULL,
    PRIMARY KEY (calculation_run_id, search_id),
    FOREIGN KEY (calculation_run_id, scenario_id) REFERENCES allocations
);
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "portfolio core", CORE),
    (2, "simulation summaries", SIMULATIONS),
    (3, "policy checks, changes and event lifecycle", POLICY_EVENTS),
    (4, "macro context and vintages", MACRO),
    (5, "dashboard views", DASHBOARD_VIEWS),
    (6, "diversification and correlations", DIVERSIFICATION),
    (7, "scenario results", SCENARIO_RESULTS),
    (8, "similar regimes", REGIMES),
    (9, "risk outlook", RISK_OUTLOOK),
    (10, "historical replays", REPLAYS),
    (11, "scenario assumptions and deltas", STRESS),
    (12, "allocation candidates", ALLOCATIONS),
    (13, "risk decomposition views", DECOMPOSITION_VIEWS),
    (14, "report asset list", ASSET_VIEW),
    (15, "allocation searches", ALLOCATION_SEARCHES),
    (16, "risk outlook and regime views", OUTLOOK_VIEWS),
    (17, "scenario lab views", SCENARIO_VIEWS),
]


def _statements(sql: str) -> list[str]:
    return [s for s in sql.split(";") if s.strip()]


def _applied(conn: sqlite3.Connection) -> set[int]:
    return {row[0] for row in conn.execute("SELECT version FROM schema_version")}


def migrate(db_path: str) -> int:
    """Bring a new or V1 database to the latest schema and return its version."""
    with connect(db_path) as conn:
        with transaction(conn):
            for statement in _statements(V1_SCHEMA):
                conn.execute(statement)
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version ("
                         "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")
        for version, name, sql in MIGRATIONS:
            with transaction(conn):
                if version in _applied(conn):
                    continue
                for statement in _statements(sql):
                    conn.execute(statement)
                conn.execute("INSERT INTO schema_version VALUES (?, ?, ?)",
                             (version, name, datetime.now(timezone.utc).isoformat()))
        return max(_applied(conn))
