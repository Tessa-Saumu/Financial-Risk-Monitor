"""Semantic model spec: one table per pbi_ view.

Facts relate to pbi_reviews by calculation_run_id, and facts about one asset
also relate to pbi_assets by ticker.
"""
from dataclasses import dataclass, field

KEY = "calculation_run_id"
DIMENSION = "pbi_reviews"
ASSETS = "pbi_assets"
TEXT, WHOLE, NUMBER, DATE = "string", "int64", "double", "dateTime"


@dataclass(frozen=True)
class Table:
    name: str
    columns: dict[str, str]  # column -> model data type
    measures: dict[str, str] = field(default_factory=dict)  # measure -> DAX
    formats: dict[str, str] = field(default_factory=dict)  # numeric measure or column -> format string
    query: tuple[str, ...] = ()  # M lines, when the source is not the pbi_ view of the same name
    asset: str = ""  # column related to pbi_assets


def _columns(text: str = "", whole: str = "", number: str = "", date: str = "") -> dict[str, str]:
    groups = {TEXT: f"{KEY} {text}", WHOLE: whole, NUMBER: number, DATE: date}
    return {name: kind for kind, names in groups.items() for name in names.split()}


SELECT_ONE = '"Select one review"'
BLANK = "BLANK()"


def one_review(dax: str, otherwise: str = SELECT_ONE) -> str:
    """Evaluate dax only when exactly one review is selected."""
    return f"IF(HASONEVALUE({DIMENSION}[{KEY}]), {dax}, {otherwise})"


def _or_unavailable(value: str, text: str) -> str:
    return f'VAR v = {value} RETURN IF(ISBLANK(v), "Unavailable", {text})'


def _value_text(table: str, column: str) -> str:
    return _or_unavailable(f"SELECTEDVALUE({table}[{column}])",
                           f'FORMAT(v, IF(SELECTEDVALUE({table}[value_kind]) = "number", "0.00", "0.00%"))')


def _change_text(table: str, column: str) -> str:
    return _or_unavailable(
        f"SELECTEDVALUE({table}[{column}])",
        f'IF(SELECTEDVALUE({table}[value_kind]) = "number", FORMAT(v, "+0.000;-0.000;0.000"), '
        'FORMAT(v * 100, "+0.00;-0.00;0.00") & " pp")')


def _row_text(table: str, dax: str) -> str:
    """Text for one table row. Blank on totals and without a single review, so the row is hidden."""
    return one_review(f"IF(COUNTROWS({table}) = 1, {dax})", BLANK)


def _current(column: str) -> str:
    return f"CALCULATE(SELECTEDVALUE(pbi_portfolio_risk[{column}]), pbi_portfolio_risk[is_current] = 1)"


def _portfolio_change(metric: str) -> str:
    """Not affected by an asset selected in another visual."""
    scope = f'pbi_risk_changes[is_portfolio] = 1, pbi_risk_changes[metric] = "{metric}", REMOVEFILTERS({ASSETS})'
    parts = [f"CALCULATE({_change_text('pbi_risk_changes', f'change_{days}d')}, {scope})" for days in (7, 30)]
    return one_review(f'{parts[0]} & " / " & {parts[1]}')


def _contribution_text(column: str, pattern: str) -> str:
    """A stored value for one holding. NULL means mathematically undefined, not zero."""
    return _row_text("pbi_contributions", f'VAR v = SELECTEDVALUE(pbi_contributions[{column}]) RETURN '
                                          f'IF(ISBLANK(v), "Undefined", FORMAT(v, "{pattern}"))')


def _full_window(column: str) -> str:
    return (f"CALCULATE(SELECTEDVALUE(pbi_diversification[{column}]), "
            "pbi_diversification[is_full_window] = 1)")


def _full_window_text(dax: str) -> str:
    """Unavailable when the review stored no diversification, so it is not confused with an undefined value."""
    return one_review(f'IF(ISBLANK({_full_window("status")}), "Unavailable", {dax})')


def _defined(column: str, pattern: str) -> str:
    return f'IF(ISBLANK({_full_window(column)}), "Undefined", FORMAT({_full_window(column)}, "{pattern}"))'


def _rolling(column: str) -> str:
    return one_review(f"CALCULATE(SELECTEDVALUE(pbi_diversification[{column}]), "
                      "pbi_diversification[is_full_window] = 0)", BLANK)


def _asset_trend(column: str) -> str:
    """One asset's history. Blank unless exactly one asset is selected."""
    return one_review(f"IF(HASONEVALUE({ASSETS}[ticker]), SELECTEDVALUE(pbi_asset_risk[{column}]))", BLANK)


