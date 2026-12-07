import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from src.data.audit import valid_values
from src.data.generate_synthetic import COLUMNS, KEY, MINUTE

LOOKBACK = 64
NAMES = [
    "return_1",
    "return_5",
    "return_10",
    "return_20",
    "log_close_slope_20",
    "volatility_20",
    "range_ratio",
    "body_ratio",
    "volume_ratio_20",
    "rd_last",
    "rd_change_5",
    "rd_mean_20",
    "rd_std_20",
]
SCHEMA = {
    "version": "direction-1m-v1",
    "lookback": LOOKBACK,
    "timeframe": "1m",
    "columns": COLUMNS,
    "features": NAMES,
    "dtype": "float64",
    "missing_policy": "reject invalid or incomplete windows; zero for all-zero volume",
}


def build(windows):
    """Common offline/online kernel for validated, closed [64, 6] windows."""
    windows = np.asarray(windows, dtype=float)
    if (
        windows.shape[-2:] != (LOOKBACK, len(COLUMNS))
        or not valid_values(windows).all()
    ):
        raise ValueError("Invalid feature window")
    rd, opening, high, low, close, volume = np.moveaxis(windows, -1, 0)
    returns = [close[..., -1] / close[..., -1 - lag] - 1 for lag in (1, 5, 10, 20)]
    log_prices = np.log(close[..., -21:])
    centered = np.arange(20) - 9.5
    volume_mean = volume[..., -20:].mean(axis=-1)
    ratio = np.divide(
        volume[..., -1],
        volume_mean,
        out=np.zeros_like(volume_mean),
        where=volume_mean > 0,
    )
    result = np.stack(
        [
            *returns,
            (log_prices[..., 1:] * centered).sum(axis=-1) / (centered**2).sum(),
            np.diff(log_prices, axis=-1).std(axis=-1),
            (high[..., -1] - low[..., -1]) / opening[..., -1],
            close[..., -1] / opening[..., -1] - 1,
            ratio,
            rd[..., -1],
            rd[..., -1] - rd[..., -6],
            rd[..., -20:].mean(axis=-1),
            rd[..., -20:].std(axis=-1),
        ],
        axis=-1,
    )
    if not np.isfinite(result).all():
        raise ValueError("Nonfinite computed features")
    return result


def build_history(bars):
    parts = []
    for _, rows in bars.groupby("symbol", sort=False):
        if len(rows) < LOOKBACK:
            continue
        times = sliding_window_view(rows.timestamp.to_numpy(), LOOKBACK)
        keep = (np.diff(times, axis=1) == MINUTE).all(axis=1)
        values = rows[COLUMNS].to_numpy(dtype=float)
        windows = sliding_window_view(values, LOOKBACK, axis=0).swapaxes(1, 2)
        keys = rows[KEY].iloc[LOOKBACK - 1 :].loc[keep].reset_index(drop=True)
        parts.append(keys.join(pd.DataFrame(build(windows[keep]), columns=NAMES)))
    return (
        pd.concat(parts, ignore_index=True)
        if parts
        else pd.DataFrame(columns=KEY + NAMES)
    )
