# Financial Risk Monitor

I built a batch pipeline that collects price data, calculates portfolio risk and prepares forecasts for a four-page Power BI report.

## V2: portfolio risk review (not released yet)

V2 answers one question: **is my portfolio taking more risk than I intended, why, and what would bring it back?** It has been checked with live data and in Power BI Desktop; see [validation](docs/v2/validation.md) for what passed and what is open.

```bash
python -m scripts.migrate_db --import portfolios/sample_diversified.json portfolios/sample_concentrated.json
python -m scripts.run_portfolio_review            # add --ingest to download data first
python -m scripts.find_allocation --portfolio sample_concentrated --allow TLT GLD SPY --max-turnover 0.7 --step 0.05
python -m scripts.review_status
```

`migrate_db` keeps all V1 tables and backs up an existing database first. Prices must already be stored, or use `--ingest` with a FRED key.

| Step | What V2 does | Guide |
|---|---|---|
| Define | Holdings and limits in a validated file | [Portfolio files](portfolios/README.md) |
| Monitor | Volatility, VaR, CVaR, drawdown and a stable score | [Calculation contracts](docs/v2/calculation_contracts.md) |
| Detect | Limit checks, 7 and 30-day changes, lasting events | [Calculation contracts](docs/v2/calculation_contracts.md) |
| Explain | Risk drivers, diversification, macro context | [Macro methodology](docs/v2/macro_methodology.md) |
| Test | Five stress scenarios and what-if allocations | [Scenario methodology](docs/v2/scenario_methodology.md) |
| Verify | Every limit rechecked for each what-if | [Allocation input](docs/v2/allocation_input.md) |

Open `dashboard/financial_risk_monitor_v2.pbix` in Power BI Desktop to see the V2 report with sample data. To refresh it, set `DatabasePath` first ([setup](docs/v2/dashboard.md)). The same report is kept as text files in `dashboard/v2/`, so that changes can be reviewed in Git. The V1 `.pbix` is unchanged.

### A review from breach to tested change

Live data on 25 December 2026, with a synthetic sample portfolio.

**1. The review shows five broken limits.** Volatility is 27.8% against a limit of 14%.

![Portfolio Review with five breaches](assets/v2_portfolio_review_breach.png)

**2. The drivers.** Bitcoin is 25% of the capital and 38.7% of the risk.

![Risk Decomposition](assets/v2_risk_decomposition.png)

Right-click an asset and choose Drill through to see [that asset on its own](assets/v2_asset_drill_through.png).

**3. The context.** Rates, yield curve and VIX are known. Inflation is shown as unknown, because the source has no October 2025 value.

![Risk Outlook and Regime](assets/v2_risk_outlook_regime.png)

**4. A what-if typed into Power BI and calculated by Python.** Moving all bitcoin to bonds is entered in the input grid.

![Allocation Input](assets/v2_allocation_input.png)

**5. The result.** Volatility falls to 18.2% and two limits recover, but three are still broken, so the outcome is "Improved but still breaching".

![Scenario Lab](assets/v2_scenario_lab.png)

For comparison: [a portfolio within policy](assets/v2_portfolio_review_within_policy.png), and [a test review with a check that could not be made](assets/v2_portfolio_review_unknown.png), which is shown as unknown, never as healthy.

```mermaid
flowchart LR
    F[Portfolio file] --> R[Portfolio review]
    Y[Yahoo and FRED] --> DB[(SQLite)]
    DB --> R
    R --> DB
    DB --> BI[Power BI V2 report]
    BI -- edited weights --> A[Allocation evaluator]
    A --> DB
    A -- result --> BI
```

**Limits of V2:** USD, long-only, 11 assets. Results use past data under fixed weights, not real account performance. Macro context uses revised data with assumed release dates. Only TLT has a modelled rate sensitivity. No forward risk forecast is shown, because the tested model [missed its criteria](docs/v2/risk_outlook_evaluation.md). What-if results are not investment advice.

## V1: the problem

Price history, risk calculations and forecasts were scattered across separate sources. I wanted one repeatable reporting path, with checks for failed downloads and incorrect calculations.

## What I built

