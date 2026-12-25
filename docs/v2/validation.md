# V2 validation record

Recorded on 2026-12-25 on one Windows 11 laptop with Python 3.12.0, pandas 3.0.3 and numpy 2.4.6. Calculation version `2.0.0`.

## Status

| Evidence | Status |
|---|---|
| Offline tests on synthetic data | Related tests passed; full suite still to run on the final branch |
| Calculations on a copy of the stored V1 database | Passed, see below |
| Clean Python 3.12 environment from `requirements-lock.txt` | **Not run** |
| GitHub Actions | **Not run.** Jobs do not start: the account is locked by a billing issue. |
| Live Yahoo and FRED ingestion | **Not run** |
| Power BI Desktop: open, refresh, edit weights, compare values, screenshots | **Not run** |

V2 is not complete until the four open rows are done.

## Offline tests

`python -m pytest tests -q` has **not completed on the final branch**. The last recorded full run on a merged branch was #25: 226 passed. Later branches ran full suites before merging, and only related tests after it. Run the full suite before merging.

`tests/test_v2_acceptance.py` checks five portfolio types: single asset, equal weight, concentrated, mixed calendar and crypto only. `tests/test_v2_journey.py` checks the whole journey, three reviews with a breach and its resolution, a failed review and a locked database.

## Stored V1 data

Prices from 2020-01-01 to 2026-07-17, loaded incrementally by V1. No DGS2 series, so the yield curve is `unknown`. The price basis is `not_recorded`. Reload with `--ingest` before relying on the numbers.

`python -m scripts.run_portfolio_review --as-of 2026-07-16`, diversified sample:

| Scenario | Volatility | CVaR 95% | Max drawdown | Score |
|---|---|---|---|---|
| Baseline | 11.79% | -1.69% | -9.1% | 0.269 |
| 2x volatility | 23.58% | -3.43% | -19.5% | 0.550 |
| Correlation crisis | 14.90% | -2.08% | -11.2% | 0.323 |
| Parallel rate shock | 11.79% | -1.69% | -9.1% | 0.269 |
| COVID-19 crash replay | Unavailable: 23 returns | Unavailable | -18.5% | Unavailable |
| 2022 rate-shock replay | 16.59% | -2.47% | -25.4% | 0.440 |

The rate shock is a one-off loss of 3.32%, stored separately from daily risk. Three portfolios took about 23 seconds with 10,000 x 30 paths.

The concentrated sample breaches all five limits. `find_allocation` with TLT, GLD and SPY allowed, a 5-point step and 70% maximum turnover found a compliant what-if at 35% turnover.

## The eight success questions

| Question | Answered by | Checked |
|---|---|---|
| Within risk budget? | `policy_checks` | Offline and stored data |
| What changed in a week or month? | `risk_changes`, `risk_events` | Offline and stored data |
| Which holdings drive risk? | `risk_contributions` | Offline and stored data |
| Is diversification working? | `diversification`, `correlations` | Offline and stored data |
| Is the regime raising risk? | `macro_context`, `regime_summaries` | Partly: association only, no yield curve in stored data |
| What happens under stress? | `scenarios` | Offline and stored data |
| What if I change the allocation? | `evaluate_allocation` | Offline; not from Desktop |
| Does that restore the budget? | `allocations.outcome` | Offline and stored data; not from Desktop |

## To finish

1. Run `python -m scripts.run_portfolio_review --ingest` with a FRED key, and record dates, coverage and gaps here.
2. Work through the Desktop checklist in `docs/v2/dashboard.md` and compare values with `python -m scripts.reconcile_dashboard`.
3. Change a weight as described in `docs/v2/allocation_input.md`, refresh, and record the scenario ID.
4. Run the tests in a clean Python 3.12 environment.
