# MarketScreener — direction-state 1m

[Контроль результатов части 1 и чек-лист сдачи](reports/results-control.md)

**Реальная история октября 2026 · локальный dry-run. Демо Streamlit — synthetic.**

Часть 1 строит состояния `SELL_HOLD`, `NEUTRAL` и `BUY_HOLD` на минутных
закрытых барах. Рабочий контур включает генерацию, аудит, разметку,
обучение, holdout и локальный dry-run. Реальная история октября 2026
обрабатывается отдельно. Streamlit-демо использует synthetic.

## Блокнот части 1

[part-1.ipynb](part-1.ipynb) последовательно показывает аудит, разметку,
признаки, разбиение, обучение, оценку и повтор прогноза. Из корня проекта
запустите `uv run --locked --with jupyterlab jupyter lab part-1.ipynb`
и выберите Run All. Для проверки без интерфейса используйте `make notebook`.

Нужны локальные CSV октября и готовые файлы `artifacts/real/2026-10`.
Если модели ещё нет, при наличии архива и исходных манифестов задайте
`REBUILD = True` в первой ячейке кода. Полный запуск обновляет производный
аудит, обучает модель в новом каталоге и сохраняет оценку в локальном MLflow.
Перед публикацией очищайте вывод ячеек с данными архива.

## Структура `data/`

```text
data/
├── README.md                                # описание поставки
├── raw/marketscreener/
│   └── YYYY-MM-DD/SYMBOL.csv                 # исходный CSV инструмента за сутки
├── manifests/
│   ├── 2026-10-download-manifest.json        # журнал выгрузки
│   ├── 2026-10-sha256sums.txt                # SHA-256 исходных CSV
│   └── 2026-10-verification.json             # сводка проверки из поставки
├── derived/
│   ├── real/2026-10/
│   │   ├── dataset-manifest.json             # manifest после локальной сверки
│   │   └── audit.json                        # качество и покрытие архива
│   └── synthetic/<dataset_id>/
│       ├── bars.csv                          # строки после аудита
│       └── audit.json                        # отчёт синтетического аудита
└── synthetic/<dataset_id>/market_1m.csv      # результат генерации
```

`raw/` и `data/manifests/` поставляются вместе с архивом. Пайплайн
создаёт `derived/` и `synthetic/` по мере запуска соответствующих задач.
Манифесты синтетических наборов лежат в корневом `manifests/synthetic/`.
Весь каталог `data/` локальный и исключён из Git.

## Реальный архив

Для проверки из корня проекта:

```powershell
uv run --locked python -m src.data.audit_raw --data-root data --month 2026-10 --contract configs/marketscreener-2026-10-contract.json
```

Эквивалентная команда — `make audit-raw`. Результаты записываются в
`data/derived/real/2026-10/`. Там находятся проверенный
`dataset-manifest.json` и `audit.json` со сводкой и покрытием по
инструментам. Исходные CSV и манифесты поставки читаются без изменений.
Разрывы внутри суток и между файлами учитываются отдельно.
[Результаты аудита](reports/data-audit-real-2026-10.md)

У каждой минутной свечи есть начало (открытие, O) и конец (закрытие, C).
Между ними ровно 60 000 мс. Поля OHLC `open` и `close` содержат цены
на этих границах. Поле CSV `timestamp` содержит время свечи в Unix ms UTC.

Для этой поставки действует подтверждённая пользователем рабочая
гипотеза `timestamp = C`. Поэтому `O = timestamp − 60 000`, а OHLCV/RD
используются начиная с C. Гипотеза привязана к SHA-256 списка файлов.
Доступность данных в будущем live API и сопоставимость динамического RD
остаются открытыми вопросами.

```sh
make pipeline-real
```

Для Windows PowerShell после аудита через uv:

