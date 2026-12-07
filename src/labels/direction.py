import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from src.data.generate_synthetic import KEY, MINUTE

CLASSES = [-1, 0, 1]
MAPPING = {"-1": "SELL_HOLD", "0": "NEUTRAL", "1": "BUY_HOLD"}


def labels(bars, horizon, deadband, persistence):
    if horizon < 1 or deadband < 0 or not 0 < persistence <= 1:
        raise ValueError("Invalid direction label parameters")
    result = []
    for _, rows in bars.groupby("symbol", sort=False):
        part = rows[KEY].copy()
        part["target"] = pd.Series(pd.NA, index=part.index, dtype="Int8")
        part["label_available_timestamp"] = pd.Series(
            pd.NA, index=part.index, dtype="Int64"
        )
        part["exclusion"] = "TAIL"
        if len(rows) > horizon:
            times = sliding_window_view(rows.timestamp.to_numpy(), horizon + 1)
            prices = sliding_window_view(rows.close.to_numpy(), horizon + 1)
            returns = prices[:, 1:] / prices[:, :1] - 1
            up, down = returns > deadband, returns < -deadband
            target = np.where(up[:, -1] & (up.mean(1) >= persistence), 1, 0)
            target[(down[:, -1]) & (down.mean(1) >= persistence)] = -1
            continuous = (np.diff(times, axis=1) == MINUTE).all(1)
            index = rows.index[:-horizon]
            part.loc[index, "exclusion"] = "GAP"
            part.loc[index[continuous], "exclusion"] = ""
            part.loc[index[continuous], "target"] = target[continuous]
            part.loc[index[continuous], "label_available_timestamp"] = times[
                continuous, -1
            ]
        result.append(part)
    return pd.concat(result, ignore_index=True)
