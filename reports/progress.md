# MarketScreener — часть 1

## Текущий статус

Техническая приёмка части 1 пройдена на синтетических данных. Доступны
генерация и аудит минутных данных, direction-state 1m, локальный dry-run
API, MLflow Tracking и Streamlit replay (**SYNTHETIC ONLY**). Реальный
архив за октябрь 2026 подключён к отдельному локальному аудиту.
Для разметки и обучения пользователь подтвердил гипотезу о времени
закрытия и доступности баров. Проверка внешнего API и сборка Docker
остаются открыты.
Части 2–5 ожидают отдельной команды.

Запуск описан в [README](../README.md), вопросы интеграции собраны в
[open-questions.md](open-questions.md).

## Исходное состояние и план

Прочитаны AGENTS.md, SPEC.md, PROMPT.md, RUNBOOK.md и девять проектных skills.
Исходный git status чистый, репозиторий содержит документы и skills, CSV отсутствуют.

План выполнения

1. Python 3.12, uv, конфиги и структура.
2. Генератор, immutable manifest, отдельные fixtures, аудит.
3. Direction labels с availability и общий 64-барный builder.
4. Хронологический split, baseline, CPU ML, validation, закрытый holdout.
5. Локальный сервис, mock, тесты, инструкции и приёмка.

Первичная проверка среды выявила отсутствие uv и py в PATH, недоступный
Windows alias python.exe и отсутствие Docker в PATH. Запрос curl к PyPI в
sandbox завершился ошибкой Schannel SEC_E_NO_CREDENTIALS. Установка
инструментов в рабочую папку выполнена.

## Выполнение и проверка

| Проверка | Статус | Результат |
|---|---|---|
| Настройка окружения | PASS | uv 0.13.13, переносимый CPython 3.12.16, `uv sync --locked --managed-python`, exit 0 |
| Генерация default и smoke | PASS | `python -m src.data.generate_synthetic` по README, exit 0, 129 600 и 8 640 строк, повторный запуск exit 0 |
| Аудит | PASS | `python -m src.data.audit` по README, exit 0, 129 600 пригодных баров |
| Разметка и признаки | PASS | 129 570 меток, 129 411 окон, пересечение 129 381 строк, после purge/embargo 128 943 |
| Обучение и holdout | PASS | `python -m src.train` и `python -m src.evaluate` по README, exit 0, версия 07d208cd861e44ca00a7 |
| Ruff | PASS | `ruff check .` и `ruff format --check .`, exit 0 |
| Тесты | PASS | `pytest -q --basetemp .cache/test-final`, exit 0, 12 тестов |
| Локальный HTTP | PASS | Uvicorn на loopback, `/health` и `/ready` вернули 200, exit 0 |
| Dry-run default | PASS | SYNTH_A → API → модель → mock, NEUTRAL с confidence 0,81584, повтор DUPLICATE, exit 0 |
| Docker | BLOCKED | Docker отсутствует в PATH. Dockerfile и команды предоставлены |
| Реальная история и внешний harness | BLOCKED | CSV, происхождение RD, семантика времени и контракт организатора ещё отсутствуют |
| Части 2–5 | NOT APPLICABLE | Ожидают отдельной команды |

Команды Python, Ruff и pytest запускались через `uv run --locked`.
Первый `uv sync` успешно установил зависимости, но `uv run` с
интерпретатором WindowsApps завершился с exit 2. Переносимый интерпретатор
устранил сбой. Первый Ruff завершился с exit 1 из-за лишнего импорта.
Первый pytest завершился с exit 1: путь из PYTEST_ADDOPTS потерял часть
абсолютного пути Windows. Повтор с явным относительным `--basetemp`
прошёл. Диагностическое чтение model manifest через Windows PowerShell
`ConvertFrom-Json` отвергло пустой JSON-ключ счётчика размеченных строк.
Python успешно прочитал manifest, загрузил модель и подтвердил SHA-256
исходных файлов. При тестах остаются два предупреждения зависимостей
Starlette/AnyIO и scikit-learn/SciPy.

После исправления lint и граничного случая аудита модель пересобрана с
теми же параметрами. Macro F1 и coverage повторились. Настройки не
менялись по holdout. На validation зафиксированы порог правила 0,002,
порог confidence 0,4 и подтверждение в одно окно. Основной synthetic
holdout дал 0,4502 для правила и 0,2483 для CatBoost.

Техническая приёмка части 1 на synthetic пройдена. Следующий шаг после
поставки реальной истории — подтвердить открытые вопросы и отдельно
повторить audit, обучение и holdout. Интеграционная приёмка зависит от
harness организатора.

## Команды GNU Make

В AGENTS.md добавлено требование сопровождать реализованные этапы
целями корневого Makefile. README описывает отдельные операции,
пайплайн, проверки и запуск API.

