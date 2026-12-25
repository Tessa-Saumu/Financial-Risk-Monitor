"""Semantic model spec: one table per pbi_ view, related to pbi_reviews by calculation_run_id."""
from dataclasses import dataclass, field

KEY = "calculation_run_id"
DIMENSION = "pbi_reviews"
TEXT, WHOLE, NUMBER, DATE = "string", "int64", "double", "dateTime"


@dataclass(frozen=True)
class Table:
    name: str
    columns: dict[str, str]  # column -> model data type
    measures: dict[str, str] = field(default_factory=dict)  # measure -> DAX
    formats: dict[str, str] = field(default_factory=dict)  # numeric measure or column -> format string
    query: tuple[str, ...] = ()  # M lines, when the source is not the pbi_ view of the same name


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
    scope = f'pbi_risk_changes[is_portfolio] = 1, pbi_risk_changes[metric] = "{metric}"'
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


def _chosen(table: str, dax: str) -> str:
    """Evaluate dax on the rows of the scenario selected in pbi_scenarios. No row matches without one selection."""
    return one_review(f"VAR s = SELECTEDVALUE(pbi_scenarios[scenario_id]) RETURN "
                      f"IF(NOT ISBLANK(s), CALCULATE({dax}, {table}[scenario_id] = s))", BLANK)


def _chosen_text(table: str, column: str, pattern: str = "0.0%") -> str:
    ref = f"SELECTEDVALUE({table}[{column}])"
    return _chosen(table, f'IF(NOT ISEMPTY({table}), IF(ISBLANK({ref}), "Unavailable", FORMAT({ref}, "{pattern}")))')


def _scenario(dax: str) -> str:
    return one_review(f'IF(HASONEVALUE(pbi_scenarios[scenario_id]), {dax}, "Select one scenario")')


def _compare(column: str, pattern: str) -> str:
    """Current / scenario (change). The view leaves the change NULL when the two are not comparable."""
    def value(name: str) -> str:
        return f'IF(ISBLANK({name}), "Unavailable", FORMAT({name}, "{pattern}"))'
    signed = f"+{pattern};-{pattern};{pattern}"
    return _scenario(
        f"VAR b = SELECTEDVALUE(pbi_scenarios[baseline_{column}]) VAR v = SELECTEDVALUE(pbi_scenarios[{column}]) "
        f"VAR d = SELECTEDVALUE(pbi_scenarios[{column}_delta]) VAR t = SELECTEDVALUE(pbi_scenarios[type_label]) RETURN "
        f'SWITCH(TRUE(), t = "Current baseline", {value("v")}, '
        f't = "Historical replay", {value("v")} & " (replay only, not comparable)", '
        f'{value("b")} & " / " & {value("v")} & IF(ISBLANK(d), "", " (" & FORMAT(d, "{signed}") & ")"))')


def _probability(column: str) -> str:
    return _scenario(f"VAR v = SELECTEDVALUE(pbi_scenarios[{column}]) VAR l = SELECTEDVALUE("
                     'pbi_scenarios[loss_threshold]) RETURN IF(ISBLANK(v), "Not simulated", FORMAT(v, "0.0%") & '
                     '" (threshold " & FORMAT(l, "0.0%") & ")")')


_COMPARED = {"Volatility": ("volatility", "0.0%"), "VaR": ("var_95", "0.0%"), "CVaR": ("cvar_95", "0.0%"),
             "Drawdown": ("max_drawdown", "0.0%"), "Score": ("risk_score", "0.00"),
             "Effective Bets": ("effective_bets", "0.00")}


def _regime(component: str, dax: str) -> str:
    return f'CALCULATE({dax}, pbi_macro_context[component] = "{component}")'


def _regime_measures(label: str, component: str) -> dict[str, str]:
    """A state card and its colour. Grey is a known state, amber is unknown or not stored."""
    state = _regime(component, "SELECTEDVALUE(pbi_macro_context[state])")
    shown = _regime(component, "SELECTEDVALUE(pbi_macro_context[state_label])")
    return {f"{label} Regime": one_review(_or_unavailable(shown, "v")),
            f"{label} Colour": one_review(f'IF(ISBLANK({state}) || {state} = "unknown", "#8A5A00", "#252423")',
                                          '"#252423"')}


