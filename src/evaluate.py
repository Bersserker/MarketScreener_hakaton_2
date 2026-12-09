import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

from src.data.generate_synthetic import MINUTE, json_bytes
from src.labels.direction import CLASSES
from src.tracking import record_evaluation
from src.train import macro

METHODS = ["majority", "rule", "logistic", "catboost", "stabilized"]


def metrics(rows, method):
    y = rows.target.to_numpy()
    p = rows[method].fillna(99).to_numpy(dtype=int)
    precision, recall, f1, support = precision_recall_fscore_support(
        y,
        p,
        labels=CLASSES,
        zero_division=0,
    )
    return {
        "rows": len(rows),
        "coverage": float((p != 99).mean()),
        "macro_f1": macro(y, p),
        "matrix_rows_true_cols_pred_sell_neutral_buy_abstain": confusion_matrix(
            y, p, labels=CLASSES + [99]
        )[:3].tolist(),
        "classes": {
            str(code): {
                "precision": float(a),
                "recall": float(b),
                "f1": float(c),
                "support": int(d),
            }
            for code, a, b, c, d in zip(CLASSES, precision, recall, f1, support)
        },
    }


def transitions(rows, method, tolerance):
    lengths = []
    lags = []
    actual = expected = 0
    for _, symbol in rows.groupby("symbol", sort=False):
        time = symbol.timestamp.to_numpy()
        target, predicted = symbol.target.to_numpy(), symbol[method].to_numpy()
        consecutive = np.diff(time) == MINUTE
        active = np.isfinite(predicted)
        changes = (
            np.flatnonzero(
                consecutive
                & active[:-1]
                & active[1:]
                & (predicted[1:] != predicted[:-1])
            )
            + 1
        )
        references = np.flatnonzero(consecutive & (target[1:] != target[:-1])) + 1
        cuts = np.flatnonzero(~consecutive | (predicted[1:] != predicted[:-1])) + 1
        boundaries = np.r_[0, cuts, len(symbol)]
        lengths.extend(np.diff(boundaries)[active[boundaries[:-1]]].tolist())
        actual += len(changes)
        expected += len(references)
        claimed = set()
        reference_times = time[references]
        left_edges = np.searchsorted(
            reference_times, time[changes] - tolerance * MINUTE
        )
        right_edges = np.searchsorted(
            reference_times, time[changes] + tolerance * MINUTE, side="right"
        )
        for change, left, right in zip(changes, left_edges, right_edges):
            candidates = [
                i
                for i in references[left:right]
                if i not in claimed and target[i] == predicted[change]
            ]
            if candidates:
                matched = min(
                    candidates, key=lambda i: (abs(time[change] - time[i]), i)
                )
                claimed.add(matched)
                lags.append(int((time[change] - time[matched]) // MINUTE))
    return {
        "predicted_switches": actual,
        "reference_switches": expected,
        "false_switches": actual - len(lags),
        "missed_reference_switches": expected - len(lags),
        "matched": len(lags),
        "median_signed_lag_minutes": float(np.median(lags)) if lags else None,
        "median_run_minutes": float(np.median(lengths)) if lengths else None,
    }


def evaluate(output):
    manifest = json.loads((output / "model-manifest.json").read_text())
    rows = pd.read_csv(output / "holdout-predictions.csv", dtype={"symbol": str})
    midpoint = (rows.timestamp.min() + rows.timestamp.max()) // 2
    groups = {
        "overall": rows,
        "early": rows[rows.timestamp <= midpoint],
        "late": rows[rows.timestamp > midpoint],
    }
    groups.update({str(symbol): group for symbol, group in rows.groupby("symbol")})
    report = {
        "mark": manifest["mark"],
        "data_origin": manifest["data_origin"],
        "model_version": manifest["model_version"],
        "groups": {
            name: {method: metrics(group, method) for method in METHODS}
            for name, group in groups.items()
            if not group.empty
        },
        "transitions": {
            method: transitions(
                rows, method, manifest["config"]["transition_tolerance"]
            )
            for method in METHODS
        },
        "reference_runs": transitions(rows, "target", 0),
        "confidence_quantiles": {
            str(k): float(v)
            for k, v in rows.confidence.quantile([0, 0.25, 0.5, 0.75, 1]).items()
        },
    }
    (output / "evaluation.json").write_bytes(json_bytes(report))
    record_evaluation(output, manifest, report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    report = evaluate(parser.parse_args().output)
    for name, score in report["groups"]["overall"].items():
        print(
            report["mark"],
            name,
            round(score["macro_f1"], 4),
            round(score["coverage"], 4),
        )
