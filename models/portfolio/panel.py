"""Build one aligned return panel so every holding is measured over the same intervals."""
import hashlib
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

PRICE_BASIS = "yahoo_auto_adjusted_close"


class PanelError(ValueError):
    """A valid common panel cannot be built. The portfolio is never changed to fit the data."""


@dataclass(frozen=True)
class PanelRules:
    window: int = 252
    min_observations: int = 126
    min_coverage: float = 0.95
    max_stale_days: int = 5


@dataclass(frozen=True)
class ReturnPanel:
    returns: pd.DataFrame  # full history; one column per holding, sorted by ticker
    periods_per_year: int
    calendar: str
    coverage: float
    fingerprint: str
    prices: pd.DataFrame  # holdings on every calendar date; a missing price is NaN
    excluded: dict[str, list[str]] = field(default_factory=dict)  # date -> tickers without a price
    rules: PanelRules = PanelRules()
    price_basis: str = PRICE_BASIS

    @property
    def window(self) -> pd.DataFrame:
        """The estimation window used by every current metric."""
        return self.returns.tail(self.rules.window)

    def metadata(self) -> dict:
        window = self.window
        return {
            "calendar": self.calendar, "price_basis": self.price_basis, "coverage": self.coverage,
            "periods_per_year": self.periods_per_year, "sample_count": len(window),
            "window_start": _iso(window.index[0]), "window_end": _iso(window.index[-1]),
            "excluded_dates": self.excluded,
        }


def _iso(day) -> str:
    return day.strftime("%Y-%m-%d")


def _wide_prices(prices: pd.DataFrame, as_of: str) -> pd.DataFrame:
    if prices.duplicated(["date", "ticker"]).any():
        raise PanelError("prices contain duplicate date and ticker rows")
    dated = prices.assign(date=pd.to_datetime(prices["date"]))
    dated = dated[dated["date"] <= pd.Timestamp(as_of)]
    wide = dated.pivot(index="date", columns="ticker", values="close").sort_index().astype(float)
    return wide.where(np.isfinite(wide) & (wide > 0))


def build_panel(prices: pd.DataFrame, tickers: list[str], asset_class: dict[str, str], as_of: str,
                rules: PanelRules = PanelRules()) -> ReturnPanel:
    """Return synchronized simple returns for every ticker, using data up to as_of only.

    prices is long format (date, ticker, close) and should hold the whole asset
    universe: other listed assets show whether a missing price is a market
    closure or a gap. Crypto moves over closures compound into the next interval.
    """
    tickers = sorted(tickers)
    wide = _wide_prices(prices, as_of)
    missing = [t for t in tickers if t not in wide or wide[t].isna().all()]
    if missing:
        raise PanelError(f"no prices on or before {as_of} for: {', '.join(missing)}")

    crypto_only = all(asset_class[t] == "crypto" for t in tickers)
    if crypto_only:
        dates = pd.date_range(wide.index[0], wide.index[-1])
    else:
        listed = [t for t in wide if asset_class.get(t) != "crypto"]
        dates = wide.index[wide[listed].notna().any(axis=1)]
    calendar_prices = wide[tickers].reindex(dates)
    held = calendar_prices.loc[calendar_prices.apply(pd.Series.first_valid_index).max():]
    complete = held.notna().all(axis=1)
    usable = held[complete]

    stale_days = (pd.Timestamp(as_of) - usable.index[-1]).days if len(usable) else None
    if stale_days is None or stale_days > rules.max_stale_days:
        last = {t: _iso(wide[t].last_valid_index()) for t in tickers}
        raise PanelError(f"latest common price is more than {rules.max_stale_days} days before {as_of}; "
                         f"last price per ticker: {last}")
    returns = usable.pct_change().iloc[1:]
    if len(returns) < rules.min_observations:
        raise PanelError(f"only {len(returns)} common returns; {rules.min_observations} are required")
    recent = complete.tail(rules.window + 1)
    if recent.mean() < rules.min_coverage:
        raise PanelError(f"price coverage {recent.mean():.1%} is below {rules.min_coverage:.0%}")

    gaps = held.loc[recent.index[~recent]]
    return ReturnPanel(
        returns=returns,
        periods_per_year=365 if crypto_only else 252,
        calendar="crypto_daily" if crypto_only else "listed_market_days",
        coverage=float(recent.mean()),
        fingerprint=hashlib.sha256(usable.to_csv(float_format="%.10g").encode()).hexdigest()[:16],
        prices=calendar_prices,
        excluded={_iso(d): row.index[row.isna()].tolist() for d, row in gaps.iterrows()},
        rules=rules,
    )


def covariance(returns: pd.DataFrame, periods_per_year: int) -> pd.DataFrame:
    """Annualized sample covariance (ddof = 1), checked for symmetry and positive semidefiniteness."""
    cov = returns.cov() * periods_per_year
    values = cov.to_numpy()
    tolerance = 1e-10 * max(1.0, float(np.abs(values).max()))
    if not np.isfinite(values).all() or not np.allclose(values, values.T, atol=tolerance):
        raise PanelError("covariance is not finite and symmetric")
    if np.linalg.eigvalsh(values).min() < -tolerance:
        raise PanelError("covariance is not positive semidefinite")
    return cov


def correlation(returns: pd.DataFrame) -> pd.DataFrame:
    """Sample correlation. Constant assets have no correlation and give NaN."""
    return returns.corr()
