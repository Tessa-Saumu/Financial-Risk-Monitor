"""Cross-checks every required portfolio type must pass. Synthetic data only."""
import pytest

from database.connection import connect
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from tests.portfolio_helpers import build_database, fetch, make_portfolio

FAST = ReviewSettings(history_days=40, asset_history_days=40, n_paths=100, horizon_days=5)
EQUITIES = ("AAPL", "MSFT", "GOOGL", "AMZN", "JPM")
PORTFOLIOS = {
    "single_asset": {"SPY": 1.0},
    "equal_weight": dict.fromkeys(EQUITIES, 0.2),
    "concentrated": {"BTC-USD": 0.8, "TLT": 0.2},
    "mixed_calendar": {"SPY": 0.4, "TLT": 0.3, "BTC-USD": 0.2, "ETH-USD": 0.1},
    "crypto_only": {"BTC-USD": 0.5, "ETH-USD": 0.5},
}
LIMITS = {"max_volatility": 0.20, "max_drawdown": 0.5, "max_cvar": 0.05, "max_single_name_weight": 0.5,
          "min_effective_bets": 1.1}


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    path = build_database(str(tmp_path_factory.mktemp("acceptance") / "a.db"),
                          [make_portfolio(pid, weights, limits=LIMITS) for pid, weights in PORTFOLIOS.items()])
    with connect(path) as c:
        for pid in PORTFOLIOS:
            assert run_review(c, pid, "2024-12-31", settings=FAST).status == "complete"
        yield c


def rows(conn, table, pid, where="1 = 1"):
    return fetch(conn, f"SELECT t.* FROM {table} t JOIN latest_reviews r USING (calculation_run_id) "
                       f"WHERE r.portfolio_id = ? AND {where}", pid)


@pytest.mark.parametrize("pid", PORTFOLIOS)
def test_every_stored_number_reconciles(conn, pid):
    risk = rows(conn, "portfolio_risk", pid, "t.date = r.window_end")[0]
    parts = rows(conn, "risk_contributions", pid)
    spread = rows(conn, "diversification", pid, "t.window = 252")[0]
    baseline = rows(conn, "scenarios", pid, "t.scenario_type = 'baseline'")[0]
    assert {p["ticker"]: p["weight"] for p in parts} == PORTFOLIOS[pid]  # nothing dropped or reweighted
    assert sum(p["component"] for p in parts) == pytest.approx(risk["volatility"])
    assert sum(p["percentage"] for p in parts) == pytest.approx(1)
    assert spread["portfolio_volatility"] == pytest.approx(risk["volatility"])
    assert baseline["portfolio_volatility"] == pytest.approx(risk["volatility"])
    assert baseline["risk_score"] == pytest.approx(risk["risk_score"])
    assert risk["cvar_95"] <= risk["var_95"] < 0 and 0 <= risk["risk_score"] <= 1


@pytest.mark.parametrize("pid", PORTFOLIOS)
def test_double_volatility_is_exactly_double(conn, pid):
    result = {r["scenario_name"]: r for r in rows(conn, "scenarios", pid)}
    assert result["2x volatility"]["portfolio_volatility"] == pytest.approx(
        2 * result["baseline"]["portfolio_volatility"])
    assert result["correlation crisis"]["portfolio_volatility"] >= result["baseline"]["portfolio_volatility"] - 1e-9


def test_policy_separates_calm_and_concentrated(conn):
    status = {c["limit_name"]: c["status"] for c in rows(conn, "policy_checks", "concentrated")}
    assert (status["max_volatility"], status["max_single_name_weight"]) == ("breach", "breach")
    assert {c["status"] for c in rows(conn, "policy_checks", "equal_weight")} == {"within"}


def test_missing_macro_data_is_unknown_and_does_not_block(conn):
    assert {r["state"] for r in rows(conn, "macro_context", "single_asset")} == {"unknown"}


def test_outlook_is_shown_as_unavailable(conn):
    outlook = rows(conn, "risk_outlook", "single_asset")
    assert outlook and all(r["status"] == "unavailable" for r in outlook)
