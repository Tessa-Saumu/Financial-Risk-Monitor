"""Page 3: where portfolio risk comes from and whether diversification is working."""
from dashboard.visuals import Box, Page, bar, card, equals, line, matrix, page_button, selectors, table, text
from models.portfolio.diversification import DiversificationRules

RISK_DATE = "pbi_portfolio_risk.date"
ROLLING = DiversificationRules().window

PAGE = Page("risk_decomposition", "Risk Decomposition", (
    text("heading", Box(16, 8, 530, 60), "Risk Decomposition",
         "Which holdings drive portfolio risk, and does diversification still help?", 18),
    *selectors(),
    card("parts", Box(16, 76, 330, 84), "Portfolio / sum-of-parts volatility",
         "pbi_diversification.Volatility versus Parts"),
    card("benefit", Box(356, 76, 296, 84), "Diversification benefit", "pbi_diversification.Diversification Benefit"),
    card("bets", Box(662, 76, 296, 84), "Effective bets (proxy, not a count)", "pbi_diversification.Effective Bets"),
    card("weighted correlation", Box(968, 76, 296, 84), "Weighted average correlation",
         "pbi_diversification.Weighted Correlation"),
    bar("weight versus risk", Box(16, 170, 400, 220), "Capital weight versus share of risk",
        "pbi_contributions.ticker", {"pbi_contributions.Capital Weight": "Weight",
                                     "pbi_contributions.Share of Risk": "Share of risk"},
        ("pbi_contributions.Share of Risk", "Descending")),
    table("contributions", Box(426, 170, 470, 220), "Risk contributions (annualized volatility)", {
        "pbi_contributions.driver_rank": "Rank", "pbi_contributions.ticker": "Ticker",
        "pbi_contributions.Contribution Marginal": "Marginal",
        "pbi_contributions.Contribution Component": "Component",
        "pbi_contributions.Contribution Percentage": "Share of risk", "pbi_contributions.role_label": "Role"},
        ("pbi_contributions.driver_rank", "Ascending")),
    matrix("correlations", Box(906, 170, 358, 220), "Correlation matrix (full estimation window)",
           "pbi_correlations.ticker_a", "pbi_correlations.ticker_b", "pbi_correlations.Pair Correlation",
           (equals("pbi_correlations.is_full_window", 1),)),
    line("volatility history", Box(16, 400, 270, 190), "Volatility, trailing estimation window", RISK_DATE,
         {"pbi_portfolio_risk.Volatility Trend": "Annualized volatility"}),
    line("drawdown history", Box(296, 400, 270, 190), "Drawdown, trailing estimation window", RISK_DATE,
         {"pbi_portfolio_risk.Drawdown Trend": "Current drawdown"}),
    line("diversification history", Box(576, 400, 270, 190), f"Diversification, rolling {ROLLING} intervals",
         "pbi_diversification.date", {"pbi_diversification.Rolling Correlation": "Weighted correlation",
                                      "pbi_diversification.Rolling Benefit": "Benefit"}),
    table("diversification events", Box(856, 400, 408, 190), "Diversification events (including resolved)", {
        "pbi_events.metric_label": "Measure", "pbi_events.Event Value": "Value",
        "pbi_events.Event Lookback Change": "Change",
        "pbi_events.breach_status": "Status", "pbi_events.onset_label": "Since"},
        filters=(equals("pbi_events.event_type", "diversification"),)),
    text("notes", Box(16, 600, 480, 112), "How to read this page",
         "A driver adds to portfolio volatility and a reducer (negative share) lowers it. Benefit is 1 minus portfolio "
         "volatility divided by sum-of-parts volatility. Undefined means the value has no meaning, for example the "
         "correlation of a single holding. It is not zero."),
    card("reconciliation", Box(506, 600, 540, 112), "Reconciliation over all holdings",
         "pbi_diversification.Reconciliation", size=11),
    page_button("back to review", Box(1056, 600, 208, 51), "Portfolio Review", "portfolio_review"),
    page_button("open asset changes", Box(1056, 661, 208, 51), "Asset changes", "asset_changes"),
))
