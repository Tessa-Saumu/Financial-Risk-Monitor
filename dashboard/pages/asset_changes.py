"""One holding on its own, or all of them. Other pages drill through to it on an asset."""
from dashboard.visuals import Box, Page, card, equals, line, page_button, selectors, table, text

ASSET = "pbi_assets.ticker"
ASSET_DATE = "pbi_asset_risk.date"

PAGE = Page("asset_changes", "Asset Changes", (
    text("heading", Box(16, 8, 530, 60), "Asset Changes",
         "On a risk page, right-click an asset and choose Drill through to see it alone.", 18),
    *selectors(),
    card("selected", Box(16, 76, 420, 76), "Showing", "pbi_assets.Selected Asset"),
    table("holdings", Box(16, 160, 420, 270), "Weight and share of portfolio risk", {
        "pbi_contributions.driver_rank": "Rank", ASSET: "Ticker", "pbi_contributions.Contribution Weight": "Weight",
        "pbi_contributions.Contribution Percentage": "Share of risk", "pbi_contributions.role_label": "Role"},
        ("pbi_contributions.driver_rank", "Ascending")),
    table("changes", Box(446, 76, 818, 354), "Risk of each asset on its own, and its changes", {
        ASSET: "Ticker", "pbi_risk_changes.metric_label": "Measure",
        "pbi_risk_changes.Change Current Value": "Current", "pbi_risk_changes.Change 7 Days": "7-day change",
        "pbi_risk_changes.Change 30 Days": "30-day change"},
        (ASSET, "Ascending"), (equals("pbi_risk_changes.is_portfolio", 0),)),
    line("asset volatility", Box(16, 440, 619, 204), "Volatility of the selected asset (needs one asset)", ASSET_DATE,
         {"pbi_asset_risk.Asset Volatility": "Annualized volatility"}),
    line("asset drawdown", Box(645, 440, 619, 204), "Drawdown of the selected asset (needs one asset)", ASSET_DATE,
         {"pbi_asset_risk.Asset Drawdown": "Current drawdown"}),
    page_button("back to review", Box(16, 654, 196, 50), "Portfolio Review", "portfolio_review"),
    page_button("open risk decomposition", Box(222, 654, 196, 50), "Risk decomposition", "risk_decomposition"),
), drill_field=ASSET)
