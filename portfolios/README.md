# Portfolio files

One JSON file per portfolio. Files other than `sample_*.json` are ignored by Git, so personal holdings stay local. The samples and their limits are synthetic illustrations, not recommendations.

```json
{
  "portfolio_id": "my_portfolio",
  "portfolio_name": "My portfolio",
  "base_currency": "USD",
  "active": true,
  "holdings": {
    "as_of_date": "2026-07-01",
    "weights": [{"ticker": "SPY", "weight": 0.6}, {"ticker": "TLT", "weight": 0.4}]
  },
  "policy": {
    "effective_date": "2026-07-01",
    "confidence": 0.95,
    "horizon_days": 1,
    "limits": {"max_volatility": 0.14, "min_effective_bets": 2}
  }
}
```

Weights must be zero or more, use tickers from `config.TICKERS`, and sum to 1.0 within 0.0001. They are used exactly as submitted; nothing is dropped or rescaled.

| Limit | Bound | Unit |
|---|---|---|
| `max_volatility` | Upper | Annualized fraction (0.14 = 14%) |
| `max_drawdown` | Upper | Loss fraction over the 252-interval window |
| `max_cvar` | Upper | 1-day loss fraction at 95% |
| `max_single_name_weight` | Upper | Fraction of capital |
| `min_effective_bets` | Lower | Count |

At least one limit is required. Holdings and policy each get a version ID made from their content, so any edit creates a new version.

```bash
python -m scripts.validate_portfolio portfolios/my_portfolio.json
```