```powershell
uv run --locked python -m src.train_real --manifest data/derived/real/2026-10/dataset-manifest.json --config configs/direction-real.yaml --output artifacts/real/2026-10
uv run --locked python -m src.evaluate --output artifacts/real/2026-10
uv run --locked python -m src.replay_real --model-dir artifacts/real/2026-10
```

Результаты сохраняются в `artifacts/real/2026-10/` и локальном
эксперименте MLflow `direction-1m-real`. Пороговые параметры
подбираются на validation. Для CPU используется каждая восьмая
допустимая train-строка по инструменту. Validation и test обрабатываются
целиком. Для нового запуска укажите свежий каталог через
`REAL_OUTPUT` или `--output`, чтобы сохранить предыдущую оценку.
`make replay-real` восстанавливает первое окно holdout из проверенных
CSV и сверяет вероятности модели с сохранённой оценкой локально. Время
открытия первой и последней свечей указано в `firstBarOpenTimestamp` и
`lastBarOpenTimestamp`. `windowEndTimestamp` — время закрытия последней свечи.
[Результаты holdout](reports/evaluation-real-2026-10.md)

## Воспроизведение

Нужны GNU Make, Python 3.12 и uv. Зависимости зафиксированы в `uv.lock`.
Из корня репозитория:

```sh
make help
make setup
make pipeline
make check
make smoke
```

`make pipeline` последовательно выполняет `make synthetic`, `make audit`,
`make train` и `make evaluate`. Каждую операцию можно запустить отдельно.
`make evaluate` читает сохранённые holdout-прогнозы. Синтетический профиль
выбирается через `PROFILE`. Например, `make pipeline PROFILE=smoke` пишет
артефакты в `artifacts/synthetic/smoke`. Параметры `UV`,
`SYNTHETIC_CONFIG`, `DIRECTION_CONFIG`, `OUTPUT` и `PYTEST_ARGS`
поддерживают переопределение. ID вычисляется по конфигу и профилю.

### MLflow Tracking

`make setup` устанавливает MLflow из зафиксированной группы `train`.
`make train` создаёт запуск в локальном эксперименте
`direction-1m-synthetic`. `make evaluate` добавляет holdout-метрики и
полный отчёт в тот же запуск по ссылке `mlflow-run.json` рядом с моделью.
Для ранее обученной модели без этой ссылки команда оценки создаёт запись
из сохранённых артефактов и прогнозов.

```sh
make pipeline PROFILE=smoke
make mlflow
```

Интерфейс доступен по адресу `http://127.0.0.1:5000`. Порт меняется через
`make mlflow MLFLOW_PORT=5001`. Метаданные хранятся в
`.mlflow/tracking.db`, копии модели, manifests, сводка аудита и отчёт
об оценке — в `.mlflow/artifacts`. При переопределении `MS_MLFLOW_DIR`
используйте один и тот же каталог для обучения, оценки и запуска интерфейса.
В MLflow видны SHA-256 датасета и модели, параметры модели и split,
validation macro F1, holdout macro F1 и coverage для всех методов.
Локальные запуски помечены **SYNTHETIC ONLY**. Телеметрия отключена.
Inference-контейнер устанавливает зависимости без группы `train`.

Эквивалентные команды uv для PowerShell:

```powershell
uv sync --locked
uv run --locked python -m src.data.generate_synthetic --config configs/synthetic.yaml
uv run --locked python -m src.data.generate_synthetic --config configs/synthetic.yaml --profile smoke

$id = "ce800faef3971e68"
$csv = "data/synthetic/$id/market_1m.csv"
$manifest = "manifests/synthetic/$id/dataset-manifest.json"
$out = "artifacts/synthetic/default"
uv run --locked python -m src.data.audit --origin synthetic --csv $csv --manifest $manifest --output "data/derived/synthetic/$id"
uv run --locked python -m src.train --origin synthetic --config configs/direction.yaml --csv $csv --manifest $manifest --output $out
uv run --locked python -m src.evaluate --output $out
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q
```

