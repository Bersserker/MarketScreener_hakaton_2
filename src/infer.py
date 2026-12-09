import json

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier

from src.data.generate_synthetic import MARK, digest, json_bytes
from src.features.direction import NAMES, SCHEMA, build
from src.labels.direction import CLASSES, MAPPING


class DirectionModel:
    def __init__(self, path, *, expected_origin="synthetic"):
        meta = json.loads((path / "model-manifest.json").read_text())
        schema = json.loads((path / "feature-schema.json").read_text())
        definition = json.loads((path / "label-definition.json").read_text())
        artifact = path / "direction.cbm"
        version = meta.pop("model_version")
        real_contract = meta.get("availability_contract", {})
        valid_origin = (expected_origin == "synthetic" and meta["mark"] == MARK) or (
            expected_origin == "real"
            and meta.get("rd_source") == "marketscreener_static_daily_csv"
            and real_contract.get("timestamp_semantics") == "bar_close"
            and real_contract.get("ohlcv_rd_available_at") == "bar_close"
            and real_contract.get("status") == "user_confirmed_working_hypothesis"
        )
        if (
            meta["data_origin"] != expected_origin
            or not valid_origin
            or meta["timeframe"] != "1m"
            or meta["mapping"] != MAPPING
            or schema != SCHEMA
            or meta["schema_version"] != SCHEMA["version"]
            or meta["schema_sha256"] != digest(json_bytes(schema))
            or definition["version"] != meta["label_version"]
            or definition["mapping"] != MAPPING
            or definition["data_origin"] != expected_origin
            or meta["label_sha256"] != digest(json_bytes(definition))
            or meta["artifact"] != artifact.name
            or meta["artifact_sha256"] != digest(artifact.read_bytes())
            or version != digest(json_bytes(meta))[:20]
        ):
            raise ValueError("Incompatible model artifacts")
        self.model = CatBoostClassifier()
        self.model.load_model(str(artifact))
        if (
            self.model.feature_names_ != NAMES
            or self.model.classes_.tolist() != CLASSES
        ):
            raise ValueError("Incompatible model features or classes")
        self.meta = {**meta, "model_version": version}

    def predict(self, values):
        features = pd.DataFrame([build(values)], columns=NAMES)
        probabilities = self.model.predict_proba(features)[0]
        if not np.isfinite(probabilities).all():
            raise ValueError("Nonfinite probabilities")
        return CLASSES[int(probabilities.argmax())], dict(
            zip(MAPPING, probabilities.tolist())
        )
