.DEFAULT_GOAL := help

UV ?= uv
RUN = "$(UV)" run --locked
PROFILE ?= default
RAW_MONTH ?= 2026-10
DATA_ROOT ?= data
RAW_CONTRACT ?= configs/marketscreener-$(RAW_MONTH)-contract.json
REAL_CONFIG ?= configs/direction-real.yaml
REAL_OUTPUT ?= artifacts/real/$(RAW_MONTH)
SYNTHETIC_CONFIG ?= configs/synthetic.yaml
DIRECTION_CONFIG ?= configs/direction.yaml
OUTPUT ?= artifacts/synthetic/$(PROFILE)
PORT ?= 8000
DASHBOARD_PORT ?= 8501
MLFLOW_PORT ?= 5000
MS_MLFLOW_DIR ?= .mlflow
MLFLOW_DISABLE_TELEMETRY := true
PYTEST_ARGS ?=
MS_MODEL_DIR ?= $(OUTPUT)
export MS_MODEL_DIR MS_MLFLOW_DIR MLFLOW_DISABLE_TELEMETRY

DATASET_ID ?= $(shell $(RUN) python -c "from pathlib import Path; from src.data.generate_synthetic import VERSION, digest, json_bytes, load_config; config = load_config(Path('$(SYNTHETIC_CONFIG)'), '$(PROFILE)'); print(digest((VERSION + ':' + digest(json_bytes(config))).encode())[:16])")
dataset_id = $(or $(strip $(DATASET_ID)),$(error Could not resolve dataset ID. Run make setup and check PROFILE and SYNTHETIC_CONFIG))
dataset_args = --origin synthetic --csv "data/synthetic/$(1)/market_1m.csv" --manifest "manifests/synthetic/$(1)/dataset-manifest.json"

.PHONY: help setup synthetic audit audit-raw train train-real evaluate evaluate-real replay-real pipeline pipeline-real lint test smoke check serve dashboard mlflow docker-build

help:
	@echo notebook     Run part-1.ipynb against local real artifacts
	@echo setup        Install locked dependencies
	@echo synthetic    Generate the selected synthetic dataset
	@echo audit        Audit the selected synthetic dataset
	@echo audit-raw    Verify and audit the real daily CSV archive
	@echo pipeline-real  Run real archive audit, training and holdout
	@echo replay-real    Verify inference on a real holdout window
	@echo train        Train direction-state models
	@echo evaluate     Report held-out metrics from existing predictions
	@echo pipeline     Run synthetic, audit, train and evaluate in order
	@echo lint         Check Ruff lint and formatting
	@echo test         Run all tests
	@echo smoke        Run integration tests with synthetic training and inference
	@echo check        Run lint and tests
	@echo serve        Run the local dry-run API
	@echo dashboard    Visualize synthetic inference in Streamlit
	@echo mlflow       Open the local experiment tracking server
	@echo docker-build Build the service image

setup:
	"$(UV)" sync --locked

.PHONY: notebook
notebook:
	$(RUN) python -c "import json, pathlib, os; os.environ['MPLBACKEND']='Agg'; cells=json.loads(pathlib.Path('part-1.ipynb').read_bytes())['cells']; exec(chr(10).join(''.join(c['source']) for c in cells if c['cell_type']=='code'))"

synthetic:
	$(RUN) python -m src.data.generate_synthetic --config "$(SYNTHETIC_CONFIG)" --profile "$(PROFILE)"

audit:
	$(call audit_dataset,$(dataset_id))

audit-raw:
	$(RUN) python -m src.data.audit_raw --data-root "$(DATA_ROOT)" --month "$(RAW_MONTH)" --contract "$(RAW_CONTRACT)"

train-real:
	$(RUN) python -m src.train_real --data-root "$(DATA_ROOT)" --manifest "$(DATA_ROOT)/derived/real/$(RAW_MONTH)/dataset-manifest.json" --config "$(REAL_CONFIG)" --output "$(REAL_OUTPUT)"

evaluate-real:
	$(RUN) python -m src.evaluate --output "$(REAL_OUTPUT)"

replay-real:
	$(RUN) python -m src.replay_real --data-root "$(DATA_ROOT)" --model-dir "$(REAL_OUTPUT)"

pipeline-real:
	$(MAKE) audit-raw
	$(MAKE) train-real
	$(MAKE) evaluate-real
	$(MAKE) replay-real

audit_dataset = $(RUN) python -m src.data.audit $(call dataset_args,$(1)) --output "data/derived/synthetic/$(1)"

train:
	$(RUN) python -m src.train $(call dataset_args,$(dataset_id)) --config "$(DIRECTION_CONFIG)" --output "$(OUTPUT)"

evaluate:
	$(RUN) python -m src.evaluate --output "$(OUTPUT)"

pipeline:
	$(MAKE) synthetic
	$(MAKE) audit
	$(MAKE) train
	$(MAKE) evaluate

lint:
	$(RUN) ruff check .
	$(RUN) ruff format --check .

test:
	$(RUN) pytest -q $(PYTEST_ARGS)

smoke:
	$(RUN) pytest -q tests/integration $(PYTEST_ARGS)

check: lint test

serve:
	$(RUN) uvicorn src.service.app:from_env --factory --host 127.0.0.1 --port "$(PORT)"

dashboard:
	$(call dashboard_command,$(dataset_id))

dashboard_command = $(RUN) --group dashboard python -m streamlit run src/dashboard/app.py --server.address 127.0.0.1 --server.port "$(DASHBOARD_PORT)" --server.headless true --browser.gatherUsageStats false -- --csv "data/synthetic/$(1)/market_1m.csv" --manifest "manifests/synthetic/$(1)/dataset-manifest.json" --model-dir "$(MS_MODEL_DIR)"

mlflow:
	$(RUN) python -c "from src.tracking import tracking_root; tracking_root()"
	$(RUN) mlflow server --host 127.0.0.1 --port "$(MLFLOW_PORT)" --workers 1 --no-serve-artifacts --backend-store-uri "sqlite:///$(abspath $(MS_MLFLOW_DIR))/tracking.db" --default-artifact-root "$(abspath $(MS_MLFLOW_DIR))/artifacts"

docker-build:
	docker build -f deployment/Dockerfile -t marketscreener:part1 .
