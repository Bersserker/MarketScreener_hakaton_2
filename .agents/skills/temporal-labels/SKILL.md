---
name: temporal-labels
description: "Генерация исторических direction и turn labels с контролем доступности и горизонта."
---
# temporal-labels

Direction: предложи baseline H=10, r_k=close[t+k]/close[t]-1; BUY если r_H>delta и доля r_k>delta не ниже p; SELL симметрично; иначе NEUTRAL. delta=0.001 и p=0.7 лишь стартовые гипотезы; зафиксируй до test, проверь чувствительность на train/val, не сравнивай разные targets как одну задачу. Окно будущих баров непрерывно; последние H и gap-crossing samples не размечай, укажи причины. label_available_timestamp=close time t+H. Turn (только этапы 3–4): локальный экстремум t в 3+3, предшествующее движение и подтверждённое обратное движение; порог 0.65 умножить на явно выбранный causal rolling scale (например median absolute close changes за 32 бара до t); документируй единицы и tie policy. События минимум через 4 бара, детерминированный chronological suppression без ретроспективной замены; если алгоритм требует больше будущего, увеличь availability. TURN_DOWN=-1, NO_TURN=0, TURN_UP=1. Событие t и подтверждение t+3 различать. Отдельные labels, event/availability timestamps, исключения и manifests/label-definition.json. Тесты на растущих, падающих, плоских, шумных рядах, gaps и границах символов.
