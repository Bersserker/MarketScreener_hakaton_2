---
name: inference-service
description: "Локальный inference API, fixtures, mock transport и отказоустойчивость."
---
# inference-service

Проверь envelope timeframe, lookbackSteps, featureColumns, generatedAt, items; item symbol/state/reason/point count/window bounds/features. Только READY [64][6] в порядке rd_value,open,high,low,close,volume oldest-first. Не выводи continuity из одних границ; если per-row timestamps не предоставлены, требуй подтверждённую гарантию API либо отклоняй в строгом режиме. Проверяй finite, schema/model compatibility, freshness по injectable clock, closed bars. Internal output: symbol, TF, windowEndTimestamp, createdAt, schema/model versions, prediction, probabilities/confidence, status, processing id; price last valid close, rating не вход; platform signal/source/rating/auth не угадывай. Direction/turn independent. Дедуп key symbol+TF+windowEndTimestamp+model_version, атомарное хранение состояния; повтор не создаёт новый сигнал. Retry bounded backoff только transient errors; 4xx без retry. SQLite persistence/restart, structured logs без секретов, /health /ready, Docker и env example, rollback manifests. Fixture -> shared builder -> loaded artifact -> mock receiver; no-signal при WARMUP/stale/invalid/missing/model error/low confidence/duplicate. Никогда не отправляй ордера или production requests.

Synthetic artifacts допускаются только в локальном dry-run; origin в результате, запрет внешней доставки.
