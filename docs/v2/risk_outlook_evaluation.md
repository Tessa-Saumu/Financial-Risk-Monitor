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
