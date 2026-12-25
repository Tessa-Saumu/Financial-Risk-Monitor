# V1 baseline

| Reference | Commit | Meaning |
|---|---|---|
| Tag `v1.0.0` | `130d5cd9a9b841e587a85cea4d73d6a03c247221` | Released V1. Not modified by V2. |
| `main` at V2 start | `000f5ef684ad407c22b609afe2175dc4ef3eea12` | V1 plus offline packaging: lockfile, CI, `scripts/offline_demo.py`, README. |

`main` differs from the tag only in packaging, documentation and offline checks (PR #15 and later).

## Table contracts

| Table | Key | Written by |
|---|---|---|
| raw_prices | date, ticker | scripts/ingest_prices.py |
| raw_macro | date, indicator_name | scripts/ingest_macro.py |
| asset_returns | date, ticker | scripts/compute_risk.py |
| risk_scores | date, ticker | scripts/compute_risk.py |
| forecasts | date, ticker, forecast_date | scripts/run_forecasts.py |
| monte_carlo | run_id, date (`run_id` is a path number) | scripts/compute_risk.py |

## Reused entry points

`daily_returns`, `rolling_volatility`, `max_drawdown`, `value_at_risk`, `conditional_var`, `combined_risk_score`, `simulate`, `fit_and_forecast`. Their signatures and results stay as in V1. `tests/test_v1_regression.py` checks the risk and simulation functions against `tests/fixtures/v1_baseline.json`.

## Checks run on 2026-12-25

Windows 11, Python 3.12.0, pandas 3.0.3, numpy 2.4.6, at `000f5ef`:

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 98 passed |
| `python -m scripts.offline_demo` | Passed: 3 rows after two writes, VaR -0.09, drawdown -0.1 |

Live ingestion and a Power BI Desktop refresh were not run for this record.
