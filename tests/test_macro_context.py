import json

import pytest

from database.connection import connect
from database.migrations import migrate
from database.queries import load_macro
from models.portfolio.macro import CLASSIFIER_VERSION, MacroHistory, coverage, months_before
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.ingest_macro import _check_gaps, _record_vintages, _upsert_macro
from tests.portfolio_helpers import build_database, fetch, make_portfolio

FAST = ReviewSettings(history_days=40, asset_history_days=40, n_paths=200, horizon_days=10)
AS_OF = "2024-12-31"


def monthly(series, end, values):
    """Monthly rows ending at end, oldest value first."""
    return [(series, months_before(end, len(values) - 1 - i), v) for i, v in enumerate(values)]


def cpi(current_yoy, earlier_yoy):
    """Sixteen months of CPI with the given year-over-year rates now and three months ago."""
    values = [100.0] * 16
    values[12], values[15] = 100 + earlier_yoy, 100 + current_yoy
    return monthly("CPIAUCSL", "2024-10-01", values)


def daily(series, value, day="2024-12-26"):
    return [(series, day, value)]


def full(rate=(5.0, 5.0, 5.0, 5.0), ten=4.5, two=4.2, vix=15.0, yoy=(3.0, 3.0)):
    return (monthly("FEDFUNDS", "2024-11-01", rate) + cpi(*yoy)
            + daily("DGS10", ten) + daily("DGS2", two) + daily("VIXCLS", vix))


def regime(rows, component, as_of=AS_OF):
    return {r.component: r for r in MacroHistory(rows).classify(as_of)}[component]


@pytest.mark.parametrize("change, state", [
    (0.20, "tightening"), (0.19, "stable"), (0.0, "stable"), (-0.19, "stable"), (-0.20, "easing")])
def test_rate_threshold(change, state):
    result = regime(full(rate=(5.13, 5.2, 5.2, 5.13 + change)), "rate_direction")
    assert (result.state, result.value) == (state, pytest.approx(change))


@pytest.mark.parametrize("two, state", [(4.51, "inverted"), (4.5, "normal"), (4.2, "normal")])
def test_curve_threshold(two, state):
    assert regime(full(two=two), "yield_curve").state == state


@pytest.mark.parametrize("yoy, state", [
    ((3.25, 3.0), "accelerating"), ((3.24, 3.0), "stable"), ((2.75, 3.0), "decelerating")])
def test_inflation_threshold(yoy, state):
    assert regime(full(yoy=yoy), "inflation_trend").state == state


@pytest.mark.parametrize("vix, state", [(20.0, "elevated"), (19.99, "normal")])
def test_volatility_threshold(vix, state):
    assert regime(full(vix=vix), "volatility_regime").state == state


def test_every_known_label_carries_its_dated_inputs():
    for result in MacroHistory(full()).classify(AS_OF):
        assert result.inputs and result.reason is None and result.freshness == "fresh"
        assert all(o.observation_date < o.available_date <= AS_OF for o in result.inputs)


def test_monthly_release_is_not_used_before_its_lag():
    rows = monthly("FEDFUNDS", "2024-11-01", (5.0, 5.0, 5.0, 5.0, 4.0))
    before, after = (regime(rows, "rate_direction", day) for day in ("2024-12-10", "2024-12-11"))
    assert (before.state, before.observation_date) == ("stable", "2024-10-01")
    assert (after.state, after.observation_date, after.available_date) == ("easing", "2024-11-01", "2024-12-11")


def test_friday_close_is_not_available_at_the_weekend():
    rows = daily("VIXCLS", 15.0, "2024-12-12") + daily("VIXCLS", 40.0, "2024-12-13")
    assert [regime(rows, "volatility_regime", d).state for d in ("2024-12-15", "2024-12-16", "2024-12-17")] == [
        "unknown", "normal", "elevated"]


def test_later_observations_never_change_an_earlier_label():
    rows = full()
    later = rows + daily("VIXCLS", 80.0, "2025-01-10") + monthly("FEDFUNDS", "2024-12-01", (1.0,))
    assert MacroHistory(rows).classify(AS_OF) == MacroHistory(later).classify(AS_OF)


def test_missing_month_is_unknown_and_not_filled():
    rows = [r for r in full() if r[:2] != ("CPIAUCSL", "2024-07-01")]
    result = regime(rows, "inflation_trend")
    assert (result.state, result.value, result.freshness) == ("unknown", None, "fresh")
    assert "2024-07" in result.reason


def test_staleness_depends_on_frequency():
    rows = full()
    states = {r.component: (r.state, r.freshness) for r in MacroHistory(rows).classify("2025-01-20")}
    assert states["volatility_regime"] == states["yield_curve"] == ("unknown", "stale")
    assert states["rate_direction"] == ("stable", "fresh")


