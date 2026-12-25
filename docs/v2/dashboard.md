# V2 dashboard

The V2 report is a Power BI Project (text files) in `dashboard/v2/`. The V1 report, `dashboard/financial_risk_monitor.pbix`, and its screenshots in `assets/` are unchanged.

## Open and refresh

1. Install the 64-bit "SQLite3 ODBC Driver" and Power BI Desktop. The files use the formats of version 2.161.
2. Prepare the database:

   ```
   python -m scripts.migrate_db --import portfolios/sample_diversified.json portfolios/sample_concentrated.json
   python -m scripts.run_portfolio_review
   ```

3. Open `dashboard/v2/financial_risk_monitor_v2.pbip`.
4. Go to Transform data > Edit parameters and set `DatabasePath` to the full path of your database, for example `C:\FinancialRiskMonitor\database\financial_risk.db`. The ODBC driver creates an empty file when the path is wrong, so "no such table" usually means a wrong path.
5. Select Refresh. If Desktop asks for ODBC credentials, choose Default or Custom with no user name. If it asks to approve a native query, check that it is a `SELECT` from a `pbi_` view, then approve it.
6. Do not commit your own path. Desktop saves it in `expressions.tmdl`. To restore the committed files, run `python -m dashboard.build_report`.

Refresh reads the latest complete run for each portfolio and review date. Failed runs never appear.

The Allocation Input page also needs Python. See [allocation_input.md](allocation_input.md).

## Model

| View | One row per | Use |
|---|---|---|
| `pbi_reviews` | latest complete run per portfolio and date | selectors, status, freshness, versions |
| `pbi_portfolio_risk` | review and date | headline risk and trends |
| `pbi_asset_risk` | review, asset and date | asset history |
| `pbi_holdings` | review and asset | weights |
| `pbi_policy_checks` | review and limit | policy table |
| `pbi_risk_changes` | review, subject and metric | 7 and 30-day changes |
| `pbi_events` | review and event | attention list (`needs_attention = 1`) and diversification events |
| `pbi_contributions` | review and asset | risk contribution, rank and driver or reducer label |
| `pbi_diversification` | review, date and window | diversification values, history and reconciliation totals |
| `pbi_correlations` | review, date, window and asset pair | correlation matrix |
| `pbi_scenarios` | review and scenario | selector, outcome, metrics, baseline and deltas |
| `pbi_scenario_checks` | review, scenario and limit | limits before and after |
| `pbi_scenario_weights` | review, allocation and asset | current, submitted and effective weights |
| `pbi_scenario_contributions` | review, scenario and asset | risk share, current and scenario |
| `pbi_scenario_bands` | review, scenario, percentile and step | fan chart |
| `pbi_replay_path` | review, replay and step | actual path |
| `pbi_allocation_searches` | review and search | heuristic search outcomes |
| `pbi_macro_context` | review and macro component | state, value, dates, freshness and change since the previous review |
| `pbi_regime_history` | review, earlier review date and component | states stored by reviews up to the selected one |
| `pbi_regime_summary` | review | similar-regime statistics, sample and coverage |
| `pbi_regime_episodes` | review and episode | matched episodes |
| `pbi_risk_outlook` | review | validated outlook, or the reason it is unavailable |

- Every fact view joins `pbi_reviews` on `calculation_run_id` only: many to one, single direction. Tables cannot filter each other, so choosing a ticker never changes a portfolio value.
- Measures return the stored value of the one selected review. Without exactly one review, cards show "Select one review" and tables are empty. No measure sums or averages.
- Contribution totals are stored per review in `pbi_diversification`, over all holdings. A ticker filter cannot reach them.
- `is_full_window = 1` marks the estimation window used for contributions, the cards and the correlation matrix. `0` marks the rolling window (63 intervals) used for the diversification history and events.
- "Undefined" means the value has no mathematical meaning, for example the correlation of a single holding or the risk share of a portfolio with zero volatility. It is never shown as 0.
- Effective bets is a proxy (the squared diversification ratio), not a count of holdings.
- Missing values show as "Unavailable". A limit that cannot be checked shows as UNKNOWN, never as within policy.
- Freshness shows the days between the last common price and the review, and marks a review older than 7 days as STALE.
- Volatility is annualized. VaR and CVaR are 1-day values at 95% confidence. Changes are in percentage points (pp), or score points for the risk score.
- Trends and changes use the current weights over past dates, so they show market changes, not past holdings.

## Scenario Lab

- The selector lists the scenarios of the selected review. Scenario tables are not related to each other: each measure reads the rows whose `scenario_id` equals the selected one, and is blank without one selection.
- Cards show current / scenario (change). A replay shows no baseline or change. Its return and drawdown are shown beside the latest window with the same number of returns.
- The rate shock is a one-off return. Its daily metrics and policy checks equal the baseline and do not include that loss.
- The fan chart is empty for replays and the actual path is empty for everything else. Ending below the threshold and falling by the threshold on the way are separate probabilities.
- Outcomes: within policy, improved but still breaching, breaching, not verified, or unavailable with a reason. The search table reports when no feasible candidate was found within the budget.
- No measure recalculates a risk value. The V1 score multiplier is not used.
### Risk Outlook & Regime

