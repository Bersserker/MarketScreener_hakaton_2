import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import yaml

from src.data.audit_raw import archive_path, verified_bars
from src.data.generate_synthetic import KEY, digest
from src.features.direction import build_history
from src.labels.direction import labels
from src.train import fit, label_sensitivity, temporal_split_at


def prepare(data_root, dataset, cfg, output):
    files = defaultdict(list)
    for record in dataset["files"]:
        relative = archive_path(
            {"date": record["date"], "name": Path(record["path"]).name},
            dataset["month"],
        )
        if relative != record["path"]:
            raise ValueError("Invalid audited archive path")
        files[record["symbol"]].append((relative, record))
    cutoffs = [pd.Timestamp(value) for value in cfg["split_cutoffs_utc"]]
    if len(cutoffs) != 2 or any(value.tzinfo is None for value in cutoffs):
        raise ValueError("Two timezone-aware split cutoffs are required")
    first, second = [value.value // 1_000_000 for value in cutoffs]
    stride = cfg["train_stride"]
    if second <= first or stride < 1:
        raise ValueError("Invalid real split configuration")

    (output / "labels").mkdir()
    (output / "features").mkdir()
    coverage, exclusions = Counter(), Counter()
    sensitivity = defaultdict(Counter)
    partitions = defaultdict(list)
    excluded = full_train_rows = 0
    for index, (_, entries) in enumerate(sorted(files.items())):
        parts = [
            verified_bars(
                data_root / relative,
                {
                    **record,
                    "name": Path(relative).name,
                    "bytes": record["size_bytes"],
                    "audit": {"rows": record["input_rows"]},
                },
            )[0]
            for relative, record in sorted(entries, key=lambda pair: pair[1]["date"])
        ]
        bars = pd.concat(parts, ignore_index=True)
        if bars.empty:
            continue
        if bars.duplicated(KEY).any() or not bars.timestamp.is_monotonic_increasing:
            raise ValueError("Audited symbol partitions overlap or are out of order")
        labeled = labels(bars, cfg["horizon"], cfg["deadband"], cfg["persistence"])
        features = build_history(bars)
        labeled.to_parquet(output / "labels" / f"{index:04d}.parquet", index=False)
        features.to_parquet(output / "features" / f"{index:04d}.parquet", index=False)
        samples = features.merge(
            labeled.dropna(subset=["target"]), on=KEY, validate="one_to_one"
        )
        samples["target"] = samples.target.astype("int8")
        split, meta = temporal_split_at(samples, first, second, cfg["horizon"])
        excluded += meta["excluded_eligible"]
        full_train_rows += len(split["train"])
        split["train"] = split["train"].iloc[::stride].copy()
        for name, rows in split.items():
            if not rows.empty:
                partitions[name].append(rows)
        coverage.update(
            audit_rows=len(bars),
            features=len(features),
            labels=int(labeled.target.notna().sum()),
            joined=len(samples),
        )
        exclusions.update(labeled.exclusion.value_counts().to_dict())
        early = bars[bars.timestamp < second]
        if not early.empty:
            for deadband, counts in label_sensitivity(early, cfg).items():
                sensitivity[deadband].update(counts)
        if (index + 1) % 50 == 0:
            print(f"Prepared {index + 1}/{len(files)} instruments", flush=True)
    if not all(name in partitions for name in ("train", "validation", "test")):
        raise ValueError("Real archive does not cover all configured splits")
    split_meta = {
        **meta,
        "excluded_eligible": excluded,
        "train_rows_before_stride": full_train_rows,
        "train_sampling": "every nth eligible train row per symbol; full validation and test",
    }
    return (
        {
            name: pd.concat(parts, ignore_index=True)
            for name, parts in partitions.items()
        },
        split_meta,
        {**coverage, "label_exclusions": dict(exclusions)},
        dict(sensitivity),
    )


def run(data_root, manifest_path, config_path, output):
    payload = manifest_path.read_bytes()
    dataset = json.loads(payload)
    contract = dataset.get("availability_contract") or {}
    if (
        dataset.get("data_origin") != "real"
        or not dataset.get("training_ready")
        or dataset.get("timestamp_semantics") != "bar_close"
        or dataset.get("rd_source") != "marketscreener_static_daily_csv"
        or contract.get("status") != "user_confirmed_working_hypothesis"
        or contract.get("ohlcv_rd_available_at") != "bar_close"
        or contract.get("checksum_inventory_sha256")
        != dataset.get("checksum_inventory_sha256")
    ):
        raise ValueError(
            "Archive audit with the confirmed timestamp hypothesis is required"
        )
    if output.exists():
        raise FileExistsError(f"Choose a new real artifact directory: {output}")
    if any(
        output.resolve().is_relative_to((data_root / name).resolve())
        for name in ("raw", "manifests")
    ):
        raise ValueError(
            "Real artifacts must be kept outside the raw archive and its manifests"
        )
    audited = (manifest_path.parent / "audit.json").read_bytes()
    audit = json.loads(audited)
    if audit["dataset_id"] != dataset["dataset_id"] or not audit["training_ready"]:
        raise ValueError("Audit summary and archive manifest disagree")
    cfg = yaml.safe_load(config_path.read_bytes())
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="direction-", dir=output.parent) as temp:
        stage = Path(temp) / "artifact"
        stage.mkdir()
        (stage / "audit.json").write_bytes(audited)
        (stage / "dataset-manifest.json").write_bytes(payload)
        splits, split_meta, coverage, sensitivity = prepare(
            data_root, dataset, cfg, stage
        )
        if coverage["audit_rows"] != audit["eligible_bars"]:
            raise ValueError("Training input differs from audited row coverage")
        result = fit(
            cfg,
            {**dataset, "sha256": digest(payload)},
            splits,
            split_meta,
            coverage,
            sensitivity,
            stage,
        )
        stage.rename(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Train direction 1m on a verified real archive"
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    for name in ("manifest", "config", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.data_root, args.manifest, args.config, args.output)
    print(result["mark"], result["model_version"], result["split_summary"])
