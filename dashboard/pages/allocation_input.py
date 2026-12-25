"""Allocation Input: the edit, apply, compare guide and the last Python result."""
from dashboard.visuals import Box, Page, card, equals, table, text

T = "allocation_result"
VALUES = {f"{T}.before_value": "Before", f"{T}.after_value": "After"}


def _section(name: str) -> tuple[dict, ...]:
    return (equals(f"{T}.section", name),)


PAGE = Page("allocation_input", "Allocation Input", (
    text("heading", Box(16, 4, 1248, 64), "Allocation Input",
         "What-if weights calculated by Python. Real holdings never change. Slicers do not run a calculation.", 18),
    text("guide", Box(16, 72, 400, 220), "Edit inputs, apply, compare",
         "1. Transform data > allocation_input > gear icon on Source: edit tickers and numbers. "
         "2. Edit parameters: portfolio or run ID, name, mode and funding rule. "
         "3. Close & Apply, then Refresh. "
         "4. Check that the status says EVALUATED and that the evaluated input below is yours. "
         "5. Compare before and after. If a refresh fails, this page still shows the previous result: "
         "check the refresh time.", 12),
    card("status", Box(428, 72, 836, 84), "Status of the last refreshed input", f"{T}.Allocation Status", size=12),
    table("identity", Box(428, 164, 836, 128), "What was evaluated (UTC times)", {
        f"{T}.item": "Scenario", f"{T}.portfolio_id": "Portfolio", f"{T}.scenario_id": "Scenario ID",
        f"{T}.input_hash": "Input hash", f"{T}.evaluated_at": "Calculated", f"{T}.refreshed_at": "Refreshed",
        f"{T}.calculation_run_id": "Review run ID"}, filters=_section("status")),
    table("input", Box(16, 300, 400, 200), "Evaluated input", {
        f"{T}.item": "Ticker", f"{T}.detail": "Input"}, filters=_section("input")),
    table("weights", Box(428, 300, 410, 200), "Weights", {f"{T}.item": "Ticker", **VALUES}, filters=_section("weight")),
    table("metrics", Box(850, 300, 414, 200), "Risk", {f"{T}.item": "Measure", **VALUES}, filters=_section("metric")),
    table("checks", Box(16, 508, 620, 204), "Policy checks", {
        f"{T}.item": "Limit name", **VALUES, f"{T}.limit_value": "Limit", f"{T}.detail": "Status after"},
        filters=_section("check")),
    table("stored", Box(648, 508, 616, 204), "Earlier stored results (not the current input)", {
        f"{T}.evaluated_at": "Calculated", f"{T}.item": "Scenario", f"{T}.portfolio_id": "Portfolio",
        f"{T}.detail": "Outcome", f"{T}.scenario_id": "Scenario ID"},
        (f"{T}.evaluated_at", "Descending"), _section("stored")),
))
