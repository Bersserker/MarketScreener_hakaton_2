---
name: decision-fusion
description: "Объединение direction и turn только после готовности предыдущих частей."
---
# decision-fusion

Rule-based baseline с явными конфликтами и abstention, затем простой классификатор. Не превращай NO_TURN в BUY/SELL. Decision target отдельно определить и согласовать; не выдавать правило за ground truth. Входы temporal OOF / earlier-only, базовый preprocessing и thresholds тоже обучены ранее; сохрани provenance fold/model/trained_until. Cross-TF as-of join backward по available timestamp, без незакрытых баров; stale/missing -> abstain. Внешний BUY/SELL/no signal; сравни с direction, turn и rule fusion на общих периодах по согласованному target, false decisions, coverage, lag. Backtest только offline по согласованию, не доказательство прибыльности. Dry-run mock only.
