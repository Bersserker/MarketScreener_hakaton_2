import json
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from src.data.audit import audit
from src.data.generate_synthetic import MARK, digest
from src.features.direction import LOOKBACK
from src.service.app import create_app
from src.service.window import ready_envelope

HISTORY = 180


def load_replay(csv, manifest, model_dir):
    dataset = json.loads(manifest.read_text(encoding="utf-8"))
    model = json.loads((model_dir / "model-manifest.json").read_text(encoding="utf-8"))
    payload = csv.read_bytes()
    checksum = digest(payload)
    if (
        dataset.get("data_origin") != "synthetic"
        or dataset.get("mark") != MARK
        or dataset.get("timestamp_semantics") != "bar_close"
        or dataset.get("sha256") != checksum
        or model.get("data_origin") != "synthetic"
        or model.get("dataset_sha256") != checksum
    ):
        raise ValueError(
            "CSV, manifest и модель должны относиться к одному синтетическому набору."
        )
    bars, summary = audit(payload)
    if summary["input_rows"] != dataset["rows"]:
        raise ValueError("Число строк CSV расходится с manifest.")
    split = model["split_rule"]
    start = split["test_cutoff_ms"] + split["embargo_ms"]
    symbols = {
        symbol: group.reset_index(drop=True)
        for symbol, group in bars.groupby("symbol", sort=False)
        if len(group) >= LOOKBACK and group.timestamp.iloc[-1] >= start
    }
    if not symbols:
        raise ValueError("В выбранном наборе нет окон после границы holdout.")
    return symbols, start


class Replay:
    def __init__(self, rows, model_dir, start):
        self.rows = rows
        self.first = max(LOOKBACK - 1, int(rows.timestamp.searchsorted(start)))
        self.position = self.first - 1
        self.history = deque(maxlen=HISTORY)
        self._clock = 0
        self._directory = TemporaryDirectory(prefix="marketscreener-replay-")
        try:
            path = Path(self._directory.name) / "replay.sqlite"
            self._client = TestClient(
                create_app(model_dir, path, clock=lambda: self._clock)
            )
            if self._client.get("/ready").status_code != 200:
                self._client.close()
                raise ValueError(
                    "Сервис не загрузил модель. Проверьте артефакты и их manifest."
                )
        except Exception:
            self._directory.cleanup()
            raise

    @property
    def finished(self):
        return self.position >= len(self.rows) - 1

    def advance(self):
        if self.finished:
            return
        position = self.position + 1
        window = self.rows.iloc[position - LOOKBACK + 1 : position + 1]
        request = ready_envelope(window)
        self._clock = request["generatedAt"]
        response = self._client.post("/infer", json=request)
        response.raise_for_status()
        self.history.append(response.json()["items"][0])
        self.position = position

    def chart_bars(self):
        return self.rows.iloc[max(0, self.position - HISTORY + 1) : self.position + 1]

    def close(self):
        self._client.close()
        self._directory.cleanup()
