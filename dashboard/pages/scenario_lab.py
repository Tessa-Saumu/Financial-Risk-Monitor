"""Page 4: stored scenarios and allocation candidates against the current baseline."""
from dashboard.pages.allocation_input import PAGE as ALLOCATION_INPUT
from dashboard.visuals import Box, Page, card, line, page_button, selectors, slicer, table, text

S, C, W, D = "pbi_scenarios", "pbi_scenario_checks", "pbi_scenario_weights", "pbi_scenario_contributions"
CARDS = ("Volatility", "VaR", "CVaR", "Drawdown", "Score", "Effective Bets")

PAGE = Page("scenario_lab", "Scenario Lab", (
    text("heading", Box(16, 8, 530, 60), "Scenario & Rebalancing Lab",
         "Stored Python results. Hypothetical, not advice. Slicers never run a calculation.", 18),
    *selectors(),
    slicer("select scenario", Box(16, 72, 400, 68), "Scenario", f"{S}.scenario_label"),
    card("outcome", Box(426, 72, 838, 68), "Policy outcome", f"{S}.Scenario Outcome", size=12),
    *(card(f"compare {name.lower()}", Box(16 + 209 * i, 148, 203, 72), f"{name}: now / scenario",
           f"{S}.Compare {name}", size=11) for i, name in enumerate(CARDS)),
    table("checks", Box(16, 228, 570, 190), "Policy limits before and after", {
        f"{C}.metric_label": "Measure", f"{C}.Limit Before": "Before", f"{C}.Limit After": "After",
        f"{C}.Limit Value": "Limit", f"{C}.Limit Headroom": "Headroom after", f"{C}.Limit Status": "Status"}),
    table("weights", Box(596, 228, 300, 190), "Weights (allocations only)", {
        f"{W}.ticker": "Ticker", f"{W}.Weight Current": "Current", f"{W}.Weight Submitted": "Submitted",
        f"{W}.Weight Effective": "Effective"}),
    table("drivers", Box(906, 228, 358, 190), "Share of risk", {
        f"{D}.ticker": "Ticker", f"{D}.Driver Current": "Current", f"{D}.Driver Scenario": "Scenario"}),
    line("fan", Box(16, 426, 410, 180), "Simulated percentile bands (growth of 1)", "pbi_scenario_bands.date", {
        f"pbi_scenario_bands.Band {p}": f"{p}th percentile" for p in (5, 25, 50, 75, 95)}),
    line("replay", Box(436, 426, 400, 180), "Historical replay, actual path (growth of 1)", "pbi_replay_path.date",
         {"pbi_replay_path.Replay Value": "Actual path"}),
    card("terminal loss", Box(846, 426, 204, 84), "Chance of ending below", f"{S}.Terminal Loss", size=11),
    card("path drawdown", Box(1060, 426, 204, 84), "Chance of falling on the way", f"{S}.Path Drawdown", size=11),
    card("special", Box(846, 518, 418, 88), "Replay versus same-length recent window, or one-off return",
         f"{S}.Replay or One-off", size=11),
    table("identity", Box(16, 614, 580, 98), "Scenario details", {
        f"{S}.scenario_id": "Scenario ID", f"{S}.type_label": "Type", f"{S}.parameters": "Parameters",
        f"{S}.Allocation Turnover": "Turnover", f"{S}.funding_rule": "Funding rule", f"{S}.evaluated_at": "Evaluated (UTC)"}),
    table("searches", Box(606, 614, 440, 98), "Risk-restoring searches for this review", {
        "pbi_allocation_searches.outcome_label": "Outcome", "pbi_allocation_searches.reason": "Reason",
        "pbi_allocation_searches.scenario_id": "Scenario ID", "pbi_allocation_searches.searched_at": "Searched (UTC)"}),
    page_button("open allocation input", Box(1056, 614, 208, 98), "Edit an allocation", ALLOCATION_INPUT.key),
))
