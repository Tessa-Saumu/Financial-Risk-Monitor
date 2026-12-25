# V2 decision log

| Date | Issue | Decision | Reason |
|---|---|---|---|
| 2026-12-25 | All | Stack each issue branch on the previous one; every PR targets the branch below it | Issues depend on each other and nothing is merged to main during the build |
| 2026-12-25 | #16 | First release is USD, long-only and fully invested | FX and borrowing are not modelled |
| 2026-12-25 | #16 | Keep signed VaR and CVaR; use positive losses only for policy and score | Preserves the V1 convention from PR #10 |
| 2026-12-25 | #16 | Score uses fixed reference values instead of history-fitted scaling | Old scores stay unchanged and scenarios are comparable |
| 2026-12-25 | #16 | 252-interval window with a 126 minimum | One trading year; half a year is the least accepted for a 5% tail |
| 2026-12-25 | #17 | Store files in `portfolios/`, not `config/portfolios/` | A `config/` folder would clash with the existing `config.py` module |
| 2026-12-25 | #17 | Version IDs are content hashes | An edit cannot reuse an old version by mistake |
| 2026-12-25 | #17 | Holdings are a list, not a JSON object | JSON objects silently drop duplicate tickers |
| 2026-12-25 | #17 | Weight sum tolerance is 0.0001 with no rescaling | The analysed portfolio is exactly the submitted one |
| 2026-12-25 | #17 | Only 95% confidence and a 1-day horizon are accepted | Limits must match the metrics that are calculated |
| 2026-12-25 | #18 | Results are calculated in memory and written with their run in one transaction | A half-finished review can never be seen |
| 2026-12-25 | #18 | Events are stored per run with a stable `event_id` | Each row stays traceable to one run and reruns cannot duplicate it |
| 2026-12-25 | #18 | A review dated before the first holdings version uses the earliest version | Allows a hypothetical backfill; the review labels it as such |
| 2026-12-25 | #19 | A date is a market day if any listed asset in the database has a price | Separates a closure from a missing price without a new calendar dependency |
| 2026-12-25 | #19 | A missing price removes that date for every holding; the next return spans the gap | Keeps all holdings on the same interval without inventing prices |
| 2026-12-25 | #19 | At least 95% coverage in the window and prices at most 5 days old | Allows long weekends, rejects stale data |
| 2026-12-25 | #19 | Added a full price reload | Incremental loads can mix prices from before and after a dividend adjustment |
| 2026-12-25 | #20 | Wealth starts at 1.0 before the first return | A loss on the first day counts as drawdown |
| 2026-12-25 | #20 | Put portfolio functions in `models/portfolio/risk.py` and reuse `models/risk_metrics.py` | V1 functions stay unchanged and are not duplicated |
| 2026-12-25 | #21 | Calculation stages are functions in one list, each marked required or optional | Later features add a stage without editing the review runner |
| 2026-12-25 | #21 | The run ID is a hash of portfolio, date, versions, prices, parameters, seed and previous review | Identical inputs give the same run, and any change gives a new one |
| 2026-12-25 | #21 | An identical complete run is returned as `unchanged`, not recalculated | Reruns are cheap and cannot duplicate history |
| 2026-12-25 | #21 | `--ingest` reloads the full price history | Keeps one price-adjustment basis per ticker |
| 2026-12-25 | #21 | Keep `scripts/compute_risk.py` for V1 asset tables and add a separate V2 command | V1 commands and tables keep working |
| 2026-12-25 | #22 | A value equal to its limit is within policy; positive distance means headroom | One rule for upper and lower limits |
| 2026-12-25 | #22 | Severity: high at 20% or more over the limit, medium below that, near_limit within 10% of it | Scales with each limit; 17.4% against 14% is high |
| 2026-12-25 | #22 | Comparison uses the latest value at or before the target date, at most 5 days older | Covers weekends and holidays without hiding gaps |
| 2026-12-25 | #22 | Changes use constant weights; the effect of a holdings edit is stored separately in run diagnostics | Separates market moves from user edits |
| 2026-12-25 | #22 | Attention thresholds for a rise: volatility 3 points, CVaR 0.5 points, drawdown 5 points, score 0.10 | Starting values, set in one table in `changes.py` |
| 2026-12-25 | #22 | A resolved event stays in later reviews and becomes `reopened` if the breach returns | Keeps one identity and first date per breach |
| 2026-12-25 | #23 | V2 report is a text-based Power BI Project next to the unchanged V1 .pbix | the .pbix is binary and cannot be reviewed or merged in Git |
| 2026-12-25 | #23 | Pages, measures and tables are Python specs and the output is committed | later issues add a page as one module and tests catch drift |
| 2026-12-25 | #23 | Fact views join pbi_reviews by calculation_run_id only, single direction | one selected review cannot show another portfolio's rows |
| 2026-12-25 | #23 | Measures return stored values for exactly one review and never aggregate | ratios, scores and limits must not be summed |
| 2026-12-25 | #23 | Reviews older than 7 days are marked STALE in the report | a quiet dashboard must not look current |
| 2026-12-25 | #23 | Report queries read every column as text and convert it in Power Query | Power BI's ODBC import loaded missing numbers as 0 when a column started with NULL, which would show missing data as zero risk |
| 2026-12-25 | #23 | Compare the loaded Desktop model with SQLite by script, not by eye | Checks every column and can be repeated after each refresh |
| 2026-12-25 | #24 | Negative contributions are kept and rank last | A hedge must stay visible as a risk reducer |
| 2026-12-25 | #24 | Volatility at or below 1e-10 counts as zero; components are 0 and percentages undefined | Avoids dividing rounding noise |
| 2026-12-25 | #25 | Effective bets is the squared diversification ratio | Simple, documented proxy that equals the asset count for equal-risk uncorrelated assets |
| 2026-12-25 | #25 | Correlation concentration is the weight-product average of pairwise correlations | One explicit formula and denominator |
| 2026-12-25 | #25 | Events compare two separate 63-interval windows; thresholds are +0.30 correlation and -0.10 benefit | Sampling noise on one pair is about 0.18, so smaller thresholds would raise false events |
| 2026-12-25 | #26 | Contribution totals are stored per review in `pbi_diversification` | A ticker filter on the contribution table cannot change them |
| 2026-12-25 | #26 | The matrix uses the full estimation window only | It matches the covariance behind the contributions, and the 63-interval history is a separate, labelled chart |
| 2026-12-25 | #26 | "Undefined" and "Unavailable" are different texts | Undefined has no mathematical meaning, unavailable was not stored |
| 2026-12-25 | #26 | Page buttons are used instead of row drill-through | Drill-through needs page filter bindings that cannot be checked without Desktop |
| 2026-12-25 | #26 | Add a shared asset table (`pbi_assets`) for drill-through | Drill-through needs the same field on the source and target; portfolio totals ignore it |
| 2026-12-25 | #26 | Drill-through passes only the asset, not the other filters | Synced selectors already carry the review; hidden filters would leave the page blank after a portfolio change |
| 2026-12-25 | #27 | Assume late-leaning publication lags and label them `assumed_lag_revised_data` | The database has observation dates only and exact ALFRED vintages are not loaded |
| 2026-12-25 | #27 | Do not use FRED `realtime_start` as a release date | A default request returns the request date |
| 2026-12-25 | #27 | Keep 35 days as the monthly gap limit, add 7 days for daily series, and list October 2025 as a known gap | A missing month must still be flagged; staleness limits are separate (85 and 100 days) |
| 2026-12-25 | #27 | A missing month makes a component unknown | Filling it would invent an observation |
| 2026-12-25 | #27 | Put the macro fingerprint and classifier version in the run parameters | A changed macro input makes a new run while the price fingerprint keeps its meaning |
| 2026-12-25 | #28 | Match exactly first and allow one mismatch only when exact matches are too few | Keeps the closest comparison and states when it was loosened |
| 2026-12-25 | #28 | Summarize per episode, with a drawdown reset at each start | Overlapping daily windows are not independent evidence |
| 2026-12-25 | #28 | List the current episode but leave it out of the statistics | The present should not be compared with itself |
| 2026-12-25 | #28 | Elevated risk means episode volatility above the full-replay volatility, divided by past episodes | One threshold per portfolio with a clear denominator |
| 2026-12-25 | #28 | Need 3 known components, 5 past episodes and 126 intervals | Below that no median is shown |
| 2026-12-25 | #29 | scenario_id is a hash of the definition; registered IDs are part of the run ID | a new or changed scenario never overwrites an earlier review |
| 2026-12-25 | #29 | Store percentile bands and 20 sample paths, not every path | 300,000 rows per scenario would not add information to the report |
| 2026-12-25 | #29 | Crypto-only portfolios use calendar-day path dates, others weekdays | matches the interval of the resampled returns |
| 2026-12-25 | #29 | An unavailable scenario is stored with a reason and no metrics | one missing input must not hide the other scenarios |
| 2026-12-25 | #30 | Both replay windows run from the S&P 500 closing peak to its closing trough, with both price dates included | Exact, reproducible dates; the choice after the event is documented |
| 2026-12-25 | #30 | A replay is one actual path and is never resampled | Bootstrapping would lose the real order of the joint returns |
| 2026-12-25 | #30 | Short replays keep return and drawdown, and leave volatility, VaR, CVaR, score, contributions and effective bets NULL with a reason | 23 returns are below the 126 minimum |
| 2026-12-25 | #30 | A replay is unavailable if any holding lacks a price in the window or the session count is wrong | A window must never be shortened silently |
| 2026-12-25 | #30 | Replays are compared only with the same weights over the latest window of equal length | The 252-day baseline has a different horizon |
| 2026-12-25 | #31 | The rate shock is applied once, in the first simulated interval; daily metrics and score stay equal to the baseline | a one-off loss is not evidence about daily volatility |
| 2026-12-25 | #31 | 2x volatility is unavailable if a return reaches -100% | clipping would break the exact 2x and 4x relation |
| 2026-12-25 | #31 | Singular correlation uses a pseudo-inverse and checks the achieved result, with no ridge | a target that cannot be reached is reported, not approximated |
| 2026-12-25 | #31 | Only TLT has rate sensitivity | no sourced value exists for equities, gold or crypto |
| 2026-12-25 | #31 | TLT convexity 3.10 is stored as 310 | usual display convention, not confirmed on the iShares page |
| 2026-12-25 | #32 | A change mode is mandatory | "BTC -50%" can mean half the weight or 50 points |
| 2026-12-25 | #32 | No default funding rule when weights do not sum to 1.0 | The user decides who absorbs the difference; nothing is rescaled silently |
| 2026-12-25 | #32 | Results are attached to the review they were tested on, and stored once per request | Baseline and candidate always share the same inputs |
| 2026-12-25 | #32 | Refuse to evaluate if stored prices changed since the review | The baseline would no longer match |
| 2026-12-25 | #33 | Use a deterministic beam search ordered by turnover | Simple to explain, needs no optimizer or random seed, and tries small changes first |
| 2026-12-25 | #33 | Check every candidate again through the normal evaluator before storing it | The search cannot mark its own result as compliant |
| 2026-12-25 | #33 | Default step 1 point, turnover 30%, 2,000 evaluations | Runs in seconds; each can be changed on the command line |
| 2026-12-25 | #34 | The Python script text is constant and both paths travel as data | no input can change the code that runs |
| 2026-12-25 | #34 | One result table holds status, inputs, values, checks and earlier results | a refresh cannot mix two evaluations |
| 2026-12-25 | #34 | Funding shares are a column of the input table, not a text parameter | no text format to learn or parse |
| 2026-12-25 | #34 | The input table is not loaded as a model table; the page shows the inputs Python received | the page cannot show new inputs beside old results |
| 2026-12-25 | #34 | Privacy levels are explained but never changed | lowering them is the user's choice |
| 2026-12-25 | #35 | Do not keep the Prophet risk outlook | Test error was 14.8% below the best baseline, but the 80% band covered 54.4% of outcomes and the written minimum was 70% |
| 2026-12-25 | #35 | Fix the target, splits and criteria in a commit before the first run | The numbers could not influence the rules |
| 2026-12-25 | #35 | Treat simple baselines as references, not candidates | The lowest error alone does not make a validated outlook |
| 2026-12-25 | #35 | Do not tune or recalibrate on the same test period | It has been used once, so a new attempt needs later data |
| 2026-12-25 | #35 | Keep the V1 Prophet price forecast unchanged | It is a separate capability and not a risk measure |
| 2026-12-25 | #36 | Regime history uses one point per stored review, up to the selected review | states are stored per run, and later reviews must not leak in |
| 2026-12-25 | #36 | Regime changes compare with the previous stored review of the same portfolio | both states can be traced to a run |
| 2026-12-25 | #36 | Unknown components are amber and read UNKNOWN | they must not look normal |
| 2026-12-25 | #37 | Scenario tables relate only to reviews, and measures match the selected scenario_id | avoids many-to-many relationships |
| 2026-12-25 | #37 | Replays have no delta from the baseline | the window lengths differ |
| 2026-12-25 | #38 | A failed what-if gives exit code 1 but does not affect the review | The review is already complete and valid |
| 2026-12-25 | #38 | Full-run target: under 30 seconds per portfolio on the documented laptop | Measured at about 8 seconds; leaves room for slower machines |
| 2026-12-25 | #39 | Keep offline, stored-data, live and Desktop evidence in separate rows | One passing tier must not suggest the others passed |
| 2026-12-25 | #40 | Do not create the `v2.0.0` tag or release | The issue requires merged PRs and completed Desktop and live checks first |
| 2026-12-25 | #23 | Ship V2 as a new `.pbix` plus its text project, and leave the V1 `.pbix` unchanged | V1 evidence stays intact, and report changes can be reviewed in Git |
