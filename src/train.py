import argparse
import importlib.metadata
import subprocess
from pathlib import Path

import numpy as np
import yaml
from catboost import CatBoostClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.data.audit import audit_dataset
from src.data.generate_synthetic import KEY, MARK, MINUTE, digest, json_bytes
from src.features.direction import LOOKBACK, NAMES, SCHEMA, build_history
from src.labels.direction import CLASSES, MAPPING, labels
from src.tracking import record_training


def temporal_split(samples, timestamps, fractions, horizon):
    times = np.sort(timestamps.unique())
    first, second = [int(times[int(len(times) * ratio)]) for ratio in fractions]
    return temporal_split_at(samples, first, second, horizon)


def temporal_split_at(samples, first, second, horizon):
    embargo = max(horizon, LOOKBACK - 1) * MINUTE
    time = samples.timestamp
    available = samples.label_available_timestamp
    masks = {
        "train": (time < first) & (available < first),
        "validation": (time >= first + embargo)
        & (time < second)
        & (available < second),
        "test": time >= second + embargo,
    }
    meta = {
        "validation_cutoff_ms": first,
        "test_cutoff_ms": second,
        "embargo_ms": embargo,
        "purge": "label availability strictly before next cutoff",
        "embargo": "max(horizon, lookback-1) to isolate input windows at split boundaries",
        "excluded_eligible": int(
            (~(masks["train"] | masks["validation"] | masks["test"])).sum()
        ),
    }
    return {key: samples.loc[mask].copy() for key, mask in masks.items()}, meta


def stabilized(rows, predictions, confidence, threshold, confirmation):
    result = np.full(len(rows), np.nan)
    key = previous_time = state = pending = None
    count = 0
    for i, (symbol, timestamp) in enumerate(
        rows[KEY].itertuples(index=False, name=None)
    ):
        if symbol != key or timestamp - previous_time != MINUTE:
            state = pending = None
            count = 0
        key, previous_time = symbol, timestamp
        if confidence[i] < threshold:
            state = pending = None
            count = 0
            continue
        proposed = predictions[i]
        count = count + 1 if proposed == pending else 1
        pending = proposed
        if count >= confirmation:
            state = proposed
        if state is not None:
            result[i] = state
    return result


def macro(y, predictions):
    # Abstentions count as missed true classes without becoming a fourth target class.
    return f1_score(
        y,
        np.nan_to_num(predictions, nan=99),
        labels=CLASSES,
        average="macro",
        zero_division=0,
    )


def predict(model, rows):
    probabilities = model.predict_proba(rows[NAMES])
    return np.asarray(model.classes_)[probabilities.argmax(1)], probabilities


def run(csv, manifest, origin, config_path, output):
    cfg = yaml.safe_load(config_path.read_text())
    bars, dataset, summary = audit_dataset(csv, manifest, origin, output)
    labeled = labels(bars, cfg["horizon"], cfg["deadband"], cfg["persistence"])
    labeled.to_csv(output / "labels.csv", index=False)
    features = build_history(bars)
    features.to_csv(output / "features.csv", index=False)
    samples = features.merge(
        labeled.dropna(subset=["target"]), on=KEY, validate="one_to_one"
    )
    samples["target"] = samples.target.astype(int)
    splits, split_meta = temporal_split(
        samples, bars.timestamp, cfg["split_fractions"], cfg["horizon"]
    )
    coverage = {
        "audit_rows": summary["eligible_bars"],
        "features": len(features),
        "labels": int(labeled.target.notna().sum()),
        "joined": len(samples),
        "label_exclusions": labeled.exclusion.value_counts().to_dict(),
    }
    sensitivity = label_sensitivity(
        bars[bars.timestamp < split_meta["test_cutoff_ms"]], cfg
    )
    return fit(cfg, dataset, splits, split_meta, coverage, sensitivity, output)


def label_sensitivity(early_bars, cfg):
    sensitivity = {}
    for deadband in [cfg["deadband"], *cfg["sensitivity_deadbands"]]:
        early_labels = labels(early_bars, cfg["horizon"], deadband, cfg["persistence"])
        counts = early_labels.target.value_counts().sort_index()
        sensitivity[str(deadband)] = {str(k): int(v) for k, v in counts.items()}
    return sensitivity


