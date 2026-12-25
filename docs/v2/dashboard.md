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

## Model

| View | One row per | Use |
|---|---|---|
| `pbi_reviews` | latest complete run per portfolio and date | selectors, status, freshness, versions |
| `pbi_portfolio_risk` | review and date | headline risk and trends |
| `pbi_asset_risk` | review, asset and date | asset history |
| `pbi_holdings` | review and asset | weights |
| `pbi_policy_checks` | review and limit | policy table |
| `pbi_risk_changes` | review, subject and metric | 7 and 30-day changes |
| `pbi_events` | review and event | attention list (`needs_attention = 1`) |

- Every fact view joins `pbi_reviews` on `calculation_run_id` only: many to one, single direction. Tables cannot filter each other, so choosing a ticker never changes a portfolio value.
- Measures return the stored value of the one selected review. Without exactly one review, cards show "Select one review" and tables are empty. No measure sums or averages.
- Missing values show as "Unavailable". A limit that cannot be checked shows as UNKNOWN, never as within policy.
- Freshness shows the days between the last common price and the review, and marks a review older than 7 days as STALE.
- Volatility is annualized. VaR and CVaR are 1-day values at 95% confidence. Changes are in percentage points (pp), or score points for the risk score.
- Trends and changes use the current weights over past dates, so they show market changes, not past holdings.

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
| `window_end`, `holdings_version`, `policy_version` | Freshness and versions |

To compare the whole loaded model at once, open and refresh the report in Desktop, then run:

```
powershell -ExecutionPolicy Bypass -File scripts\reconcile_desktop.ps1 -Database C:\path\financial_risk.db
```

It compares row counts, missing values and totals of every column with SQLite, and lists any difference.

## Desktop checklist (not done yet)

- [ ] The project opens without a repair or schema message.
- [ ] Refresh completes for all seven tables.
- [ ] The model view shows six single-direction relationships to `pbi_reviews`.
- [ ] Selecting each portfolio changes every card, table and chart on the page.
- [ ] Both selectors keep their choice on the Asset Changes page, and the page buttons work.
- [ ] Selecting a ticker leaves the portfolio values unchanged.
- [ ] Values match `reconciliation.csv` for two portfolios.
- [ ] Screenshots are saved for a normal, a breach and an unknown review.
- [ ] Text is readable and nothing is cut off at 100% zoom.
