from src.data.generate_synthetic import COLUMNS
from src.features.direction import LOOKBACK


def ready_envelope(rows):
    times = rows.timestamp.astype(int).tolist()
    return {
        "timeframe": "1m",
        "lookbackSteps": LOOKBACK,
        "featureColumns": COLUMNS,
        "generatedAt": times[-1],
        "items": [
            {
                "symbol": str(rows.symbol.iloc[-1]),
                "state": "READY",
                "reason": None,
                "pointCount": len(rows),
                "timestamps": times,
                "windowStartTimestamp": times[0],
                "windowEndTimestamp": times[-1],
                "features": rows[COLUMNS].to_numpy().tolist(),
            }
        ],
    }
