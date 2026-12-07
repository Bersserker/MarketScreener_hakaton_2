import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.data.audit import valid_values
from src.data.generate_synthetic import COLUMNS, MARK, MINUTE
from src.features.direction import LOOKBACK, SCHEMA
from src.infer import DirectionModel
from src.labels.direction import MAPPING

LOGGER = logging.getLogger(__name__)


def clock_ms():
    return time.time_ns() // 1_000_000


def int_time(value):
    return type(value) is int and 0 <= value <= 253402300799999


def validate(item, generated, now, freshness):
    if not isinstance(item, dict):
        return "INVALID"
    if not isinstance(item.get("symbol"), str) or not item["symbol"].strip():
        return "INVALID"
    if item.get("state") == "WARMUP":
        return "WARMUP"
    if item.get("state") != "READY":
        return "NOT_READY"
    if "reason" not in item or not isinstance(item["reason"], (str, type(None))):
        return "INVALID"
    timestamps = item.get("timestamps")
    start, end = item.get("windowStartTimestamp"), item.get("windowEndTimestamp")
    if (
        item.get("pointCount") != LOOKBACK
        or not isinstance(timestamps, list)
        or len(timestamps) != LOOKBACK
        or not all(map(int_time, timestamps))
        or not int_time(start)
        or not int_time(end)
        or start != timestamps[0]
        or end != timestamps[-1]
        or end % MINUTE
        or end > generated
        or any(b - a != MINUTE for a, b in zip(timestamps, timestamps[1:]))
    ):
        return "INVALID_WINDOW"
    if now - min(generated, end) > freshness:
        return "STALE"
    values = item.get("features")
    if (
        not isinstance(values, list)
        or len(values) != LOOKBACK
        or any(
            not isinstance(row, list)
            or len(row) != len(COLUMNS)
            or any(type(value) not in (int, float) for value in row)
            for row in values
        )
    ):
        return "INVALID_VALUES"
    if not valid_values(np.asarray(values, dtype=float)).all():
        return "INVALID_VALUES"
    return None


class State:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS processed (
                symbol TEXT, timeframe TEXT, version TEXT, stamp INTEGER,
                state INTEGER, pending INTEGER, count INTEGER,
                PRIMARY KEY (symbol, timeframe, version, stamp)
            )""")

    def record(self, key, stamp, proposed, confirmation):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            last = db.execute(
                """SELECT stamp, state, pending, count FROM processed
                WHERE symbol=? AND timeframe=? AND version=? ORDER BY stamp DESC LIMIT 1""",
                key,
            ).fetchone()
            if last and stamp <= last[0]:
                seen = db.execute(
                    "SELECT 1 FROM processed WHERE symbol=? AND timeframe=? AND version=? AND stamp=?",
                    (*key, stamp),
                ).fetchone()
                return ("DUPLICATE" if seen else "OUT_OF_ORDER"), None
            previous, pending, count = (None, None, 0)
            if last and stamp - last[0] == MINUTE and proposed is not None:
                previous, pending, count = last[1:]
            count = 0 if proposed is None else count + 1 if proposed == pending else 1
            state = proposed if count >= confirmation else previous
            db.execute(
                "INSERT INTO processed VALUES (?, ?, ?, ?, ?, ?, ?)",
                (*key, stamp, state, proposed, count),
            )
            if proposed is None:
                return "LOW_CONFIDENCE", None
            return ("OK" if state is not None else "CONFIRMING"), state


def create_app(model_dir, state_path, clock=clock_ms, freshness=120_000):
    app = FastAPI(title="MarketScreener direction 1m dry-run")
    state = None
    model = None
    try:
        state = State(state_path)
        model = DirectionModel(model_dir)
    except Exception as error:
        LOGGER.error(
            json.dumps({"event": "startup_error", "kind": type(error).__name__})
        )

    @app.get("/health")
    def health():
        return {"status": "OK", "mode": "dry-run", "mark": MARK}

    @app.get("/ready")
    def ready():
        return JSONResponse(
            {"ready": model is not None, "mark": MARK},
            status_code=200 if model is not None else 503,
        )

    def process(item, generated, now):
        data = item if isinstance(item, dict) else {}
        result = {
            "symbol": data.get("symbol")
            if isinstance(data.get("symbol"), str)
            else None,
            "timeframe": "1m",
            "windowEndTimestamp": data.get("windowEndTimestamp")
            if int_time(data.get("windowEndTimestamp"))
            else None,
            "createdAt": now,
            "schemaVersion": SCHEMA["version"],
            "outputVersion": "1",
            "modelVersion": model.meta["model_version"] if model else None,
            "data_origin": "synthetic",
            "mark": MARK,
            "mode": "dry-run",
            "processingId": uuid4().hex,
            "prediction": None,
            "probabilities": None,
            "confidence": None,
            "price": None,
        }
        try:
            status = validate(item, generated, now, freshness)
            if status is None and model is None:
                status = "MODEL_UNAVAILABLE"
            if status is None:
                raw, probabilities = model.predict(item["features"])
                confidence = probabilities[str(raw)]
                proposed = (
                    raw if confidence >= model.meta["confidence_threshold"] else None
                )
                status, selected = state.record(
                    (item["symbol"], "1m", model.meta["model_version"]),
                    item["windowEndTimestamp"],
                    proposed,
                    model.meta["confirmation"],
                )
                if status not in {"DUPLICATE", "OUT_OF_ORDER"}:
                    result.update(
                        probabilities=probabilities,
                        confidence=confidence,
                        price=item["features"][-1][4],
                    )
                if selected is not None:
                    result["prediction"] = MAPPING[str(selected)]
        except (OverflowError, ValueError):
            status = "INVALID_VALUES"
        except Exception as error:
            status = "INFERENCE_ERROR"
            LOGGER.error(json.dumps({"event": status, "kind": type(error).__name__}))
        result["status"] = status
        LOGGER.info(
            json.dumps(
                {
                    "event": "prediction",
                    "status": status,
                    "processingId": result["processingId"],
                    "ageMs": now - result["windowEndTimestamp"]
                    if result["windowEndTimestamp"] is not None
                    else None,
                }
            )
        )
        return result

    @app.post("/infer")
    async def infer(request: Request):
        now = clock()
        try:
            envelope = await request.json()
        except ValueError:
            envelope = None
        if (
            not isinstance(envelope, dict)
            or (
                envelope.get("timeframe"),
                envelope.get("lookbackSteps"),
                envelope.get("featureColumns"),
            )
            != ("1m", LOOKBACK, COLUMNS)
            or not int_time(envelope.get("generatedAt"))
            or (
                envelope["generatedAt"] > now
                or not isinstance(envelope.get("items"), list)
            )
        ):
            return JSONResponse(
                {"status": "INVALID_ENVELOPE", "mark": MARK, "items": []},
                status_code=422,
            )
        if not envelope["items"]:
            return {"status": "MISSING", "mark": MARK, "items": []}
        return {
            "mark": MARK,
            "items": [
                process(item, envelope["generatedAt"], now)
                for item in envelope["items"]
            ],
        }

    return app


def from_env():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    return create_app(
        Path(os.getenv("MS_MODEL_DIR", "artifacts/synthetic/default")),
        Path(os.getenv("MS_STATE_PATH", "direction.sqlite")),
        freshness=int(os.getenv("MS_FRESHNESS_MS", "120000")),
    )