def fit(cfg, dataset, splits, split_meta, coverage, sensitivity, output):
    origin = dataset["data_origin"]
    mark = MARK if origin == "synthetic" else "REAL HISTORICAL · DRY-RUN"
    train, val = splits["train"], splits["validation"]
    if set(train.target) != set(CLASSES) or val.empty or splits["test"].empty:
        raise ValueError("Insufficient chronological coverage")
    majority = int(train.target.value_counts().idxmax())
    rule_threshold = max(
        (0.0005, 0.001, 0.002),
        key=lambda d: macro(val.target, rule(val, d)),
    )
    linear = make_pipeline(
        StandardScaler(), LogisticRegression(random_state=cfg["seed"])
    )
    linear.fit(train[NAMES], train.target)
    model = CatBoostClassifier(
        iterations=cfg["iterations"],
        depth=5,
        learning_rate=0.1,
        random_seed=cfg["seed"],
        thread_count=4,
        task_type="CPU",
        allow_writing_files=False,
        verbose=False,
    )
    model.fit(train[NAMES], train.target)
    raw, probabilities = predict(model, val)
    confidence = probabilities.max(1)
    candidates = []
    for threshold in cfg["confidence_candidates"]:
        for confirmation in cfg["confirmation_candidates"]:
            filtered = stabilized(val, raw, confidence, threshold, confirmation)
            candidates.append((macro(val.target, filtered), threshold, confirmation))
    val_score, threshold, confirmation = max(candidates)
    model_path = output / "direction.cbm"
    model.save_model(str(model_path))
    (output / "feature-schema.json").write_bytes(json_bytes(SCHEMA))
    definition = {
        "version": "direction-label-v1",
        "mapping": MAPPING,
        "mark": mark,
        "data_origin": origin,
        "horizon": cfg["horizon"],
        "deadband": cfg["deadband"],
        "persistence": cfg["persistence"],
        "rule": "terminal return strictly beyond deadband and required fraction beyond same band",
        "availability": "contiguous close timestamp t+H; tails and gaps unlabelled",
    }
    (output / "label-definition.json").write_bytes(json_bytes(definition))
    manifest = {
        "mark": mark,
        "data_origin": origin,
        "dataset_id": dataset["dataset_id"],
        "dataset_sha256": dataset["sha256"],
        "timeframe": "1m",
        "config": cfg,
        "split_rule": split_meta,
        "mapping": MAPPING,
        "split_summary": {
            name: {
                "rows": len(rows),
                "first_ms": int(rows.timestamp.min()),
                "last_ms": int(rows.timestamp.max()),
                "last_label_ms": int(rows.label_available_timestamp.max()),
                "classes": {
                    str(k): int(v) for k, v in rows.target.value_counts().items()
                },
            }
            for name, rows in splits.items()
        },
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "code_sha256": {
            path.as_posix(): digest(path.read_bytes())
            for path in sorted(Path("src").rglob("*.py"))
        },
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("numpy", "pandas", "scikit-learn", "catboost")
        },
        "schema_sha256": digest(json_bytes(SCHEMA)),
        "schema_version": SCHEMA["version"],
        "label_sha256": digest(json_bytes(definition)),
        "label_version": definition["version"],
        "artifact_sha256": digest(model_path.read_bytes()),
        "artifact": model_path.name,
        "confidence_threshold": threshold,
        "confirmation": confirmation,
        "validation_macro_f1": val_score,
        "rule_deadband": rule_threshold,
        "majority": majority,
        "label_sensitivity_pre_test": sensitivity,
        "coverage": coverage,
    }
    if origin == "real":
        manifest["availability_contract"] = dataset["availability_contract"]
        manifest["rd_source"] = dataset["rd_source"]
    manifest["model_version"] = digest(json_bytes(manifest))[:20]
    (output / "model-manifest.json").write_bytes(json_bytes(manifest))

    test = splits["test"]
    raw, probabilities = predict(model, test)
    confidence = probabilities.max(1)
    predictions = test[KEY + ["target", "label_available_timestamp"]].copy()
    predictions["majority"] = majority
    predictions["rule"] = rule(test, rule_threshold)
    predictions["logistic"] = linear.predict(test[NAMES])
    predictions["catboost"] = raw
    predictions["stabilized"] = stabilized(
        test, raw, confidence, threshold, confirmation
    )
    predictions["confidence"] = confidence
    for index, code in enumerate(model.classes_):
        predictions[f"p_{code}"] = probabilities[:, index]
    predictions.to_csv(output / "holdout-predictions.csv", index=False)
    record_training(output, manifest)
    return manifest


def rule(rows, threshold):
    values = rows.return_10
    return np.where(values > threshold, 1, np.where(values < -threshold, -1, 0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("csv", "manifest", "config", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--origin", required=True)
    args = parser.parse_args()
    result = run(args.csv, args.manifest, args.origin, args.config, args.output)
    print(MARK, result["model_version"], result["split_summary"])
