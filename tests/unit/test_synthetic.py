from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data.audit import audit, audit_dataset, valid_values
from src.data.generate_synthetic import (
    COLUMNS,
    KEY,
    generate,
    instrument,
    load_config,
    rd_proxy,
)


def test_reproducibility_and_invariants(tmp_path):
    cfg = load_config(Path("configs/synthetic.yaml"), "smoke")
    csv, manifest = generate(cfg, tmp_path)
    assert generate(cfg, tmp_path) == (csv, manifest)
    other, _ = generate(cfg, tmp_path / "independent")
    assert csv.read_bytes() == other.read_bytes()
    changed, _ = generate({**cfg, "seed": 43}, tmp_path)
    assert csv.read_bytes() != changed.read_bytes()
    bars, _, summary = audit_dataset(csv, manifest, "synthetic", tmp_path / "audit")
    assert len(bars) == 8640 == summary["eligible_bars"]
    assert set(bars) == set(KEY + COLUMNS)
    assert not bars.duplicated(KEY).any()
    assert bars.groupby("symbol").timestamp.diff().dropna().eq(60_000).all()
    assert valid_values(bars[COLUMNS].to_numpy()).all()
    assert np.array_equal(
        bars.groupby("symbol").close.shift().dropna(),
        bars.loc[bars.groupby("symbol").cumcount().gt(0), "open"],
    )
    csv.write_text("changed")
    with pytest.raises(ValueError, match="Existing file differs"):
        generate(cfg, tmp_path)


def test_rd_prefix_and_symbol_isolation():
    values = np.array([-0.002, 0.003, 0.001, -0.003])
    first = rd_proxy(values, 3, 1e-12)
    values[2:] = 0
    np.testing.assert_array_equal(first[:2], rd_proxy(values, 3, 1e-12)[:2])
    cfg = load_config(Path("configs/synthetic.yaml"), "smoke")
    changed = deepcopy(cfg)
    changed["prices"]["SYNTH_B"] = 1000
    pd.testing.assert_frame_equal(
        instrument("SYNTH_A", 100, cfg),
        instrument("SYNTH_A", 100, changed),
    )


def test_audit_invalid_rows_and_forbidden_field(tmp_path):
    import json

    cfg = load_config(Path("configs/synthetic.yaml"), "smoke")
    csv, manifest = generate(cfg, tmp_path)
    bars = pd.read_csv(csv).iloc[:80]

    def serialized(frame):
        return frame.to_csv(index=False).encode()

    original, _ = audit(serialized(bars))
    tagged, stats = audit(serialized(bars.assign(signal_barrier=np.nan)))
    pd.testing.assert_frame_equal(original, tagged)
    assert stats["signal_barrier_present"]
    bad = bars.drop(index=5).copy()
    bad.loc[8, "volume"] = np.inf
    bad = pd.concat([bad.iloc[::-1], bad.iloc[[10]]])
    _, stats = audit(serialized(bad))
    assert stats["backward_steps"] > 0
    assert stats["duplicate_rows"] == 2
    assert stats["invalid_ohlcv_rd"] == 1
    assert stats["instruments"]["SYNTH_A"]["missing_minutes_24_7"] == 3
    with pytest.raises(ValueError, match="missing required"):
        audit(b"irrelevant\n1\n")
    meta = json.loads(manifest.read_text())
    manifest.write_text(json.dumps({**meta, "rd_source": "unconfirmed_dynamic"}))
    with pytest.raises(ValueError, match="Unconfirmed RD"):
        audit_dataset(csv, manifest, "synthetic", tmp_path / "audit")