- The page describes past association, not cause. It shows no price forecast.
- The macro summary on Portfolio Review and the regime table read the same `pbi_macro_context` rows of the selected run.
- Changes compare with the previous stored review of the same portfolio. Regime history has one point per stored review, so it is sparse when reviews are sparse.
- Macro values are revised data with assumed release dates, not the values first published.
- An unknown component is amber and reads UNKNOWN, with "(stale)" for old data. The reason is in the table.
- Similar-regime values replay the current weights over past dates. With too few episodes they read "Unavailable".
- No tested outlook method met the criteria, so the panel reads "validated forward risk outlook unavailable" and the chart shows past volatility only.

## Change the report

Edit `dashboard/model.py` (tables and measures) or `dashboard/pages/`, then run `python -m dashboard.build_report` and commit the output. To add a page, write a module with a `PAGE` and list it in `dashboard/pages/__init__.py`. The build replaces changes made in Desktop, so copy those into the specs first.

## Reconcile with SQLite

```
python -m scripts.reconcile_dashboard --out reconciliation.csv
```

The export reads the base tables, not the `pbi_` views. Select each review in Desktop and compare:

| CSV column | Report item |
|---|---|
| `risk_score` | Risk score |
| `volatility`, `volatility_limit` | Volatility versus limit |
| `breaches`, `unknown_checks` | Overall policy status |
| `score_change_7d`, `score_change_30d` | Score change |
| `volatility_change_7d`, `volatility_change_30d` | Volatility change, times 100 for pp |
| `open_events` | Rows in the attention list |
| `top_driver`, `top_driver_share` | First row of Primary risk drivers, and rank 1 on Risk Decomposition |
| `component_total`, `percentage_total` | Reconciliation: equal to `volatility` and to 1 |
| `sum_of_parts_volatility`, `diversification_benefit`, `effective_bets`, `weighted_correlation` | Cards on Risk Decomposition (`unavailable` in the CSV can read Undefined in the report) |
| `window_end`, `holdings_version`, `policy_version` | Freshness and versions |

To compare the whole loaded model at once, open and refresh the report in Desktop, then run:

```
powershell -ExecutionPolicy Bypass -File scripts\reconcile_desktop.ps1 -Database C:\path\financial_risk.db
```

It compares row counts, missing values and totals of every column with SQLite, and lists any difference.

## Desktop checklist (not done yet)

- [ ] The project opens without a repair or schema message.
- [ ] Refresh completes for all 22 ODBC tables.
- [ ] The model view shows 21 single-direction relationships to `pbi_reviews`.
- [ ] Selecting each portfolio changes every card, table and chart on the page.
- [ ] Both selectors keep their choice on the Asset Changes, Risk Decomposition and Risk Outlook & Regime pages, and all page buttons work.
- [ ] Selecting a ticker leaves the portfolio values unchanged.
- [ ] Values match `reconciliation.csv` for two portfolios.
- [ ] Primary risk drivers on Portfolio Review matches `top_driver` and `top_driver_share`.
- [ ] Risk Decomposition: selecting a ticker in the bar chart leaves the cards and the reconciliation unchanged.
- [ ] Risk Decomposition: the reconciliation card starts with "Reconciled" for every review.
- [ ] Risk Decomposition: a hedge shows a negative bar and the role Reducer.
- [ ] Risk Decomposition: a single-holding portfolio shows "Undefined" for weighted correlation, not 0.
- [ ] Risk Decomposition: the matrix has no totals, and its diagonal is 1.00.
- [ ] Screenshots are saved of Risk Decomposition for a hedged and a concentrated portfolio.
- [ ] Risk Outlook & Regime: states match the macro summary on Portfolio Review for two reviews, and `macro_context` in SQLite.
- [ ] Risk Outlook & Regime: an unknown or stale component is amber and shows its reason.
- [ ] Risk Outlook & Regime: summary and episodes match `regime_summaries` and `regime_episodes`.
- [ ] Risk Outlook & Regime: the outlook panel shows the unavailable text in full, and no price forecast appears.
- [ ] Risk Outlook & Regime: selecting an earlier review removes later dates from the regime history.
- [ ] Screenshots are saved of Risk Outlook & Regime with known and with unknown components.
- [ ] Screenshots are saved for a normal, a breach and an unknown review.
- [ ] Text is readable and nothing is cut off at 100% zoom.
- [ ] Scenario Lab: the selector lists only scenarios of the selected review and changes every scenario visual.
- [ ] Scenario Lab: a replay shows a path and no bands. A synthetic stress shows bands and no path.
- [ ] Scenario Lab: values match `scenarios`, `scenario_policy_checks` and `allocation_weights` in SQLite.
- [ ] Scenario Lab: an edited allocation appears after a refresh. If it is missing, refresh again, because the ODBC tables may load before Python stores the result.