VOLATILITY_LIMIT = ('CALCULATE(SELECTEDVALUE(pbi_policy_checks[policy_limit]), '
                    'pbi_policy_checks[limit_name] = "max_volatility")')

TABLES = [
    Table(ASSETS, {"ticker": TEXT}, {
        "Selected Asset": one_review(f'IF(HASONEVALUE({ASSETS}[ticker]), SELECTEDVALUE({ASSETS}[ticker]), '
                                     '"All holdings")')}),
    Table(DIMENSION, _columns(
        "portfolio_id portfolio_label review_label as_of_label holdings_version policy_version calculation_version "
        "exposure_label policy_status finished_at",
        "is_latest price_age_days horizon_days breach_count unknown_count", "confidence",
        "as_of_date window_start window_end"), {
        "Policy Status": one_review(
            'VAR b = SELECTEDVALUE(pbi_reviews[breach_count]) VAR u = SELECTEDVALUE(pbi_reviews[unknown_count]) '
            'RETURN SWITCH(SELECTEDVALUE(pbi_reviews[policy_status]), '
            '"breach", "BREACH: " & b & " over limit" & IF(u > 0, ", " & u & " unknown"), '
            '"unknown", "UNKNOWN: " & u & " not checked", "within", "Within policy", "Not evaluated")'),
        "Policy Status Colour": 'SWITCH(SELECTEDVALUE(pbi_reviews[policy_status]), '
                                '"breach", "#B3261E", "within", "#1B6E3C", "#8A5A00")',
        "Freshness": one_review(
            'VAR d = SELECTEDVALUE(pbi_reviews[price_age_days]) VAR a = DATEDIFF(SELECTEDVALUE('
            'pbi_reviews[as_of_date]), TODAY(), DAY) RETURN IF(d > 0, "Last common price is " & d & '
            '" day(s) before the review", "Prices up to the review date") & IF(SELECTEDVALUE('
            'pbi_reviews[is_latest]) = 1, ". Latest review", ". A newer review exists") & IF(a > 7, '
            '". STALE: review is " & a & " days old", "")', BLANK),
        "Confidence and Horizon": one_review(
            'FORMAT(SELECTEDVALUE(pbi_reviews[confidence]), "0%") & " confidence, " & '
            'SELECTEDVALUE(pbi_reviews[horizon_days]) & "-day horizon"', BLANK),
    }),
    Table("pbi_portfolio_risk", _columns(
        "basis status", "is_current sample_count",
        "volatility var_95 cvar_95 current_drawdown max_drawdown risk_score", "date"), {
        "Risk Score": one_review(_or_unavailable(_current("risk_score"), 'FORMAT(v, "0.00") & " of 1"')),
        "Volatility versus Limit": one_review(
            f'VAR v = {_current("volatility")} VAR l = {VOLATILITY_LIMIT} RETURN '
            'IF(ISBLANK(v), "Unavailable", FORMAT(v, "0.0%")) & IF(ISBLANK(l), " (no limit set)", '
            '" / limit " & FORMAT(l, "0.0%"))'),
        "Data Status": one_review(
            f'IF({_current("status")} = "ok", "Sufficient history", "Insufficient history: " & '
            f'{_current("sample_count")} & " returns")', BLANK),
        "Volatility Trend": one_review("SELECTEDVALUE(pbi_portfolio_risk[volatility])", BLANK),
        "Volatility Limit": one_review(f"IF(NOT ISEMPTY(pbi_portfolio_risk), {VOLATILITY_LIMIT})", BLANK),
        "Risk Score Trend": one_review("SELECTEDVALUE(pbi_portfolio_risk[risk_score])", BLANK),
        "Drawdown Trend": one_review("SELECTEDVALUE(pbi_portfolio_risk[current_drawdown])", BLANK),
    }, {"Drawdown Trend": "0.0%", "Volatility Trend": "0.0%", "Volatility Limit": "0.0%", "Risk Score Trend": "0.00"}),
    Table("pbi_asset_risk", _columns(
        "ticker status", "is_current sample_count",
        "volatility var_95 cvar_95 current_drawdown max_drawdown risk_score", "date"), {
        "Asset Volatility": _asset_trend("volatility"), "Asset Drawdown": _asset_trend("current_drawdown"),
    }, {"Asset Volatility": "0.0%", "Asset Drawdown": "0.0%"}, asset="ticker"),
    Table("pbi_holdings", _columns("ticker", number="weight"), {
        "Holding Weight": one_review("SELECTEDVALUE(pbi_holdings[weight])", BLANK)}, {"Holding Weight": "0.0%"}, asset="ticker"),
    Table("pbi_policy_checks", _columns(
        "limit_name metric metric_label value_kind bound status severity rule_version",
        number="current_value policy_limit distance_to_limit"), {
        "Check Value": _row_text("pbi_policy_checks", _value_text("pbi_policy_checks", "current_value")),
        "Check Limit": _row_text("pbi_policy_checks", 'SELECTEDVALUE(pbi_policy_checks[bound]) & " " & '
                                 f'({_value_text("pbi_policy_checks", "policy_limit")})'),
        "Check Headroom": _row_text("pbi_policy_checks", _change_text("pbi_policy_checks", "distance_to_limit")),
        "Check Status": _row_text("pbi_policy_checks", "UPPER(SELECTEDVALUE(pbi_policy_checks[status]))"),
    }),
    Table("pbi_risk_changes", _columns(
        "subject metric metric_label value_kind unit", "is_portfolio", "current_value change_7d change_30d",
        "comparison_date_7d comparison_date_30d"), {
        "Risk Score Change 7d / 30d": _portfolio_change("risk_score"),
        "Volatility Change 7d / 30d": _portfolio_change("volatility"),
        "Change Current Value": _row_text("pbi_risk_changes", _value_text("pbi_risk_changes", "current_value")),
        "Change 7 Days": _row_text("pbi_risk_changes", _change_text("pbi_risk_changes", "change_7d")),
        "Change 30 Days": _row_text("pbi_risk_changes", _change_text("pbi_risk_changes", "change_30d")),
    }, asset="subject"),
    Table("pbi_events", _columns(
        "event_id event_type event_label subject_label metric metric_label value_kind severity breach_status "
        "onset_label rule_version", "needs_attention onset_known",
        "current_value policy_limit distance_to_limit change_7d change_30d lookback_change",
        "event_date first_breached_date status_since"), {
        "Event Value": _row_text("pbi_events", _value_text("pbi_events", "current_value")),
        "Event Change 30 Days": _row_text("pbi_events", _change_text("pbi_events", "change_30d")),
        "Event Lookback Change": _row_text("pbi_events", _change_text("pbi_events", "lookback_change")),
    }, asset="subject_label"),
    Table("pbi_contributions", _columns(
        "ticker status role_label", "driver_rank is_top_driver", "weight marginal component percentage"), {
        "Capital Weight": one_review("SELECTEDVALUE(pbi_contributions[weight])", BLANK),
        "Share of Risk": one_review("SELECTEDVALUE(pbi_contributions[percentage])", BLANK),
        "Contribution Weight": _contribution_text("weight", "0.0%"),
        "Contribution Marginal": _contribution_text("marginal", "0.0000"),
        "Contribution Component": _contribution_text("component", "0.00%"),
        "Contribution Percentage": _contribution_text("percentage", "0.0%"),
    }, {"Capital Weight": "0.0%", "Share of Risk": "0.0%"}, asset="ticker"),
    Table("pbi_diversification", _columns(
        "status method_version", "window is_full_window reconciles",
        "portfolio_volatility sum_of_parts_volatility diversification_benefit effective_bets weighted_correlation "
        "component_total percentage_total", "date"), {
        "Volatility versus Parts": _full_window_text(
            f'{_defined("portfolio_volatility", "0.0%")} & " / " & {_defined("sum_of_parts_volatility", "0.0%")}'),
        "Diversification Benefit": _full_window_text(_defined("diversification_benefit", "0.0%")),
        "Effective Bets": _full_window_text(_defined("effective_bets", "0.00")),
        "Weighted Correlation": _full_window_text(_defined("weighted_correlation", "0.00")),
        "Reconciliation": _full_window_text(
            f'IF({_full_window("reconciles")} = 1, "Reconciled", "NOT RECONCILED") & ": components " & '
            f'{_defined("component_total", "0.00%")} & ", volatility " & '
            f'{_defined("portfolio_volatility", "0.00%")} & ", shares " & {_defined("percentage_total", "0.0%")}'),
        "Rolling Correlation": _rolling("weighted_correlation"),
        "Rolling Benefit": _rolling("diversification_benefit"),
    }, {"Rolling Correlation": "0.00", "Rolling Benefit": "0.00"}),
    Table("pbi_correlations", _columns(
        "ticker_a ticker_b status", "window is_full_window sample_count", "correlation", "date"), {
        "Pair Correlation": _row_text(
            "pbi_correlations", 'VAR v = SELECTEDVALUE(pbi_correlations[correlation]) RETURN '
            'IF(ISBLANK(v), "Undefined", FORMAT(v, "0.00"))'),
    }),
]
