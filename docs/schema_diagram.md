# SQLite schema and population order

Schema source: scripts/init_db.py (SCHEMA_SQL); no foreign keys are declared.

| Table | Primary key | Populated by | Meaning |
|---|---|---|---|
| raw_prices | date,ticker | ingest_prices | OHLCV observations |
| raw_macro | date,indicator_name | ingest_macro | FRED observations; unused downstream |
| asset_returns | date,ticker | compute_risk | returns, volatility, drawdown |
| risk_scores | date,ticker | compute_risk | historical VaR/CVaR and heuristic score |
| forecasts | date,ticker,forecast_date | run_forecasts | predicted date, ticker, originating forecast date |
| monte_carlo | run_id,date | compute_risk | simulated portfolio paths and breach flag |

Price-derived tables align by ticker/date by convention, not enforced relations. Initialize first; ingest prices before analytics/forecasts. Macro ingestion is independent and does not drive current metrics. Monte Carlo is portfolio-level; it has no ticker key. Dashboard sliders adjust existing scores using DAX; they do not rerun simulations. Forecast dates follow business-day or crypto-calendar conventions described in the scripts.

## V2 tables

Created by `python -m scripts.migrate_db` (`database/migrations.py`). V1 tables are not altered. Foreign keys are switched on for every V2 connection.

| Table | Grain (primary key) | Notes |
|---|---|---|
| schema_version | version | Applied migrations |
| portfolios | portfolio_id | Name, currency, active flag |
| holdings_versions | portfolio_id, holdings_version | Date the holdings apply from |
| holdings | portfolio_id, holdings_version, ticker | Weights, never edited after import |
| risk_policy | portfolio_id, policy_version | NULL limit means no limit |
| calculation_runs | calculation_run_id | One review: dates, versions, fingerprint, parameters, seed, status, diagnostics |
| portfolio_risk | calculation_run_id, date | `snapshot` is the review date; `replay` is hypothetical history under the same weights |
| asset_risk | calculation_run_id, ticker, date | Same metrics per holding |
| risk_contributions | calculation_run_id, ticker | Volatility attribution |
| risk_events | calculation_run_id, event_id | `event_id` stays the same across reviews |
| macro_context | calculation_run_id, component | Regime state per macro component |
| scenarios | calculation_run_id, scenario_id | One scenario result per review |

View `latest_reviews` gives the latest complete run per portfolio.

- Dates are ISO text, fractions are REAL (0.14 = 14%), flags are 0 or 1.
- A NULL metric means it could not be calculated; the row's `status` says so. NULL is never zero risk.
- `calculation_run_id`, `scenario_id` and `path_id` are separate. V1 `monte_carlo.run_id` is a path number and is not used by V2.
- A run and all its rows are written in one transaction. A failed run keeps its error in `diagnostics` and never replaces a complete one.

### Upgrade and recovery

`migrate_db` first copies an existing database to `<name>.pre-v2.db.bak`. To go back, close all programs using the database and rename that copy to `financial_risk.db`.

### Tables added by later migrations

| Table | Content |
|---|---|
| policy_checks, risk_changes | Limit results; 7 and 30-day changes |
| diversification, correlations | Diversification measures and matrices |
| macro_vintages | FRED retrieval metadata |
| regime_summaries, regime_episodes | Behaviour in similar regimes |
| risk_outlook | Validated outlook or the unavailable state |
| simulation_summaries, scenario_* | Path statistics, weights, checks, drivers, bands, paths, replays and assumptions per scenario |
| allocations, allocation_weights, allocation_searches | What-if results and searches |
| pbi_* (views) | Read-only sources for the V2 report |
