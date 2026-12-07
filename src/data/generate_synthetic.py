import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

VERSION = "1"
MARK = "SYNTHETIC ONLY"
MINUTE = 60_000
COLUMNS = ["rd_value", "open", "high", "low", "close", "volume"]
KEY = ["symbol", "timestamp"]


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def json_bytes(value):
    return (
        json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode()


def immutable_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if digest(path.read_bytes()) != digest(payload):
            raise ValueError(f"Existing file differs: {path}")


def rd_proxy(log_returns, span, eps):
    series = pd.Series(log_returns)
    return series.ewm(span=span, adjust=False).mean() / (
        series.abs().ewm(span=span, adjust=False).mean() + eps
    )


def instrument(symbol, price, config):
    symbol_seed = int(digest(symbol.encode())[:16], 16)
    rng = np.random.default_rng(np.random.SeedSequence([config["seed"], symbol_seed]))
    size = config["days"] * 1440
    returns = np.empty(size)
    start = 0
    previous = None
    while start < size:
        length = rng.integers(
            config["regime_minutes"][0], config["regime_minutes"][1] + 1
        )
        end = min(start + length, size)
        previous = rng.choice(
            [drift for drift in config["drifts"] if drift != previous]
        )
        returns[start:end] = rng.normal(
            previous, rng.choice(config["volatilities"]), end - start
        )
        if previous and rng.random() < config["pullback_probability"]:
            width = min(end - start, config["pullback_minutes"])
            offset = rng.integers(start, end - width + 1)
            returns[offset : offset + width] -= 2 * previous
        start = end
    jumps = rng.random(size) < config["jump_probability"]
    returns[jumps] += rng.normal(0, config["jump_sigma"], jumps.sum())
    close = price * np.exp(np.cumsum(returns))
    opening = np.r_[price, close[:-1]]
    first = pd.Timestamp(config["start"])
    if first.tzinfo is None or first.value % (MINUTE * 1_000_000):
        raise ValueError("start must be timezone-aware and minute-aligned")
    return pd.DataFrame(
        {
            "timestamp": first.value // 1_000_000 + MINUTE * np.arange(size),
            "symbol": symbol,
            "rd_value": rd_proxy(returns, config["rd_span"], config["rd_eps"]),
            "open": opening,
            "high": np.maximum(opening, close)
            * np.exp(rng.exponential(config["wick_scale"], size)),
            "low": np.minimum(opening, close)
            * np.exp(-rng.exponential(config["wick_scale"], size)),
            "close": close,
            "volume": config["volume_base"]
            * np.exp(
                config["volume_return_multiplier"] * np.abs(returns)
                + rng.normal(0, config["volume_noise"], size)
            ),
        }
    )


def generate(config, root=Path(".")):
    config_hash = digest(json_bytes(config))
    dataset_id = digest(f"{VERSION}:{config_hash}".encode())[:16]
    frame = pd.concat(
        [
            instrument(symbol, price, config)
            for symbol, price in sorted(config["prices"].items())
        ],
        ignore_index=True,
    )
    csv = root / "data/synthetic" / dataset_id / "market_1m.csv"
    manifest = root / "manifests/synthetic" / dataset_id / "dataset-manifest.json"
    payload = frame.to_csv(
        index=False, lineterminator="\n", float_format="%.17g"
    ).encode()
    immutable_write(csv, payload)
    immutable_write(
        manifest,
        json_bytes(
            {
                "dataset_id": dataset_id,
                "data_origin": "synthetic",
                "mark": MARK,
                "generator_version": VERSION,
                "seed": config["seed"],
                "config": config,
                "config_sha256": config_hash,
                "filename": csv.name,
                "sha256": digest(payload),
                "size_bytes": len(payload),
                "rows": len(frame),
                "period_utc": [
                    pd.to_datetime(t, unit="ms", utc=True).isoformat()
                    for t in (frame.timestamp.min(), frame.timestamp.max())
                ],
                "symbols": sorted(config["prices"]),
                "timestamp_semantics": "bar_close",
                "calendar": "synthetic_24_7",
                "rd_source": "synthetic_ema_proxy_v1",
                "rd_proxy": "EMA(log return) / (EMA(abs(log return)) + eps)",
            }
        ),
    )
    return csv, manifest


def load_config(path, profile):
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["days"] = config.pop("profiles")[profile]
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--profile", choices=["default", "smoke", "long"], default="default"
    )
    args = parser.parse_args()
    print(MARK, *generate(load_config(args.config, args.profile)))
