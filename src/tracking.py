import json
import os
import time
from pathlib import Path

from mlflow.client import MlflowClient
from mlflow.entities import Metric, Param, RunTag
from mlflow.exceptions import MlflowException

from src.data.generate_synthetic import digest, json_bytes

RUN_FILE = "mlflow-run.json"
TRAIN_ARTIFACTS = (
    "direction.cbm",
    "model-manifest.json",
    "feature-schema.json",
    "label-definition.json",
    "audit.json",
)


def tracking_root():
    root = Path(os.environ.get("MS_MLFLOW_DIR", ".mlflow")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def tracking_client():
    os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
    return MlflowClient(
        tracking_uri=f"sqlite:///{(tracking_root() / 'tracking.db').as_posix()}"
    )


def record_training(output, manifest):
    root = tracking_root()
    client = tracking_client()
    origin = manifest["data_origin"]
    name = f"direction-{manifest['timeframe']}-{origin}"
    experiment = client.get_experiment_by_name(name)
    if experiment is None:
        try:
            experiment_id = client.create_experiment(
                name, artifact_location=(root / "artifacts" / name).as_uri()
            )
        except MlflowException as exc:
            if exc.error_code != "RESOURCE_ALREADY_EXISTS":
                raise
            experiment_id = client.get_experiment_by_name(name).experiment_id
    else:
        experiment_id = experiment.experiment_id

    version = manifest["model_version"]
    mark = manifest["mark"]
    run = client.create_run(
        experiment_id,
        run_name=f"{mark} {version}",
        tags={
            "data_origin": origin,
            "mark": mark,
            "model_version": version,
            "dataset_sha256": manifest["dataset_sha256"],
            "git_revision": manifest["git_revision"],
            "timeframe": manifest["timeframe"],
            "holdout.status": "pending",
        },
    )
    run_id = run.info.run_id
    try:
        params = {
            **manifest["config"],
            **manifest["split_rule"],
            "confidence_threshold": manifest["confidence_threshold"],
            "confirmation": manifest["confirmation"],
            "rule_deadband": manifest["rule_deadband"],
            "artifact_sha256": manifest["artifact_sha256"],
        }
        now = time.time_ns() // 1_000_000
        client.log_batch(
            run_id,
            params=[
                Param(key, json.dumps(value, ensure_ascii=False))
                for key, value in params.items()
            ],
            metrics=[
                Metric("validation.macro_f1", manifest["validation_macro_f1"], now, 0),
                *[
                    Metric(f"{split}.rows", summary["rows"], now, 0)
                    for split, summary in manifest["split_summary"].items()
                ],
            ],
        )
        for filename in TRAIN_ARTIFACTS:
            client.log_artifact(run_id, str(output / filename), "training")
        if origin == "real":
            client.log_artifact(
                run_id, str(output / "dataset-manifest.json"), "training"
            )
        link = {
            "run_id": run_id,
            "experiment_id": experiment_id,
            "model_version": version,
            "data_origin": origin,
            "mark": mark,
        }
        client.set_terminated(run_id, status="FINISHED")
    except Exception:
        client.set_terminated(run_id, status="FAILED")
        raise
    (output / RUN_FILE).write_bytes(json_bytes(link))
    return link


def record_evaluation(output, manifest, report):
    link_path = output / RUN_FILE
    link = (
        json.loads(link_path.read_text(encoding="utf-8"))
        if link_path.exists()
        else record_training(output, manifest)
    )
    client = tracking_client()
    run_id = link["run_id"]
    run = client.get_run(run_id)
    if (
        run.info.status != "FINISHED"
        or run.data.tags.get("model_version") != manifest["model_version"]
        or run.data.tags.get("dataset_sha256") != manifest["dataset_sha256"]
        or run.data.tags.get("data_origin") != manifest["data_origin"]
    ):
        raise ValueError("MLflow run does not match the evaluated model")

    path = output / "evaluation.json"
    report_hash = digest(path.read_bytes())
    if run.data.tags.get("holdout.report_sha256") == report_hash:
        return
    now = time.time_ns() // 1_000_000
    metrics = [
        Metric(f"holdout.{method}.{name}", scores[name], now, 0)
        for method, scores in report["groups"]["overall"].items()
        for name in ("macro_f1", "coverage")
    ]
    client.log_artifact(run_id, str(path), "holdout")
    client.log_batch(
        run_id,
        metrics=metrics,
        tags=[
            RunTag("holdout.status", "complete"),
            RunTag("holdout.report_sha256", report_hash),
        ],
    )
