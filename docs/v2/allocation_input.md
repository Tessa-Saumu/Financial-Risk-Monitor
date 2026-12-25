# Allocation input in Power BI Desktop

Edit what-if weights in Power Query and refresh. Python calculates the result with the same service as the command line. Real holdings never change, and a slicer or DAX measure never runs a calculation.

**Status:** checked in Power BI Desktop 2.161 on 2026-12-25. Changing the bitcoin value in the grid from -0.5 to -1 and applying it gave scenario `s-e50ad2cf1119`. The command line returned the same ID and reported "already stored".

## Set up once

1. Prepare the database (see [dashboard.md](dashboard.md)) and run at least one review.
2. In Desktop, open File > Options and settings > Options > Python scripting. Select the folder that holds the `python.exe` of the environment with this project's `requirements.txt`. Microsoft also lists pandas and Matplotlib as required. Conda environments may need Desktop to be started from their prompt.
3. In Transform data > Edit parameters, set `ProjectPath` (the folder that contains `dashboard` and `pipeline`) and `DatabasePath`. Use full paths.
4. Desktop may ask you to approve the Python script. It is the short constant text in `dashboard/allocation_input.py`; compare it before you approve.
5. Read "Privacy levels" below before you answer a privacy prompt.

## Edit inputs, apply, compare

1. **Edit.** In Transform data, select `allocation_input` and the gear icon next to Source. Enter one row per ticker, as fractions (0.05 is 5%).

   | Column | Meaning |
   |---|---|
   | `ticker` | asset |
   | `value` | the change or target weight, read according to `AllocationMode` |
   | `funding_share` | only for the `tickers` funding rule: this asset's share of the difference. Shares sum to 1 |

2. Set the parameters, and select Apply under each one you change:

   | Parameter | Value |
   |---|---|
   | `AllocationPortfolio` or `AllocationRunId` | a portfolio (its latest review) or one review. Leave the other empty |
   | `AllocationName` | scenario name |
   | `AllocationMode` | `target_weights` (list every current holding, 0 to sell), `relative_change` (-0.5 halves) or `percentage_points` (-0.05 takes off 5 points) |
   | `AllocationFundingRule` | `none`, `proportional` or `tickers`. Use `none` with target weights |

3. **Apply.** Select Close & Apply. If nothing changed, select Refresh to run it again.
4. **Compare.** On the Allocation Input page, check that the status starts with EVALUATED and that "Evaluated input" is what you typed. Then compare before and after.

## What the result means

All rows come from one query, `allocation_result`, so the inputs, IDs and values always belong together. It does not depend on when the ODBC tables refresh.

- `scenario_id` identifies the calculation. `input_hash` identifies the input as typed and its review.
- `evaluated_at` is when the scenario was first calculated and stored. `refreshed_at` is when Python last ran. Both are UTC.
- Desktop may run the script several times for previews. The same input gives the same scenario ID and is stored once.
- Even a preview stores a valid scenario, including the starting example.
- **Invalid input:** the status says NOT EVALUATED with the reason, and nothing is stored. Earlier results appear only in "Earlier stored results" (the latest 50).
- **Script failure** (wrong `ProjectPath`, wrong Python folder, missing package): the status says NOT EVALUATED with the error, and every other table still refreshes. "Access is denied" usually means Desktop is set to the Microsoft Store Python, which it cannot start. Choose another Python folder (step 2).
- **Locked database:** Python tries three times, waiting up to 5 seconds each time, then reports the lock. Close the other program and refresh.

## The same calculation from the command line

The starting example is this `request.json`:

```json
{"name": "Halve bitcoin into bonds", "mode": "relative_change",
 "changes": {"BTC-USD": -0.5}, "funding": {"rule": "tickers", "shares": {"TLT": 1.0}}}
```

```
python -m scripts.evaluate_allocation request.json --portfolio sample_concentrated --db C:\FinancialRiskMonitor\database\financial_risk.db
```

Use `--run RUN_ID` in place of `--portfolio` for one review. The scenario ID is the same as in Desktop, and the second of the two reports "already stored".

## Privacy levels

Microsoft states that Python data source settings, and all other steps in a query that uses Python in Power Query, must be set to Public. This project does not change any privacy setting, and you should decide this yourself.

- A privacy level controls whether Power Query may pass data from one source to another on this computer. Public does not publish your holdings, but it removes that protection for the source.
- `allocation_result` reads only the typed table, the parameters and the local Python script. It does not use the ODBC source.
- If you agree, set the level for the Python source only, in File > Options and settings > Data source settings > Edit Permissions. Do not turn on "Ignore the Privacy Levels" for this: it affects more than this source.
- If you do not agree, use the command line. It gives the same result.

## Limits

- Python returns pandas data frames only. Nested tables are not supported.
- A script stops after 30 minutes. Interactive prompts halt it.
- Desktop only. Refresh in the Power BI service would need a personal gateway on a computer with Python, and is not supported or tested here.
- Inputs are saved in the project files as plain data. Do not commit real holdings. `python -m dashboard.build_report` restores the example.

Sources, read on 2026-12-25: [Run Python scripts in Desktop](https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-python-scripts) and [Python in Power Query Editor](https://learn.microsoft.com/en-gb/power-bi/connect-data/desktop-python-in-query-editor).

## Desktop checklist

- [x] The project opens, and the gear icon opens the input grid.
- [x] The script runs with the chosen Python after one approval prompt. No privacy prompt appeared in this setup.
- [x] A changed weight gives a new scenario ID that matches the command line, and is stored once.
- [x] An invalid request shows NOT EVALUATED with the reason in the loaded model, and stores nothing.
- [ ] A screen recording. Screenshots were saved instead.
