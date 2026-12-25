"""Page 4: the macro regime, what it was associated with for this exposure, and the outlook decision."""
from dashboard.visuals import Box, Page, card, line, page_button, selectors, table, text

M, S, E = "pbi_macro_context", "pbi_regime_summary", "pbi_regime_episodes"

PAGE = Page("risk_outlook", "Risk Outlook & Regime", (
    text("heading", Box(16, 8, 530, 60), "Risk Outlook & Regime",
         "What has today's environment been associated with for this exposure?", 18),
    *selectors(),
    *(card(label.lower(), Box(16 + i * 314, 76, 304, 70), label, f"{M}.{label} Regime", f"{M}.{label} Colour")
      for i, label in enumerate(("Interest rates", "Yield curve", "Inflation", "VIX"))),
    table("regime detail", Box(16, 154, 850, 150), "Current regime (revised data, assumed release dates)", {
        f"{M}.component_label": "Component", f"{M}.state_label": "State", f"{M}.Regime Value": "Value",
        f"{M}.observation_date": "Observed", f"{M}.available_date": "Available", f"{M}.freshness": "Freshness",
        f"{M}.change_label": "Since last review", f"{M}.reason": "Reason if unknown"}),
    table("regime history", Box(876, 154, 388, 150), "Regime history (stored reviews)", {
        "pbi_regime_history.review_date": "Review", "pbi_regime_history.component_label": "Component",
        "pbi_regime_history.state_label": "State"}, ("pbi_regime_history.review_date", "Descending")),
    card("sample", Box(16, 312, 420, 70), "Similar past episodes", f"{S}.Similar Sample", f"{S}.Similar Colour"),
    card("median volatility", Box(446, 312, 196, 70), "Median volatility", f"{S}.Similar Median Volatility"),
    card("median drawdown", Box(652, 312, 196, 70), "Median drawdown", f"{S}.Similar Median Drawdown"),
    card("worst drawdown", Box(858, 312, 196, 70), "Worst drawdown", f"{S}.Similar Worst Drawdown"),
    card("elevated", Box(1064, 312, 200, 70), "Elevated-risk frequency", f"{S}.Similar Elevated Frequency"),
    table("episodes", Box(16, 390, 620, 200), "Matched episodes (hypothetical replay of current weights)", {
        f"{E}.start_date": "Start", f"{E}.end_date": "End", f"{E}.observations": "Returns",
        f"{E}.Episode Volatility": "Volatility", f"{E}.Episode Drawdown": "Max drawdown",
        f"{E}.elevated_label": "Risk", f"{E}.period_label": "Period"}, (f"{E}.start_date", "Descending")),
    table("outlook", Box(646, 390, 618, 70), "Forward risk outlook", {
        "pbi_risk_outlook.Outlook": "Outlook", "pbi_risk_outlook.origin_date": "Data up to"}),
    line("volatility history", Box(646, 468, 618, 122), "Historical volatility trend (not a forecast)",
         "pbi_portfolio_risk.date", {"pbi_portfolio_risk.Volatility Trend": "Annualized volatility"}),
    table("coverage", Box(16, 598, 620, 114), "Coverage of the comparison", {
        f"{S}.Regime Coverage": "Coverage", f"{S}.match_level": "Match", f"{S}.left_out": "Left out",
        f"{S}.reason": "Reason if unavailable"}),
    text("notes", Box(646, 598, 400, 114), "Association, not cause",
         "Hypothetical replay: current weights over past dates. Macro values are revised data, not first releases. "
         "Elevated means volatility above the full replay history. Unknown is not normal."),
    page_button("back to review", Box(1056, 598, 208, 52), "Portfolio Review", "portfolio_review"),
    page_button("open risk decomposition", Box(1056, 660, 208, 52), "Risk decomposition", "risk_decomposition"),
))
