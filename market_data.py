import json
from datetime import datetime, timezone
from threading import Lock
from time import monotonic, time
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def fetch_rows(path, **params):
    url = "https://api.upbit.com/v1/" + path + "?" + urlencode({"market": "KRW-BTC", **params})
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=5) as response:
        rows = json.load(response)
    if not rows or any(row["market"] != "KRW-BTC" for row in rows):
        raise ValueError("BTC/KRW market data unavailable")
    return rows


def minute_candles(count):
    now = int(time() * 1000)
    result = []
    for row in reversed(fetch_rows("candles/minutes/1", count=count + 1)):
        stamp = datetime.fromisoformat(row["candle_date_time_utc"]).replace(tzinfo=timezone.utc)
        end = int(stamp.timestamp() * 1000) + 60_000
        if end <= now:
            result.append({
                "end": end, "open": int(row["opening_price"]), "high": int(row["high_price"]),
                "low": int(row["low_price"]), "close": int(row["trade_price"]),
            })
    return result[-count:]


def volume_profile(trades):
    prices = [int(row["trade_price"]) for row in trades]
    low, high = min(prices), max(prices)
    width = max(1000, ((high - low) // 10_000 + 1) * 1000)
    start = low // width * width
    bins = {}
    for price, row in zip(prices, trades):
        level = start + ((price - start) // width) * width
        bins[level] = bins.get(level, 0.0) + float(row["trade_volume"])
    return [
        {"low": level, "high": level + width, "volume": bins[level]}
        for level in sorted(bins, reverse=True)
    ]


def add_averages(candles):
    for index, candle in enumerate(candles):
        for window in (5, 20):
            period = candles[max(0, index + 1 - window):index + 1]
            complete = len(period) == window and candle["end"] - period[0]["end"] == (window - 1) * 60_000
            candle[f"ma{window}"] = sum(row["close"] for row in period) / window if complete else None
    return candles


_lock = Lock()
_chart = None
_refresh_at = 0.0


def chart_data():
    global _chart, _refresh_at
    with _lock:
        if monotonic() >= _refresh_at:
            _refresh_at = monotonic() + 30
            _chart = None
            candles = add_averages(minute_candles(139))[-120:]
            if not candles:
                raise ValueError("Completed candles unavailable")
            trades = fetch_rows("trades/ticks", count=500)
            _chart = {
                "candles": candles, "profile": volume_profile(trades), "trade_count": len(trades),
                "profile_at": int(trades[0]["timestamp"]),
                "recent_trades": [
                    {"price": int(row["trade_price"]), "size": float(row["trade_volume"]),
                     "time": int(row["timestamp"]), "side": row["ask_bid"]}
                    for row in trades[:12]
                ],
            }
        return _chart



_book_lock = Lock()
_book = None
_book_refresh_at = 0.0


def order_book():
    global _book, _book_refresh_at
    with _book_lock:
        if monotonic() >= _book_refresh_at:
            _book_refresh_at = monotonic() + 10
            _book = None
            request = Request(
                "https://api.upbit.com/v1/orderbook?markets=KRW-BTC&count=6",
                headers={"Accept": "application/json"},
            )
            with urlopen(request, timeout=5) as response:
                row = json.load(response)[0]
            if row["market"] != "KRW-BTC" or not row["orderbook_units"]:
                raise ValueError("BTC/KRW order book unavailable")
            levels = [
                {key: level[key] for key in ("ask_price", "ask_size", "bid_price", "bid_size")}
                for level in row["orderbook_units"][:6]
            ]
            _book = {"levels": levels, "time": int(row["timestamp"])}
        return _book
