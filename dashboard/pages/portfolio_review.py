"""Page 1: the state of one portfolio review."""
from dashboard.pages.asset_changes import PAGE as ASSET_CHANGES
from dashboard.pages.risk_decomposition import PAGE as RISK_DECOMPOSITION
from dashboard.pages.risk_outlook import PAGE as RISK_OUTLOOK
from dashboard.pages.scenario_lab import PAGE as SCENARIO_LAB
from dashboard.visuals import Box, Page, card, equals, line, page_button, selectors, table, text

DATE = "pbi_portfolio_risk.date"

PAGE = Page("portfolio_review", "Portfolio Review", (
    text("heading", Box(16, 8, 530, 60), "Portfolio Review", "Right-click a ticker and choose Drill through for its details.", 18),
    *selectors(),
    card("score", Box(16, 76, 200, 76), "Risk score", "pbi_portfolio_risk.Risk Score"),
    card("volatility", Box(226, 76, 270, 76), "Volatility versus limit", "pbi_portfolio_risk.Volatility versus Limit"),
    card("policy status", Box(506, 76, 290, 76), "Overall policy status", "pbi_reviews.Policy Status",
         "pbi_reviews.Policy Status Colour", 14),
    card("score change", Box(806, 76, 200, 76), "Score change, 7 / 30 days",
         "pbi_risk_changes.Risk Score Change 7d / 30d", size=12),
    card("volatility change", Box(1016, 76, 248, 76), "Volatility change, 7 / 30 days",
         "pbi_risk_changes.Volatility Change 7d / 30d", size=12),
    table("policy", Box(16, 160, 460, 180), "Policy checks", {
        "pbi_policy_checks.metric_label": "Measure", "pbi_policy_checks.Check Value": "Value",
        "pbi_policy_checks.Check Limit": "Limit", "pbi_policy_checks.Check Headroom": "Headroom",
        "pbi_policy_checks.Check Status": "Status"}),
    table("attention", Box(486, 160, 778, 180), "Attention list (resolved events excluded)", {
        "pbi_events.event_label": "Event", "pbi_assets.ticker": "Subject", "pbi_events.metric_label": "Measure",
        "pbi_events.Event Value": "Value", "pbi_events.Event Change 30 Days": "30-day change",
        "pbi_events.severity": "Severity", "pbi_events.breach_status": "Status", "pbi_events.onset_label": "Since"},
        filters=(equals("pbi_events.needs_attention", 1),)),
    line("volatility trend", Box(16, 350, 410, 250), "Volatility trend (current weights)", DATE, {
        "pbi_portfolio_risk.Volatility Trend": "Volatility", "pbi_portfolio_risk.Volatility Limit": "Policy limit"}),
    line("score trend", Box(436, 350, 410, 250), "Risk score trend (current weights)", DATE, {
        "pbi_portfolio_risk.Risk Score Trend": "Risk score"}),
    table("drivers", Box(856, 350, 408, 110), "Primary risk drivers", {
        "pbi_contributions.driver_rank": "Rank", "pbi_assets.ticker": "Ticker",
        "pbi_contributions.Contribution Weight": "Weight", "pbi_contributions.Contribution Percentage": "Share of risk",
        "pbi_contributions.role_label": "Role"},
        ("pbi_contributions.driver_rank", "Ascending"), (equals("pbi_contributions.is_top_driver", 1),)),
    table("macro summary", Box(856, 466, 408, 134), "Macro regime (association, not cause)", {
        "pbi_macro_context.component_label": "Component", "pbi_macro_context.state_label": "State",
        "pbi_macro_context.change_label": "Since previous review"}),
    table("footer", Box(16, 608, 1040, 104), "Freshness and versions", {
        "pbi_reviews.Freshness": "Freshness", "pbi_portfolio_risk.Data Status": "Data",
        "pbi_reviews.Confidence and Horizon": "VaR and CVaR basis", "pbi_reviews.exposure_label": "Exposure",
        "pbi_reviews.window_start": "Window start", "pbi_reviews.window_end": "Last price",
        "pbi_reviews.finished_at": "Run finished (UTC)", "pbi_reviews.holdings_version": "Holdings version",
        "pbi_reviews.policy_version": "Policy version", "pbi_reviews.calculation_version": "Calculation",
        "pbi_reviews.calculation_run_id": "Run ID"}),
    page_button("open asset changes", Box(1066, 608, 198, 23), "Asset changes", ASSET_CHANGES.key),
    page_button("open risk decomposition", Box(1066, 635, 198, 23), "Risk decomposition", RISK_DECOMPOSITION.key),
    page_button("open risk outlook", Box(1066, 662, 198, 23), "Outlook & regime", RISK_OUTLOOK.key),
    page_button("open scenario lab", Box(1066, 689, 198, 23), "Scenario Lab", SCENARIO_LAB.key),
))
