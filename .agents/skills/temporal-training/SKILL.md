---
name: temporal-training
description: "Хронологическое обучение, baseline, holdout и модельные manifests."
---
# temporal-training

Зафиксируй общие UTC cutoffs train/val/test до оценки, per-symbol порядок; purge samples, чьи label availability пересекают следующую границу, embargo явно обоснуй по горизонту и overlap. Не random split. Majority на train, causal rule-based (например прошлый 10-bar return с deadband), sklearn baseline и CatBoost CPU либо HistGradientBoosting; одинаковые eligible samples. Валидация для thresholds, class weights и hysteresis; не меняй после test. Report per-class precision/recall/F1/support, confusion matrix, macro F1, coverage, по периодам и инструментам, run lengths, false switches (определи сопоставление переходов), lag относительно reference transitions, abstention. Для turn event matching one-to-one с фиксированным tolerance, false-turn rate и misses. Отдельно raw и stabilized predictions, не смешивай NEUTRAL с no-signal. Manifest: dataset hash, git revision, TF, config, seed, split, versions, label mapping, schema, artifact hash; load только trusted artifact. Отрицательный результат допустим. Отчёт и model-card, команды воспроизведения. При малом support не утверждай надёжность.

На synthetic выполняй тот же temporal split и реальные эксперименты; метрики и artifacts маркируй synthetic, не оптимизируй генератор по test, не переносить thresholds автоматически на реальные данные.
