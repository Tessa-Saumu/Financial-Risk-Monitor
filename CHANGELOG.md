# Changelog

## [Unreleased] - V2

### #16 Freeze the V1 baseline and define V2 calculation contracts

- Added `tests/test_v1_regression.py` and its fixture for V1 returns, VaR, CVaR, drawdown, scores and seeded simulation.
- Added `docs/v2/baseline.md`, `docs/v2/calculation_contracts.md` and `docs/v2/decision_log.md`.

### #17 Versioned portfolio and risk-policy configuration

- Added `models/portfolio/definition.py`: typed portfolio, holdings and policy with field-specific validation errors.
- Added `scripts/validate_portfolio.py`, `portfolios/README.md` and three synthetic sample portfolios.
- Personal portfolio files are ignored by Git.

### #18 Additive SQLite migrations and auditable V2 storage

- Added `database/`: connections with foreign keys, ordered migrations and all V2 queries.
- Added `scripts/migrate_db.py`: backup, upgrade and all-or-nothing portfolio import.
- Added V2 tables and the `latest_reviews` view. V1 tables are unchanged.

### #19 Aligned multi-asset return panels and data-quality checks

- Added `models/portfolio/panel.py`: common valuation dates, compounded crypto weekends, coverage and staleness checks, covariance and correlation.
- Added `python -m scripts.ingest_prices --full`, which reloads all prices on one adjustment basis.
- Added the `price_metadata` table with the price basis and load type per ticker.

### #20 Portfolio risk metrics and stable comparable risk scores

- Added `models/portfolio/risk.py`: portfolio returns, covariance volatility, VaR, CVaR, drawdown, fixed-calibration score and rolling history.

### #21 Reproducible batch portfolio reviews

- Added `python -m scripts.run_portfolio_review`, which runs one or all active portfolios over stored data, with optional ingestion.
- Added `pipeline/`: frozen review inputs, calculation stages and all-or-nothing publication.
- `simulate` and `run_monte_carlo` accept an explicit start date; `run_monte_carlo` also accepts a seed.
- Added simulation summaries that keep terminal loss and path drawdown probabilities apart.

### #22 Policy breaches, 7/30-day changes and event lifecycles

- Added policy checks with distance to limit, status and severity (`models/portfolio/policy.py`).
- Added 7 and 30-day changes for the portfolio and each holding, with the actual comparison dates (`models/portfolio/changes.py`).
- Added event lifecycles that keep identity and first-breach date between reviews (`models/portfolio/events.py`).
- Added the `policy_checks` and `risk_changes` tables.

### #24 Marginal and component portfolio risk attribution

- Added `models/portfolio/attribution.py` and a review stage that stores marginal, component and percentage contributions.

### #25 Diversification metrics and correlation-change events

- Added `models/portfolio/diversification.py`: sum-of-parts volatility, diversification benefit and ratio, effective bets and weighted correlation.
- Added rolling diversification, correlation matrices and two attention events for weakening diversification.
- `min_effective_bets` is now checked with the same policy rules as the other limits.
- Migrations are applied by missing version number, so branches can add them in any order.

### #27 Release-aware macro features and regime classification

- Added descriptive macro regimes (rate direction, yield curve, inflation trend, volatility) with assumed publication lags, stored per review in `macro_context`.
- Added DGS2 to the FRED series, and `macro_vintages` for retrieval time and FRED real-time dates.
- Macro gap checks now depend on series frequency and known source gaps.

### #28 Portfolio behaviour in similar historical regimes

- Added a similar-regimes comparison: the current weights replayed through past episodes with matching macro labels, stored in `regime_summaries` and `regime_episodes` (migration 8).

### #29 Reproducible scenario contract and shared simulation engine

- Added the scenario contract, one shared evaluator and a `scenarios` review stage that replaces the `simulation` stage.
- Added migration 7: scenario weights, policy checks, contributions, percentile bands and sample paths.

### #30 COVID-19 and 2022 rate-shock historical replays

- Added historical replays of the COVID-19 crash (2020-02-19 to 2020-03-23) and the 2022 rate shock (2022-01-03 to 2022-10-12)
- Added tables scenario_replays, scenario_replay_path and scenario_replay_assets (migration 10)

### #31 Volatility, correlation-crisis and parallel-rate stress scenarios

- Added three synthetic stress scenarios: 2x volatility, correlation crisis (k = 0.5) and a +100 basis point parallel rate shock.
- Added migration 11: `scenario_assumptions` table and `scenario_deltas` view.
- Added sourced TLT duration and convexity to `config.py`.

### #32 Manual allocation scenarios and policy comparisons

- Added `python -m scripts.evaluate_allocation`, which compares a proposed allocation with a stored review.
- Added three explicit change modes and funding rules (`models/portfolio/allocation.py`).
- Added the `allocations` and `allocation_weights` tables and the `allocation_comparison` view.

### #33 Bounded risk-restoring allocation heuristic

- Added `python -m scripts.find_allocation`, which searches for a low-turnover allocation inside every policy limit.
- Added `models/portfolio/heuristic.py` and the `allocation_searches` table.

### #35 Risk outlook evaluation and defensible outputs

- Evaluated a Prophet volatility outlook against four simple baselines on held-out data (`scripts/evaluate_risk_outlook.py`, `docs/v2/risk_outlook_evaluation.md`).
- Each review stores a `risk_outlook` row (migration 9). It currently reads "validated forward risk outlook unavailable".
