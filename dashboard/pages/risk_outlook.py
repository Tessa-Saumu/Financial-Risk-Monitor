"""Page 4: the macro regime, what it was associated with for this exposure, and the outlook decision."""
from dashboard.visuals import Box, Page, card, line, page_button, selectors, table, text

M, S, E = "pbi_macro_context", "pbi_regime_summary", "pbi_regime_episodes"

PAGE = Page("risk_outlook", "Risk Outlook & Regime", (
    text("heading", Box(16, 8, 530, 60), "Risk Outlook & Regime",
         "What has today's environment been associated with for this exposure?", 18),
    *selectors(),
    *(card(label.lower(), Box(16 + i * 314, 76, 304, 76), label, f"{M}.{label} Regime", f"{M}.{label} Colour", 14)
      for i, label in enumerate(("Interest rates", "Yield curve", "Inflation", "VIX"))),
    table("regime detail", Box(16, 160, 850, 148), "Current regime (revised data, assumed release dates)", {
        f"{M}.component_label": "Component", f"{M}.state_label": "State", f"{M}.Regime Value": "Value",
        f"{M}.observation_date": "Observed", f"{M}.available_date": "Available", f"{M}.freshness": "Freshness",
        f"{M}.change_label": "Since last review", f"{M}.reason": "Reason if unknown"}),
    table("regime history", Box(876, 160, 388, 148), "Regime history (stored reviews)", {
        "pbi_regime_history.review_date": "Review", "pbi_regime_history.component_label": "Component",
        "pbi_regime_history.state_label": "State"}, ("pbi_regime_history.review_date", "Descending")),
    card("sample", Box(16, 316, 420, 76), "Similar past episodes", f"{S}.Similar Sample", f"{S}.Similar Colour", 14),
    card("median volatility", Box(446, 316, 196, 76), "Median volatility", f"{S}.Similar Median Volatility", size=14),
    card("median drawdown", Box(652, 316, 196, 76), "Median drawdown", f"{S}.Similar Median Drawdown", size=14),
    card("worst drawdown", Box(858, 316, 196, 76), "Worst drawdown", f"{S}.Similar Worst Drawdown", size=14),
    card("elevated", Box(1064, 316, 200, 76), "Elevated-risk frequency", f"{S}.Similar Elevated Frequency", size=14),
    table("episodes", Box(16, 400, 620, 200), "Matched episodes (hypothetical replay of current weights)", {
        f"{E}.start_date": "Start", f"{E}.end_date": "End", f"{E}.observations": "Returns",
        f"{E}.Episode Volatility": "Volatility", f"{E}.Episode Drawdown": "Max drawdown",
        f"{E}.elevated_label": "Risk", f"{E}.period_label": "Period"}, (f"{E}.start_date", "Descending")),
    table("outlook", Box(646, 400, 618, 84), "Forward risk outlook", {
        "pbi_risk_outlook.Outlook": "Outlook", "pbi_risk_outlook.origin_date": "Data up to"}),
    line("volatility history", Box(646, 492, 618, 108), "Historical volatility trend (not a forecast)",
         "pbi_portfolio_risk.date", {"pbi_portfolio_risk.Volatility Trend": "Annualized volatility"}),
    table("coverage", Box(16, 608, 620, 104), "Coverage of the comparison", {
        f"{S}.Regime Coverage": "Coverage", f"{S}.match_level": "Match", f"{S}.left_out": "Left out",
        f"{S}.reason": "Reason if unavailable"}),
    text("notes", Box(646, 608, 400, 104), "Association, not cause",
         "Hypothetical replay: current weights over past dates. Macro values are revised data, not first releases. "
         "Elevated means volatility above the full replay history. Unknown is not normal."),
    page_button("back to review", Box(1056, 608, 208, 48), "Portfolio Review", "portfolio_review"),
    page_button("open risk decomposition", Box(1056, 664, 208, 48), "Risk decomposition", "risk_decomposition"),
))
