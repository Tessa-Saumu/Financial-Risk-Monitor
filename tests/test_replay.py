"""Replay arithmetic on frozen synthetic prices. This is not evidence of real crisis performance."""
import numpy as np
import pandas as pd
import pytest

import pipeline.scenarios as registry
from config import ASSET_CLASS
from database.connection import connect
from models.portfolio.panel import PanelRules, build_panel
from models.portfolio.replay import COVID_CRASH, RATE_SHOCK_2022, ReplayWindow, evaluate_replay, replay_inputs
from models.portfolio.scenarios import EvaluationSettings, ScenarioUnavailable
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, long_prices, make_portfolio, synthetic_prices

FAST = ReviewSettings(history_days=20, asset_history_days=20, n_paths=50, horizon_days=5)
WINDOW = ReplayWindow("2024-01-02", "2024-01-05", 4, "test")
RULES = PanelRules(window=6, min_observations=2)
SETTINGS = EvaluationSettings("2024-01-09", 42, 252, 126, {"max_drawdown": 0.10, "max_volatility": 0.14})
PRICES = pd.DataFrame({"SPY": [50, 100, 90, 99, 99, 10, 10], "TLT": [50, 100, 110, 99, 99, 99, 99]}, dtype=float,
                      index=pd.bdate_range("2024-01-01", periods=7))


def replay(weights, prices=PRICES, settings=SETTINGS, window=WINDOW):
    panel = build_panel(long_prices(prices), list(weights), ASSET_CLASS, "2024-01-09", RULES)
    definition = registry.replay("test", window).define(FAST)
    return evaluate_replay(definition, replay_inputs(panel, weights, window), settings)


def test_known_loss_drawdown_and_boundaries():
    # SPY returns: -10%, +10%, 0. Jumps into the start price and after the end price are excluded.
    result = replay({"SPY": 1.0})
    assert [p["value"] for p in result.path] == pytest.approx([1, 0.9, 0.99, 0.99])
    assert [p["date"] for p in result.path] == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    assert result.summary["cumulative_return"] == pytest.approx(-0.01)
    assert result.summary["max_drawdown"] == pytest.approx(-0.10)
    assert result.summary["first_return_date"] == result.window_start == "2024-01-03"
    assert result.assets[0]["return_contribution"] == pytest.approx(-0.01)


def test_changed_weights_change_the_joint_path():
    # Half each: -10% and +10% cancel, then +10% and -10% cancel.
    even = replay({"SPY": 0.5, "TLT": 0.5})
    assert [p["value"] for p in even.path] == pytest.approx([1, 1, 1, 1])
    tilted = replay({"SPY": 0.75, "TLT": 0.25})  # -5%, then +5%
    assert tilted.summary["cumulative_return"] == pytest.approx(0.95 * 1.05 - 1)
    assert sum(a["return_contribution"] for a in tilted.assets) == pytest.approx(
        tilted.summary["cumulative_return"])


def test_short_window_keeps_path_metrics_and_explains_the_rest():
    result = replay({"SPY": 1.0})
    m = result.metrics
    assert (m.volatility, m.var_95, m.cvar_95, m.risk_score, result.diversification) == (None,) * 5
    assert "only 3 returns; 126 are required" in result.summary["metrics_reason"]
    assert {c.metric: c.status for c in result.checks} == {"drawdown_loss": "within", "volatility": "unknown"}


def test_enough_returns_give_every_metric():
    result = replay({"SPY": 0.75, "TLT": 0.25}, settings=EvaluationSettings("2024-01-09", 42, 252, 3, SETTINGS.limits))
    assert result.metrics.status == "ok" and result.metrics.risk_score is not None
    assert result.summary["metrics_reason"] is None and len(result.contributions) == 2


def test_matched_window_has_the_same_length_and_may_be_missing():
    result = replay({"SPY": 1.0})
    assert result.summary["matched_first_return"] == "2024-01-05"
    assert result.summary["matched_cumulative_return"] == pytest.approx(10 / 99 - 1)


