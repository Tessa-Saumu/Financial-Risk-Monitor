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
