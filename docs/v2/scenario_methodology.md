# Scenario methodology

A scenario turns the review's asset returns or weights into new inputs. One evaluator, `evaluate_scenario`, then calculates every metric for the baseline and for each scenario with the same functions and the same fixed score calibration.

## Contract

| Part | Meaning |
|---|---|
| `ScenarioDefinition` | Name, type, version, method, parameters, horizon, path count and loss threshold |
| `scenario_id` | Hash of the definition. Any change gives a new ID |
| `ScenarioInputs` | Transformed asset returns and weights |
| `ScenarioResult` | Metrics, policy checks, contributions, path statistics, status and reason |

The seed and window dates are stored in `scenarios`. The as-of date, holdings version, policy version and source fingerprint are in `calculation_runs`, joined on `calculation_run_id`. The IDs of all registered scenarios are part of the run ID, so adding or changing a scenario gives a new run and keeps the old one.

Holdings are never dropped and weights are never renormalized. A scenario that cannot be calculated is stored as `unavailable` with a reason and no metrics. The other scenarios still run. All rows of a review are published in one transaction.

## Common random draws

Each path resamples the scenario's daily portfolio returns with replacement. The same seed and number of observations select the same days for the baseline and the scenario, so their difference is not caused by different draws. With a different number of observations the draws are not matched.

## Horizons

| Value | Horizon | Table |
|---|---|---|
| Volatility | Annualized | `scenarios` |
| VaR, CVaR | 1 interval, signed | `scenarios` |
| Drawdown | Worst fall in the historical window, signed | `scenarios` |
| Terminal VaR, CVaR | End of the simulation horizon, signed | `simulation_summaries` |
| `terminal_loss_probability` | Paths that end below the loss threshold | `simulation_summaries` |
| `path_drawdown_probability` | Paths that fall by the threshold from a peak at any time | `simulation_summaries` |

Do not compare 1-interval values with terminal values.

## Stored paths

`scenario_bands` holds the 5th, 25th, 50th, 75th and 95th percentiles per date. `scenario_paths` holds the first 20 paths as examples. Values are growth of 1.0. A band is a percentile at each date, not one path. Step 0 is the last common price date of the review. Later steps are weekdays, or every day for a crypto-only portfolio. Market holidays are not removed.

## Limits

- At most 100,000 paths and 252 steps. Every numeric parameter has declared bounds.
- Returns must be finite and above -100%. The minimum number of observations is the same as for the baseline.
- Resampling treats days as independent, so it does not keep volatility clustering.
- Paths only contain daily returns seen in the window. They are not forecasts.

## Scenarios

| Name | Type | Change |
|---|---|---|
| `baseline` | `baseline` | None |
| `covid_crash_2020` | `historical_replay` | Actual returns of the COVID-19 crash window |
| `rate_shock_2022` | `historical_replay` | Actual returns of the 2022 rate-shock window |

## Historical replays

A replay applies the selected weights to the returns that the assets really had on the same days. It is hypothetical: the user did not necessarily hold this allocation then.

| Window (version 1) | Start price | First return | End price | Listed sessions | Returns | Reason |
|---|---|---|---|---|---|---|
| COVID-19 crash | 2020-02-19 | 2020-02-20 | 2020-03-23 | 24 | 23 | S&P 500 closing peak to closing trough |
| 2022 rate shock | 2022-01-03 | 2022-01-04 | 2022-10-12 | 196 | 195 | S&P 500 closing peak to closing trough while the Federal Reserve raised rates |

- **Endpoints:** both price dates are included. The first return runs from the start close to the next close. The move into the start date is excluded.
- **Selection:** the windows run from peak to trough, so they were chosen after the event and show a severe period on purpose.
- **Calendar:** listed-market days. Weekend crypto moves compound into the next listed day. A crypto-only portfolio uses every calendar day, which gives 33 and 282 returns.
- **Rebalancing:** weights are reset every interval, as in the baseline.
- **Coverage:** every holding needs a price on every date of the window, and the number of listed sessions must match the table. Otherwise the replay is `unavailable` and the reason names the tickers and dates. A window is never shortened and no ticker is replaced.
- **Path:** `scenario_replay_path` holds the one actual path. Nothing is resampled, so a replay has no bands, sample paths or simulation summary.
- **Short windows:** cumulative return and maximum drawdown are always calculated. Volatility, VaR, CVaR, score, risk contributions and effective bets need the review's minimum number of returns (126 by default). Below it they are NULL, `metrics_reason` says why, and the policy checks that need them are `unknown`. The drawdown and single-name checks still run.
- **Assets:** `scenario_replay_assets` holds each asset's return and its contribution. A contribution is the sum of weight x return x portfolio value before the interval. Contributions add up to the cumulative return.
- **Horizons:** cumulative return and drawdown cover `return_count` intervals. VaR and CVaR cover 1 interval.
- **Comparison:** do not subtract the 252-day baseline from a replay. `comparability` is `matched_length_only`. The `matched_` columns give the return and drawdown of the same weights over the latest window with the same number of returns.