Двухдневный smoke использует ID `3bdc5b4a54a01b32` и подходит для
отдельного запуска с собственным каталогом артефактов. Профиль `long`
задаётся числом суток в конфиге. Достаточность истории для 1D требует отдельной
проверки. ID меняется при изменении параметров или версии генератора.
Генератор печатает фактические пути CSV и manifest.

В рабочей среде Windows использовался переносимый Python 3.12.16 через
`UV_PYTHON_INSTALL_DIR` и отдельное окружение `UV_PROJECT_ENVIRONMENT`.
Обычный запуск выше предполагает доступный интерпретатор Python 3.12 или
возможность его установки через uv.

## Визуализация инференса

```sh
make pipeline PROFILE=smoke
make dashboard PROFILE=smoke
```

Откройте `http://127.0.0.1:8501`. Если модель и CSV уже подготовлены,
достаточно второй команды. Без `PROFILE` используется основной набор.
Порт можно изменить через `DASHBOARD_PORT`. Streamlit устанавливается
из отдельной группы `dashboard` при запуске этой цели.

### Windows PowerShell без Make

Из корня репозитория запустите Streamlit одной командой. Панель сама
подберёт CSV и manifest для модели в `artifacts/synthetic/smoke`.

```powershell
uv run --locked --group dashboard python -m streamlit run src/dashboard/app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Если CSV или модель ещё отсутствуют, подготовьте их и повторите запуск:

```powershell
uv run --locked python -m src.data.generate_synthetic --config configs/synthetic.yaml --profile smoke
uv run --locked python -m src.train --origin synthetic --config configs/direction.yaml --csv data/synthetic/3bdc5b4a54a01b32/market_1m.csv --manifest manifests/synthetic/3bdc5b4a54a01b32/dataset-manifest.json --output artifacts/synthetic/smoke
```

Экран начинает replay с первого окна после границы holdout и embargo.
Выберите инструмент и включите автовоспроизведение или нажимайте
«Следующий бар». «С начала» сбрасывает позицию и состояние подтверждения.
При каждом шаге локальный сервис получает окно из 64 закрытых баров,
а интерфейс обновляет свечи, вероятности, прогноз и статус.
**SYNTHETIC ONLY**. Исторический replay обновляется на экране в реальном
времени, используя время закрытия свечи в качестве часов инференса.

## Локальный сервис

```sh
make serve
make serve PROFILE=smoke PORT=8001
```

`make serve` выбирает каталог артефактов по профилю или использует
`MS_MODEL_DIR`, если он задан. Эквивалентный запуск из PowerShell:

```powershell
$env:MS_MODEL_DIR = "artifacts/synthetic/default"
$env:MS_STATE_PATH = "direction.sqlite"
uv run --locked uvicorn src.service.app:from_env --factory --host 127.0.0.1 --port 8000
```

`GET /health` проверяет процесс, `GET /ready` — загрузку артефакта и схемы.
`POST /infer` принимает локальный envelope 1m. Для исторических окон smoke-тест
подставляет время fixture через injectable clock. На живом локальном сервере
историческое окно получит `STALE`.

```powershell
uv run --locked pytest -q tests/integration
make docker-build
docker run --rm -p 127.0.0.1:8000:8000 --mount "type=bind,source=$PWD/artifacts/synthetic/default,target=/models,readonly" --mount "type=volume,source=marketscreener-state,target=/state" marketscreener:part1
```

Для обновления подготовьте новый каталог артефактов и проверьте его на
fixtures. Сохраните прежний каталог, переключите `MS_MODEL_DIR`, перезапустите
сервис и проверьте `/ready`. Для отката восстановите прежний путь и
перезапустите сервис. Сохраните SQLite между запусками, чтобы прежние ключи
дедупликации сохранялись для каждой версии. Загружайте только доверенные
локальные артефакты.

Описание данных, оценка и интеграция — в [reports](reports/).
Текущий статус и результаты проверок — в [журнале проекта](reports/progress.md).
