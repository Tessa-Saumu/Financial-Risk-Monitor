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

## Allocation scenarios

`python -m scripts.evaluate_allocation request.json --portfolio <id>` tests a proposed allocation against a stored review. It never changes holdings and is not advice.

| Mode | A value means | Example with 20% bitcoin |
|---|---|---|
| `target_weights` | Final weight; every current holding must be listed | `0.10` gives 10% |
| `relative_change` | Fraction of the current weight | `-0.5` gives 10% |
| `percentage_points` | Amount added to the weight | `-0.05` gives 15% |

"BTC -50%" without a mode is rejected. If the weights do not sum to 1.0, the request must say who absorbs the difference: `proportional` (all unchanged holdings by weight) or `tickers` with shares. Submitted, funded and final weights are stored.

The candidate uses the review's own prices, window, seed, limits and score calibration. If stored prices changed since the review, or an added asset lacks a price on any window date, nothing is evaluated.

| Outcome | Meaning |
|---|---|
| `within_policy` | Every limit is met |
| `improved_but_breaching` | At least one breach is smaller, none is larger or new, but a limit is still broken |
| `breaching` | A limit is broken without that clean improvement |
| `not_verified` | No breach found, but a limit could not be checked |

## Risk-restoring search, method `beam-1`

`python -m scripts.find_allocation --portfolio <id>` looks for a small change that meets every policy limit. The goal is low turnover: half the sum of absolute weight changes.

- Moves one weight step (default 1 point) at a time from one asset to another. Each level adds one step of turnover, and the 20 allocations with the smallest total limit excess are kept.
- Stops at the first level with an allocation inside every limit, bound and frozen weight. The candidate is then checked again by the normal allocation evaluator before it is stored.
- Limits: allowed assets, bounds, step, maximum turnover (default 30%), evaluations (default 2,000) and frozen holdings. There is no randomness.

| Status | Meaning |
|---|---|
| `feasible_found` | A candidate passed both checks. Zero turnover if the portfolio already complies. |
| `no_feasible_within_budget` | None found within the limits given. One may still exist. |
| `invalid_constraints` | The constraints contradict each other or the holdings |
| `insufficient_data` | A policy limit could not be checked |

It is a heuristic, so a lower-turnover candidate may exist. The result is hypothetical, meets limits on past data only, and is not a recommendation.
| `2x volatility` | `synthetic` | Centred returns are doubled |
| `correlation crisis` | `synthetic` | Correlations move halfway to 1 |
| `parallel rate shock` | `synthetic` | Yields rise 100 basis points once |
| `COVID-19 crash replay` | `historical_replay` | Actual returns of the COVID-19 crash window |
| `2022 rate-shock replay` | `historical_replay` | Actual returns of the 2022 rate-shock window |

## Synthetic stress

These are assumptions, not forecasts, and have no probability. `scenario_assumptions` stores the inputs, expected direction and one-off return. The `scenario_deltas` view gives each scenario minus the baseline of the same run.

### 2x volatility

`r* = mean + 2 (r - mean)` for each asset. The mean stays the same, volatility doubles and covariance is four times larger. If a transformed return is -100% or less, the scenario is unavailable. Returns are not clipped.

### Correlation crisis

The target is `(1 - k) C + k ones`, with `k = 0.5` and a range of 0 to 1. Both parts are positive semidefinite with a unit diagonal, so the target is too. Standardized returns are multiplied by `C^(-1/2) target^(1/2)`, then each mean and volatility is restored.

Eigenvalues below 1e-10 of the largest are treated as zero, and no ridge is added. The achieved correlation is checked to 1e-6. Some singular samples, such as two assets with correlation -1, cannot reach the target and are unavailable. Constant assets have no correlation and do not change. With fewer than two varying assets, nothing changes.

### Parallel rate shock

`price return = -duration * dy + 0.5 * convexity * dy^2`, where 1 basis point is 0.0001. The allowed range is -300 to +300 basis points.

| Holding | Duration | Convexity | As of | Source |
|---|---|---|---|---|
| TLT | 14.81 | 310 (shown as 3.10) | 2026-12-23 | [iShares](https://www.ishares.com/us/products/239454/ishares-20-year-treasury-bond-etf) |

The page does not state the factor of 100 for convexity. It is our reading of the usual convention. These values are later than reviews dated before 2026-12-23. The stored assumptions flag this, and such a review is not a point-in-time result.

Only TLT is modelled. Equities, gold and crypto get no rate sensitivity and are listed as `not_modelled`. This does not mean their real rate risk is zero. A portfolio without TLT has a modelled impact of zero.

The loss happens once, in the first simulated interval. Terminal and path statistics, bands and paths include it. Daily volatility, VaR, CVaR, historical drawdown, score and policy checks equal the baseline because they do not estimate a one-off shock. Do not read them as proof that the shock has no risk.

### Distribution limits

- Doubling keeps the shape of the sample. It does not add new kinds of extreme events.
- The correlation change is linear. It keeps means and volatilities, but mixes returns between assets, so each asset's skew and tails can change.
- Correlation is the same in calm and stressed days. Tail dependence is not modelled separately.
- Duration and convexity are a local approximation. Curve twists, spreads and later income are not modelled.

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
