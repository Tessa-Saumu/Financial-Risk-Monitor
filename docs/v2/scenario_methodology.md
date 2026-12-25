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
