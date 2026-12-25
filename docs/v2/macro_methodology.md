# Macro context methodology

Classifier version `macro-1`. Code: `models/portfolio/macro.py`. The labels describe conditions. They are not forecasts and do not change any risk number.

## Rules

| Component | Inputs | Value | States |
|---|---|---|---|
| `rate_direction` | FEDFUNDS | Change over 3 months | `tightening` at +0.20 points or more, `easing` at -0.20 or less, otherwise `stable` |
| `yield_curve` | DGS10, DGS2 | DGS10 minus DGS2 on their latest common date | `inverted` below 0, otherwise `normal` |
| `inflation_trend` | CPIAUCSL | Year-over-year inflation now minus 3 months earlier | `accelerating` at +0.25 points or more, `decelerating` at -0.25 or less, otherwise `stable` |
| `volatility_regime` | VIXCLS | Latest close | `elevated` at 20 or more, otherwise `normal` |

The thresholds are fixed design choices, not estimates. Changing one requires a new classifier version. UNRATE is ingested but no rule uses it.

## Availability

`raw_macro` holds observation dates only, so the availability date is assumed from a lag. The lags lean late.

| Series | Frequency | Assumed lag from the observation date | Oldest usable observation |
|---|---|---|---|
| FEDFUNDS | Monthly, dated the 1st | 40 calendar days | 85 days |
| CPIAUCSL | Monthly, dated the 1st | 55 calendar days | 100 days |
| DGS10, DGS2, VIXCLS | Daily | 2 weekdays | 10 days |

An observation is used only when its availability date is on or before the review date. Every row is labelled `assumed_lag_revised_data`.

## Unknown

A component is `unknown`, with a reason, when a series is missing, its latest observation is too old, or a month it needs is absent. Nothing is filled in or replaced by another series. `freshness` is `fresh`, `stale` or `missing`. An unknown component with `fresh` data is missing an earlier month. The `macro_coverage` view counts known components per run.

Ingestion warns about gaps above 35 days in monthly series and 7 days in daily series. October 2025 is absent from CPIAUCSL and UNRATE and is listed in `config.KNOWN_MACRO_GAPS`, so it does not raise a warning. Inflation is still `unknown` whenever the rule needs that month.

## Storage

- `macro_context`: state, value, dates, frequency, freshness, reason, classifier version and the dated input values (`inputs`, JSON).
- `macro_vintages`: each value ingested from now on, with its retrieval time and FRED real-time period.
- The run ID includes the classifier version and a fingerprint of the macro data up to the review date.

## Limits

- Values are the ones stored at ingestion, which may include later revisions. Historical labels are therefore retrospective, not a record of what was known.
- A default FRED request returns the request date as `realtime_start`. It is not a release date, and the classifier does not use it. Exact ALFRED vintages are not implemented.
- Ingestion fetches only new dates, so later revisions of stored months are not picked up. CPI from different retrievals can be mixed in one year-over-year figure.
- A release delayed beyond the assumed lag would be used too early.
- Databases loaded before V2 have no DGS2, so `yield_curve` is `unknown` until the next ingestion.

Source: [FRED series observations](https://fred.stlouisfed.org/docs/api/fred/series_observations.html), which defines the observation and real-time (vintage) parameters.

## Similar regimes

Rule version `similar-1`. Code: `models/portfolio/regimes.py`. The current weights are applied to past returns on dates whose macro labels match the review date. This is a **hypothetical fixed-allocation replay**, not what the investor earned. It shows association, not cause, and does not predict returns.

| Item | Definition |
|---|---|
| Compared components | Those known on the review date. Unknown ones are left out and listed in `left_out`. Fewer than 3 known gives `insufficient_coverage`. |
| Exact match | Every compared component has the same state |
| Relaxed match | At most one compared component differs. Used only when exact matches miss the sample minimums. A component unknown in the past never counts as agreeing. |
| Episode | A run of matched intervals. Gaps of up to 3 unmatched intervals are bridged, and their returns are included. Runs shorter than 10 intervals are dropped. |
| Current episode | An episode ending within 3 intervals of the last date. It is listed with `is_current = 1` and left out of every statistic. |
| Sample minimums | 5 past episodes and 126 intervals. Otherwise the status is `insufficient_history` and every statistic is NULL. |
| Volatility | Annualized, from the returns inside one episode |
| Drawdown | Lowest running drawdown inside one episode. Wealth restarts at 1.0 before its first interval. |
| Medians | One value per episode, so overlapping daily windows are never counted as separate evidence |
| Elevated-risk frequency | Past episodes with volatility above the full-replay volatility (`elevated_threshold`), divided by all past episodes (`episode_count`) |

`regime_summaries` holds the statistics, sample sizes, history dates, versions and revised-data status. Coverage is `comparable_observations / history_observations`: the share of dates where every compared component was known. `regime_episodes` lists every episode. The rules are part of the run ID, and the holdings version is on the run.

Limits: 5 episodes is a small sample, short episodes give noisy volatility, and the labels use revised data. The minimums and tolerances are design choices, not estimates.
