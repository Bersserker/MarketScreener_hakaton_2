---
name: timeframe-aggregation
description: "Агрегация 1m в старшие TF и online восстановление для этапов 2 и 4."
---
# timeframe-aggregation

UTC intervals с явно согласованными timestamp semantics; OHLCV first/max/min/last/sum, RD first/max/min/last -> rd_open/high/low/close; rd_value=rd_close если schema фиксирует. Expected counts 5/15/60/240/1440 для непрерывных UTC интервалов; календарные исключения только подтверждённые. Дубликаты, gaps, incomplete отмечай и не выдавай прогноз. Сохрани manifest производных данных. Online aggregator тот же алгоритм, буфер истории, persistent state SQLite, backfill interface fixture, restart/replay parity, закрытие периода и warmup; 64 минут недостаточно. Рассчитай потребность в истории по TF/lookback. Не угадывай endpoint. Отдельный artifact/metrics по TF и comparable holdout; укажи coverage, support и недостаток данных.
