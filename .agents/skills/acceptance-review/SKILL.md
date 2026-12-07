---
name: acceptance-review
description: "Проверка критериев сдачи каждой части, тестов, артефактов и воспроизводимости."
---
# acceptance-review

Сверь SPEC.md и текущий этап. Проверь README, pyproject/lock, configs, src/data labels features train evaluate infer, service transport deployment, tests fixtures, manifests dataset/feature/label/model, reports audit/evaluation/model-card/integration, artifacts (или согласованное место). Проверь causal tests, split overlap, label availability, forbidden-column invariance, model load, parity, gaps, stale, WARMUP, invalid, duplicates/restart, no-signal, deterministic fixture run. Для TF закрытие/aggregation/backfill/restart; для decision OOF provenance. Запусти реально доступные команды, зафиксируй exit codes и результаты. Различай PASS/FAIL/BLOCKED/NOT APPLICABLE; fixture-only не заменяет holdout. Напиши reports/progress.md и список blockers, не объявляй production compatibility без harness организатора.

Проверь генератор, детерминизм, provenance, отдельные synthetic artifacts и реальные exit codes. Различай synthetic holdout (техническая проверка) и real holdout (BLOCKED до получения данных).
