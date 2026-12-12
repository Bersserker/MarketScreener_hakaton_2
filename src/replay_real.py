import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.data.audit_raw import verified_bars
from src.data.generate_synthetic import COLUMNS, MINUTE, digest
from src.features.direction import LOOKBACK
from src.infer import DirectionModel


def verify_holdout_window(data_root, model_dir):
    model = DirectionModel(model_dir, expected_origin="real")
    payload = (model_dir / "dataset-manifest.json").read_bytes()
    if digest(payload) != model.meta["dataset_sha256"]:
        raise ValueError("Dataset manifest does not match the model")
    dataset = json.loads(payload)
    sample = pd.read_csv(
        model_dir / "holdout-predictions.csv", nrows=1, dtype={"symbol": str}
    ).iloc[0]
    end = int(sample.timestamp)
    start = end - (LOOKBACK - 1) * MINUTE
    dates = set(pd.to_datetime([start, end], unit="ms", utc=True).strftime("%Y-%m-%d"))
    parts = [
        verified_bars(
            data_root / record["path"],
            {
                **record,
                "name": Path(record["path"]).name,
                "bytes": record["size_bytes"],
                "audit": {"rows": record["input_rows"]},
            },
        )[0]
        for record in dataset["files"]
        if record["symbol"] == sample.symbol and record["date"] in dates
    ]
    bars = pd.concat(parts, ignore_index=True)
    window = bars.loc[bars.timestamp.between(start, end)].sort_values("timestamp")
    if not np.array_equal(window.timestamp, np.arange(start, end + MINUTE, MINUTE)):
        raise ValueError("Holdout replay requires 64 consecutive archived bars")
    prediction, probabilities = model.predict(window[COLUMNS].to_numpy())
    np.testing.assert_allclose(
        list(probabilities.values()),
        [sample[f"p_{code}"] for code in probabilities],
        rtol=1e-12,
        atol=1e-12,
    )
    if prediction != sample.catboost:
        raise ValueError("Holdout prediction does not match replay")
    return {
        "data_origin": "real",
        "mark": model.meta["mark"],
        "mode": "dry-run",
        "model_version": model.meta["model_version"],
        "symbol": sample.symbol,
        "firstBarOpenTimestamp": start - MINUTE,
        "lastBarOpenTimestamp": end - MINUTE,
        "windowEndTimestamp": end,
        "raw_prediction": prediction,
        "probabilities": probabilities,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Replay one verified real holdout window locally"
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--model-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify_holdout_window(args.data_root, args.model_dir)))