def test_curve_uses_the_latest_common_date():
    rows = full(ten=4.5, two=4.2) + daily("DGS10", 1.0, "2024-12-27")
    result = regime(rows, "yield_curve")
    assert (result.state, result.observation_date) == ("normal", "2024-12-26")


@pytest.mark.parametrize("series, component", [("DGS2", "yield_curve"), ("VIXCLS", "volatility_regime")])
def test_missing_daily_series_is_unknown(series, component):
    results = MacroHistory(r for r in full() if r[0] != series).classify(AS_OF)
    result = next(r for r in results if r.component == component)
    assert (result.state, result.freshness) == ("unknown", "missing") and series in result.reason
    assert coverage(results) == {"known": 3, "total": 4}


def test_no_data_is_all_unknown():
    assert coverage(MacroHistory().classify(AS_OF)) == {"known": 0, "total": 4}


# Ingestion and storage

@pytest.fixture
def conn(tmp_path):
    with connect(build_database(str(tmp_path / "m.db"), [make_portfolio("p1")])) as connection:
        yield connection


def store(conn, rows):
    conn.executemany("INSERT OR REPLACE INTO raw_macro (indicator_name, date, indicator_value) VALUES (?, ?, ?)", rows)
    conn.commit()


def review(conn, as_of=AS_OF):
    return run_review(conn, "p1", as_of, settings=FAST)


def stored(conn, run_id):
    rows = fetch(conn, "SELECT * FROM macro_context WHERE calculation_run_id = ?", run_id)
    return {row["component"]: row for row in rows}


@pytest.mark.parametrize("series, days, clean", [
    ("DGS10", ("2024-01-01", "2024-01-08"), True), ("DGS10", ("2024-01-01", "2024-01-09"), False),
    ("CPIAUCSL", ("2025-09-01", "2025-11-01"), True), ("CPIAUCSL", ("2024-09-01", "2024-11-01"), False)])
def test_gap_check_uses_series_frequency_and_known_gaps(conn, series, days, clean):
    store(conn, [(series, day, 1.0) for day in days])
    assert _check_gaps(conn, series) is clean


def test_vintages_keep_each_retrieved_revision(conn):
    for value, day in ((100.0, "2024-02-15"), (100.4, "2024-03-15"), (100.4, "2024-03-15")):
        raw = [{"date": "2024-01-01", "value": str(value), "realtime_start": day, "realtime_end": day}]
        clean = [{"date": "2024-01-01", "value": value}]
        _upsert_macro(conn, "CPIAUCSL", clean)
        _record_vintages(conn, "CPIAUCSL", raw, clean)
    rows = fetch(conn, "SELECT * FROM macro_vintages ORDER BY realtime_start")
    assert [r["value"] for r in rows] == [100.0, 100.4] and all(r["retrieved_at"] for r in rows)
    assert load_macro(conn, AS_OF) == [("CPIAUCSL", "2024-01-01", 100.4)]


def test_review_stores_traceable_context(conn):
    store(conn, full(vix=25.0))
    result = review(conn)
    context = stored(conn, result.run_id)
    assert {c: r["state"] for c, r in context.items()} == {
        "rate_direction": "stable", "yield_curve": "normal", "inflation_trend": "stable",
        "volatility_regime": "elevated"}
    vix = context["volatility_regime"]
    assert (vix["availability_basis"], vix["classifier_version"]) == ("assumed_lag_revised_data", CLASSIFIER_VERSION)
    assert json.loads(vix["inputs"]) == [{"series": "VIXCLS", "observation_date": "2024-12-26",
                                          "available_date": "2024-12-30", "value": 25.0}]
    assert fetch(conn, "SELECT known_components, total_components FROM macro_coverage") == [
        {"known_components": 4, "total_components": 4}]


def test_review_without_macro_data_completes_with_unknown_context(conn):
    result = review(conn)
    assert result.status == "complete"
    context = stored(conn, result.run_id)
    assert len(context) == 4 and all(r["state"] == "unknown" and r["reason"] for r in context.values())


def test_malformed_macro_data_does_not_block_a_review(conn):
    store(conn, [("VIXCLS", "2024-11-45", 15.0)])
    result = review(conn)
    assert result.status == "complete" and stored(conn, result.run_id) == {}


def test_a_revision_makes_a_new_run_but_later_data_does_not(conn):
    store(conn, full())
    first = review(conn)
    store(conn, daily("VIXCLS", 30.0, "2025-01-02"))
    assert review(conn).status == "unchanged"
    store(conn, daily("VIXCLS", 30.0))
    second = review(conn)
    assert second.run_id != first.run_id
    assert stored(conn, first.run_id)["volatility_regime"]["state"] == "normal"
    assert stored(conn, second.run_id)["volatility_regime"]["state"] == "elevated"
