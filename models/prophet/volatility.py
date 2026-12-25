"""Prophet model of portfolio volatility, tested in docs/v2/risk_outlook_evaluation.md.

Separate from the V1 price forecast in forecast.py.
"""
import logging

import numpy as np
import pandas as pd
from prophet import Prophet

from models.portfolio.outlook import HORIZON, future_dates

SAMPLE_EVERY = 5
logging.getLogger("cmdstanpy").setLevel(logging.WARNING)


def prophet_volatility(returns: pd.Series, periods_per_year: int) -> float:
    """Annualized volatility of the next HORIZON intervals, from past log volatility only.

    The trailing volatility read HORIZON intervals ahead covers exactly the target intervals.
    """
    past = np.log(returns.rolling(HORIZON).std().dropna() * np.sqrt(periods_per_year))
    sample = past.iloc[::-1].iloc[::SAMPLE_EVERY].iloc[::-1]  # always keeps the origin
    model = Prophet(weekly_seasonality=False, daily_seasonality=False, uncertainty_samples=0)
    model.fit(pd.DataFrame({"ds": sample.index, "y": sample.to_numpy()}))
    target = future_dates(returns.index[-1], periods_per_year)[-1:]
    return float(np.exp(model.predict(pd.DataFrame({"ds": target}))["yhat"].iloc[0]))
