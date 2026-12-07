---
name: data-audit
description: "Аудит исходных CSV MarketScreener, manifest и проверка качества перед ML."
---
# data-audit

Проверь поля, типы, timestamp UTC ms, symbol, OHLCV invariants, finite, volume, дубликаты ключа, порядок, gaps по инструменту, распределения и coverage. Не предполагается круглосуточная торговля без подтверждения календаря. Уточни timestamp open/close semantics. Различай статические CSV и dynamic RD. Сохрани SHA-256, размер, имена, периоды и provenance в manifests/dataset-manifest.json; отчёт reports/data-audit.md с причинами исключений. Не исправляй raw. signal_barrier только отдельный аудит, далее allowlist полей. Тесты: malformed CSV, duplicates, gaps, nonfinite, RD source mismatch. Без CSV — fixture-only, без вымышленного manifest реальных данных.

Если реальных CSV нет, сначала $synthetic-data; аудитируй созданный набор как synthetic, не создавай manifest якобы реального источника.
