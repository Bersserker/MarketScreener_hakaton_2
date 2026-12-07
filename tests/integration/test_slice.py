import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from fixtures.direction import negative_windows
from src.dashboard.replay import Replay
from src.data.generate_synthetic import generate, load_config
from src.evaluate import evaluate
from src.service.app import State, create_app
from src.service.window import ready_envelope as envelope
from src.tracking import RUN_FILE, tracking_client
from src.train import run
from src.transport.mock import MockReceiver, deliver


@pytest.fixture(scope="module")
def smoke(tmp_path_factory):
    base = tmp_path_factory.mktemp("slice")
    csv, manifest = generate(load_config(Path("configs/synthetic.yaml"), "smoke"), base)
    path = base / "model"
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MS_MLFLOW_DIR", str(base / "tracking"))
        run(csv, manifest, "synthetic", Path("configs/direction.yaml"), path)
        result = evaluate(path)
        assert result["groups"]["overall"]["catboost"]["rows"] > 0
        bars = pd.read_csv(csv, float_precision="round_trip")
        yield path, bars[bars.symbol == "SYNTH_A"].reset_index(drop=True)


def test_training_and_holdout_share_an_mlflow_run(smoke):
    path, _ = smoke
    link = json.loads((path / RUN_FILE).read_text())
    report = evaluate(path)
    client = tracking_client()
    run = client.get_run(link["run_id"])
    assert run.info.status == "FINISHED"
    assert run.data.tags["mark"] == "SYNTHETIC ONLY"
    assert run.data.tags["model_version"] == report["model_version"]
    assert run.data.tags["holdout.status"] == "complete"
    assert run.data.params["seed"] == "42"
    metric = "holdout.catboost.macro_f1"
    assert (
        run.data.metrics[metric] == report["groups"]["overall"]["catboost"]["macro_f1"]
    )
    assert len(client.get_metric_history(run.info.run_id, metric)) == 1
    assert {
        item.path for item in client.list_artifacts(run.info.run_id, "training")
    } == {
        "training/audit.json",
        "training/direction.cbm",
        "training/feature-schema.json",
        "training/label-definition.json",
        "training/model-manifest.json",
    }
    assert [
        item.path for item in client.list_artifacts(run.info.run_id, "holdout")
    ] == [
        "holdout/evaluation.json",
    ]


def test_replay_advances_one_closed_bar_and_stops(smoke):
    model_path, rows = smoke
    replay = Replay(rows, model_path, int(rows.timestamp.iloc[-2]))
    try:
        replay.advance()
        assert replay.history[-1]["windowEndTimestamp"] == rows.timestamp.iloc[-2]
        assert replay.chart_bars().timestamp.max() == rows.timestamp.iloc[-2]
        replay.advance()
        assert replay.history[-1]["windowEndTimestamp"] == rows.timestamp.iloc[-1]
        assert replay.history[-1]["mark"] == "SYNTHETIC ONLY"
        assert replay.finished
        replay.advance()
        assert len(replay.history) == 2
    finally:
        replay.close()


def test_fixture_to_model_to_receiver_and_restart(smoke, tmp_path):
    model_path, rows = smoke
    state = tmp_path / "state.sqlite"
    now = [0]
    client = TestClient(create_app(model_path, state, clock=lambda: now[0]))
    assert client.get("/health").status_code == client.get("/ready").status_code == 200
    receiver = MockReceiver()
    holdout = pd.read_csv(model_path / "holdout-predictions.csv")
    holdout = holdout[holdout.symbol == "SYNTH_A"].set_index("timestamp")
    first = rows.index[rows.timestamp.eq(holdout.index[0])][0]
    raw = None
    for end in range(first, first + 100):
        request = envelope(rows.iloc[end - 63 : end + 1])
        now[0] = request["generatedAt"]
        raw = client.post("/infer", json=request).json()["items"][0]
        reference = holdout.loc[now[0]]
        for code, probability in raw["probabilities"].items():
            assert probability == pytest.approx(reference[f"p_{code}"])
        expected = reference.stabilized
        if pd.isna(expected):
            assert raw["prediction"] is None
        else:
            assert (
                raw["prediction"]
                == {-1: "SELL_HOLD", 0: "NEUTRAL", 1: "BUY_HOLD"}[expected]
            )
        assert deliver(receiver.send, raw) == 200
    assert receiver.received
    assert raw["mark"] == "SYNTHETIC ONLY"
    assert raw["price"] == rows.iloc[end].close
    restarted = TestClient(create_app(model_path, state, clock=lambda: now[0]))
    repeated = restarted.post("/infer", json=request).json()["items"][0]
    assert repeated["status"] == "DUPLICATE"
    assert repeated["prediction"] is None


def test_negative_windows_and_missing_model(smoke, tmp_path):
    model_path, rows = smoke
    ready = envelope(rows.iloc[:64])
    now = [ready["generatedAt"]]
    state = tmp_path / "state.sqlite"
    client = TestClient(create_app(model_path, state, clock=lambda: now[0]))
    cases = {
        "gap": "INVALID_WINDOW",
        "duplicate": "INVALID_WINDOW",
        "shuffled": "INVALID_WINDOW",
        "nan": "INVALID_VALUES",
        "stale": "STALE",
        "invalid_ohlc": "INVALID_VALUES",
        "warmup": "WARMUP",
        "unclosed": "INVALID_WINDOW",
    }
    for name, request in negative_windows(ready).items():
        now[0] = ready["generatedAt"] + (180_000 if name == "stale" else 0)
        response = client.post("/infer", content=json.dumps(request)).json()["items"][0]
        assert response["status"] == cases[name]
        assert response["prediction"] is None
    now[0] = ready["generatedAt"]
    assert (
        client.post("/infer", json={**ready, "items": []}).json()["status"] == "MISSING"
    )
    assert client.post("/infer", json={**ready, "lookbackSteps": 63}).status_code == 422
    missing = TestClient(create_app(tmp_path / "missing", state, clock=lambda: now[0]))
    assert missing.get("/ready").status_code == 503
    assert (
        missing.post("/infer", json=ready).json()["items"][0]["status"]
        == "MODEL_UNAVAILABLE"
    )


def test_state_and_retry(tmp_path):
    path = tmp_path / "state.sqlite"
    key = ("A", "1m", "v1")
    assert State(path).record(key, 0, 1, 2) == ("CONFIRMING", None)
    assert State(path).record(key, 60_000, 1, 2) == ("OK", 1)
    assert State(path).record(key, 120_000, None, 2) == ("LOW_CONFIDENCE", None)
    assert State(path).record(key, 180_000, 1, 2) == ("CONFIRMING", None)
    responses = iter([503, 502, 200])
    sleeps = []
    assert deliver(lambda _: next(responses), {}, sleeps.append) == 200
    assert sleeps == [0.05, 0.1]
    assert deliver(lambda _: 400, {}, lambda _: pytest.fail("Unexpected retry")) == 400