Python ingestion scripts for Yahoo Finance and FRED (the Federal Reserve's economic data service), a six-table SQLite database, statistical risk calculations, Prophet price forecasts and a Power BI Desktop report. The configured universe contains 11 assets across equities, exchange-traded funds and cryptocurrencies. Macro indicators are collected but do not yet drive analytics.

## Architecture

```mermaid
flowchart LR
    Y[Yahoo Finance] --> P[Price ingestion]
    F[FRED] --> M[Macro ingestion]
    P --> DB[(SQLite)]
    M --> DB
    DB --> R[Risk calculations and return sampling]
    DB --> T[Prophet forecasts]
    R --> DB
    T --> DB
    DB --> BI[Power BI Desktop via ODBC]
```

## How it works

I initialize the database, fetch missing price and macro records, and write them using keys that prevent duplicate rows on repeated runs. Risk scripts calculate returns, volatility, drawdown and tail-risk measures. Forecasts and sampled portfolio paths are stored for the report to refresh through a SQLite database driver.

## ML / AI methodology

Prophet fits each asset's closing-price series and forecasts 30 future observations. Historical tuning uses rolling time windows, but there is no final held-out comparison against a simple forecast baseline. I therefore claim forecasting implementation, not demonstrated forecasting advantage.

The risk calculations are statistical methods, not trained models. Monte Carlo here means repeatedly sampling historical returns to explore possible portfolio paths. VaR (Value at Risk) is a lower-tail return threshold; CVaR averages returns beyond that threshold. Neither measures guaranteed future loss.

## Engineering

Incremental ingestion, repeated-run-safe writes, database transactions, logging, input validation, retries and service-failure tests exist. An offline CI workflow is committed; its presence does not establish a successful hosted run. The pipeline is manually run, without a scheduler or streaming service.

## Results

The project connects batch market-data ingestion, repeatable SQLite storage, risk calculations and forecasts to a **four-page Power BI report across 11 configured assets**. Incremental writes and failure handling support repeat runs; the offline checks verify storage behavior and risk arithmetic. Forecasting is implemented, but its advantage over a simple forecast baseline has not been established.

On 13 October 2026, **98 offline tests passed** in isolated Python 3.12. The synthetic demo writes three prices twice and retains exactly three rows. It checks +10% and −10% returns, a 10% drawdown and −9% historical VaR. These verify arithmetic and storage, not investment performance.

## Demo

![Historical Power BI portfolio overview](assets/dashboard_overview.png)

This screenshot shows the Desktop report. There is no claimed live deployment. Run the offline demo below without API keys; a fresh live-data-to-Desktop refresh has not been verified.

## Run locally

The verified offline path uses Python 3.12 from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pytest tests/ -v
.\.venv\Scripts\python.exe -m scripts.offline_demo
```

For historical full-pipeline setup, see [FRED configuration](docs/fred_api_setup.md) and [refresh workflow](docs/data_refresh_workflow.md). That path needs network access, a FRED key, Power BI Desktop and a SQLite ODBC driver; it is outside the current verified offline run. Keep keys in an ignored local `.env` file using `.env.example` as the template.

## Repository structure

- `scripts/`: database initialization, ingestion, analytics orchestration and offline demo.
- `models/`: risk functions, return sampling and Prophet implementation.
- `tests/`: numerical, database and mocked-service checks.
- `dashboard/`, `assets/`, `docs/`: Desktop report, screenshots and refresh/schema documentation.
- `config.py`: assets, calculation settings and database path.

## Limitations

Prices reflect the last manual run. Macro records do not influence current calculations or visuals. Forecast tuning is not final holdout validation. Dashboard sliders use DAX, Power BI's formula language, to adjust existing scores; they do not rerun Python simulations. There is no measured financial benefit or production deployment claim.

## What I would improve next

1. Compare forecasts with a last-price baseline on a separate held-out period.
2. Record a permitted live ingestion and Desktop refresh with reconciled totals.
3. Connect macro indicators only after defining and testing their analytical use.

## My contribution

Repository history attributes ingestion, storage, risk, forecasting and dashboard implementation to my Tessa-Saumu/Theresia Saumu identity. Adeyeri Michael reviewed and merged changes. I do not claim sole participation in that review process.
