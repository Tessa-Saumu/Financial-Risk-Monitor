# V2 validation record

Recorded on 2026-12-25 on one Windows 11 laptop with Python 3.12.0, pandas 3.0.3 and numpy 2.4.6. Calculation version `2.0.0`.

## Status

| Evidence | Status |
|---|---|
| Offline tests on synthetic data | Passed, see below |
| Clean Python 3.12 environment from `requirements-lock.txt` | Passed, 521 tests |
| Calculations on a copy of the stored V1 database | Passed, see below |
| Live Yahoo and FRED ingestion | Passed, see below |
| Power BI Desktop: open, refresh, edit a weight, compare values, screenshots | Passed, see below |
| GitHub Actions | **Not run.** Jobs do not start: the account is locked by a billing issue. |

## Offline tests

`python -m pytest tests -q` on the final V2 branch, on 2026-12-25: **521 passed in 179 seconds**. This was a new Python 3.12 environment installed only from `requirements-lock.txt` (pandas 3.0.6, numpy 2.5.4). `python -m scripts.offline_demo` also passed there.

`tests/test_v2_acceptance.py` checks five portfolio types: single asset, equal weight, concentrated, mixed calendar and crypto only. `tests/test_v2_journey.py` checks the whole journey, three reviews with a breach and its resolution, a failed review and a locked database.

## Live data

`python -m scripts.run_portfolio_review --ingest` on 2026-12-25 at about 08:26 UTC, into a copy of the V1 database.

| Source | Coverage |
|---|---|
| Yahoo, 9 listed assets | 2020-01-02 to 2026-12-24, 1,755 rows each |
| Yahoo, BTC-USD and ETH-USD | 2020-01-01 to 2026-12-25, 2,551 rows each |
| FRED daily: DGS10, DGS2 | 2020-01-02 to 2026-12-22 |
| FRED daily: VIXCLS | 2020-01-02 to 2026-12-23 |
| FRED monthly: CPIAUCSL, UNRATE, FEDFUNDS | 2020-01 to 2026-11 |

All 11 tickers and 6 series loaded. Prices were fully reloaded on one adjustment basis. CPI has no October 2025 value at the source, so the inflation trend is `unknown` for reviews that need that month. Yahoo and FRED revise their data, so a later download can give slightly different numbers.

Reviews for 2026-11-25, 2026-12-24 and 2026-12-25 completed for all three portfolios, and all five stress scenarios were calculated.

| Portfolio on 2026-12-25 | Volatility | Limit | Status |
|---|---|---|---|
| Concentrated | 27.75% | 14% | 5 breaches |
| Diversified | 14.001% | 14% | 1 breach, by 0.001 points |
| Single asset | 15.82% | 20% | Within policy |

## Power BI Desktop

Version 2.161 with the SQLite3 ODBC Driver, on the live data above.

- The report opened and refreshed. `scripts/reconcile_desktop.ps1` compared 279 columns in 23 tables with SQLite: 0 differ.
- Headline measures matched SQLite for all nine reviews.
- Right-clicking an asset drills through to its own page, tested from the risk drivers and the weight chart.
- Changing the bitcoin what-if from -0.5 to -1 in Desktop stored scenario `s-e50ad2cf1119`: volatility 27.75% to 18.17%, two of five limits restored. The command line returned the same ID and values.
- A test copy covered three cases the live portfolios lack: an unknown policy check, a hedge and an invalid what-if. It also matched SQLite in every column.
- The full checklist is in `docs/v2/dashboard.md`.

Opening it in Desktop exposed faults that the offline tests had missed. All are fixed and have a test or script check, except the layout fixes, which were checked by eye:

| Fault | Fix |
|---|---|
| A measure and a column shared a name, so the project did not open | Renamed, with a test for name clashes |
| Missing numbers loaded as 0 in 8 columns | Queries pass text and convert it |
| A Python failure blocked every table | The query falls back to a NOT EVALUATED row |
| The outlook panel listed other reviews | The measure returns one row |
| Clipped cards and hidden columns | New sizes and layout |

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
| Within risk budget? | `policy_checks` | Offline, live data and Desktop |
| What changed in a week or month? | `risk_changes`, `risk_events` | Offline, live data and Desktop |
| Which holdings drive risk? | `risk_contributions` | Offline, live data and Desktop |
| Is diversification working? | `diversification`, `correlations` | Offline, live data and Desktop |
| Is the regime raising risk? | `macro_context`, `regime_summaries` | Association only. All components known except inflation. |
| What happens under stress? | `scenarios` | Offline, live data and Desktop |
| What if I change the allocation? | `evaluate_allocation` | Offline, live data and Desktop |
| Does that restore the budget? | `allocations.outcome` | Offline, live data and Desktop |

## The twelve definition-of-done steps

From the V2 roadmap. "Desktop" means seen in the refreshed report on live data.

| Step | Evidence |
|---|---|
| 1. Define a portfolio and risk budget | `migrate_db --import` with three portfolio files |
| 2. Run the pipeline | `run_portfolio_review --ingest` on live data |
| 3. See portfolio-level risk | Desktop, Portfolio Review |
| 4. See whether risk is inside policy | Desktop: one portfolio within, one just over, one with 5 breaches |
| 5. See what changed | Desktop: 7 and 30-day changes, attention list |
| 6. Identify the largest contributors | Desktop: bitcoin has 25% of capital and 38.7% of risk |
| 7. Assess diversification | Desktop: effective bets, benefit, correlation matrix |
| 8. Understand the macro regime | Desktop: four components, with inflation marked UNKNOWN |
| 9. Compare named stress scenarios | Desktop: selector lists all five, 2022 replay viewed; values of all five checked by query |
| 10. Test alternative allocations | Desktop: weight edited in the grid |
| 11. See whether compliance improves | Desktop: "Improved but still breaching", with before and after per limit |
| 12. Finish without raw tables | Steps 3 to 11 use only the report. Steps 1 and 2 use documented commands. |

## To finish

1. Clear the GitHub billing lock and let the checks run on the pull requests.
2. Repeat the tests on the final `main` commit after merging.