- PASS · GNU Make 4.4.1 на Windows, `make help` и `make setup`, exit 0.
- PASS · `make -j 4 pipeline PROFILE=smoke`, exit 0. SYNTHETIC ONLY:
  аудит 8 640 строк, обучение и holdout из 1 509 прогнозов.
- PASS · `make check`, exit 0, Ruff и 12 тестов. `make smoke`, exit 0,
  три интеграционных теста.
- PASS · `make serve PROFILE=smoke PORT=18766`. Оба HTTP-эндпоинта
  `/ready` и `/health` ответили 200. Вспомогательный `taskkill /T`
  получил Access denied в sandbox. После завершения командной сессии
  процессы проверки отсутствовали.
- PASS · `make -n docker-build`, exit 0. Реальная сборка BLOCKED:
  Docker отсутствует в PATH.

## MLflow Tracking

MLflow 3.18.0 зафиксирован в `uv.lock` в группе `train`. Обучение и
holdout привязаны к одному локальному запуску через `mlflow-run.json`.
SQLite и файловое хранилище расположены в `.mlflow/`. Телеметрия
отключена. Группа `train` исключена из inference-контейнера.

- PASS · `uv sync` и `make check`, exit 0. Ruff и 13 тестов, включая
  проверку параметров, метрик, артефактов и повторной оценки в одном run.
- PASS · `make pipeline PROFILE=smoke`, exit 0. SYNTHETIC ONLY, run
  `fe0bcc4cd5724c02881638a67d1d86b5`. Зарегистрированы обучение и holdout.
- PASS · `make evaluate`, exit 0. Существующий основной артефакт и
  сохранённый holdout зарегистрированы в run
  `1057da90efc14180a4efbb9a928a4915` без переобучения. CatBoost macro
  F1 остался 0,2483.
- PASS · `make mlflow MLFLOW_PORT=18950` на loopback. Проверены HTTP
  200 для UI и health, извлечение run, метрики CatBoost и списка
  артефактов holdout через API. Встроенный исполнитель MLflow jobs
  на Windows недоступен. Трекинг и API работают.

## Streamlit replay

Добавлен локальный режим визуализации `make dashboard`. Каждый тик
передаёт в тот же сервис окно из 64 закрытых баров и использует время
закрытия текущей свечи для проверки свежести. Свечи, вероятности,
состояние и статус отображаются по мере поступления ответов.
Источник и модель сверяются по SHA-256. Режим **SYNTHETIC ONLY**.

- PASS · `uv sync --group dashboard`, установка Streamlit 1.68.0 и lockfile.
- PASS · Ruff и `uv run --locked --group dashboard pytest -q --basetemp .cache/test-dashboard`,
  14 тестов. Проверены пошаговый replay, граница данных и сохранение
  последнего результата после завершения.
- PASS · Streamlit AppTest проверил оба графика, шаг, старт и паузу,
  выбор инструмента и сброс. Первый запуск тестового скрипта не нашёл
  кнопку по кириллической подписи при передаче через PowerShell;
  тест с обращением к элементам по позиции прошёл.
- PASS · `make dashboard PROFILE=smoke DASHBOARD_PORT=18501`.
  HTTP health вернул 200, Chrome отобразил страницу и продвинул
  воспроизведение с первого до четвёртого бара одним включением таймера.
  Предварительные попытки browser-сценария прерывались при подключении
  CDP и поиске элемента до завершения отрисовки.

- PASS · Однострочный запуск через uv без аргументов приложения
  автоматически выбирает smoke-модель и подбирает CSV по её manifest
  аудита. Streamlit AppTest подтвердил отрисовку метрик и двух графиков.

## Подключение реального архива

- Изучены `data/README.md`, download manifest, SHA-256 inventory и CSV.
- PASS · `uv run --locked python -m src.data.audit_raw` и
  `make audit-raw`, обе команды завершились с exit 0.
  Проверены 5 698 CSV, 243 инструмента, 8 184 077 строк, 26 дат.
  Внутренние разрывы совпали со сводкой поставки. Дубликатов и
  структурно невалидных строк нет.
- PASS · Ruff и pytest, 15 тестов. Новый тест проверяет переносимость
  путей, сохранение исходника, разрыв и отказ при несовпадении SHA-256.
- BLOCKED · Метки, обучение и replay на реальном архиве. Следующий шаг —
  получить подтверждение timestamp и времени доступности OHLCV/RD.

[Отчёт по реальному архиву](data-audit-real-2026-10.md)

## Разметка и обучение на реальной истории

- 2026-12-09 · Пользователь подтвердил рабочую гипотезу: timestamp —
  закрытие бара и момент доступности OHLCV/RD. Контракт привязан к
  SHA-256 списка файлов октября 2026.
