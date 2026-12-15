import json
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from desk_engine import MARKETS, PRICE, COIN, Depth, Quote


def fetch(path, **params):
    url = "https://api.upbit.com/v1/" + path + "?" + urlencode(params)
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=4) as response:
        return json.load(response, parse_float=Decimal)


def fetch_quotes(symbols):
    rows = fetch("ticker", markets=",".join(sorted(symbols)))
    return {
        row["market"]: Quote(row["market"], int(row["trade_price"] * PRICE),
                             int(row["trade_timestamp"]), float(row["signed_change_rate"]), float(row["high_price"]), float(row["low_price"]), float(row["acc_trade_price_24h"]))
        for row in rows if row["market"] in symbols
    }


def fetch_books(symbols):
    rows = fetch("orderbook", markets=",".join(sorted(symbols)), count=15)
    books = {}
    for row in rows:
        if row["market"] not in symbols or not row["orderbook_units"]:
            continue
        levels = row["orderbook_units"]
        books[row["market"]] = Depth(
            int(row["timestamp"]),
            tuple((int(level["ask_price"] * PRICE), int(level["ask_size"] * COIN)) for level in levels),
            tuple((int(level["bid_price"] * PRICE), int(level["bid_size"] * COIN)) for level in levels),
        )
    return books


_quote_lock = Lock()
_book_lock = Lock()
_chart_locks = {symbol: Lock() for symbol in MARKETS}
_quotes = {}
_books = {}
_refresh_at = 0
_book_refresh_at = 0
_charts = {}


def quotes():
    global _quotes, _refresh_at
    with _quote_lock:
        if monotonic() >= _refresh_at:
            _refresh_at = monotonic() + 5
            _quotes = {}
            _quotes = fetch_quotes(MARKETS)
        return _quotes


def book(market):
    global _books, _book_refresh_at
    with _book_lock:
        if monotonic() >= _book_refresh_at:
            _book_refresh_at = monotonic() + 3
            _books = {}
            _books = fetch_books(MARKETS)
        return _books.get(market)


def profile(trades):
    prices = [int(row["trade_price"] * PRICE) for row in trades]
    low, high = min(prices), max(prices)
    width = max(1, (high - low + 9) // 10)
    start = low // width * width
    levels = defaultdict(Decimal)
    for price, row in zip(prices, trades):
        group = start + ((price - start) // width) * width
        levels[group] += row["trade_volume"]
    return [{"low": group / PRICE, "high": (group + width) / PRICE, "volume": float(levels[group])}
            for group in sorted(levels, reverse=True)]


VOLUME_WINDOW = 20
VOLUME_SPIKE = 3.0
RSI_WINDOW = 14


def add_indicators(series, step=60000):
    gains, losses = [], []
    avg_gain = avg_loss = None
    for index, row in enumerate(series):
        previous = series[max(0, index - VOLUME_WINDOW):index]
        complete = len(previous) == VOLUME_WINDOW and row["end"] - previous[0]["end"] == VOLUME_WINDOW * step
        baseline = sum(item["volume"] for item in previous) / VOLUME_WINDOW if complete else None
        ratio = row["volume"] / baseline if baseline and baseline > 0 else None
        row.update(volume_ratio=ratio, volume_spike=ratio is not None and ratio >= VOLUME_SPIKE)

        if not index or row["end"] - series[index - 1]["end"] != step:
            gains, losses = [], []
            avg_gain = avg_loss = None
        else:
            change = row["close"] - series[index - 1]["close"]
            gain, loss = max(change, 0), max(-change, 0)
            if avg_gain is None:
                gains.append(gain)
                losses.append(loss)
                if len(gains) == RSI_WINDOW:
                    avg_gain = sum(gains) / RSI_WINDOW
                    avg_loss = sum(losses) / RSI_WINDOW
            else:
                avg_gain = (avg_gain * (RSI_WINDOW - 1) + gain) / RSI_WINDOW
                avg_loss = (avg_loss * (RSI_WINDOW - 1) + loss) / RSI_WINDOW
        if avg_gain is None:
            row["rsi"] = None
        elif avg_loss == 0:
            row["rsi"] = 100 if avg_gain else 50
        else:
            row["rsi"] = 100 - 100 / (1 + avg_gain / avg_loss)
    return series


def summarize_chart(series, step=60000):
    last = series[-1]
    recent = [row for row in series if row["end"] > last["end"] - 30 * step]
    ma5, ma20 = last["ma5"], last["ma20"]
    return {
        "time": last["end"], "rsi": last["rsi"],
        "ma_gap_pct": (ma5 / ma20 - 1) * 100 if ma5 is not None and ma20 else None,
        "low": min(row["low"] for row in recent), "high": max(row["high"] for row in recent),
        "volume": last["volume"], "volume_ratio": last["volume_ratio"],
    }


INTERVALS = (1,5,15,60,1440)

def chart(market, minutes=1, radar_only=False):
    if minutes not in INTERVALS:
        raise ValueError("interval")
    step = minutes * 60000
    key = (market,minutes,radar_only)
    with _chart_locks[market]:
        existing, expiry = _charts.get(key, (None, 0))
        if monotonic() < expiry:
            return existing
        _charts[key] = (None, monotonic() + 5)
        rows = fetch("candles/days" if minutes==1440 else f"candles/minutes/{minutes}", market=market, count=200)
        series = []
        for row in reversed(rows):
            stamp = datetime.fromisoformat(row["candle_date_time_utc"]).replace(tzinfo=timezone.utc)
            end = int(stamp.timestamp() * 1000) + step
            if end <= int(datetime.now(timezone.utc).timestamp() * 1000):
                series.append({
                    "end": end, "open": float(row["opening_price"]), "high": float(row["high_price"]),
                    "low": float(row["low_price"]), "close": float(row["trade_price"]),
                    "volume": float(row["candle_acc_trade_volume"]),
                })
        if not series:
            raise ValueError("종목의 분봉이 없습니다.")
        for index, row in enumerate(series):
            for window in (5, 20):
                values = series[max(0, index + 1 - window):index + 1]
                complete = len(values) == window and row["end"] - values[0]["end"] == (window - 1) * step
                row[f"ma{window}"] = sum(item["close"] for item in values) / window if complete else None

        add_indicators(series,step)
        if radar_only:
            _charts[key]=(series, monotonic()+15)
            return series
        trades = fetch("trades/ticks", market=market, count=500)
        if not trades:
            raise ValueError("종목의 최근 체결이 없습니다.")
        result = {
            "candles": series[-180:], "profile": profile(trades),
            "analysis": summarize_chart(series, step),
            "profile_at": int(trades[0]["timestamp"]), "trade_count": len(trades),
            "recent_trades": [
                {"price": float(row["trade_price"]), "size": float(row["trade_volume"]),
                 "time": int(row["timestamp"]), "side": row["ask_bid"]}
                for row in trades[:12]
            ],
        }
        _charts[key] = (result, monotonic() + 20)
        return result

