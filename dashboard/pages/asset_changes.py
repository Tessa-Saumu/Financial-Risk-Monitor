"""Page 2: how each holding's own risk changed. Portfolio values are never recalculated here."""
from dashboard.visuals import Box, Page, equals, page_button, selectors, table, text

PAGE = Page("asset_changes", "Asset Changes", (
    text("heading", Box(16, 8, 530, 60), "Asset Changes",
         "Each row is one holding on its own, not its share of portfolio risk.", 18),
    *selectors(),
    table("holdings", Box(16, 80, 300, 560), "Holdings", {
        "pbi_holdings.ticker": "Ticker", "pbi_holdings.Holding Weight": "Weight"},
        ("pbi_holdings.Holding Weight", "Descending")),
    table("changes", Box(328, 80, 936, 560), "Risk changes by asset", {
        "pbi_risk_changes.subject": "Ticker", "pbi_risk_changes.metric_label": "Measure",
        "pbi_risk_changes.Change Current Value": "Current", "pbi_risk_changes.Change 7 Days": "7-day change",
        "pbi_risk_changes.Change 30 Days": "30-day change"},
        ("pbi_risk_changes.subject", "Ascending"), (equals("pbi_risk_changes.is_portfolio", 0),)),
    page_button("back to review", Box(16, 652, 196, 52), "Portfolio Review", "portfolio_review"),
    page_button("open risk decomposition", Box(222, 652, 196, 52), "Risk decomposition", "risk_decomposition"),
))
