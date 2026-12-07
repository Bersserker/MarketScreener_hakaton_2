from copy import deepcopy


def negative_windows(ready):
    variants = {
        name: deepcopy(ready)
        for name in (
            "gap",
            "duplicate",
            "shuffled",
            "nan",
            "stale",
            "invalid_ohlc",
            "warmup",
            "unclosed",
        )
    }
    items = {name: value["items"][0] for name, value in variants.items()}
    items["gap"]["timestamps"][7] += 1
    items["duplicate"]["timestamps"][7] = items["duplicate"]["timestamps"][6]
    times = items["shuffled"]["timestamps"]
    times[6], times[7] = times[7], times[6]
    items["nan"]["features"][7][0] = float("nan")
    items["invalid_ohlc"]["features"][7][2] = 0
    items["warmup"].update(state="WARMUP", reason="insufficient_history")
    variants["unclosed"]["generatedAt"] -= 1
    return variants
