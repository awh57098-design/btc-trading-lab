from threading import Lock
from time import monotonic

from dynamodb_candles import load_candles

REFRESH_SECONDS = 300
_lock = Lock()
_candles = None
_refresh_at = 0.0


def get_candles():
    global _candles, _refresh_at

    with _lock:
        if _candles is None or monotonic() >= _refresh_at:
            candles = load_candles()
            if len(candles) < 62:
                raise RuntimeError("모의매매에 필요한 DynamoDB 일봉이 부족합니다.")

            _candles = tuple(candles)
            _refresh_at = monotonic() + REFRESH_SECONDS

        return _candles
