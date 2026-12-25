import json

import numpy as np
import pandas as pd
import pytest

from database.connection import connect
from models.portfolio.macro import Regime
from models.portfolio.regimes import RULE_VERSION, RegimeRules, similar_regimes
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio

NAMES = ("rate_direction", "yield_curve", "inflation_trend", "volatility_regime")
RULES = RegimeRules(max_gap=1, min_length=3, min_episodes=2, min_observations=6)
A, B, C = ("s", "n", "s", "n"), ("s", "n", "s", "e"), ("t", "i", "s", "e")


def regimes(states):
    return tuple(Regime(name, "daily", state) for name, state in zip(NAMES, states))


def series(values):
    return pd.Series(values, index=pd.bdate_range("2024-01-01", periods=len(values)), dtype=float)


def summarize(values, labels, current=A, rules=RULES):
    return similar_regimes(series(values), regimes(current), [regimes(s) for s in labels], 252, rules)


VALUES = [0.01, -0.10, 0.02, 0.5, 0.5, 0.02, -0.20, 0.10, 0.0, 0.0, 0.0]
LABELS = [A, A, A, C, C, A, A, A, C, C, C]


def test_exact_summary_is_reproducible_from_the_listed_episodes():
    result = summarize(VALUES, LABELS)
    first, second = result.episodes
    assert (result.status, result.match_level, result.episode_count) == ("ok", "exact", 2)
    assert (first.start_date, first.end_date, second.start_date) == ("2024-01-01", "2024-01-03", "2024-01-08")
    # Each drawdown starts from its own 1.0, so the +50% days between episodes do not matter.
    assert [first.max_drawdown, second.max_drawdown] == pytest.approx([-0.10, -0.20])
    vols = [np.std(VALUES[a:b], ddof=1) * np.sqrt(252) for a, b in ((0, 3), (5, 8))]
    assert result.median_volatility == pytest.approx(np.mean(vols))
    assert (result.median_drawdown, result.worst_drawdown) == pytest.approx((-0.15, -0.20))
    assert result.elevated_threshold == pytest.approx(np.std(VALUES, ddof=1) * np.sqrt(252))
    assert result.elevated_frequency == 0.0


def test_first_day_loss_counts_as_drawdown():
    assert summarize([-0.1, 0, 0, 0, 0, -0.3, 0, 0, 0, 0, 0], LABELS).worst_drawdown == pytest.approx(-0.3)


def test_elevated_frequency_uses_past_episodes_as_denominator():
    values = [0.3, -0.3, 0.3, 0, 0, 0.001, 0, 0.001, 0, 0, 0]
    assert summarize(values, LABELS).elevated_frequency == 0.5


def test_relaxed_match_only_when_exact_is_sparse():
    labels = [B, B, B, C, C, A, A, A, C, C, C]
    result = summarize(VALUES, labels)
    assert (result.status, result.match_level, result.episode_count) == ("ok", "relaxed", 2)


def test_gap_tolerance_and_minimum_length():
    labels = [A, A, C, A, C, C, A, A, C, C, C]
    result = summarize(VALUES, labels)
    assert [(e.observations, e.matched_observations) for e in result.episodes] == [(4, 3)]
    assert result.status == "insufficient_history"


def test_sparse_history_has_no_statistics():
    result = summarize(VALUES, LABELS, rules=RegimeRules(max_gap=1, min_length=3, min_episodes=3, min_observations=6))
    assert result.status == "insufficient_history" and "2 past episodes" in result.reason
    assert (result.median_volatility, result.median_drawdown, result.worst_drawdown,
            result.elevated_frequency) == (None,) * 4
    few = summarize(VALUES, LABELS, rules=RegimeRules(max_gap=1, min_length=3, min_episodes=2, min_observations=7))
    assert few.status == "insufficient_history"


def test_current_episode_is_listed_but_not_summarized():
    result = summarize(VALUES[:8], LABELS[:8])
    assert [e.is_current for e in result.episodes] == [False, True]
    assert result.episode_count == 1 and result.status == "insufficient_history"


def test_unknown_current_component_is_left_out_and_disclosed():
    result = summarize(VALUES, LABELS, current=("s", "unknown", "s", "n"))
    assert result.left_out == ("yield_curve",) and "yield_curve" not in result.components
    assert result.status == "ok"
    few = summarize(VALUES, LABELS, current=("s", "unknown", "unknown", "n"))
    assert (few.status, few.episodes, few.median_volatility) == ("insufficient_coverage", (), None)


