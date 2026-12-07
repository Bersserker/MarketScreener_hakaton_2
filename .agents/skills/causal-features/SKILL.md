---
name: causal-features
description: "Построение и тестирование одинаковых offline/online причинных признаков."
---
# causal-features

Используй только rd_value, open, high, low, close, volume и подтверждённые timestamps. Для 1m один builder принимает 64 закрытые строки; признаки returns 1/5/10/20, rolling volatility, slope, candle range/body, volume ratios, RD change/rolling stats с окнами <=64. Защити нулевые знаменатели и missing; не используй centered windows, negative shift, bfill, глобальные fitted stats. По каждому symbol отдельно. Обучаемый preprocessing fit только train. Manifest feature-schema.json: порядок, dtype, версия, lookback, missing policy. Тест prefix invariance (изменение будущего не меняет прошлое), symbol isolation, offline/online parity, исключение signal_barrier, warmup/gaps; проверяй доступность закрытия.
