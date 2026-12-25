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
| 2026-12-25 | #24 | Negative contributions are kept and rank last | A hedge must stay visible as a risk reducer |
| 2026-12-25 | #24 | Volatility at or below 1e-10 counts as zero; components are 0 and percentages undefined | Avoids dividing rounding noise |
| 2026-12-25 | #25 | Effective bets is the squared diversification ratio | Simple, documented proxy that equals the asset count for equal-risk uncorrelated assets |
| 2026-12-25 | #25 | Correlation concentration is the weight-product average of pairwise correlations | One explicit formula and denominator |
| 2026-12-25 | #25 | Events compare two separate 63-interval windows; thresholds are +0.30 correlation and -0.10 benefit | Sampling noise on one pair is about 0.18, so smaller thresholds would raise false events |
| 2026-12-25 | #23 | V2 report is a text-based Power BI Project next to the unchanged V1 .pbix | the .pbix is binary and cannot be reviewed or merged in Git |
| 2026-12-25 | #23 | Pages, measures and tables are Python specs and the output is committed | later issues add a page as one module and tests catch drift |
| 2026-12-25 | #23 | Fact views join pbi_reviews by calculation_run_id only, single direction | one selected review cannot show another portfolio's rows |
| 2026-12-25 | #23 | Measures return stored values for exactly one review and never aggregate | ratios, scores and limits must not be summed |
| 2026-12-25 | #23 | Reviews older than 7 days are marked STALE in the report | a quiet dashboard must not look current |
| 2026-12-25 | #26 | Contribution totals are stored per review in `pbi_diversification` | A ticker filter on the contribution table cannot change them |
| 2026-12-25 | #26 | The matrix uses the full estimation window only | It matches the covariance behind the contributions, and the 63-interval history is a separate, labelled chart |
| 2026-12-25 | #26 | "Undefined" and "Unavailable" are different texts | Undefined has no mathematical meaning, unavailable was not stored |
| 2026-12-25 | #26 | Page buttons are used instead of row drill-through | Drill-through needs page filter bindings that cannot be checked without Desktop |
