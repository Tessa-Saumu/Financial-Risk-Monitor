# Risk outlook evaluation

Does a Prophet model of volatility add useful forward risk information? Code: `models/portfolio/outlook.py`, `models/prophet/volatility.py` and `scripts/evaluate_risk_outlook.py`.

The sections "Design" and "Acceptance criteria" were written and committed before the first run.

## Design

| Item | Definition |
|---|---|
| Target | Realized portfolio volatility over the next 21 common intervals: sample standard deviation of the 21 returns, annualized. A fraction, not a price, a VaR or a CVaR. |
| Portfolios | The three sample portfolios, current weights replayed over the full history |
| Origins | Every 21 intervals, so no two targets overlap |
| Splits | By time: train 40%, validation 20%, test 40% of the intervals. One extra 21-interval gap after the last target of a split and before the next origin. |
| Information | A forecast at an origin sees returns up to that origin only |
| Train | History that every method can use before the first scored origin |
| Validation | Sets the 80% band: the 10% and 90% quantiles of log(realized / forecast), per method, pooled over portfolios. Nothing else is selected on it. |
| Test | Scored once, with the bands fixed |

| Method | Role | Forecast |
|---|---|---|
| `trailing_21` | Baseline | Volatility of the last 21 intervals (persistence) |
| `trailing_63` | Baseline | Volatility of the last 63 intervals |
| `ewma` | Baseline | Exponentially weighted volatility, decay 0.94, zero mean |
| `long_run` | Baseline | Volatility of all returns so far |
| `prophet` | Candidate | Prophet on the log of trailing 21-interval volatility, sampled every 5 intervals, read 21 intervals ahead. Prophet defaults, weekly and daily seasonality off. No tuning. |

## Acceptance criteria

The candidate is kept only if all four hold on the test split:

1. Pooled mean absolute error at least 5% lower than the best baseline (the one with the lowest pooled test error).
2. Lower error than that baseline in at least 2 of the 3 portfolios.
3. Directional accuracy at least as high as the best baseline that has one. Direction means whether volatility rises or falls against the last 21 intervals.
4. The 80% band covers between 70% and 90% of test outcomes.

Baselines are references, not candidates. A baseline with the lowest error is not a validated outlook. If the candidate fails any criterion, reviews show "validated forward risk outlook unavailable".

## Results

One run on a copy of the V1 database, reviewed as of 2026-07-17. Each portfolio has 1,641 intervals from 2020-01-03. Validation: 15 origins from 2022-08-10 to 2023-10-11. Test: 30 origins from 2023-12-11 to 2026-05-18, last target ending 2026-06-17. Three portfolios give 45 validation and 90 test forecasts per method.

Errors are in annualized volatility points (0.050 means 5.0 percentage points).

| Method | Validation error | Test error | Test bias | Direction | 80% band coverage |
|---|---|---|---|---|---|
| `trailing_21` | 0.0453 | 0.0629 | -0.0024 | not defined | 64.4% |
| `trailing_63` | 0.0494 | 0.0590 | +0.0032 | 62.2% | 62.2% |
| `ewma` | 0.0419 | 0.0621 | +0.0065 | 66.7% | 55.6% |
| `long_run` | 0.0957 | 0.0859 | +0.0655 | 60.0% | 81.1% |
| `prophet` | 0.0863 | 0.0503 | -0.0254 | 72.2% | 54.4% |

| Test error by portfolio | `trailing_63` | `prophet` |
|---|---|---|
| Concentrated | 0.0807 | 0.0740 |
| Diversified | 0.0375 | 0.0315 |
| Single asset | 0.0588 | 0.0452 |

| Criterion | Result | Met |
|---|---|---|
| Error at least 5% below the best baseline (`trailing_63`) | 14.8% lower | Yes |
| Better in at least 2 of 3 portfolios | 3 of 3 | Yes |
| Direction at least as good as the baselines | 72.2% against 66.7% | Yes |
| Band coverage between 70% and 90% | 54.4% | **No** |

## Decision: not kept

The Prophet candidate fails the coverage criterion, so reviews store "validated forward risk outlook unavailable".

- Prophet had the lowest test error, and that is a real result. The criteria still require a usable uncertainty band, and an 80% band that holds 54% of outcomes would understate risk.
- Its advantage is not stable. On validation its error was about twice that of `ewma` (0.0863 against 0.0419).
- On test it forecast too low on average (bias -0.0254), which is the unsafe direction for a risk monitor.
- Only `long_run` had acceptable coverage, and it had the highest error.

The criteria were not changed and the model was not tuned after seeing these numbers. A new attempt, for example with a band recalibrated over time, needs new criteria and data after 2026-06-17, because this test period has now been used.

## What reviews store

`risk_outlook` has one row per review: origin, target dates, horizon, method, calibration version, point, lower, upper, status and reason. The run ID links it to its source data. Target dates are expected dates and do not account for market holidays. `VALIDATED_METHOD` in `models/portfolio/outlook.py` is `None`. A method that passes later is set there, and `OUTLOOK_VERSION` must change with it.

The V1 Prophet price forecast is unchanged and separate. Its price interval is not a portfolio risk measure.

## Limits

- The three portfolios share assets and dates, so 90 test forecasts are far fewer than 90 independent results.
- Validation covers 15 dates, so the band quantiles are rough.
- Current weights are replayed over the past. These are not realized client portfolios.
- One horizon, one Prophet configuration and one split were tested.

## How to rerun

```
python -m scripts.evaluate_risk_outlook --db data/financial_data.db --out results.json
```

It took 92 seconds. The JSON holds every forecast, its origin and its target dates.
