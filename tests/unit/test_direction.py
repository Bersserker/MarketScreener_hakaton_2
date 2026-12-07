from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data.generate_synthetic import COLUMNS, instrument, load_config
from src.features.direction import NAMES, build, build_history
from src.labels.direction import labels
from src.train import temporal_split


@pytest.mark.parametrize("factor,code", [(1.002, 1), (0.998, -1), (1, 0), (None, 0)])
def test_labels_availability_gap_and_symbols(factor, code):
    times = np.arange(32) * 60_000
    close = factor ** np.arange(32) if factor else 1 + np.arange(32) % 2 * 0.002
    a = pd.DataFrame({"timestamp": times, "symbol": "A", "close": close})
    b = a.assign(symbol="B").drop(index=14)
    out = labels(pd.concat([a, b], ignore_index=True), 10, 0.001, 0.7)
    assert out.iloc[0].target == code
    assert out.iloc[0].label_available_timestamp == 600_000
    assert out.iloc[31].exclusion == "TAIL"
    assert out.iloc[32 + 4].exclusion == "GAP"
    assert pd.isna(out.iloc[32 + 4].target)


def test_features_prefix_online_parity_and_gap():
    cfg = load_config(Path("configs/synthetic.yaml"), "smoke")
    bars = instrument("SYNTH_A", 100, cfg).iloc[:130].copy()
    original = build_history(bars)
    alternate = bars.copy()
    alternate.loc[80:, COLUMNS] = alternate.loc[80:, COLUMNS] * 2
    alternate["signal_barrier"] = np.nan
    second = instrument("SYNTH_B", 60, cfg).iloc[:130]
    changed = build_history(pd.concat([alternate, second], ignore_index=True))
    pd.testing.assert_frame_equal(original.iloc[:17], changed.iloc[:17])
    np.testing.assert_allclose(
        original.iloc[0][NAMES].to_numpy(dtype=float),
        build(bars[COLUMNS].iloc[:64]),
    )
    assert build_history(bars.iloc[:63]).empty
    gap = build_history(bars.drop(index=64))
    assert gap.timestamp.tolist() == [
        bars.timestamp.iloc[63],
        *bars.timestamp.iloc[128:].tolist(),
    ]


def test_temporal_split_isolation():
    times = pd.Series(np.arange(1000) * 60_000)
    rows = pd.DataFrame(
        {"timestamp": times, "label_available_timestamp": times + 600_000}
    )
    splits, meta = temporal_split(rows, times, [0.6, 0.8], 10)
    train, val, test = (splits[key] for key in ("train", "validation", "test"))
    assert train.label_available_timestamp.max() < meta["validation_cutoff_ms"]
    assert val.label_available_timestamp.max() < meta["test_cutoff_ms"]
    assert train.timestamp.max() < val.timestamp.min() - 63 * 60_000
    assert val.timestamp.max() < test.timestamp.min() - 63 * 60_000