def _similar(column: str) -> str:
    """Never zero when the sample was too small."""
    return one_review(_or_unavailable(f"SELECTEDVALUE(pbi_regime_summary[{column}])", 'FORMAT(v, "0.0%")'))


VOLATILITY_LIMIT = ('CALCULATE(SELECTEDVALUE(pbi_policy_checks[policy_limit]), '
                    'pbi_policy_checks[limit_name] = "max_volatility")')

TABLES = [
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
        "volatility var_95 cvar_95 current_drawdown max_drawdown risk_score", "date")),
    Table("pbi_holdings", _columns("ticker", number="weight"), {
        "Holding Weight": one_review("SELECTEDVALUE(pbi_holdings[weight])", BLANK)}, {"Holding Weight": "0.0%"}),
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
    }),
    Table("pbi_events", _columns(
        "event_id event_type event_label subject_label metric metric_label value_kind severity breach_status "
        "onset_label rule_version", "needs_attention onset_known",
        "current_value policy_limit distance_to_limit change_7d change_30d lookback_change",
        "event_date first_breached_date status_since"), {
        "Event Value": _row_text("pbi_events", _value_text("pbi_events", "current_value")),
        "Event Change 30 Days": _row_text("pbi_events", _change_text("pbi_events", "change_30d")),
        "Event Lookback Change": _row_text("pbi_events", _change_text("pbi_events", "lookback_change")),
    }),
    Table("pbi_contributions", _columns(
        "ticker status role_label", "driver_rank is_top_driver", "weight marginal component percentage"), {
        "Capital Weight": one_review("SELECTEDVALUE(pbi_contributions[weight])", BLANK),
        "Share of Risk": one_review("SELECTEDVALUE(pbi_contributions[percentage])", BLANK),
        "Contribution Weight": _contribution_text("weight", "0.0%"),
        "Contribution Marginal": _contribution_text("marginal", "0.0000"),
        "Contribution Component": _contribution_text("component", "0.00%"),
        "Contribution Percentage": _contribution_text("percentage", "0.0%"),
    }, {"Capital Weight": "0.0%", "Share of Risk": "0.0%"}),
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
            f'"Components " & {_defined("component_total", "0.00%")} & " versus volatility " & '
            f'{_defined("portfolio_volatility", "0.00%")} & ". Shares " & {_defined("percentage_total", "0.00%")} & '
            f'IF({_full_window("reconciles")} = 1, ". Reconciled", ". NOT RECONCILED")'),
        "Rolling Correlation": _rolling("weighted_correlation"),
        "Rolling Benefit": _rolling("diversification_benefit"),
    }, {"Rolling Correlation": "0.00", "Rolling Benefit": "0.00"}),
    Table("pbi_correlations", _columns(
        "ticker_a ticker_b status", "window is_full_window sample_count", "correlation", "date"), {
        "Pair Correlation": _row_text(
            "pbi_correlations", 'VAR v = SELECTEDVALUE(pbi_correlations[correlation]) RETURN '
            'IF(ISBLANK(v), "Undefined", FORMAT(v, "0.00"))'),
    }),
    Table("pbi_scenarios", _columns(
        "scenario_id scenario_label type_label status reason parameters window_start window_end outcome_label "
        "funding_rule change_mode evaluated_at metrics_reason", "horizon_days replay_returns",
        " ".join(f"{c} baseline_{c} {c}_delta" for c, _ in _COMPARED.values()) +
        " one_off_return turnover terminal_loss_probability path_drawdown_probability loss_threshold replay_return "
        "replay_drawdown matched_return matched_drawdown"), {
        "Scenario Outcome": _scenario("SELECTEDVALUE(pbi_scenarios[outcome_label])"),
        **{f"Compare {name}": _compare(*spec) for name, spec in _COMPARED.items()},
        "Terminal Loss": _probability("terminal_loss_probability"),
        "Path Drawdown": _probability("path_drawdown_probability"),
        "Allocation Turnover": _row_text("pbi_scenarios", 'VAR v = SELECTEDVALUE(pbi_scenarios[turnover]) RETURN '
                              'IF(ISBLANK(v), "Not an allocation", FORMAT(v, "0.0%"))'),
        "Replay or One-off": _scenario(
            "VAR r = SELECTEDVALUE(pbi_scenarios[replay_return]) VAR m = SELECTEDVALUE(pbi_scenarios[matched_return]) "
            "VAR o = SELECTEDVALUE(pbi_scenarios[one_off_return]) RETURN SWITCH(TRUE(), NOT ISBLANK(r), "
            '"Return " & FORMAT(r, "0.0%") & ", drawdown " & FORMAT(SELECTEDVALUE(pbi_scenarios[replay_drawdown]), '
            '"0.0%") & " over " & SELECTEDVALUE(pbi_scenarios[replay_returns]) & " returns. Recent: " & '
            'IF(ISBLANK(m), "unavailable", FORMAT(m, "0.0%") & ", drawdown " & '
            'FORMAT(SELECTEDVALUE(pbi_scenarios[matched_drawdown]), "0.0%")), '
            'NOT ISBLANK(o), "One-off return " & FORMAT(o, "0.0%"), "Not applicable")'),
    }),
    Table("pbi_scenario_checks", _columns(
        "scenario_id limit_name metric_label value_kind before_status after_status",
        number="before_value after_value policy_limit distance_to_limit"), {
        name: _chosen("pbi_scenario_checks", f"IF(NOT ISEMPTY(pbi_scenario_checks), {dax})") for name, dax in {
            "Limit Before": _value_text("pbi_scenario_checks", "before_value"),
            "Limit After": _value_text("pbi_scenario_checks", "after_value"),
            "Limit Value": _value_text("pbi_scenario_checks", "policy_limit"),
            "Limit Headroom": _change_text("pbi_scenario_checks", "distance_to_limit"),
            "Limit Status": 'UPPER(SELECTEDVALUE(pbi_scenario_checks[before_status])) & " to " & '
                            "UPPER(SELECTEDVALUE(pbi_scenario_checks[after_status]))"}.items()}),
    Table("pbi_scenario_weights", _columns(
        "scenario_id ticker", number="current_weight proposed_weight effective_weight"), {
        "Weight Current": _chosen_text("pbi_scenario_weights", "current_weight"),
        "Weight Submitted": _chosen_text("pbi_scenario_weights", "proposed_weight"),
        "Weight Effective": _chosen_text("pbi_scenario_weights", "effective_weight")}),
    Table("pbi_scenario_contributions", _columns(
        "scenario_id ticker status", number="current_share scenario_share"), {
        "Driver Current": _chosen_text("pbi_scenario_contributions", "current_share"),
        "Driver Scenario": _chosen_text("pbi_scenario_contributions", "scenario_share")}),
    Table("pbi_scenario_bands", _columns("scenario_id", "percentile step", "value", "date"), {
        f"Band {p}": _chosen("pbi_scenario_bands", "CALCULATE(SELECTEDVALUE(pbi_scenario_bands[value]), "
                             f"pbi_scenario_bands[percentile] = {p})") for p in (5, 25, 50, 75, 95)},
        {f"Band {p}": "0.00" for p in (5, 25, 50, 75, 95)}),
    Table("pbi_replay_path", _columns("scenario_id", "step", "value drawdown", "date"), {
        "Replay Value": _chosen("pbi_replay_path", "SELECTEDVALUE(pbi_replay_path[value])")}, {"Replay Value": "0.00"}),
    Table("pbi_allocation_searches", _columns(
        "search_id status outcome_label reason scenario_id searched_at", "evaluations", "turnover")),
    Table("pbi_macro_context", _columns(
        "component component_label state state_label unit freshness reason basis_label classifier_version "
        "previous_state change_label", "is_changed", "value", "observation_date available_date previous_as_of"), {
        **_regime_measures("Interest rates", "rate_direction"), **_regime_measures("Yield curve", "yield_curve"),
        **_regime_measures("Inflation", "inflation_trend"), **_regime_measures("VIX", "volatility_regime"),
        "Regime Value": _row_text("pbi_macro_context", _or_unavailable(
            "SELECTEDVALUE(pbi_macro_context[value])",
            'FORMAT(v, "0.00") & IF(SELECTEDVALUE(pbi_macro_context[unit]) = "percentage points", " pp")')),
        "Macro Summary": one_review(
            'IF(ISEMPTY(pbi_macro_context), "Unavailable", CONCATENATEX(pbi_macro_context, '
            'pbi_macro_context[component_label] & ": " & pbi_macro_context[state_label], ", ", '
            'pbi_macro_context[component_label]))'),
        "Macro Changes": one_review(
            'VAR d = SELECTEDVALUE(pbi_macro_context[previous_as_of]) RETURN IF(ISEMPTY(pbi_macro_context), '
            '"Unavailable", IF(ISBLANK(d), "No earlier review", IF(COUNTROWS(FILTER(pbi_macro_context, '
            'pbi_macro_context[change_label] = "Unchanged")) = COUNTROWS(pbi_macro_context), "No change", '
            'CONCATENATEX(FILTER(pbi_macro_context, pbi_macro_context[change_label] <> "Unchanged"), '
            'pbi_macro_context[component_label] & ": " & IF(pbi_macro_context[is_changed] = 1, '
            'pbi_macro_context[previous_state] & " to " & pbi_macro_context[state], '
            'pbi_macro_context[change_label]), ", ", pbi_macro_context[component_label])) & '
            '" (since " & FORMAT(d, "yyyy-mm-dd") & ")"))'),
    }),
    Table("pbi_regime_history", _columns("component component_label state_label", number="value", date="review_date")),
    Table("pbi_regime_summary", _columns(
        "status reason match_level left_out exposure_basis basis_label rule_version",
        "history_observations comparable_observations episode_count episode_observations",
        "median_volatility median_drawdown worst_drawdown elevated_threshold elevated_frequency",
        "history_start history_end"), {
        "Similar Sample": one_review(
            'IF(ISEMPTY(pbi_regime_summary), "Unavailable", SELECTEDVALUE(pbi_regime_summary[episode_count]) & '
            '" episodes, " & SELECTEDVALUE(pbi_regime_summary[episode_observations]) & " returns" & '
            'IF(SELECTEDVALUE(pbi_regime_summary[status]) <> "ok", " (TOO FEW)"))'),
        "Similar Colour": one_review(
            'IF(SELECTEDVALUE(pbi_regime_summary[status]) = "ok", "#252423", "#8A5A00")', '"#252423"'),
        "Similar Median Volatility": _similar("median_volatility"),
        "Similar Median Drawdown": _similar("median_drawdown"),
        "Similar Worst Drawdown": _similar("worst_drawdown"),
        "Similar Elevated Frequency": _similar("elevated_frequency"),
        "Regime Coverage": _row_text("pbi_regime_summary", (
            'SELECTEDVALUE(pbi_regime_summary[comparable_observations]) & " of " & '
            'SELECTEDVALUE(pbi_regime_summary[history_observations]) & " returns comparable, " & '
            'FORMAT(SELECTEDVALUE(pbi_regime_summary[history_start]), "yyyy-mm-dd") & " to " & '
            'FORMAT(SELECTEDVALUE(pbi_regime_summary[history_end]), "yyyy-mm-dd")')),
    }),
    Table("pbi_regime_episodes", _columns(
        "elevated_label period_label", "episode observations matched_observations", "volatility max_drawdown",
        "start_date end_date"), {
        "Episode Volatility": _row_text("pbi_regime_episodes",
                                        'FORMAT(SELECTEDVALUE(pbi_regime_episodes[volatility]), "0.0%")'),
        "Episode Drawdown": _row_text("pbi_regime_episodes",
                                      'FORMAT(SELECTEDVALUE(pbi_regime_episodes[max_drawdown]), "0.0%")'),
    }),
    Table("pbi_risk_outlook", _columns(
        "status reason method outlook_version", "horizon_intervals", "point lower upper",
        "origin_date target_start target_end"), {
        "Outlook": one_review(
            'IF(SELECTEDVALUE(pbi_risk_outlook[status]) = "ok", "Volatility " & '
            'FORMAT(SELECTEDVALUE(pbi_risk_outlook[point]), "0.0%") & " (" & '
            'FORMAT(SELECTEDVALUE(pbi_risk_outlook[lower]), "0.0%") & " to " & '
            'FORMAT(SELECTEDVALUE(pbi_risk_outlook[upper]), "0.0%") & "), next " & '
            'SELECTEDVALUE(pbi_risk_outlook[horizon_intervals]) & " intervals", '
            'COALESCE(SELECTEDVALUE(pbi_risk_outlook[reason]), "validated forward risk outlook unavailable"))'),
    }),
]