def test_unknown_past_component_never_agrees():
    gap = ("s", "unknown", "s", "n")
    result = summarize(VALUES, [gap if s == A else s for s in LABELS])
    assert result.match_level == "relaxed"
    assert (result.comparable_observations, result.history_observations) == (5, 11)


def test_misaligned_history_is_rejected():
    with pytest.raises(ValueError):
        summarize(VALUES, LABELS[:-1])


# Through a review

SETTINGS = ReviewSettings(history_days=40, asset_history_days=40, n_paths=200, horizon_days=10,
                          regimes=RegimeRules(min_episodes=2, min_observations=40))


def macro_rows():
    """Stable monthly series, with the VIX alternating between two levels every two months."""
    months = [d.strftime("%Y-%m-%d") for d in pd.date_range("2021-01-01", "2024-12-01", freq="MS")]
    days = pd.bdate_range("2022-12-01", "2025-03-31")
    rows = [(s, m, 5.0 if s == "FEDFUNDS" else 100.0) for s in ("FEDFUNDS", "CPIAUCSL") for m in months]
    return rows + [("VIXCLS", d.strftime("%Y-%m-%d"), 30.0 if (d.month - 1) // 2 % 2 else 15.0) for d in days]


@pytest.fixture
def conn(tmp_path):
    portfolios = [make_portfolio("p1"), make_portfolio("p2", {"BTC-USD": 1.0})]
    with connect(build_database(str(tmp_path / "r.db"), portfolios)) as connection:
        connection.executemany("INSERT INTO raw_macro (indicator_name, date, indicator_value) VALUES (?, ?, ?)",
                               macro_rows())
        connection.commit()
        yield connection


def stored(conn, pid="p1", as_of="2024-12-31", settings=SETTINGS):
    run = run_review(conn, pid, as_of, settings=settings)
    summary = fetch(conn, "SELECT * FROM regime_summaries WHERE calculation_run_id = ?", run.run_id)[0]
    return run, summary, fetch(conn, "SELECT * FROM regime_episodes WHERE calculation_run_id = ? ORDER BY episode",
                               run.run_id)


def test_review_stores_a_labelled_reproducible_summary(conn):
    _, row, episodes = stored(conn)
    past = [e for e in episodes if not e["is_current"]]
    assert (row["status"], row["basis"], row["availability_basis"], row["rule_version"]) == (
        "ok", "hypothetical_fixed_allocation_replay", "assumed_lag_revised_data", RULE_VERSION)
    assert json.loads(row["left_out"]) == ["yield_curve"]
    assert row["median_volatility"] == pytest.approx(np.median([e["volatility"] for e in past]))
    assert row["worst_drawdown"] == min(e["max_drawdown"] for e in past)
    assert row["episode_count"] == len(past) >= 2


def test_other_holdings_give_another_replay(conn):
    assert stored(conn)[1]["median_volatility"] < stored(conn, "p2")[1]["median_volatility"]


def test_dates_after_the_review_are_excluded(conn):
    _, row, episodes = stored(conn, as_of="2024-06-28")
    assert max(e["end_date"] for e in episodes) <= row["history_end"] <= "2024-06-28"
    conn.execute("DELETE FROM raw_prices WHERE date > '2024-06-28'")
    conn.execute("DELETE FROM raw_macro WHERE date > '2024-06-28'")
    conn.execute("DELETE FROM calculation_runs")
    conn.commit()
    assert stored(conn, as_of="2024-06-28")[2] == episodes


def test_rules_are_part_of_the_run_id(conn):
    other = ReviewSettings(**{**SETTINGS.__dict__, "regimes": RegimeRules(min_episodes=3, min_observations=40)})
    run, *_ = stored(conn)
    assert run.run_id != stored(conn, settings=other)[0].run_id
    parameters = json.loads(fetch(conn, "SELECT parameters FROM calculation_runs")[0]["parameters"])
    assert parameters["regime_rules"] == RULE_VERSION and parameters["regimes"]["max_gap"] == 3


def test_review_without_macro_data_reports_insufficient_coverage(conn):
    conn.execute("DELETE FROM raw_macro")
    conn.commit()
    run, row, episodes = stored(conn)
    assert (run.status, row["status"], episodes) == ("complete", "insufficient_coverage", [])