- PASS · Аудит по контракту, подготовка 8 163 338 меток и 8 057 494
  окон признаков, `make train-real`. Образцы через разрывы исключены.
  Проверены границы purge и embargo на model manifest.
- PASS · `make evaluate-real`, exit 0. CatBoost macro F1 0,3901
  на 1 957 837 прогнозах. MLflow run
  `8aa8ec22c2e44739941f11e1f11b811f`.
- PASS · `make replay-real`, exit 0. Вероятности на первом реальном
  holdout-окне совпали с сохранённым прогнозом.
- PASS · `make check`, exit 0, Ruff и 15 тестов. Первая попытка
  `uv lock --offline` не разрешила uncached watchdog. Lockfile
  обновлён через `uv lock`.
- BLOCKED · Внешний API и динамический RD. Следующий шаг при поставке
  harness — сверить доступность баров и происхождение RD. Части 2–5
  остаются за пределами работ.

[Отчёт по holdout](evaluation-real-2026-10.md)

## Границы минутной свечи

- 2026-12-10 · В README описаны O и C. Для CSV октября сохранена
  ранее подтверждённая привязка timestamp к C и доступность OHLCV/RD на C.
- PASS · `make lint replay-real`, exit 0. Replay показывает время
  открытия первой и последней свечей. Закрытие последней свечи на
  60 000 мс позже её открытия, вероятности совпали с holdout.

## Проверка перед коммитом

- Правила `.gitignore` для `data/` и `artifacts/` ограничены корнем.
  Исходники `src/data/` и шаблон `deployment/.env.example` видны Git.
  CSV, модели, локальный MLflow и файлы `.env` игнорируются.
- Первый `ruff format --check .` после правки `.gitignore` обнаружил
  два ранее исключённых Python-файла. После форматирования прошли
  `ruff check .`, `ruff format --check .` и
  `pytest -q --basetemp .cache/test-commit` через uv.
  Итог: 14 тестов прошли, три предупреждения зависимостей.

## 2026-12-12 · Блокнот части 1

- Добавлен `part-1.ipynb` для реального архива октября. Источник метрик —
  локальный эксперимент `d92116b2be511891f878`, data_origin=real.
- PASS · `make notebook RUN=` и выполнение отдельных ячеек в общем
  пространстве Python завершились с кодом 0. Использованы локальные
  GNU Make, Python 3.12.16 и зависимости из .venv через PYTHONPATH.
  В sandbox штатный запуск .venv через WindowsApps недоступен.
- Проверены совпадение признаков, временные границы, версии модели
  и replay окна 0G на 22 октября 01:03 UTC. Вывод графиков отключён
  бэкендом Agg. Ruff check и format --check прошли.
- Полное переобучение и интерфейс Jupyter не запускались. Следующая
  проверка при обновлении архива — полный запуск с REBUILD=True после
  подтверждения контракта поставки. Live API остаётся открытым вопросом.

## 2026-12-12 · Контроль результатов части 1

- [Единый документ](results-control.md) сопоставляет шесть критериев
  с доказательствами для версии 7674c2d. Метрики взяты из локального
  evaluation.json реальной модели. Доставка проверена на synthetic.
- PASS · В локальном Python 3.12 с зависимостями .venv выполнены
  `python -m pytest -q --basetemp .cache/control-7674c2d` (15 тестов,
  3 предупреждения), `ruff check .`, `ruff format --check .` и
  `python -m src.replay_real --model-dir artifacts/real/2026-10`.
  Коды выхода 0. Локальные ссылки и SHA-256 модели сверены.
- Остаются проверка чистого CPU-запуска и согласованная передача комплекта.
  Внешние права доступа не проверялись. Публикации не было.

## 2026-12-12 · Презентация методики разметки

- По запросу пользователя подготовлены `reports/presentations/methodology.pptx`
  и `reports/presentations/methodology.pdf`: 10 слайдов о direction-state 1m,
  H=10, deadband=0,001, persistence=0,7, GAP/TAIL, availability, causal features,
  purge/embargo и оценке. Учебный пример явно отделён от реальных котировок.
- Источники: текущие исходники, конфигурация и отчёты реального запуска.
  Обучение и оценка повторно не запускались; CSV и модели не включены.
- PASS · XML всех частей PPTX разобран стандартным парсером; 10 слайдов.
  Проверены иллюстрированная раскладка и размеры текстов. `pdfinfo` подтвердил
  10 страниц 960×540 pt. PDF создан из растрового рендера той же раскладки.
- Ограничения проверки: установка python-pptx не прошла из-за DNS; PPTX
  создан средствами стандартной библиотеки Python на базе оформления
  существующей презентации. LibreOffice headless завершился с exit 1
  в sandbox, поэтому визуальное открытие PPTX в Office не проверено.
  Существующие `reports/part-1.pptx` и изменения блокнота сохранены.
