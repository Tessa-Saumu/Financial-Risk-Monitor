import copy
import json
from pathlib import Path

import pytest

from config import TICKERS
from models.portfolio.definition import PortfolioConfigError, parse_portfolio
from scripts.validate_portfolio import main

SAMPLES = sorted((Path(__file__).parent.parent / "portfolios").glob("sample_*.json"))


@pytest.fixture
def raw() -> dict:
    return {
        "portfolio_id": "p1", "portfolio_name": "P1", "base_currency": "USD", "active": True,
        "holdings": {"as_of_date": "2026-01-02",
                     "weights": [{"ticker": "SPY", "weight": 0.6}, {"ticker": "TLT", "weight": 0.4}]},
        "policy": {"effective_date": "2026-01-02", "limits": {"max_volatility": 0.14}},
    }


def errors_for(raw: dict) -> str:
    with pytest.raises(PortfolioConfigError) as exc:
        parse_portfolio(raw, TICKERS)
    return "\n".join(exc.value.errors)


def test_valid_portfolio_keeps_submitted_weights(raw):
    portfolio = parse_portfolio(raw, TICKERS)
    assert portfolio.holdings.weights == {"SPY": 0.6, "TLT": 0.4}
    assert portfolio.policy.limits == {"max_volatility": 0.14}


@pytest.mark.parametrize("weights, message", [
    ([("SPY", 0.5), ("SPY", 0.5)], "weights.SPY: duplicate"),
    ([("NOPE", 1.0)], "weights.NOPE: unknown ticker"),
    ([("SPY", 1.2), ("TLT", -0.2)], "weights.TLT: must not be negative"),
    ([("SPY", float("nan"))], "weights.SPY: must be a finite"),
    ([("SPY", float("inf"))], "weights.SPY: must be a finite"),
    ([("SPY", None)], "weights.SPY: must be a finite"),
    ([("SPY", 0.6), ("TLT", 0.3)], "must sum to 1.0"),
    ([], "at least one holding"),
])
def test_invalid_weights(raw, weights, message):
    raw["holdings"]["weights"] = [{"ticker": t, "weight": w} for t, w in weights]
    assert message in errors_for(raw)


@pytest.mark.parametrize("limits, message", [
    ({"max_volatility": 0}, "policy.limits.max_volatility"),
    ({"max_drawdown": 1.5}, "policy.limits.max_drawdown"),
    ({"max_cvar": "low"}, "policy.limits.max_cvar"),
    ({"max_fun": 1}, "policy.limits.max_fun: unknown"),
    ({}, "at least one limit"),
])
def test_invalid_limits(raw, limits, message):
    raw["policy"]["limits"] = limits
    assert message in errors_for(raw)


@pytest.mark.parametrize("field, value", [
    ("base_currency", "EUR"), ("active", "yes"), ("portfolio_id", ""), ("holdings", None), ("policy", []),
])
def test_invalid_top_level_fields(raw, field, value):
    raw[field] = value
    assert field in errors_for(raw)


def test_incompatible_confidence_and_horizon(raw):
    raw["policy"].update(confidence=0.99, horizon_days=10)
    message = errors_for(raw)
    assert "policy.confidence" in message and "policy.horizon_days" in message


def test_all_errors_are_reported_together(raw):
    raw["base_currency"] = "EUR"
    raw["holdings"]["as_of_date"] = "02/01/2026"
    message = errors_for(raw)
    assert "base_currency" in message and "holdings.as_of_date" in message


def test_inactive_portfolio_is_valid_and_marked(raw):
    raw["active"] = False
    assert parse_portfolio(raw, TICKERS).active is False


def test_versions_change_only_with_content(raw):
    first = parse_portfolio(raw, TICKERS)
    edited = copy.deepcopy(raw)
    edited["holdings"]["weights"][0]["weight"], edited["holdings"]["weights"][1]["weight"] = 0.5, 0.5
    second = parse_portfolio(edited, TICKERS)
    assert first.holdings.version == parse_portfolio(copy.deepcopy(raw), TICKERS).holdings.version
    assert first.holdings.version != second.holdings.version
    assert first.policy.version == second.policy.version


def test_holding_order_does_not_change_the_version(raw):
    first = parse_portfolio(raw, TICKERS).holdings.version
    raw["holdings"]["weights"].reverse()
    assert parse_portfolio(raw, TICKERS).holdings.version == first


def test_command_accepts_samples_and_rejects_bad_file(tmp_path, raw, capsys):
    assert len(SAMPLES) == 3
    assert main([str(p) for p in SAMPLES]) == 0
    raw["base_currency"] = "EUR"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw))
    assert main([str(bad)]) == 1
    assert "base_currency" in capsys.readouterr().out


def test_repeated_limit_in_a_file_is_rejected(tmp_path):
    from scripts.validate_portfolio import load_portfolio
    text = Path("portfolios/sample_diversified.json").read_text(encoding="utf-8")
    file = tmp_path / "twice.json"
    file.write_text(text.replace('"limits": {', '"limits": {"max_volatility": 0.9, ', 1), encoding="utf-8")
    with pytest.raises(PortfolioConfigError, match="max_volatility is given more than once"):
        load_portfolio(file)
