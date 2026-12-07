import time


class MockReceiver:
    def __init__(self):
        self.received = {}

    def send(self, payload):
        if payload["mode"] != "dry-run" or payload["data_origin"] != "synthetic":
            raise ValueError("Expected locally generated synthetic payload")
        key = tuple(
            payload[field]
            for field in (
                "symbol",
                "timeframe",
                "windowEndTimestamp",
                "modelVersion",
            )
        )
        if payload["status"] == "OK":
            self.received.setdefault(key, payload)
        return 200


def deliver(send, payload, sleep=time.sleep):
    """Bounded retry to a local receiver. A new call reopens the transport."""
    for attempt in range(3):
        try:
            code = send(payload)
            if code not in {500, 502, 503, 504}:
                return code
        except (ConnectionError, TimeoutError):
            code = 503
        if attempt < 2:
            sleep(0.05 * 2**attempt)
    return code
