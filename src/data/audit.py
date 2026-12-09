import argparse
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.data.generate_synthetic import COLUMNS, KEY, MARK, MINUTE, digest, json_bytes


def valid_values(values):
    rd, opening, high, low, close, volume = np.moveaxis(values, -1, 0)
    return (
        np.isfinite(values).all(axis=-1)
        & (low > 0)
        & (low <= np.minimum(opening, close))
        & (high >= np.maximum(opening, close))
        & (volume >= 0)
    )


def inspect_bars(payload):
    frame = pd.read_csv(
        io.BytesIO(payload), dtype={"symbol": "string"}, float_precision="round_trip"
    )
    missing = set(KEY + COLUMNS) - set(frame)
    if missing or frame.empty:
        raise ValueError(f"Empty CSV or missing required columns: {sorted(missing)}")
    if not isinstance(frame.index, pd.RangeIndex):
        raise ValueError("Malformed CSV: row has unexpected fields")
    numeric = frame[["timestamp", *COLUMNS]].apply(pd.to_numeric, errors="coerce")
    times = numeric.timestamp
    bad_time = ~np.isfinite(times) | times.mod(MINUTE).ne(0)
    bad_time |= pd.to_datetime(times, unit="ms", utc=True, errors="coerce").isna()
    bad_symbol = frame.symbol.isna() | frame.symbol.str.strip().eq("").fillna(False)
    bad_values = ~valid_values(numeric[COLUMNS].to_numpy(dtype=float))
    invalid = bad_time | bad_symbol | bad_values
    bars = pd.concat([frame[["symbol"]], numeric], axis=1)
    duplicates = bars.duplicated(KEY, keep=False)
    clean = bars.loc[~(invalid | duplicates)].sort_values(KEY).reset_index(drop=True)
    clean.timestamp = clean.timestamp.astype("int64")
    return clean, {
        "input_rows": len(frame),
        "eligible_bars": len(clean),
        "invalid_time": int(bad_time.sum()),
        "invalid_symbol": int(bad_symbol.sum()),
        "invalid_ohlcv_rd": int(bad_values.sum()),
        "duplicate_rows": int(duplicates.sum()),
        "backward_steps": int(
            bars.groupby("symbol", sort=False).timestamp.diff().lt(0).sum()
        ),
        "signal_barrier_present": "signal_barrier" in frame,
    }


def audit(payload):
    clean, summary = inspect_bars(payload)
    instruments = {}
    for symbol, rows in clean.groupby("symbol"):
        delta = rows.timestamp.diff().dropna()
        distribution = rows[COLUMNS].describe().astype(object)
        distribution = distribution.where(distribution.notna(), None)
        instruments[symbol] = {
            "rows": len(rows),
            "first_ms": int(rows.timestamp.iloc[0]),
            "last_ms": int(rows.timestamp.iloc[-1]),
            "observed_gap_intervals": int(delta.gt(MINUTE).sum()),
            "missing_minutes_24_7": int((delta // MINUTE - 1).sum()),
            "distribution": distribution.to_dict(),
        }
    return clean, {**summary, "instruments": instruments}


def audit_dataset(csv, manifest, origin, output):
    meta = json.loads(manifest.read_text())
    payload = csv.read_bytes()
    if origin != "synthetic" or meta.get("data_origin") != origin:
        raise ValueError(
            "Training requires the synthetic fixture until the real bar timestamp "
            "semantics are confirmed. Use python -m src.data.audit_raw for the real archive."
        )
    if meta.get("rd_source") != "synthetic_ema_proxy_v1" or (
        meta.get("timestamp_semantics"),
        meta.get("calendar"),
    ) != ("bar_close", "synthetic_24_7"):
        raise ValueError("Unconfirmed RD source, timestamp semantics or calendar")
    if digest(payload) != meta["sha256"] or len(payload) != meta["size_bytes"]:
        raise ValueError("Dataset integrity check failed")
    bars, summary = audit(payload)
    if summary["input_rows"] != meta["rows"]:
        raise ValueError("Manifest row count mismatch")
    output.mkdir(parents=True, exist_ok=True)
    bars.to_csv(output / "bars.csv", index=False, float_format="%.17g")
    (output / "audit.json").write_bytes(
        json_bytes(
            {
                **summary,
                "data_origin": origin,
                "mark": MARK,
                "dataset": meta,
            }
        )
    )
    return bars, meta, summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("csv", "manifest", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--origin", required=True)
    args = parser.parse_args()
    _, _, result = audit_dataset(args.csv, args.manifest, args.origin, args.output)
    print(MARK, result["eligible_bars"], "eligible bars")
