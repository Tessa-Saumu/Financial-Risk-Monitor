# V2 calculation contracts

Python, SQLite and Power BI all use these definitions. Calculation version: `2.0.0`.

## Scope

- USD only, long-only, fully invested, using the assets in `config.TICKERS`. Other currencies and negative weights are rejected. FX and borrowing are not modelled.
- Current weights applied to past returns show **hypothetical exposure**, not what the investor earned. Monitored history starts at the first stored review. Each review keeps the holdings and policy versions it used.

## Inputs

| Item | Definition |
|---|---|
| Price | `raw_prices.close`, from Yahoo with `auto_adjust=True` (split and dividend adjusted) |
| Return | Simple return between consecutive common valuation dates |
| Calendar | Dates with a price for any non-crypto asset in the database. Crypto-only portfolios use every calendar day. |
| Crypto weekends | Compounded into the next common interval |
| Missing price | The date is excluded for every holding and the reason is stored. Never filled with zero. |
| Data quality | At least 95% of window dates usable; latest common price at most 5 days before the review date. Otherwise the review fails and names the holding. |
| Estimation window | Latest 252 common intervals, minimum 126 |
| Rebalancing | Constant target weights, rebalanced every interval |
| Annualization | 252 intervals; 365 for crypto-only portfolios |

## Metrics

| Metric | Unit and sign | Horizon | Definition |
|---|---|---|---|
| Volatility | Annualized fraction, >= 0 | 1 year | sqrt(w'Σw) x sqrt(periods), sample covariance (ddof = 1) |
| VaR 95% | Signed return | 1 interval | 5% quantile of portfolio returns |
| CVaR 95% | Signed return, <= VaR | 1 interval | Mean of returns at or below VaR |
| Current drawdown | Signed fraction, <= 0 | Window | Last wealth value against its running peak |
| Maximum drawdown | Signed fraction, <= 0 | Window | Lowest running drawdown. Wealth starts at 1.0. |
| Policy loss | Positive magnitude | As source | max(0, -signed value) |
| Risk score | 0 to 1 | Window | Equal-weight mean of the four components below |

VaR keeps the V1 convention from PR #10: constant +1% returns give **+0.01**, not -0.01. The issue #3 text implied a loss magnitude; the implementation is signed. Policy limits use the positive loss magnitude.

## Risk score, calibration `fixed-1`

Each component is `min(magnitude / reference, 1)`.

| Component | Reference |
|---|---|
| Annualized volatility | 0.40 |
| Maximum drawdown loss | 0.50 |
| VaR loss | 0.04 |
| CVaR loss | 0.06 |

The references are fixed design choices, not estimates. New data therefore never changes an old score, and scenarios share the baseline's scale. V2 scores are not comparable with V1 `combined_risk_score`.

## Insufficient data

A metric without enough data is stored as NULL with a status. It is never shown as zero risk.

## V1 behaviours V2 must not copy

| V1 behaviour | V2 rule |
|---|---|
| Scores are min-max scaled over full history, so old scores change | Fixed calibration |
| `run_monte_carlo` drops missing holdings and reweights the rest | Fail and name the missing holding |
| `monte_carlo.run_id` is a path number | Separate `calculation_run_id`, `scenario_id` and `path_id` |
| Simulation dates start from today's clock | Explicit origin date |
| Dashboard sliders multiply scores in DAX | Python computes every scenario |
| Crypto and equity returns cover different intervals | Common valuation dates |

## Policy checks and events

- `distance_to_limit` is positive inside the limit and negative in breach, for upper and lower limits. Equal is within.
- Severity: `high` at 20% or more past the limit, `medium` below that, `near_limit` with 10% headroom or less, otherwise `none`. A missing metric is `unknown`, never within.
- Changes compare with the latest valid value at or before 7 and 30 calendar days earlier, at most 5 days older than the target. Percentages change in percentage points and scores in score points.
- Event status: `active`, `unknown` (cannot be checked now), `resolved`, `reopened`. `first_breached_date` and `event_id` never change. `onset_known = 0` means the breach was already there at the first review.
- Reviews run out of date order do not rewrite later reviews. Rerun the later dates to update their events.

## Risk attribution

With covariance Σ, weights w and volatility σp from the same window:

| Value | Definition |
|---|---|
| Marginal | (Σw)i / σp |
| Component | wi x marginal; components sum to σp |
| Percentage | component / σp; percentages sum to 1 |

A negative component reduces risk. At zero volatility, components are 0 and the marginal and percentage are NULL with status `undefined`.

## Diversification, method `dr2-1`

| Value | Definition |
|---|---|
| Sum-of-parts volatility | Σ wi σi |
| Diversification benefit | 1 - σp / Σ wi σi |
| Diversification ratio (DR) | Σ wi σi / σp |
| Effective bets | DR squared. A proxy; it can exceed the asset count when holdings hedge each other. |
| Weighted correlation | Σ wi wj ρij / Σ wi wj over pairs i ≠ j with positive weight |

At zero portfolio volatility, DR and effective bets are undefined, so `min_effective_bets` reports `unknown`. Constant assets have no correlation.

Policy uses the 252-interval window. Attention events compare the latest 63 intervals with the 63 before them: weighted correlation up by 0.30 or more, or benefit down by 0.10 or more. They describe a change in co-movement, not its cause.