@pytest.mark.parametrize("day", ["2024-01-02", "2024-01-04", "2024-01-05"])
def test_missing_price_names_the_ticker_and_date(day):
    prices = PRICES.copy()
    prices.loc[day, "TLT"] = np.nan
    with pytest.raises(ScenarioUnavailable, match=rf"TLT \({day}\)"):
        panel = build_panel(long_prices(prices), ["SPY", "TLT"], ASSET_CLASS, "2024-01-09",
                            PanelRules(window=6, min_observations=2, min_coverage=0.5))
        replay_inputs(panel, {"SPY": 0.5, "TLT": 0.5}, WINDOW)


def test_date_missing_for_every_asset_is_refused():
    with pytest.raises(ScenarioUnavailable, match="3 market dates .* 4 are expected"):
        replay({"SPY": 1.0}, PRICES.drop(pd.Timestamp("2024-01-04")))


def test_review_stores_both_replays(tmp_path):
    prices = synthetic_prices(start="2019-06-03", end="2022-12-30")
    closed = ["2022-01-17", "2022-02-21", "2022-04-15", "2022-05-30", "2022-06-20", "2022-07-04", "2022-09-05"]
    prices.loc[closed, [t for t in prices if ASSET_CLASS[t] != "crypto"]] = np.nan
    path = build_database(str(tmp_path / "r.db"),
                          [make_portfolio("p1", as_of="2022-01-03", effective="2022-01-03",
                                          limits={"max_volatility": 0.14, "max_drawdown": 0.2}),
                           make_portfolio("coin", {"BTC-USD": 1.0}, as_of="2022-01-03", effective="2022-01-03")], prices)
    with connect(path) as conn:
        for pid, counts in (("p1", (23, 195)), ("coin", (33, 282))):
            run = run_review(conn, pid, "2022-12-30", settings=FAST)
            assert run.status == "complete"
            rows = {r["scenario_name"]: r for r in fetch(
                conn, "SELECT * FROM scenarios JOIN scenario_replays USING (calculation_run_id, scenario_id) "
                      "WHERE calculation_run_id = ?", run.run_id)}
            covid, rates = rows["COVID-19 crash replay"], rows["2022 rate-shock replay"]
            assert (covid["return_count"], rates["return_count"]) == counts
            assert (covid["horizon_days"], rates["horizon_days"]) == counts
            assert (covid["price_start"], covid["price_end"]) == (COVID_CRASH.start, COVID_CRASH.end)
            assert (rates["price_start"], rates["price_end"]) == (RATE_SHOCK_2022.start, RATE_SHOCK_2022.end)
            assert covid["status"] == "ok" and covid["risk_score"] is None and covid["metrics_reason"]
            assert rates["risk_score"] is not None and rates["portfolio_volatility"] > 0
            for row in rows.values():
                parts = fetch(conn, "SELECT return_contribution AS c FROM scenario_replay_assets "
                                    "WHERE calculation_run_id = ? AND scenario_id = ?", run.run_id, row["scenario_id"])
                assert sum(p["c"] for p in parts) == pytest.approx(row["cumulative_return"])
                for table in ("scenario_bands", "scenario_paths", "simulation_summaries"):
                    assert not fetch(conn, f"SELECT 1 FROM {table} WHERE scenario_id = ?", row["scenario_id"])


def test_history_that_starts_later_is_unavailable(tmp_path):
    with connect(build_database(str(tmp_path / "u.db"), [make_portfolio("p1")])) as conn:
        assert run_review(conn, "p1", "2024-12-31", settings=FAST).status == "complete"
        rows = fetch(conn, "SELECT * FROM scenarios WHERE scenario_type = 'historical_replay'")
        assert len(rows) == 2 and {r["status"] for r in rows} == {"unavailable"}
        assert all("SPY (" in r["reason"] and r["portfolio_drawdown"] is None for r in rows)
